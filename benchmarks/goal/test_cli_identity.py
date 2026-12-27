"""Offline checks against the pinned x86-64 guest. No formal version selection."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import cli_identity as cli


class Sources(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41'
        self.plan = cli.v.parse((self.root/'manifest.json').read_bytes())

    def test_official_entries_are_bound_before_freezing_settings(self):
        clients = cli.measured(self.root, self.plan)
        for version, release in [('Pi', '1.12.0'), ('Codex', '0.180.0')]:
            actual = clients[version]
            self.assertEqual(actual['release'], release)
            self.assertNotIn('config_sha256', actual)
            self.assertNotIn('driver_build_sha256', actual)
            self.plan['versions'][version] = dict(actual, config_sha256='e'*64, driver_build_sha256='d'*64)
            cli.check(self.root, self.plan)
            for field in actual:
                with self.subTest(field=field, version=version), self.assertRaises(ValueError):
                    altered = copy.deepcopy(self.plan)
                    altered['versions'][version][field] = '0'*len(actual[field])
                    cli.check(self.root, altered)

    def test_registered_toolchain_and_architecture_are_mandatory(self):
        self.plan['policy']['toolchain_sha256'] = 'b'*64
        with self.assertRaises(ValueError):
            cli.measured(self.root, self.plan)

    def test_changed_node_is_not_the_measured_pi_environment(self):
        data = cli.v.parse((self.root/'evidence/joint-kvm.json').read_bytes())
        other = copy.deepcopy(data)
        other['entries']['clients/bin/node'] = 'd'*64
        with self.assertRaises(ValueError):
            cli.common_entries([data, data, other], data['installed_sha256'])


if __name__ == '__main__':
    unittest.main()
