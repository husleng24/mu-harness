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


def runner(folder, selected, *, conclusion='success'):
    job = d.load(folder, 'runner.json')
    launch = hosted_job.verify_matrix(job['head_sha'], selected)
    required = ['Verify public inputs before use or storage', 'Verify in disconnected disposable guests',
                'Publish offline counters', 'Clear offline counters']
    expected = list(zip(required, ['success', conclusion, 'success', 'success']))
    v.require(job['status'] == 'completed' and job['conclusion'] == conclusion and job['run_attempt'] == 1
              and [(name, status) for name, status, *_ in job['steps'] if name in required] == expected,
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
    _, inputs = final_matrix.inputs(identity['commit'])
    source = v.sha(final_matrix.matrix.canonical(inputs))
    first = runner(folder, selected, conclusion='failure')
    interrupted = d.load(folder, 'repository.json')
    v.require(interrupted['commit'] == identity['commit'] and interrupted['source_sha256'] == source
              and interrupted['suite'] == 'repository' and interrupted['exit'] == 0
              and interrupted['observed'][-3:] == ['populated 0', 'frozen 0', 'GUEST_EXIT=1']
              and [s for s in interrupted['observed'] if s.startswith('PASS ')] ==
              ['PASS bad-disk', 'PASS bad-limit', 'PASS not-leaf', 'PASS no-join'], 'different initial failure')
    folders = sorted(folder.glob('repository-*'))
    v.require(folders and all(f.is_dir() and not f.is_symlink() for f in folders), 'missing repository run')
    initial, repository_folder = folders[:-1], folders[-1]
    prior = first
    intermediate = []
    for path in initial:
        job = runner(path, selected, conclusion='failure')
        stopped = d.load(path, 'repository.json')
        v.require(job['deployment']['before'] == prior['deployment']['head'] and job['deployment']['repository']
                  and stopped['commit'] == identity['commit'] and stopped['source_sha256'] == source
                  and stopped['suite'] == 'repository' and stopped['exit'] == 0
                  and stopped['observed'][-3:] == ['populated 0', 'frozen 0', 'GUEST_EXIT=1'],
                  'unlinked failure')
        intermediate.append(dict(job=job, incomplete=stopped))
        prior = job
    second = runner(repository_folder, selected)
    v.require(second['deployment']['before'] == prior['deployment']['head'] and
              second['deployment']['repository'] and first['job']['id'] != second['job']['id'],
              'unrelated repository rerun')
    machine = dict(build=first, incomplete=interrupted, intermediate=intermediate, repository=second)
    linux = final_matrix.guest_checks(folder, identity['commit'], inputs, repository_folder=repository_folder)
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
