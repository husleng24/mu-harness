"""Check paired Terminal-Bench controls, never count them as model trials."""
import json
import os
import subprocess
from pathlib import Path


def main():
    tasks = os.environ['TASKS'].split()
    root = Path('tasks')
    if len(set(tasks)) != 5 or len(tasks) != 5 or set(tasks) != {p.parent.name for p in root.glob('*/task.toml')}:
        raise ValueError('task checkout differs from the frozen cohort')
    valid = True
    checksums = {}
    with open('controls.jsonl', 'x') as output:
        for agent, expected in [('nop', 0), ('oracle', 1)]:
            status = subprocess.run(['harbor', 'run', '--path', str(root), '--agent', agent,
                                     '--env', 'docker', '--jobs-dir', 'jobs', '--job-name', agent,
                                     '--n-concurrent', '2', '--n-samples', '1', '--max-retries', '0',
                                     '--no-force-build', '--delete', '--quiet'], check=False)
            pending = set(tasks)
            valid &= status.returncode == 0
            for path in sorted((Path('jobs') / agent).glob('*/result.json')):
                trial = json.loads(path.read_text())
                task = trial['task_name'].split('/')[-1]
                if task not in pending or trial['agent_info']['name'] != agent:
                    raise ValueError(f'unexpected or duplicate trial: {path.parent.name}')
                pending.remove(task)
                checksum = trial['task_checksum']
                rewards = (trial.get('verifier_result') or {}).get('rewards') or {}
                error = trial.get('exception_info') or {}
                row = dict(task=task, agent=agent, checksum=checksum, reward=rewards.get('reward'),
                           error=error.get('exception_type'), trial=trial['trial_name'])
                print(json.dumps(row), file=output, flush=True)
                print(task, agent, row['reward'], row['error'], flush=True)
                valid &= bool(checksum) and checksums.setdefault(task, checksum) == checksum
                valid &= not error and row['reward'] == expected
            if pending:
                print('Missing trials:', sorted(pending))
                valid = False
    if not valid:
        raise SystemExit('Control failed; do not interpret agent scores for these tasks.')


if __name__ == '__main__':
    main()
