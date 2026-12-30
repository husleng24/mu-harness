"""R58 metering. All amounts are integer 10^-8 CNY, including unknown holds."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r58_r60.ledger import LIMITS, SLOT, TOTAL, require

WINDOW = 1_048_576
OUTPUT = 8192
MODEL = 'deepseek-flash'
RATES = dict(hit=4, miss=200, output=800)
PLAN = dict(model=MODEL, reasoning_effort='high', thinking='enabled (default)',
            units_per_yuan=100_000_000, peak=RATES, output=OUTPUT, window=WINDOW,
            total=TOTAL, slot=SLOT, D=LIMITS['D']*SLOT, V=LIMITS['V']*SLOT,
            unassigned=TOTAL-sum(LIMITS.values())*SLOT, calls_per_slot=70,
            other_costs=0, paid_services=[], retries=0)


def cost(hit, miss, output):
    require(all(type(n) is int and n >= 0 for n in (hit, miss, output))
            and hit + miss <= WINDOW and output <= OUTPUT, 'invalid token counters')
    return hit*RATES['hit'] + miss*RATES['miss'] + output*RATES['output']


def _unique(entries):
    obj = dict(entries)
    require(len(obj) == len(entries), 'duplicate request field')
    return obj


def quote(packet, input_limit=WINDOW):
    """Require a trusted, inclusive billing bound. Default to the entire window.

    Only call this after authenticating the bound for the exact packet. This
    calculation does not establish that proof, authorize, or reserve funds.
    """
    require(type(packet) is bytes and len(packet) <= WINDOW, 'wire limit')
    body = json.loads(packet.decode(), object_pairs_hook=_unique)
    require(isinstance(body, dict) and set(body) <= {
        'model', 'stream', 'reasoning_effort', 'messages', 'max_tokens', 'tools', 'tool_choice'}
        and body.get('model') == MODEL and body.get('stream') is False
        and body.get('reasoning_effort') == 'high' and type(body.get('max_tokens')) is int
        and body['max_tokens'] == OUTPUT and isinstance(body.get('messages'), list)
        and body['messages'] and isinstance(body.get('tools', []), list)
        and all(isinstance(t, dict) and t.get('type') == 'function' for t in body.get('tools', [])),
        'unexpected model, reasoning, service or settings')
    require(type(input_limit) is int and input_limit > 0, 'invalid input bound')
    amount = cost(0, input_limit, OUTPUT)
    require(amount <= SLOT, 'reservation exceeds slot limit')
    return amount


def history(folder):
    """Use the old frozen events for feasibility only. Never transfer their balance."""
    estimates, calls, maximum = {}, 0, 0
    for path in sorted(folder.glob('trial-D*.json')):
        old = json.loads(path.read_bytes())
        slot = old['slot']
        require(slot not in estimates and old['events'], 'missing or repeated old trial')
        estimates[slot] = 0
        for row in old['events']:
            value = cost(row['hit'], row['miss'], row['output'])
            require(row['model'] == MODEL and row['charged'] == value and
                    row['hit']+row['miss'] == row['input'], 'historical rate mismatch')
            estimates[slot] += value
            calls += 1
            maximum = max(maximum, row['input'])
    require(len(estimates) == 40, 'incomplete historical cohort')
    return dict(source='R42-R47 D estimates only', slots=estimates, calls=calls,
                max_input=maximum, total=sum(estimates.values()),
                within_slot=sum(v <= SLOT for v in estimates.values()),
                whole_window=cost(0, WINDOW, OUTPUT),
                first_input_ceiling=(SLOT-cost(0, 0, OUTPUT))//RATES['miss'])
