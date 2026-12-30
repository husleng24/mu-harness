"""Put a serial decision_peer trial behind the R58 ledger. No network client."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r58_r60 import budget, ledger, runner
from r58_r60.ledger import digest, require
from goal import meter


def run(peer, root, task, arm, checks, *, book, slot, approve, authorize, transport,
        input_bound=None, binding=None, stable=()):
    """Execute a single serial trial under a trusted caller's policy and ledger.

    The caller owns isolation, independent approvals, admission and cleanup.
    input_bound(packet) must be an authenticated inclusive token ceiling for
    those exact bytes. Without proof the full context price blocks the claim.
    transport returns a native Chat completion with authenticated usage. Any
    unknown effect interrupts this trial. No retries, close or recovery here.
    """
    dispatch = action = None

    def claim(kind, request, event, amount):
        body = digest(event)
        permit = book.permit(slot, kind, request, body, amount)
        require(approve(kind, permit, event) is True, 'claim refused')
        return book.claim(slot, kind, request, body, permit, amount)

    def preserve(event):
        nonlocal dispatch, action
        require(dispatch is None and action is None and book.pending is None, 'effect unresolved')
        if event['kind'] == 'dispatch':
            # Reservation needs the exact bytes. Stage this event without
            # releasing any external effect until exchange validates them.
            dispatch = event
        else:
            require(event['kind'] == 'review', 'unexpected gate')
            vote = event['vote']
            if vote['allowed']:
                token = claim('action', vote['request'], event, 0)
                action = (vote, token)
        return True

    def exchange(packet, turn):
        nonlocal dispatch
        require(dispatch and dispatch['sent'] == runner.digest(packet)
                and dispatch['wire_bytes'] == len(packet), 'different packet')
        limit = input_bound(packet) if input_bound is not None else budget.WINDOW
        hold = budget.quote(packet, limit)
        # Keep the version bound to the permit across approval and durable acknowledgement.
        revision = dispatch['revision']
        token = claim('model', dispatch['model'], dispatch, hold)
        dispatch = None
        require(runner.version(root) == revision, 'workspace changed during model claim')
        response = transport(packet, turn)
        usage = meter.usage('chat', response)
        require(usage['input'] <= limit, 'usage exceeds authorized input')
        charge = budget.cost(usage['hit'], usage['miss'], usage['output'])
        book.complete(token, charge, digest(response))
        choice, = response['choices']
        require(len(choice['message'].get('tool_calls') or []) <= 1, 'batch unsupported')
        return response

    def observe(event):
        nonlocal action
        if action is not None:
            vote, token = action
            require(all(event[k] == vote[k] for k in ('request', 'model', 'name'))
                    and event['status'] in ('ok', 'error'), 'unmatched effect')
            book.complete(token, 0, digest(event))
            action = None
        else:
            require(event['name'] not in runner.receipts.REVIEWED or event['status'] == 'denied',
                    'missing effect claim')
        return True

    try:
        result = runner.run(peer, root, task, arm, checks, authorize=authorize,
                            preserve=preserve, exchange=exchange, observe=observe,
                            binding=binding, stable=stable)
        require(action is dispatch is book.pending is None, 'unknown result')
        return result
    except BaseException:
        if not book.broken and not book.stopped:
            book.cancel()
        raise


# Synthetic accounting only. This constant makes no assertion about any
# provider tokenizer, hidden prompt or possible billable overhead.
BOUND = 32768
SLOT = 'D-control-only'
TASK = 'Read state, set n to 2, then check the requested value.'
CHECK = 'grep -qx n=2 state'
CHECKS = (('.', CHECK),)
READ = runner.propose('read_file', dict(path='state', offset=0, length=32))
EDIT = runner.verify_checks.edit('state', 'n=1', 'n=2')
TEST = runner.verify_checks.bash(CHECK)


def _reply(text, turn):
    response = json.loads(runner.chat_packet(runner.reply(text, turn)['response']))
    response['usage'] = dict(prompt_tokens=1000+turn, prompt_cache_hit_tokens=50,
                             prompt_cache_miss_tokens=950+turn, completion_tokens=20)
    return response


def _transport(packet, turn, batch):
    rows = runner.variants.observations(json.loads(packet))
    if not rows:
        return _reply(READ, turn)
    row, = rows
    require(row['status'] == 'ok', 'unexpected synthetic outcome')
    if row['name'] == 'read_file' and json.loads(row['output'])['content'] == 'n=1\n':
        return _reply(EDIT + TEST if batch else EDIT, turn)
    if row['name'] == 'apply_edits':
        return _reply(TEST, turn)
    require(row['name'] == 'bash' and json.loads(row['output'])['exit_code'] == 0, 'missing check')
    return _reply('complete', turn)


def _authorize(item):
    name, args = item['name'], item['args']
    return ((name == 'apply_edits' and runner.propose(name, args) == EDIT)
            or (name == 'bash' and args == dict(command=CHECK, cwd='.')))


def _case(peer, mode):
    approved = []
    batch = 'R58/synthetic/' + mode
    with TemporaryDirectory() as folder:
        journal = Path(folder)/'events'

        def append(event):
            with journal.open('ab') as stream:
                stream.write(ledger.encoded(event) + b'\n')
                stream.flush()
                os.fsync(stream.fileno())
            return True

        def approve(kind, permit, event):
            approved.append(event)
            return not (mode == 'refusal' and kind == 'action')

        book = ledger.Ledger(batch, [SLOT], append)
        result, reason = None, None
        with TemporaryDirectory() as work:
            root = Path(work)
            (root/'state').write_text('n=1\n')
            try:
                result = run(peer, root, TASK, 'M', CHECKS, book=book, slot=SLOT, approve=approve,
                             authorize=_authorize, stable=CHECKS, input_bound=lambda _: BOUND,
                             transport=lambda packet, turn: _transport(packet, turn, mode == 'batch'))
            except ValueError as exc:
                if str(exc) not in ('claim refused', 'batch unsupported'):
                    raise
                reason = str(exc)
            final = runner.version(root)
        require(not root.exists(), 'incomplete cleanup')
        if result:
            book.close(SLOT, 0, digest(['removed', final]), digest(result))
        events = [json.loads(line) for line in journal.read_bytes().splitlines()]
    return dict(proposals=approved, events=events, final=final, result=result, stop=reason)


def control(peer):
    """Use real peer feedback with a synthetic transport and a private local journal."""
    return {mode: _case(peer, mode) for mode in ('serial', 'refusal', 'batch')}


def _effects(result, old, new):
    """Reconstruct the expected proposal identities and resulting observations."""
    require((result['arm'], result['initial'], result['final']) == ('M', old, new)
            and result['answer'] == runner.digest(b'complete') and len(result['requests']) == 4,
            'unexpected peer result')
    common = dict(arm='M', policy=result['policy'], initial=old)
    actions = result['actions']
    read, edit, test = actions
    require(read['name'] == 'read_file' and read['arguments'] == digest(
                dict(path='state', offset=0, length=32)) and edit['name'] == 'apply_edits'
            and edit['applied'] is edit['durable'] is True and edit['cleanup_pending'] is False
            and test['name'] == 'bash' and test['exit'] == 0 and test['check'] == 0,
            'wrong edit or check')
    proposals, receipts = [], {}
    for turn, call in enumerate(result['requests']):
        require(call['model'] == 2*turn+1 and call['revision'] == (old if turn < 2 else new)
                and call['native'] == ledger.fingerprint(call['sent']) and call['note'] is None,
                'decision identity')
        proposals.append(dict(kind='dispatch', **common, **call))
        if turn == 3:
            break
        row = actions[turn]
        require(row['model'] == call['model'] and row['action'] == 1 and row['status'] == 'ok'
                and row['request'] == call['model']+1 and row['record'] == 3*turn+3,
                'unexpected action')
        if not turn:
            continue
        params = (dict(path='state', edits=[dict(old_text='n=1', new_text='n=2')])
                  if turn == 1 else dict(command=CHECK, cwd='.'))
        require(row['allowed'] is True and row['arguments'] == digest(params)
                and row['signature'] == digest([row['name'], params])
                and row['before'] == call['revision'] and row['after'] == new, 'approval drift')
        vote = {k: row[k] for k in runner.receipts.REVIEW}
        proposals.append(dict(kind='review', sent=call['sent'], vote=vote, **common))
        fields = ('request', 'model', 'name', 'status', 'record', 'output', 'arguments')
        receipts[row['request']] = digest(dict(batch_revision=new, **{k: row[k] for k in fields}))
    return proposals, receipts


def verify(report):
    """Recompute synthetic reservations, settlements and the two rejected prefixes."""
    require(set(report) == {'serial', 'refusal', 'batch'}, 'missing bridge case')
    old, new = (digest(dict(state=[0, runner.digest(v)])) for v in (b'n=1\n', b'n=2\n'))
    result = report['serial']['result']
    proposals, receipts = _effects(result, old, new)
    for mode, case in report.items():
        reason = {'serial': None, 'refusal': 'claim refused', 'batch': 'batch unsupported'}[mode]
        count = {'serial': 6, 'refusal': 3, 'batch': 2}[mode]
        require(case['stop'] == reason and case['proposals'] == proposals[:count]
                and case['final'] == (new if not reason else old)
                and (not reason or case['result'] is None), 'wrong stopping boundary')
        batch = 'R58/synthetic/' + mode
        expected = ledger.Ledger(batch, [SLOT], lambda _: True)
        for event in proposals[:2 if reason else count]:
            if event['kind'] == 'dispatch':
                kind, number = 'model', event['model']
                turn = (number-1)//2
                text = [READ, EDIT + TEST if mode == 'batch' else EDIT, TEST, 'complete'][turn]
                receipt = digest(_reply(text, turn))
                amount = budget.cost(0, BOUND, budget.OUTPUT)
                charge = budget.cost(50, 950+turn, 20)
            else:
                kind, number = 'action', event['vote']['request']
                receipt, amount, charge = receipts[number], 0, 0
            body = digest(event)
            token = expected.permit(SLOT, kind, number, body, amount)
            expected.claim(SLOT, kind, number, body, token, amount)
            expected.complete(token, charge, receipt)
        if reason:
            expected.cancel()
        else:
            expected.close(SLOT, 0, digest(['removed', new]), digest(result))
        require(ledger.encoded(case['events']) == ledger.encoded(expected.records), 'ledger mismatch')
        restored = ledger.Ledger(batch, [SLOT], None, case['events'])
        require(restored.pending is None and restored.held == 0 and restored.spent == expected.spent
                and restored.stopped == bool(reason), 'wrong recovery state')


if __name__ == '__main__':
    report = control(Path(sys.argv[1]))
    verify(report)
    print(json.dumps(report, separators=(',', ':')))
