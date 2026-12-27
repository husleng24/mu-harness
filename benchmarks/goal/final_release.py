"""Review the registered choice and both matrix observations in a private staging directory."""
import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import hosted_job
from goal import cli_identity, diagnostic_driver as d, final_matrix

v = d.v


def runner(folder, selected):
    job = d.load(folder, 'runner.json')
    launch = hosted_job.verify_matrix(job['head_sha'], selected)
    required = ['Verify public inputs before use or storage', 'Verify in disconnected disposable guests',
                'Publish offline counters', 'Clear offline counters']
    v.require(job['status'] == 'completed' and job['conclusion'] == 'success' and job['run_attempt'] == 1
              and [name for name, status, *_ in job['steps'] if name in required and status == 'success'] == required,
              'missing hosted execution')
    for name in ('run_id', 'id', 'artifact'):
        v.integer(job[name], 1)
    v.fingerprint(job['archive_sha256'])
    return dict(deployment=launch, job=job)


def review(private, folder, output):
    report, plan, checks, attempts, history = v._review(d.ROOT)
    v.control_order('defaults', attempts, checks)
    selected = report['summary']['selected']
    v.require(selected in ('B', 'C') and all(plan['versions'][k] is None for k in ('F', 'Pi', 'Codex'))
              and d.registered() == (plan, history), 'unavailable final selection')
    journal = d.journal.Journal(private, plan)
    v.require(journal.closed_history() == history and journal.status()['pending'] is None, 'open trial')
    identity = plan['versions'][selected]
    machine = runner(folder, selected)
    _, inputs = final_matrix.inputs(identity['commit'])
    source = v.sha(final_matrix.matrix.canonical(inputs))
    linux = final_matrix.guest_checks(folder, identity['commit'], inputs)
    release = {name: linux['release'][name] for name in ('arch', 'binary_sha256')}
    plan['versions']['F'] = dict(identity, release=release)
    plan['versions'].update(cli_identity.expected(d.ROOT, plan, selected))
    v.require(v.final_product(plan) == selected, 'different promoted executable')
    native = d.load(folder, 'darwin.json')
    documents = {}
    for system, details in [('darwin', native['details']), ('linux', linux)]:
        group = 'R41/F/'+system
        plan['inventory'][group] = {k: v.names(details[k]['passed']) for k in v.CTEST}
        data = final_matrix.verify_results(plan, selected, system, details)
        data.update(source_sha256=source, files=len(inputs))
        if system == 'darwin':
            v.require(data == native, 'changed native receipt')
            for suite, key in final_matrix.SUITES.items():
                v.require(v.sha((folder/(suite+'.log')).read_bytes()) == details[key]['log_sha256'],
                          'changed native build log')
        else:
            data.update(hosted=machine)
        documents[system] = data

    actual = d.load(folder, 'decisions.json')
    prior = d.load(d.ROOT, 'evidence/history-'+selected.lower()+'.json')
    v.fingerprint(actual['peer_sha256'])
    v.require(actual == dict(prior, peer_sha256=actual['peer_sha256']), 'changed decisions or authority')
    # The decisive peer runs on Darwin. The Linux job independently binds
    # the selected sources to the Release. D1 then checks the live driver.
    doc = documents['linux']
    doc['checks']['defaults'] = True
    doc['details']['defaults'] = dict(selected=selected, overrides=[], exit=0, passed=v.CASES['defaults'],
                                      log_sha256=v.object_digest(actual), effective_sha256=identity['config_sha256'],
                                      decision_platform='darwin', decisions=actual, scope_sha256=v.object_digest(d.scope()))
    v.require(v.plan_digest(plan) == plan['plan_sha256'], 'preregistration changed')
    shutil.copytree(d.ROOT, output, symlinks=True)
    (output/'manifest.json').write_text(json.dumps(plan, indent=2, ensure_ascii=False)+'\n')
    with (output/'results.jsonl').open('a') as out:
        for system, data in documents.items():
            path = f'evidence/f-{system}.json'
            d.save(output, path, data)
            row = dict(kind='control', stage='R41', task='matrix', version='F', platform=system, trial=1,
                       commit=identity['commit'], artifact=path, sha256=v.sha((output/path).read_bytes()))
            out.write(v.canonical(row)+'\n')
    result, observed, checked, _, closed = v._review(output)
    v.require(observed == plan and closed == history == journal.closed_history() and
              result['summary']['total_units'] == journal.status()['charged']
              and checked['R41/F/linux/defaults']['selected'] == selected, 'incomplete release')
    return dict(selected=selected, commit=identity['commit'], receipt=v.object_digest(documents),
                added={k: doc['added'] for k, doc in documents.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('private', 'folder', 'output'):
        parser.add_argument(name, type=Path)
    print(v.canonical(review(**vars(parser.parse_args()))))
