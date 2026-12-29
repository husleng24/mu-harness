"""Build the synthetic calibration input without reading a corpus or executing code."""
from hashlib import sha256

from . import cases_assets as assets


def example(dependencies):
    """Return a standalone control with output-dependent tests and the approved pytest files."""
    workspace = {'counter.py': (0o644, b'def inc(n):\n    return n\n'),
                 'user.txt': (0o644, b'Keep this note.\n'),
                 'test_old.py': (0o644, b'from counter import inc\ndef test_number():\n'
                                         b'    assert isinstance(inc(10), int)\n')}
    rubric = dict(user='user.txt', deps_sha256=assets.digest(dependencies),
                  target=['test_add.py::test_add'], preserved=['test_old.py::test_number'],
                  tests={'test_old.py': workspace['test_old.py'],
                         'test_add.py': (0o644, b'from counter import inc\ndef test_add():\n'
                                                 b'    assert inc(10) == 11\n')},
                  reference={'counter.py': (0o644, b'def inc(n):\n    return n + 1\n')})
    return assets.pack(workspace, dependencies, rubric)


def checked(raw):
    """Reject a mislabeled benchmark or unexpected project before synthetic dispatch."""
    workspace, deps, rubric, pins = assets.unpack(raw, sha256(raw).hexdigest())
    expected = example(deps)
    if (workspace, deps, rubric, pins) != assets.unpack(expected, sha256(expected).hexdigest()):
        raise ValueError('not the synthetic calibration fixture')
    return pins
