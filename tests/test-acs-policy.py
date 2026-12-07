#!/usr/bin/env python3
"""ACS planner tests: synthetic PCI/sysfs/config evidence, no hardware writes."""
import copy
from dataclasses import replace
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
spec = importlib.util.spec_from_file_location('acs_policy', ROOT / 'scripts/gpu-p2p-detect.py')
acs = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = acs
spec.loader.exec_module(acs)
R, S, D1, D2 = '0000:00:01.0', '0000:01:00.0', '0000:02:00.0', '0000:02:01.0'
A, B, AUDIO, NIC = '0000:03:00.0', '0000:04:00.0', '0000:03:00.1', '0000:05:00.0'


def device(bdf, path, cls=0x060400, driver='pcieport', **kw):
    defaults = dict(vendor=0x1002, device=0x73a1, subvendor=0x1002, subdevice=0x0e34,
                    revision=1, external=False, override='', vf=False, vfs=0,
                    group=(bdf,), group_type='DMA')
    defaults.update(kw)
    return acs.Device(bdf=bdf, ancestry=path, cls=cls, driver=driver, **defaults)


def config(kind, active=(), cap=acs.ACS_BITS, extra=''):
    def bits(values):
        return ' '.join(bit + ('+' if bit in values else '-') for bit in acs.ACS_BITS)
    return (f'\tCapabilities: [40] Express (v2) {kind}, MSI 00\n'
            f'\tCapabilities: [150 v1] Access Control Services\n'
            f'\t\tACSCap: {bits(cap)}\n\t\tACSCtl: {bits(active)}\n{extra}')


class Policy(unittest.TestCase):
    def setUp(self):
        self.dev = {d.bdf: d for d in (
            device(R, (R,)), device(S, (R, S)), device(D1, (R, S, D1)),
            device(D2, (R, S, D2)),
            device(A, (R, S, D1, A), 0x030000, 'amdgpu', group=(A, AUDIO)),
            device(B, (R, S, D2, B), 0x030000, 'amdgpu'),
            device(AUDIO, (R, S, D1, AUDIO), 0x040300, 'snd_hda_intel',
                   device=0xab28, group=(A, AUDIO)),
            device(NIC, (NIC,), 0x020000, 'ixgbe', vendor=0x8086),
        )}
        self.cfg = {R: config('Root Port', ('SrcValid', *acs.REDIR)),
                    S: config('Upstream Port', ('SrcValid', *acs.REDIR)),
                    D1: config('Downstream Port', ('SrcValid', *acs.REDIR)),
                    D2: config('Downstream Port', ('SrcValid',)),
                    A: config('Endpoint'), B: config('Endpoint'), AUDIO: config('Endpoint')}

    def change(self, bdf, **kw):
        self.dev[bdf] = replace(self.dev[bdf], **kw)

    def plan(self, roots=(S,), gpus=(A, B)):
        return acs.make_plan(list(roots), list(gpus), self.dev, self.cfg.__getitem__)

    def postboot(self):
        plan = self.plan()
        self.cfg[S] = config('Upstream Port', ('SrcValid',))
        self.cfg[D1] = config('Downstream Port', ('SrcValid',))
        return plan

    def verify(self, plan, cmd=None):
        acs.verify_plan(plan, self.dev, self.cfg.__getitem__,
                        cmd if cmd is not None else 'root=/dev/test ' + plan['trial_option'])

    def test_explicit_switch_only_semicolon_plan(self):
        p = self.plan(roots=(R,))
        self.assertEqual(p['targets'], [R + '/00.0', R + '/00.0/00.0'])
        self.assertEqual(p['trial_option'], 'pci=disable_acs_redir=' + ';'.join(p['targets']))
        self.assertNotIn(R, p['bridges'])
        self.assertIn(R, p['baseline_acs'])

    def test_missing_or_overlapping_approval(self):
        for roots, gpus in [([], [A, B]), ([S, S], [A, B]), ([R, S], [A, B]),
                            ([S], [A]), ([S], [A, A, B]), ([S], [A, B, NIC])]:
            with self.subTest(roots=roots, gpus=gpus), self.assertRaises(ValueError):
                self.plan(roots, gpus)

    def test_endpoint_identity_and_ownership(self):
        original = self.dev[A]
        for fields in [{'driver': ''}, {'driver': 'vfio-pci'}, {'override': 'amdgpu'},
                       {'vf': True}, {'vfs': 1}, {'external': True}, {'device': 0x73bf},
                       {'subdevice': 0x1234}, {'group': ()}, {'group_type': 'identity'},
                       {'group_type': ''}]:
            self.dev[A] = replace(original, **fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.plan()

    def test_global_passthrough_ownership(self):
        original = self.dev[NIC]
        for fields in [{'driver': 'vendor-vfio-pci'}, {'override': 'vfio-pci'}, {'vfs': 2}]:
            self.dev[NIC] = replace(original, **fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.plan()

    def test_mixed_subtree_and_companion_audio(self):
        self.change(NIC, ancestry=(R, S, D2, NIC))
        with self.assertRaises(ValueError):
            self.plan()
        self.change(NIC, ancestry=(NIC,))
        self.change(AUDIO, driver='')
        with self.assertRaises(ValueError):
            self.plan()

    def test_group_escape(self):
        self.change(A, group=(A, AUDIO, NIC))
        with self.assertRaises(ValueError):
            self.plan()
        self.change(A, group=(A, AUDIO))
        self.change(R, group=(R, NIC))
        with self.assertRaises(ValueError):
            self.plan()

    def test_external_ancestor_and_unreadable_acs(self):
        self.cfg[R] += 'SltCap: HotPlug+ Surprise-\n'
        with self.assertRaises(ValueError):
            self.plan()
        self.cfg[R] = config('Root Port')
        self.cfg[S] = config('Upstream Port').replace('ACSCtl:', 'unreadable:')
        with self.assertRaises(ValueError):
            self.plan()
        self.cfg[S] = config('Upstream Port', ('ReqRedir',), cap=())
        with self.assertRaises(ValueError):
            self.plan()

    def test_postboot_positive_and_group_merge(self):
        p = self.postboot()
        for b in (A, AUDIO, B):
            self.change(b, group=(A, AUDIO, B))
        self.verify(p)

    def test_postboot_rejects_identity_drift_and_bad_groups(self):
        p = self.postboot()
        self.change(B, revision=2)
        with self.assertRaises(ValueError):
            self.verify(p)
        self.change(B, revision=1, group_type='identity')
        with self.assertRaises(ValueError):
            self.verify(p)

    def test_postboot_rejects_other_control_changes(self):
        p = self.postboot()
        self.cfg[D2] = config('Downstream Port', ())
        with self.assertRaises(ValueError):
            self.verify(p)
        self.cfg[D2] = config('Downstream Port', ('SrcValid',))
        self.cfg[D1] = config('Downstream Port', ('SrcValid', 'ReqRedir'))
        with self.assertRaises(ValueError):
            self.verify(p)
        self.cfg[D1] = config('Downstream Port', ('SrcValid',))
        self.cfg[R] = config('Root Port', ('SrcValid',))
        with self.assertRaises(ValueError):
            self.verify(p)

    def test_bad_saved_plan(self):
        p = self.postboot()
        for key, value in [('fingerprint', 'bad'), ('targets', [R]), ('gpus', [A]),
                           ('trial_option', 'pci=disable_acs_redir=bad'), ('baseline_acs', {})]:
            altered = copy.deepcopy(p)
            altered[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.verify(altered)

    def test_cmdline_strict(self):
        p = self.postboot()
        arg = p['trial_option']
        for cmd in ['', arg + ' ' + arg, arg + ' "pci=disable_acs_redir=bad"',
                    arg.replace(';', ','), arg + ' pci=config_acs=bad',
                    arg + ' pcie_acs_override=downstream', arg + ' iommu=pt',
                    arg + ' iommu.passthrough=true', arg + ' vfio_pci.ids=1002:73a1']:
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                self.verify(p, cmd)
        self.verify(p, arg + ' iommu=nopt')

    def test_snapshot_tracks_ownership_and_acs(self):
        first = acs.snapshot_digest(self.dev, self.cfg.__getitem__, 'quiet')
        self.cfg[S] = config('Upstream Port', ('SrcValid',))
        self.assertNotEqual(first, acs.snapshot_digest(self.dev, self.cfg.__getitem__, 'quiet'))
        self.cfg[S] = config('Upstream Port', ('SrcValid', *acs.REDIR))
        self.change(B, group_type='identity')
        self.assertNotEqual(first, acs.snapshot_digest(self.dev, self.cfg.__getitem__, 'quiet'))

    def test_guest_and_detection_error(self):
        with patch.object(acs.os, 'geteuid', return_value=0), patch.object(acs.platform, 'machine', return_value='x86_64'):
            for status, output in [(0, 'kvm\n'), (2, ''), (1, '')]:
                with patch.object(acs.subprocess, 'run', return_value=subprocess.CompletedProcess([], status, output, '')):
                    with self.assertRaises(ValueError):
                        acs.native_check()

    def test_boot_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            boot = root / 'boot/grub/grub.cfg'
            boot.parent.mkdir(parents=True)
            boot.write_text('linux /vmlinuz quiet\n')
            acs.check_boot_sources(root)
            dropin = root / 'etc/default/grub.d/old.cfg'
            dropin.parent.mkdir(parents=True)
            dropin.write_text('GRUB_CMDLINE_LINUX="pci=disable_acs_redir=bad"\n')
            with self.assertRaises(ValueError):
                acs.check_boot_sources(root)
            dropin.unlink()
            boot.unlink()
            with self.assertRaises(ValueError):
                acs.check_boot_sources(root)

    def test_sysfs_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bus = root / 'bus'
            bus.mkdir()
            drv = root / 'drivers/amdgpu'
            drv.mkdir(parents=True)
            actual = root / 'devices' / A
            actual.mkdir(parents=True)
            (bus / A).symlink_to(actual)
            (actual / 'driver').symlink_to(drv)
            for name, value in {'vendor': '0x1002', 'device': '0x73a1', 'subsystem_vendor': '0x1002',
                                'subsystem_device': '0x0e34', 'revision': '0x01', 'class': '0x030000',
                                'driver_override': '(null)', 'sriov_numvfs': '0'}.items():
                (actual / name).write_text(value)
            group = root / 'groups/1'
            (group / 'devices').mkdir(parents=True)
            (group / 'devices' / A).symlink_to(actual)
            (group / 'type').write_text('DMA\n')
            (actual / 'iommu_group').symlink_to(group)
            self.assertEqual(acs.inventory(bus)[A].group_type, 'DMA')
            self.assertEqual(acs.inventory(bus)[A].group, (A,))
            (actual / 'sriov_numvfs').write_text('-1')
            with self.assertRaises(ValueError):
                acs.inventory(bus)


if __name__ == '__main__':
    unittest.main(verbosity=2)
