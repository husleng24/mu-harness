"""Join a closed μ Run, isolated grading and independent observation review. No file access."""
from base64 import b64decode, b64encode
from copy import deepcopy

from r68 import store, trace
from r68.trace import v
from . import cases, verify_evidence


def _check(ok):
    if not ok:
        raise ValueError('inconsistent private trial evidence')


def _calls(raw):
    for turn in raw['turns']:
        yield from turn['calls']


def _observations(result):
    raw, launch = result['trace'], result['launch']
    trace.analyze(raw)
    _check(raw['review'] == {} and raw['task_sha256'] == launch['case_sha256']
           and raw['prompt_sha256'] == launch['prompt_sha256']
           and raw['initial_sha256'] == launch['input_sha256']
           and type(result['exit']) is int and raw['completed'] == (result['exit'] == 0))
    expected = (c for c in _calls(raw) if c['observation'] is not None)
    items = []
    _check(type(result['observations']) is list)
    for call, row in zip(expected, result['observations'], strict=True):
        trace.fields(row, 'request tool arguments output')
        _check(all(type(row[k]) is str for k in ('tool', 'arguments', 'output'))
               and v.integer(row['request'], 1) == call['request']
               and v.sha(row['output'].encode()) == call['output_sha256']
               and v.object_digest(dict(name=row['tool'], arguments=row['arguments'])) == call['proposal_sha256'])
        if call['category'] == 'command' and call['operation']:
            # An approval, process description or zero exit alone cannot prove an isolated check.
            code = store._exit_code(dict(body=row['output']), call['operation'])
            _check(code is not None and code == call['exit_code'] and call['approved'] is True
                   and call['before_sha256'] == call['after_sha256'] and call['before_sha256'])
        elif call['category'] != 'read' or call['operation'] != 'read' or call['status'] != 'ok':
            continue
        items.append(dict(row, status=call['status'], exit_code=call['exit_code'],
                          observation_sha256=call['output_sha256']))
    return items


def observations(result):
    """Private list of successful reads and confirmed checks requiring independent review.

    Keep tool, arguments and output inside the authorized reviewer. Never include them
    in public evidence. The reviewer may decide that an item has no qualifying facts.
    """
    try:
        return _observations(result)
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, RecursionError):
        raise ValueError('invalid private observation records') from None


def _labels(items, relevance):
    if relevance is None:
        return None, []
    _check(type(relevance) is dict and all(type(key) is int for key in relevance)
           and relevance.keys() <= {item['request'] for item in items})
    decisions, facts = [], []
    for item in items:
        request = item['request']
        if request not in relevance:
            continue
        evidence = relevance[request]
        trace.fields(evidence, 'observation_sha256 proof_sha256 facts')
        v.fingerprint(evidence['proof_sha256'])
        labels = evidence['facts']
        _check(evidence['observation_sha256'] == item['observation_sha256']
               and type(labels) is list and len(labels) == len(set(labels))
               and set(labels) <= {'relevant', 'test', 'failure'})
        decisions.append(dict(request=request, observation_sha256=evidence['observation_sha256'],
                              proof_sha256=evidence['proof_sha256'], kinds=sorted(labels)))
        code = item['exit_code']
        for kind in labels:
            _check((kind == 'relevant' and item['status'] == 'ok')
                   or (kind == 'failure' and code is not None and code > 0)
                   or (kind == 'test' and code == 0))
            facts.append(dict(request=request, kind=kind, proof_sha256=evidence['proof_sha256']))
    # A missing earlier observation could precede the first labelled read.
    # A missing later check could invalidate a positive test. Don't infer either.
    return (decisions, facts) if len(items) == len(relevance) else (None, [])


def _revisions(result, judged):
    expected = (c for c in _calls(result['trace'])
                if c['before_sha256'] and c['after_sha256'] and c['before_sha256'] != c['after_sha256'])
    facts, rows = [], judged['changes']
    _check(type(rows) is list and type(result['changes']) is list)
    for call, change, score in zip(expected, result['changes'], rows, strict=True):
        _check(v.integer(change['request'], 1) == call['request'] == score['request']
               and change['before_sha256'] == call['before_sha256']
               and change['after_sha256'] == call['after_sha256'] == score['after_sha256']
               and type(change['files']) is dict and change['files'])
        if score['effective'] is True:
            facts.append(dict(request=call['request'], kind='effective', proof_sha256=score['proof_sha256']))
    # Missing independent measurements cannot be excused as failed tests.
    # The public replay validates every error, count and adjacent comparison.
    _check(judged['review_complete'] is all(row['effective'] is not None for row in rows))
    return facts


def _delivery(result, judged):
    delivery, grade, final = result['delivery'].copy(), judged['grade'], judged['final_sha256']
    patch = delivery.pop('patch')
    _check(cases._encode(delivery) == cases._encode(judged['delivery']) and delivery['final_sha256'] == final
           and (v.integer(judged['changed_files']) > 0) == (final != result['trace']['initial_sha256']))
    pin = delivery['patch_sha256']
    delivered = patch is not None
    if delivered:
        raw = b64decode(patch, validate=True)
        _check(raw and b64encode(raw).decode() == patch and v.sha(raw) == pin
               and 0 < v.integer(delivery['approved_ns']) < v.integer(delivery['delivered_ns'])
               and delivery['reconstructed_sha256'] == grade['reconstructed_sha256'] == final)
    else:
        _check(delivery['approved_ns'] is delivery['delivered_ns'] is delivery['reconstructed_sha256'] is None)
    _check(pin is None or final != result['trace']['initial_sha256'])
    proof = cases._digest(judged)
    row = dict(grade=dict(grade, receipt_sha256=proof), patch_sha256=pin)
    passed, _ = verify_evidence._grade(row, judged['pins'], final, delivered)
    if delivered:
        latest = judged['changes'][-1]
        _check(all(grade[key] == latest[key] for key in ('error', 'target_passed', 'preserved_passed')))
    return dict(approved=delivery['approved_ns'] is not None, delivered=delivered, passed=passed,
                final_sha256=final, patch_sha256=pin, proof_sha256=proof,
                approved_ns=delivery['approved_ns'], delivered_ns=delivery['delivered_ns'],
                graded_ns=None, grade_elapsed_ns=judged['elapsed_ns'])


def review(result, judged, relevance):
    """Return a checked public trace and metrics, leaving both private receipts unchanged.

    Supply authenticated trial and grading receipts after validating the launch,
    control bundle pin, guest cleanup and transport closure. Map each integer
    observations(result) request to a dict with observation_sha256, proof_sha256,
    and facts (a list of relevant, failure or test, empty for reviewed negatives).
    None or missing decisions leave complete_capture false. A missing grader
    returns the original provisional trace. Inconsistent records raise ValueError.
    """
    try:
        items = _observations(result)
        raw = deepcopy(result['trace'])
        if judged is not None:
            pins = judged['pins']
            v.fingerprint(judged['bundle_sha256'])
            _check(pins['input_sha256'] == raw['initial_sha256']
                   and pins['deps_sha256'] == result['launch']['deps_sha256']
                   and judged['attempt_sha256'] == cases._digest({k: result[k] for k in ('changes', 'delivery')}))
            decisions, facts = _labels(items, relevance)
            facts.extend(_revisions(result, judged))
            contributions = dict(target_total=pins['target_total'], preserved_total=pins['preserved_total'],
                                 rows=deepcopy(judged['changes']))
            raw['review'] = dict(complete=decisions is not None, relevance=decisions, facts=facts,
                                 contributions=contributions,
                                 delivery=_delivery(result, judged))
        return raw, trace.analyze(raw)
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, RecursionError, OverflowError):
        raise ValueError('invalid trial review') from None
