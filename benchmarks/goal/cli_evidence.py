"""Reconcile Pi and Codex receipts. No guest access, permissions, publication or model calls."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'clients'))
from clients import cli_receipt
from clients.exchange import protocol_for
from . import native_evidence as common
from .journal import v


def checkpoints(receipt, capture, read):
    """Confirm every disclosure against the previous callbacks, including negative decisions."""
    votes = receipt['votes']
    outputs = {}
    v.fingerprint(capture['native']['tools_sha256'])
    for i, grant in enumerate(receipt['grants']):
        row = read(i+1)
        batch = [vote for vote in votes if vote['turn'] == i]
        expected = {str(vote['request']) for vote in batch if vote['request']}
        v.require(row['grant'] == grant and row['votes'] == batch and row['tools_sha256'] ==
                  capture['native']['tools_sha256'] and row['visible'].keys() == expected
                  and expected.isdisjoint(outputs), 'unverified CLI disclosure')
        for digest in row['visible'].values():
            v.fingerprint(digest)
        outputs.update(row['visible'])
    ordinary = {str(row['request']): row for row in votes if row['mode'] == 'execute'}
    v.require(ordinary.keys() == receipt['commands'].keys(), 'missing CLI command')
    for key, command in receipt['commands'].items():
        v.require(command['request'] == int(key) and v.sha(command['proposal'].encode()) ==
                  ordinary[key]['arguments_sha256'] and ('observation' in command) == (key in outputs)
                  and (key not in outputs or v.object_digest(command['observation']) == outputs[key]),
                  'different command observation')
    return outputs


def decisions(receipt, rows, retests, visible):
    """Join private approvals to release intents. Expose hashes and measurements only."""
    votes = {}
    confirmed = receipt['confirmed']
    approvals = [r['intent'] for r in rows if r['intent']['kind'] == 'authorization']
    for decision, item in zip(receipt['votes'], approvals, strict=True):
        request = item['request']
        key = str(request)
        v.require(decision['human'] is False and decision['mode'] == (decision['scope'] if item['allowed'] else 'deny')
                  and all(decision[k] == item[k] for k in ('seq', 'request', 'name_sha256', 'arguments_sha256'))
                  and (not request or all(decision[k] == item[k] for k in ('call_sha256', 'scope'))),
                  'different CLI intent')
        votes[key] = dict(mode=decision['mode'], turn=decision['turn'], confirmed_ms=v.integer(confirmed[key]),
                          retest=retests.get(request, False), observed_sha256=visible.get(key))
    v.require(confirmed.keys() == votes.keys() and set(retests) ==
              {int(key) for key, vote in votes.items() if vote['mode'] == 'execute'}, 'incomplete CLI vote review')
    return votes


def activity(position, trial, rows, votes, end, events, ended):
    """Use callback order for permission timing and actual effect order for revisions."""
    name = position.split('/')[-1].lower()
    cli_receipt.check(name, end)
    columns = cli_receipt.pi_job.FIELDS if name == 'pi' else cli_receipt.codex_job.FIELDS
    actions = [dict(zip(columns, fields, strict=True)) for fields in end['actions']]
    first = events[0]['reserved_ms']
    v.require(len(rows) == 1+sum(end['counts']) and len(events) == end['counts'][0]
              and len(votes) == len(actions)+1, 'different CLI totals')
    measured, commands, seen, keys = [], {}, set(), set()
    previous = model = 0
    effects = []
    for request, row in enumerate(rows):
        item = row['intent']
        stamp = v.integer(row['at_ms'])
        v.require(item['position'] == position and item['request'] == request
                  and row['sequence'] == request+1 and row['stream'] == rows[0]['stream']
                  and previous <= stamp <= ended, 'nonconsecutive CLI stream')
        if item['kind'] == 'model':
            v.require(request and len(measured) < len(events), 'unexpected CLI dispatch')
            event = events[len(measured)]
            expected = position.replace('/', '-')+f'-{trial}-{len(measured)+1}'
            v.require(item['id'] == event['id'] == expected and item['protocol'] == protocol_for(name)
                      and previous <= event['reserved_ms'] <= event['settled_ms'] <= stamp, 'unmatched CLI exchange')
            for field in ('client_sha256', 'request_sha256', 'reply_sha256', 'wire_sha256'):
                v.fingerprint(item[field])
            measured.append(dict(event, edits=0, repeated=0, approvals=0, retested=False, elapsed_ms=stamp-first))
            previous = stamp
            model = request
            keys.clear()
            continue
        vote = votes[str(request)]
        mode = vote['mode']
        previous = v.integer(vote['confirmed_ms'])
        v.require(item['kind'] == 'authorization' and item['seq'] == request+1 and item['model'] == model
                  and item['action'] == request-model and item['allowed'] is (mode != 'deny')
                  and stamp <= previous <= ended and vote['turn'] == len(measured)
                  and type(vote['retest']) is bool and (not vote['retest'] or mode == 'execute'),
                  'different CLI authority')
        if request == 0:
            v.require(mode == 'open' and vote['observed_sha256'] is None and item['name_sha256'] == v.sha(b'open'),
                      'invalid CLI opening')
            continue
        record = actions[request-len(measured)-1]
        proposal = v.integer(item['proposal'], 1)
        v.require(model and 1 <= proposal <= 8 and proposal not in keys and item['call_sha256'] not in keys
                  and mode == record['mode'] and (mode == 'deny' or mode == item['scope'])
                  and record['turn'] == len(measured) and record['callback_sha256'] == item['callback_sha256'],
                  'unmatched guest action')
        keys.update((proposal, item['call_sha256']))
        tool = record['name']
        if name == 'codex' and tool == 'Bash':
            tool = 'exec_command'
        v.require(item['name_sha256'] == v.sha(tool.encode()), 'different CLI tool')
        for field in ('arguments_sha256', 'call_sha256', 'proposed_sha256'):
            v.fingerprint(item[field])
        signature = item['name_sha256'], item['proposed_sha256']
        measured[-1]['repeated'] += int(signature in seen)
        seen.add(signature)
        digest = vote['observed_sha256']
        if len(measured) < len(events):
            v.fingerprint(digest)
            v.require(name != 'pi' or digest == record['observed_sha256'], 'changed Pi feedback')
        else:
            v.require(digest is None, 'invented CLI feedback')
        if mode in ('execute', 'git'):
            v.require(record['status'] is not None, 'unconfirmed shell command')
            commands[str(request)] = {k: record[k] for k in ('mode', 'status', 'bytes')}
        if mode in ('write', 'execute', 'git'):
            effects.append((record.get('order', len(effects)+1), record, vote))
    v.require(len(measured) == len(events), 'missing CLI grant')
    revision = None
    for _, effect, vote in sorted(effects, key=lambda value: value[0]):
        current = measured[effect['turn']-1]
        before, after = effect['before_sha256'], effect['after_sha256']
        if before != after:
            if not current['edits']:
                current['elapsed_ms'] = vote['confirmed_ms']-first
            current['edits'] += 1
            revision = after
            current['retested'] = False
        if vote['retest']:
            v.require(before == after, 'retest changed revision')
            current['retested'] = before == revision
    v.require(not end['returncode'] or end['blocked'], 'unclassified CLI failure')
    return measured, commands, 'budget' if end['blocked'] else 'complete'


def review(plan, position, launch, boot, raw, capture, rows, events, votes, *, ended_ms, grader, trial,
           replaces_sha256, clearance):
    """Share the measured launch, commit grader, ledger score and archive format with μ."""
    stage, task, version = position.split('/')
    v.require(stage == 'R41' and position in v.ORDER and version in ('Pi', 'Codex')
              and 0 < len(raw) <= 262144
              and clearance['source'] == 'live' and clearance['pending'] is False
              and all(clearance[key] is True for key in ('authorized', 'isolated', 'cleanup')),
              'unsupported CLI trial')
    v.check_replacement(plan, position, trial, replaces_sha256)
    receipt = v.parse(raw)
    common._fields(receipt, 'launch_sha256 log_sha256 guest unmounted end collection independent')
    v.require(v.canonical(receipt).encode() == raw and capture['native']['client'] == version.lower()
              and capture['native']['stream'] == rows[0]['stream']
              and capture['end_sha256'] == v.object_digest(receipt['end'])
              and rows[0]['intent']['arguments_sha256'] == boot['task_sha256'], 'different CLI capture')
    common._launch(plan, task, version, launch, boot, receipt, grader)
    measured, commands, reason = activity(position, trial, rows, votes, receipt['end'], events, ended_ms)
    delivery = common._delivery(plan, task, receipt['collection'], receipt['independent'], commands, grader)
    shared = dict(kind='autonomous', source='live', trial=trial, task=task, version=version,
                  version_sha256=launch['version_sha256'], ledger_sha256=v.meter_digest(events))
    if trial > 1:
        shared['replaces_sha256'] = replaces_sha256
    # Redacted release records contain request IDs, timestamps, votes and
    # hashes only. Never copy the private command or raw upstream payload.
    trace = dict(shared, native=capture['native'], votes=votes, releases=rows, ended_ms=ended_ms,
                 end=receipt['end'], guest=receipt['guest'], unmounted=receipt['unmounted'], delivery=delivery)
    return common.result_record(plan, position, launch, raw, receipt, shared, trace, grader, clearance,
                                measured, ended_ms, reason, delivery)


def replay(plan, data, trace, grader, proof):
    """Independently replay the client-specific metrics and verify the same final receipt."""
    version, task = data['version'], data['task']
    position = 'R41/'+task+'/'+version
    fields = v.METER_FIELDS + ('max_input', 'max_output', 'reserved_ms', 'settled_ms')
    events = [{key: event[key] for key in fields} for event in data['events']]
    rows = trace['releases']
    ended = trace['ended_ms']
    v.check_replacement(plan, position, data['trial'], data.get('replaces_sha256'))
    v.require(position in v.ORDER and version in ('Pi', 'Codex')
              and trace.get('replaces_sha256') == data.get('replaces_sha256')
              and trace['native']['client'] == version.lower() and rows[0]['stream'] == trace['native']['stream']
              and v.object_digest(trace) == data['trace_sha256'] and v.object_digest(rows) == proof['intents_sha256']
              and rows[0]['intent']['arguments_sha256'] == plan['tasks'][task]['prompt_sha256']
              and ended == events[0]['reserved_ms']+data['elapsed_ms']
              and all(trace[k] == data[k] for k in ('task', 'version', 'source', 'kind', 'trial', 'version_sha256',
                                                   'ledger_sha256'))
              and all(data[k] == plan['policy'][k] for k in common.PLATFORM)
              and all(data[k] == plan['tasks'][task][k] for k in v.TASK_DIGESTS), 'unrelated CLI trace')
    v.fingerprint(trace['native']['tools_sha256'])
    measured, commands, reason = activity(position, data['trial'], rows, trace['votes'], trace['end'], events, ended)
    grade = data['commit_receipt' if data['verified'] else 'nop_receipt']
    delivery = common._delivery(plan, task, data['collection'], grade, commands, grader)
    receipt = dict(launch_sha256=data['launch_sha256'], log_sha256=data['log_sha256'], guest=trace['guest'],
                   unmounted=trace['unmounted'], end=trace['end'], collection=data['collection'], independent=grade)
    guest = trace['guest']
    v.require(v.object_digest(receipt) == data['receipt_sha256'] and trace['unmounted'] is True
              and guest['guest_exit'] == guest['final_populated'] == 0
              and guest['arch'] == 'x86_64' and guest['accelerator'] == 'kvm'
              and v.canonical(measured) == v.canonical(data['events']) and data['stop'] == reason
              and delivery == trace['delivery'] and data['verified'] is (delivery['outcome'] == 'verified')
              and data['rewards'] == grade['rewards'] and data['diff_sha256'] == grade['patch_sha256']
              and data['delivery'] == grade['delivery'], 'mismatched CLI outcome')
