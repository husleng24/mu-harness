"""Review a proposed R34–R41 plan in memory. No dispatch, journal or publication."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import seal
from .seal import v


def off_peak(days):
    """Convert explicitly reviewed Shanghai calendar dates to half-open UTC millisecond spans.

    Use consecutive dates only when both are approved. Never create a new
    scheduling boundary at midnight in a continuous low-price interval.
    """
    zone = ZoneInfo('Asia/Shanghai')
    windows = []
    for day in days:
        v.require(type(day) is date, 'expected Shanghai service date')
        midnight = datetime.combine(day, time(), zone)
        hours = ((0, 24),) if day.weekday() >= 5 else ((0, 9), (12, 14), (18, 24))
        for first, last in hours:
            start, end = (int((midnight+timedelta(hours=h)).timestamp())*1000 for h in (first, last))
            if windows and windows[-1]['end_ms'] == start:
                windows[-1]['end_ms'] = end
            else:
                windows.append(dict(start_ms=start, end_ms=end))
    return v.service_windows(dict(window=windows))


def toolchain_sha256(tasks, assets):
    """Bind all nine redacted task inputs and a name-to-SHA256 map of shared guest/build assets."""
    v.require(set(tasks) == set(v.TASKS) and type(assets) is dict and assets, 'missing toolchain inputs')
    for name, digest in assets.items():
        v.label(name)
        v.fingerprint(digest)
    images = {key: {field: tasks[key][field] for field in ('image_sha256', 'input_sha256')} for key in v.TASKS}
    for item in images.values():
        for digest in item.values():
            v.fingerprint(digest)
    return v.object_digest(dict(tasks=images, assets=assets))


def candidate(manifest, draft, approval, *, scope, assets, service_days):
    """Return a detached proposed manifest for review from the redacted preparation draft.

    Supply the exact approved bytes, shared authorization rules as a JSON
    object, measured asset hashes and ordered, verified off-peak service dates.
    The digest identifies the proposal. It grants no execution authority.
    """
    v.require(type(approval) is bytes and manifest['approval']['sha256'] == v.sha(approval)
              and manifest['policy'] is None, 'different approval or existing policy')
    v.require(type(scope) is dict and scope, 'missing common authorization rules')
    plan = seal.resume(manifest, draft)
    terms = v.parse(approval)
    keys = ('model', 'effort', 'rates', 'reserve_rates', 'max_requests', 'max_ms', 'trial_units', 'total_units')
    plan['policy'] = dict({k: terms[k] for k in keys}, service='DeepSeek', max_tokens=terms['max_output'],
                          accelerator='kvm', cpu=2, memory_bytes=8192*2**20, network='no-network',
                          scope_sha256=v.object_digest(scope), authorization_sha256=v.sha(approval),
                          toolchain_sha256=toolchain_sha256(plan['tasks'], assets), window=off_peak(service_days))
    v.approved_terms(plan['policy'], approval)
    plan['plan_sha256'] = v.plan_digest(plan)
    v.registration(plan, [])
    return plan


def service_deadline(policy, started_ms, now_ms, *, model, rates, reserve_rates):
    """Check independently observed actual model and prices on every preflight.

    Return the exclusive UTC millisecond deadline for this original attempt.
    The caller must obtain current terms independently of this plan and still
    verify disclosure, confinement, grading and metering before dispatch.
    """
    observed = dict(model=model, rates=rates, reserve_rates=reserve_rates)
    v.require(v.canonical(observed) == v.canonical({key: policy[key] for key in observed}),
              'service version or price changed')
    end = v.check_time(policy, started_ms, now_ms)
    deadline = min(end, started_ms+policy['max_ms'])
    v.require(now_ms < deadline, 'attempt deadline')
    return deadline
