#!/usr/bin/env python3
"""Synthetic legacy migration tests; no host service or boot mutations."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import legacy_policy as p
import manage_boot as m

UNIT = 'macpro2019localai-postboot-verify.service'
BASE = '/etc/systemd/system'


class LegacyPolicy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.units = ''
        self.jobs = ''
        self.properties = ''
        self.calls = []

    def call(self, args):
        self.calls.append(args)
        if args == ['show', '--property=UnitPath', '--value']:
            return BASE + '\n/run/systemd/system\n'
        if args[0] == 'list-units':
            return self.units
        if args[0] == 'list-jobs':
            return self.jobs
        if args[0] == 'show':
            return self.properties
        raise AssertionError(args)

    def file(self, path, text=''):
        file = self.root / path.lstrip('/')
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def link(self, path, target):
        file = self.root / path.lstrip('/')
        file.parent.mkdir(parents=True, exist_ok=True)
        file.symlink_to(target)
        return file

    def inspect(self):
        return p.inspect(self.root, self.call)

    def test_clean_baseline(self):
        self.file(BASE + '/unrelated.service',
                  '# old bare-p2p.service reference\n[Service]\nExecStart=/usr/bin/true\n')
        self.assertEqual(self.inspect(), [])
        self.assertTrue(all(c[0] in ('show', 'list-units', 'list-jobs') for c in self.calls))

    def test_known_artifacts_even_if_inactive(self):
        for name in p.ARTIFACTS:
            path = self.file(name)
            self.assertTrue(self.inspect())
            path.unlink()

    def test_unit_and_dropin(self):
        unit = self.file(BASE + '/' + UNIT)
        self.assertTrue(self.inspect())
        unit.unlink()
        self.file(BASE + '/bare-p2p.service.d/override.conf', '[Service]\n')
        self.assertTrue(self.inspect())

    def test_enablement_and_alias_links(self):
        path = self.link(BASE + '/multi-user.target.wants/' + UNIT, '../' + UNIT)
        self.assertTrue(self.inspect())
        path.unlink()
        self.link(BASE + '/renamed.service', '../bare-p2p.service')
        self.assertTrue(self.inspect())

    def test_mask_and_historical_logs(self):
        self.link(BASE + '/' + UNIT, '/dev/null')
        self.file('/var/lib/macpro2019localai/completed.conf', 'historical data')
        self.units = UNIT + ' masked inactive dead Legacy\n'
        self.assertEqual(self.inspect(), [])
        self.file('/usr/lib/systemd/system/' + UNIT)
        self.assertTrue(self.inspect(), 'mask alone must not conceal underlying definition')

    def test_active_or_queued_unit(self):
        for state in ('loaded activating start', 'loaded active exited', 'loaded failed failed'):
            self.units = UNIT + ' ' + state + ' Legacy\n'
            self.assertTrue(self.inspect())
        self.units = ''
        self.jobs = '12 bare-p2p.service start waiting\n'
        self.assertTrue(self.inspect())

    def test_renamed_helper_on_disk(self):
        self.file(BASE + '/renamed.service',
                  '[Service]\nExecStart=/usr/local/sbin/macpro2019localai-postboot-verify\n')
        self.assertTrue(self.inspect())

    def test_loaded_alias_or_cached_command(self):
        self.units = 'renamed.service loaded active running Renamed\n'
        for props in ('Names=renamed.service ' + UNIT + '\n',
                      'Names=renamed.service\nExecStart=/usr/local/sbin/bare-p2p.sh\n'):
            self.properties = 'Id=renamed.service\n' + props
            self.assertTrue(self.inspect())
        self.properties = 'Id=renamed.service\nNames=renamed.service\nExecStart=/usr/bin/true\n'
        self.assertEqual(self.inspect(), [])

    def test_manager_unavailable_and_incomplete(self):
        with self.assertRaises(subprocess.CalledProcessError):
            p.inspect(self.root, lambda _: (_ for _ in ()).throw(subprocess.CalledProcessError(1, 'systemctl')))
        self.units = 'renamed.service loaded active running Renamed\n'
        with self.assertRaises(ValueError):
            self.inspect()

    def test_template_and_linked_dropin(self):
        path = self.file('/run/systemd/transient/bare-p2p@trial.service')
        self.assertTrue(self.inspect())
        path.unlink()
        target = self.root / 'external'
        target.mkdir()
        self.link(BASE + '/other.service.d', str(target))
        self.assertTrue(self.inspect())

    def test_special_unit_file_refused(self):
        import os
        path = self.root / BASE.lstrip('/') / 'unknown.service'
        path.parent.mkdir(parents=True)
        os.mkfifo(path)
        with self.assertRaises(ValueError):
            self.inspect()


class Integration(unittest.TestCase):
    def test_legacy_stub_never_delegates(self):
        path = ROOT / 'patches/suite/MacPro2019LocalAI-AllInOne-v07.sh'
        for args in ([], ['--help'], ['--build-only'], ['--verify'], ['--accept-acs-risk', '--reboot']):
            result = subprocess.run(['bash', str(path), *args], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertIn('retired', result.stderr)
            self.assertIn('No build', result.stderr)

    def test_boot_operations_refuse_before_other_actions(self):
        with patch.object(m.legacy, 'require_clean', side_effect=ValueError('legacy conflict')), \
             patch.object(m.pkg, 'secure_boot') as secure, \
             patch.object(m.grub, 'check_layout') as layout:
            for fn, args in ((m.probe, ()), (m.confirm_baseline, ()), (m.install_begin, ('4345', 'a'*64)),
                             (m.install_finish, ('4345',)), (m.trial, ()), (m.confirm_trial, ()),
                             (m.promote, (None, 'a'*64)), (m.rollback, ()), (m.confirm_rollback, ()),
                             (m.archive, ())):
                with self.subTest(fn=fn.__name__), self.assertRaisesRegex(ValueError, 'legacy conflict'):
                    fn(*args)
            secure.assert_not_called()
            layout.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
