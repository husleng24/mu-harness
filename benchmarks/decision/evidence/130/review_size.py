"""Exploratory offline control: vary only the length of an untouched line."""
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'interfaces'))
import report
import scenario
import trial


def local(payload, body, turn):
    return trial.response(scenario.fake(body, turn, 'native'), turn)


def measure(binary):
    # 24 is the fixture's original line length; 128 is the largest literal
    # operand admitted by this experiment's shell review policy.
    for width in (24, 128):
        template = tuple(line + ('x'*(width-24) if line.startswith('operator=') else '') for line in scenario.BASE)
        with patch.object(scenario, 'BASE', template):
            for sample in (22, 35):
                trial.require(len(scenario.fixture(sample)[1].splitlines()[2]) == width, 'wrong operator line')
                for arm in ('read', 'edit'):
                    result = trial.run(binary, arm, sample, local)
                    trial.require(report.score(result) == (True, True) and result['fake_verified'], 'unverified')
                    change, = [a for a in result['actions'] if a['op'] in ('rewrite', 'patch')]
                    print(width, sample, change['op'], change['review']['review_bytes'])


if __name__ == '__main__':
    measure(Path(sys.argv[1]).resolve())
