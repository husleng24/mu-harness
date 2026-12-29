"""Synthetic inputs for the offline runner's local reply function only."""
from goal import journal
from goal.journal import v


def terms():
    """Return fresh simulated prices and bounds. These carry no account authority."""
    data = dict(synthetic=True, round='R34-R41', attempts=len(v.ORDER), retries=0,
                model='synthetic-offline', api_model='deepseek-flash', effort='high',
                max_requests=12, max_ms=300000, max_input=131072, max_output=4096,
                unit_cny='0.00000001', trial_units=1000000, total_units=1000000,
                rates=dict(hit=1, miss=2, output=3), reserve_rates=dict(hit=2, miss=4, output=6))
    data['hold_units'] = v.reservation(dict(rates=data['reserve_rates']), data['max_input'], data['max_output'])
    return data


def setup(folder):
    """Return a draft and an exclusive terms file in Simulation's temporary directory.

    Only Simulation supplies the control window and freezes the plan. No study
    manifest, private assignments, prior observations or account files are read.
    """
    # The journal validates a full nine-slot schema even for one feedback control.
    # Use only the verifier's own diagnostic constants and synthetic placeholders.
    tasks = {}
    for slot in v.TASKS:
        name = 'fixture-'+slot
        tasks[slot] = dict(id=name, repository=name, checksum=v.object_digest(name),
                           delivery='commit', f2p_total=1, p2p_total=1,
                           **{field: v.object_digest([name, field]) for field in v.TASK_DIGESTS})
    for slot, (name, (checksum, new, old)) in zip(v.TASKS[:3], v.D.items(), strict=True):
        tasks[slot].update(id=name, checksum=checksum, f2p_total=new, p2p_total=old)

    versions = dict.fromkeys(v.ENTRY)
    versions['A'] = dict(commit=v.A, arch='x86_64', entry='mu_submission_open/run',
                         release=dict(arch='x86_64', binary_sha256=v.object_digest('fixture-release')),
                         **{key: v.object_digest(['fixture', key]) for key in
                            ('binary_sha256', 'source_sha256', 'config_sha256', 'driver_build_sha256')})
    inventory = {group: dict.fromkeys(suites) for group, suites in v.SUITES.items()}
    for group in v.A_SUITES:
        inventory[group]['release'] = ['fixture']
    policy = dict(network='offline', cpu=1, memory_bytes=1048576, scope_sha256=v.object_digest('fixture-scope'),
                  toolchain_sha256=v.object_digest('fixture-tools'))
    draft = dict(schema=1, seed='fixture', tasks=tasks, versions=versions, inventory=inventory, amendments=[],
                 order=list(v.ORDER), controls={k: list(names) for k, names in v.CONTROLS.items()},
                 policy=policy, plan_sha256=None)
    path = journal.database(folder).with_name('synthetic-terms.json')
    with path.open('xb') as output:
        output.write(v.canonical(terms()).encode())
    return draft, path
