"""Review parsing and non-guest rejection. No candidate programs are run."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'app/runtime'))
import check_launch as launch


class Launcher(unittest.TestCase):
    def test_approval_exact(self):
        script = 'printf "x"\n' + launch.PROMPT.decode()
        args = dict(cwd='app', command=script)
        wire = (b'workspace_rules=absent\n\nProposed bash ' + launch.ISOLATED +
                b'\nrequest=20 model=17 action=3\n' + json.dumps(args, indent=4).encode())
        self.assertEqual(launch.proposal(wire), dict(tool='bash', request=20, model=17,
                                                    action=3, args=args))
        for broken in (wire.replace(launch.ISOLATED, b'ordinary'), wire + b'unknown',
                       wire[:-1], wire.replace(b'"cwd":', b'"cwd":"a", "cwd":')):
            with self.assertRaises(ValueError):
                launch.proposal(broken)

    def test_unavailable(self):
        with patch.object(launch.owner, 'require_guest', side_effect=SystemExit('unavailable')), \
                patch.object(launch.subprocess, 'Popen') as popen, self.assertRaises(SystemExit):
            launch.launch(None, None, None, None, None, model=None, requests=1, max_tokens=1,
                          deadline=0, model_channel=None)
        popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
