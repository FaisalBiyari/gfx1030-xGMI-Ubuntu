#!/usr/bin/env python3
"""Synthetic GRUB parser, journal and state-machine tests; no bootloader writes."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import boot_state as j
import grub_policy as g
import manage_boot as m

FALLBACK = '7.0.0-44-generic'
TARGET = '7.0.0-4345-generic'
UUID = '12345678-1234-1234-1234-123456789abc'
HEADER = '''
### BEGIN /etc/grub.d/00_header ###
if [ -s $prefix/grubenv ]; then
  load_env
fi
if [ "${next_entry}" ] ; then
  set default="${next_entry}"
  set next_entry=
  save_env next_entry
  set boot_once=true
else
  set default="${saved_entry}"
fi
### END /etc/grub.d/00_header ###
'''


def config():
    return HEADER + f'''
### BEGIN /etc/grub.d/10_linux ###
function gfxmode {{
    set gfxpayload="$1"
}}
submenu 'Advanced options' $menuentry_id_option 'gnulinux-advanced-{UUID}' {{
    menuentry 'Ubuntu old' $menuentry_id_option 'gnulinux-{FALLBACK}-advanced-{UUID}' {{
        search --no-floppy --fs-uuid --set=root {UUID}
        linux /boot/vmlinuz-{FALLBACK} root=UUID={UUID} ro quiet $vt_handoff
        initrd /boot/initrd.img-{FALLBACK}
    }}
    menuentry 'Ubuntu new' $menuentry_id_option 'gnulinux-{TARGET}-advanced-{UUID}' {{
        search --no-floppy --fs-uuid --set=root {UUID}
        linux /boot/vmlinuz-{TARGET} root=UUID={UUID} ro quiet $vt_handoff
        initrd /boot/initrd.img-{TARGET}
    }}
}}
### END /etc/grub.d/10_linux ###
'''


class GrubParser(unittest.TestCase):
    def test_saved_header_and_exact_entry(self):
        g.check_header(config())
        e = g.parse_entry(config(), TARGET)
        self.assertEqual(e['id'], f'gnulinux-advanced-{UUID}>gnulinux-{TARGET}-advanced-{UUID}')
        self.assertEqual(e['search_uuid'], UUID)
        g.current_matches(e, f"BOOT_IMAGE={e['linux']} root=UUID={UUID} ro quiet")
        g.current_matches(e, f"BOOT_IMAGE={e['linux']} root=UUID={UUID} ro quiet vt.handoff=7")

    def test_header_rejects_non_saved_or_automatic_selection(self):
        for text in (config().replace('set default="${saved_entry}"', 'set default="0"'),
                     config().replace('save_env next_entry', 'echo next_entry'),
                     config() + '\n savedefault\n', config() + '\nset default=0\n'):
            with self.subTest(text=text[-100:]), self.assertRaises(ValueError):
                g.check_header(text)

    def test_entry_rejects_retry_and_wrong_root(self):
        for text in (config().replace('linux /boot/vmlinuz-', 'initrdfail\nlinux /boot/vmlinuz-'),
                     config().replace('--set=root', '--set=other'),
                     config().replace('ro quiet', 'ro quiet iommu=off'),
                     config().replace('ro quiet', 'ro quiet p2pdma_force_host_bridge=1'),
                     config().replace('ro quiet', 'ro quiet pci=disable_acs_redir=bad'),
                     config().replace('ro quiet', 'ro root=/dev/other quiet')):
            with self.assertRaises(ValueError):
                g.parse_entry(text, TARGET)

    def test_rejects_duplicate_id_and_runtime_drift(self):
        e = g.parse_entry(config(), TARGET)
        with self.assertRaises(ValueError):
            g.parse_entry(config() + f"\nmenuentry 'duplicate' --id 'gnulinux-{TARGET}-advanced-{UUID}' {{}}\n", TARGET)
        for cmd in ('quiet', f"BOOT_IMAGE={e['linux']} root=UUID={UUID} ro quiet iommu=nopt"):
            with self.assertRaises(ValueError):
                g.current_matches(e, cmd)

    def test_environment_retry_and_unknown_variables(self):
        for output in ('saved_entry=x\ninitrdfail=1\n', 'saved_entry=x\nprev_entry=x\n',
                       'saved_entry=x\nenv_block=other\n', 'saved_entry=x\nsaved_entry=y\n'):
            with patch.object(g, 'run', return_value=output), self.assertRaises(ValueError):
                g.read_env()
        with patch.object(g, 'run', return_value='saved_entry=x\nrecordfail=1\n'):
            with self.assertRaises(ValueError):
                g.read_env()
            self.assertEqual(g.read_env(allow_failure=True)['saved_entry'], 'x')


class Journal(unittest.TestCase):
    def test_save_archive_and_unsafe_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'state'
            # /tmp's writable ancestor is intentionally rejected in production.
            # Stub only the directory boundary to exercise real journal I/O.
            root.mkdir(mode=0o700)
            with patch.object(j, 'secure_dir'):
                state = {'schema': 1, 'phase': 'rolled-back', 'host': 'test'}
                j.save(state, root)
                if (root / 'state.json').stat().st_uid != 0:
                    self.skipTest('root-owned journal tests require root')
                self.assertEqual(j.load(root), state)
                record = j.archive(root)
                self.assertIsNone(j.load(root))
                self.assertEqual(json.loads(record.read_text()), state)
                j.save(state, root)
                (root / 'state.json').chmod(0o644)
                with self.assertRaises(ValueError):
                    j.load(root)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.state = None
        self.release = FALLBACK
        self.boot = 'boot-1'
        self.cfg = 'config-1'
        self.fallback = g.parse_entry(config(), FALLBACK)
        self.target = g.parse_entry(config(), TARGET)
        for entry, rel in ((self.fallback, FALLBACK), (self.target, TARGET)):
            entry.update(release=rel, boot_uuid=UUID, files={'file': 'a' * 64})
        self.env = {'saved_entry': self.fallback['id'], 'next_entry': ''}
        self.writes = []
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        for obj, name, fn in (
            (m, 'audit', lambda: None),
            (m.legacy, 'require_clean', lambda: None),
            (g, 'check_layout', lambda: None),
            (j, 'load', lambda: self.state),
            (j, 'save', lambda state: setattr(self, 'state', dict(state))),
            (j, 'host_id', lambda: 'host'),
            (j, 'boot_id', lambda: self.boot),
            (g, 'snapshot', lambda rel: dict(self.target if rel == TARGET else self.fallback)),
            (g, 'digest', lambda _: self.cfg),
            (g, 'read_env', lambda allow_failure=False: dict(self.env)),
            (m, 'running', self.running),
            (m, 'verify_target', lambda _: None),
            (m, 'run', self.run_command),
            (m.os, 'uname', lambda: type('Uname', (), {'release': self.release})()),
        ):
            self.stack.enter_context(patch.object(obj, name, side_effect=fn))

    def running(self, entry):
        if entry['release'] != self.release:
            raise ValueError('unexpected running kernel')

    def run_command(self, args):
        if args[0] != 'grub-editenv':
            raise AssertionError(args)
        self.writes.append(args)
        for item in args[3:]:
            key, _, value = item.partition('=')
            self.env[key] = value
        return ''

    def new_boot(self, release):
        self.release = release
        self.boot += '-new'
        self.env['next_entry'] = ''

    def baseline(self):
        m.probe()
        self.new_boot(FALLBACK)
        m.confirm_baseline()

    def install(self):
        self.baseline()
        m.install_begin('4345', 'a' * 64)
        self.cfg = 'config-2'
        m.install_finish('4345')

    def trial_boot(self):
        self.install()
        m.trial()
        self.new_boot(TARGET)
        m.confirm_trial()

    def report(self, path, **changes):
        report = {'schema': 1, 'host': self.state['host'], 'trial_boot': self.state['trial_boot'],
                  'target': self.state['target'], 'manifest_sha256': self.state['manifest_sha256'],
                  'gates': dict.fromkeys(('boot', 'storage', 'gpu', 'iommu', 'workload', 'fallback'), 'PASS'),
                  'operator_approval': True}
        report.update(changes)
        path.write_text(json.dumps(report))
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_probe_requires_new_boot_and_consumption(self):
        m.probe()
        self.assertEqual(self.state['phase'], 'probe-pending')
        with self.assertRaises(ValueError):
            m.confirm_baseline()
        self.boot = 'different'
        with self.assertRaises(ValueError):
            m.confirm_baseline()
        self.env['next_entry'] = ''
        m.confirm_baseline()
        self.assertEqual(self.state['phase'], 'baseline')

    def test_install_and_trial_preserve_fallback(self):
        self.install()
        self.assertEqual(self.state['phase'], 'installed')
        m.trial()
        self.assertEqual(self.state['phase'], 'trial-pending')
        self.assertEqual(self.env['saved_entry'], self.fallback['id'])
        self.assertEqual(self.env['next_entry'], self.target['id'])
        self.new_boot(FALLBACK)
        with self.assertRaises(ValueError):
            m.confirm_trial()

    def test_interrupted_scheduling_stays_arming(self):
        self.install()
        with patch.object(m, 'write_env', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                m.trial()
        self.assertEqual(self.state['phase'], 'trial-arming')
        with self.assertRaises(ValueError):
            m.confirm_trial()
        m.rollback()
        self.assertEqual(self.state['phase'], 'rolled-back')

    def test_config_drift_refuses_trial(self):
        self.install()
        self.cfg = 'unexpected'
        before = len(self.writes)
        with self.assertRaises(ValueError):
            m.trial()
        self.assertEqual(len(self.writes), before)

    def test_promotion_requires_exact_report(self):
        self.trial_boot()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.json'
            for changes in ({'operator_approval': False}, {'trial_boot': 'wrong'},
                            {'gates': {'boot': 'PASS'}}):
                digest = self.report(path, **changes)
                with self.assertRaises(ValueError):
                    m.promote(path, digest)
            digest = self.report(path)
            with self.assertRaises(ValueError):
                m.promote(path, '0' * 64)
            m.promote(path, digest)
            self.assertEqual(self.state['phase'], 'promoted')
            self.assertEqual(self.env['saved_entry'], self.target['id'])

    def test_rollback_after_promotion(self):
        self.trial_boot()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.json'
            m.promote(path, self.report(path))
        m.rollback()
        self.assertEqual(self.state['phase'], 'rollback-pending')
        self.assertEqual(self.env['saved_entry'], self.fallback['id'])
        with self.assertRaises(ValueError):
            m.confirm_rollback()
        self.new_boot(FALLBACK)
        m.confirm_rollback()
        self.assertEqual(self.state['phase'], 'rolled-back')

    def test_foreign_environment_refuses_rollback(self):
        self.install()
        self.env['next_entry'] = 'unrelated'
        before = len(self.writes)
        with self.assertRaises(ValueError):
            m.rollback()
        self.assertEqual(len(self.writes), before)

    def test_partial_install_rollback_preserves_fallback(self):
        self.baseline()
        m.install_begin('4345', 'a' * 64)
        self.cfg = 'regenerated-by-hook'
        m.rollback()
        self.assertEqual(self.state['phase'], 'rolled-back')
        self.assertEqual(self.env['saved_entry'], self.fallback['id'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
