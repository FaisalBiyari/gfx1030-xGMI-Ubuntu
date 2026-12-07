#!/usr/bin/env python3
"""Synthetic boot, kernel image and runtime evidence checks; no system mutations."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import iommu_policy as p

CFG = '''CONFIG_IOMMU_SUPPORT=y
CONFIG_INTEL_IOMMU=y
CONFIG_AMD_IOMMU=y
CONFIG_IRQ_REMAP=y
CONFIG_IOMMU_DEFAULT_DMA_STRICT=y
CONFIG_CMDLINE=""
'''


class Policy(unittest.TestCase):
    def test_safe_options(self):
        for line in ('quiet splash', 'iommu=nopt', 'iommu.passthrough=0 iommu.strict=1',
                     'intel_iommu=on,sp_off intremap=on', 'amd_iommu=force_isolation',
                     'GRUB_CMDLINE_LINUX="iommu=nopt"', 'vfio.enable_unsafe_noiommu_mode=0',
                     'vfio_iommu_type1.allow_unsafe_interrupts=N'):
            with self.subTest(line=line):
                p.check_baseline(line)

    def test_unsafe_and_ambiguous_options(self):
        for line in ('iommu=pt', 'iommu=ptjunk', 'iommu=off', 'iommu=soft', 'iommu=off,nopt',
                     'iommu=nopt,', 'iommu', 'iommu=nopt iommu=nopt', 'iommu=nopt iommu=pt',
                     'iommu.passthrough=1', 'iommu.strict=0', 'intel_iommu=igfx_off',
                     'amd_iommu=force_enable', 'intremap=nosid', 'intremap=off',
                     'vfio.enable_unsafe_noiommu_mode=1', 'vfio-iommu-type1.allow-unsafe-interrupts=Y',
                     'GRUB_CMDLINE_LINUX="iommu=pt"', 'iommu.debug_pagealloc=1'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                p.check_options(line)

    def test_local_opt_in_is_not_baseline(self):
        for opt in ('p2pdma_force_host_bridge=1', 'p2pdma_vm_pair=example',
                    'p2pdma_bare_gpu=example', 'p2pdma_bare_pair=0,1',
                    'amdgpu.v620_min_powercap_120w=1'):
            p.check_options(opt)
            with self.assertRaises(ValueError):
                p.check_baseline(opt)

    def test_compiled_defaults(self):
        self.assertEqual(p.check_config(CFG), 'CONFIG_IOMMU_DEFAULT_DMA_STRICT')
        self.assertEqual(p.check_config(CFG.replace('DMA_STRICT', 'DMA_LAZY')), 'CONFIG_IOMMU_DEFAULT_DMA_LAZY')
        for cfg in (CFG.replace('DMA_STRICT', 'PASSTHROUGH'), CFG.replace('CONFIG_IRQ_REMAP=y', ''),
                    CFG.replace('CONFIG_INTEL_IOMMU=y', 'CONFIG_INTEL_IOMMU=m'),
                    CFG + 'CONFIG_CMDLINE_FORCE=y\n', CFG + 'CONFIG_CMDLINE_OVERRIDE=y\n',
                    CFG.replace('CMDLINE=""', 'CMDLINE="iommu=pt"'),
                    CFG.replace('CMDLINE=""', 'CMDLINE="quiet"'),
                    CFG + 'CONFIG_IOMMU_DEFAULT_DMA_LAZY=y\n', CFG + 'CONFIG_IRQ_REMAP=y\n'):
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                p.check_config(cfg)

    def test_boot_sources_and_module_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            boot = root / 'boot/grub/grub.cfg'
            boot.parent.mkdir(parents=True)
            boot.write_text('linux /vmlinuz iommu=nopt\n')
            p.audit_boot_sources(root)
            boot.write_text('linux /vmlinuz iommu=pt\n')
            with self.assertRaises(ValueError):
                p.audit_boot_sources(root)
            boot.write_text('linux /vmlinuz quiet\n')
            drop = root / 'etc/default/grub.d/test.cfg'
            drop.parent.mkdir(parents=True)
            drop.write_text('GRUB_CMDLINE_LINUX="iommu=\\\npt"\n')
            with self.assertRaises(ValueError):
                p.audit_boot_sources(root)
            drop.unlink()
            mod = root / 'etc/modprobe.d/test.conf'
            mod.parent.mkdir(parents=True)
            mod.write_text('options vfio_iommu_type1 allow_unsafe_interrupts=1\n')
            with self.assertRaises(ValueError):
                p.audit_boot_sources(root)
            mod.write_text('options amdgpu v620_min_powercap_120w=1\n')
            with self.assertRaises(ValueError):
                p.audit_boot_sources(root)
            mod.write_text('options vfio enable_unsafe_noiommu_mode=0\n')
            p.audit_boot_sources(root)
            boot.unlink()
            with self.assertRaises(ValueError):
                p.audit_boot_sources(root)

    def test_live_module_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / 'sys/module/vfio/parameters/enable_unsafe_noiommu_mode'
            f.parent.mkdir(parents=True)
            f.write_text('N\n')
            p.audit_loaded_modules(root)
            f.write_text('Y\n')
            with self.assertRaises(ValueError):
                p.audit_loaded_modules(root)

    def test_profiles(self):
        def result(rc, stdout, stderr=''):
            return subprocess.CompletedProcess([], rc, stdout, stderr)
        for results, expected in (([result(1, 'none'), result(1, 'none')], 'native-candidate'),
                                  ([result(0, 'kvm'), result(1, 'none')], 'guest'),
                                  ([result(1, 'none'), result(0, 'lxc')], 'container'),
                                  ([result(2, ''), result(1, 'none')], 'unknown'),
                                  ([result(0, 'kvm', 'error'), result(1, 'none')], 'unknown')):
            with patch.object(p.subprocess, 'run', side_effect=results):
                self.assertEqual(p.detect_profile(), expected)

    def test_t2_runtime_evidence(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            cmd = root / 'proc/cmdline'
            cmd.parent.mkdir()
            cmd.write_text('iommu=nopt')
            dmi = root / 'sys/class/dmi/id/product_name'
            dmi.parent.mkdir(parents=True)
            dmi.write_text('MacPro7,1')
            pci = root / 'sys/bus/pci/devices/0000:01:00.0'
            pci.mkdir(parents=True)
            for name, value in [('vendor', '0x106b'), ('device', '0x2005'), ('class', '0x010802')]:
                (pci / name).write_text(value)
            group = pci / 'iommu_group/type'
            group.parent.mkdir()
            group.write_text('DMA')
            p.audit_runtime(root, 'test', 'native-candidate')
            for kind in ('identity', ''):
                group.write_text(kind)
                with self.assertRaises(ValueError):
                    p.audit_runtime(root, 'test', 'native-candidate')
            group.write_text('DMA-FQ')
            cmd.write_text('iommu=off')
            with self.assertRaises(ValueError):
                p.audit_runtime(root, 'test', 'native-candidate')
            cmd.write_text('quiet')
            with self.assertRaises(ValueError):
                p.audit_runtime(root, 'test', 'native-candidate')
            (root / 'boot').mkdir()
            (root / 'boot/config-test').write_text(CFG)
            p.audit_runtime(root, 'test', 'native-candidate')

    def test_guest_no_virtual_iommu_required(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            (root / 'proc').mkdir()
            (root / 'proc/cmdline').write_text('quiet')
            (root / 'sys/bus/pci/devices').mkdir(parents=True)
            p.audit_runtime(root, 'test', 'guest')

    def test_actual_deb_config_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / 'pkg'
            (pkg / 'DEBIAN').mkdir(parents=True)
            (pkg / 'DEBIAN/control').write_text('Package: linux-image-unsigned-7.0.0-4345-generic\nVersion: 1\nArchitecture: amd64\nMaintainer: Test <test@example.invalid>\nDescription: synthetic config fixture\n')
            (pkg / 'boot').mkdir()
            cfg = pkg / 'boot/config-7.0.0-4345-generic'
            deb = root / 'fixture.deb'
            for value in (CFG, CFG.replace('DMA_STRICT', 'PASSTHROUGH'), None):
                if value is None:
                    cfg.unlink()
                else:
                    cfg.write_text(value)
                subprocess.run(['dpkg-deb', '--build', str(pkg), str(deb)], check=True, stdout=subprocess.DEVNULL)
                if value == CFG:
                    self.assertEqual(p.check_image(deb), 'CONFIG_IOMMU_DEFAULT_DMA_STRICT')
                else:
                    with self.assertRaises(ValueError):
                        p.check_image(deb)


if __name__ == '__main__':
    unittest.main(verbosity=2)
