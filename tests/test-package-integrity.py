#!/usr/bin/env python3
"""Real synthetic Debian packages; no host installation or boot mutation."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import package_integrity as p

ABI = p.DEFAULT_ABI
KREL, VERSION, EXPECTED = p.bundle_spec(ABI)
CONFIG = '''CONFIG_IOMMU_SUPPORT=y
CONFIG_INTEL_IOMMU=y
CONFIG_AMD_IOMMU=y
CONFIG_IRQ_REMAP=y
CONFIG_IOMMU_DEFAULT_DMA_STRICT=y
CONFIG_CMDLINE=""
'''


class Integrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.root = Path(cls.work.name)
        cls.good = cls.root / 'good'
        cls.good.mkdir()
        for name, (pkg, arch) in EXPECTED.items():
            cls.make_deb(cls.good / name, pkg, arch, VERSION)
        cls.digest = p.seal(cls.good, ABI)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    @classmethod
    def make_deb(cls, path, pkg, arch, version, config=CONFIG, depends='', omit=None, rust_layout=None):
        with tempfile.TemporaryDirectory(dir=cls.root) as tmp:
            root = Path(tmp)
            (root / 'DEBIAN').mkdir()
            control = f'Package: {pkg}\nSource: linux\nVersion: {version}\nArchitecture: {arch}\nMaintainer: Test <test@example.invalid>\nInstalled-Size: 1\nDescription: synthetic fixture\n'
            if depends:
                control += 'Depends: ' + depends + '\n'
            (root / 'DEBIAN/control').write_text(control)
            files = {}
            if pkg.startswith('linux-image-unsigned-'):
                files['boot/vmlinuz-' + KREL] = 'synthetic image'
            elif pkg.startswith('linux-modules-'):
                files['boot/config-' + KREL] = config
                files['boot/System.map-' + KREL] = 'synthetic map'
                files['usr/lib/modules/' + KREL + '/kernel/drivers/gpu/drm/amd/amdgpu/amdgpu.ko.zst'] = 'synthetic module'
            elif pkg == 'linux-headers-' + KREL:
                files['usr/src/' + pkg + '/include/config/kernel.release'] = KREL + '\n'
                files['usr/src/' + pkg + '/Module.symvers'] = 'synthetic symbols'
                files['usr/src/' + pkg + '/.config'] = config
            elif pkg == 'linux-headers-' + KREL.removesuffix('-generic'):
                files['usr/src/' + pkg + '/include/linux/module.h'] = 'synthetic header'
            else:
                prefix = 'usr/src/' + pkg + '/rust/'
                files.update({prefix + rel: ('' if 'rust:' + rel == p.RUST_EMPTY_ALLOWED else 'synthetic Rust build member')
                              for rel in p.RUST_PAYLOAD})
                if rust_layout is not None:
                    files = rust_layout
            for name, value in files.items():
                if omit and omit in name:
                    continue
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(value)
            subprocess.run(['dpkg-deb', '--build', str(root), str(path)], check=True, stdout=subprocess.DEVNULL)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / 'source'
        shutil.copytree(self.good, self.src)
        self.dest = Path(self.tmp.name) / 'stage'
        self.dest.mkdir(mode=0o700)

    def verify(self, digest=None):
        return p.stage_bundle(self.src, self.dest, ABI, digest or self.digest)

    def reseal(self):
        (self.src / 'SHA256SUMS').unlink()
        data = ''.join(f'{hashlib.sha256((self.src / n).read_bytes()).hexdigest()}  {n}\n' for n in sorted(EXPECTED)).encode()
        (self.src / 'SHA256SUMS').write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def test_valid_bundle_and_staging_isolation(self):
        self.assertEqual(self.verify(), KREL)
        name = next(iter(EXPECTED))
        original = (self.dest / name).read_bytes()
        (self.src / name).write_bytes(b'tampered later')
        self.assertEqual((self.dest / name).read_bytes(), original)

    def test_legacy_manifest_filename_only(self):
        (self.src / 'SHA256SUMS').rename(self.src / 'SHA256SUMS.txt')
        self.verify()

    def test_missing_and_duplicate_manifest(self):
        manifest = self.src / 'SHA256SUMS'
        manifest.rename(self.src / 'saved')
        with self.assertRaises(ValueError): self.verify()
        (self.src / 'saved').rename(manifest)
        shutil.copyfile(manifest, self.src / 'SHA256SUMS.txt')
        with self.assertRaises(ValueError): self.verify()

    def test_wrong_trusted_digest(self):
        with self.assertRaises(ValueError): self.verify('0' * 64)

    def test_tampered_package(self):
        name = next(iter(EXPECTED))
        with (self.src / name).open('ab') as f: f.write(b'bad')
        with self.assertRaises(ValueError): self.verify()

    def test_extra_or_missing_package(self):
        extra = self.src / 'extra.deb'
        extra.write_bytes(b'bad')
        with self.assertRaises(ValueError): self.verify()
        extra.unlink()
        (self.src / next(iter(EXPECTED))).unlink()
        with self.assertRaises(ValueError): self.verify()

    def test_symlink_and_fifo_rejected(self):
        name = next(iter(EXPECTED))
        (self.src / name).unlink()
        (self.src / name).symlink_to(self.good / name)
        with self.assertRaises(OSError): self.verify()
        (self.src / name).unlink()
        import os
        os.mkfifo(self.src / name)
        with self.assertRaises(ValueError): self.verify()

    def test_manifest_entries(self):
        data = (self.src / 'SHA256SUMS').read_bytes()
        for changed in (data + data.splitlines()[0] + b'\n', b'0'*64 + b'  ../bad.deb\n',
                        data.splitlines()[0] + b'\n', data.replace(b'  ', b'  /', 1)):
            with self.subTest(changed=changed[:80]), self.assertRaises(ValueError):
                p.parse_manifest(changed, EXPECTED, hashlib.sha256(changed).hexdigest())

    def test_metadata_not_filename(self):
        name, (pkg, arch) = next(iter(EXPECTED.items()))
        for wrong_pkg, wrong_arch, wrong_version in ((pkg+'-other', arch, VERSION), (pkg, 'amd64', VERSION), (pkg, arch, VERSION+'1')):
            self.make_deb(self.src / name, wrong_pkg, wrong_arch, wrong_version)
            with tempfile.TemporaryDirectory(dir=self.root) as stage, self.assertRaises(ValueError):
                p.stage_bundle(self.src, Path(stage), ABI, self.reseal())

    def test_unsafe_target_config(self):
        name, (pkg, arch) = next((n, v) for n, v in EXPECTED.items() if v[0].startswith('linux-modules-'))
        self.make_deb(self.src / name, pkg, arch, VERSION, CONFIG.replace('DMA_STRICT', 'PASSTHROUGH'))
        with self.assertRaises(ValueError): self.verify(self.reseal())

    def test_missing_payload(self):
        for pattern, omit in [('linux-image-unsigned-', 'vmlinuz'), ('linux-modules-', 'amdgpu.ko'),
                              ('linux-lib-rust-', '.rlib'), ('linux-headers-' + KREL, 'kernel.release')]:
            name, (pkg, arch) = next((n, v) for n, v in EXPECTED.items() if v[0].startswith(pattern))
            self.make_deb(self.src / name, pkg, arch, VERSION, omit=omit)
            with tempfile.TemporaryDirectory(dir=self.root) as stage, self.assertRaises(ValueError):
                p.stage_bundle(self.src, Path(stage), ABI, self.reseal())
            shutil.copyfile(self.good / name, self.src / name)

    def test_exact_rust_layout_and_required_members(self):
        name, (pkg, arch) = next((n, v) for n, v in EXPECTED.items() if v[0].startswith('linux-lib-rust-'))
        path=self.src/name
        p.payload(path,pkg,KREL)
        prefix='usr/src/'+pkg+'/rust/'
        complete={prefix+rel: ('' if 'rust:'+rel==p.RUST_EMPTY_ALLOWED else 'fixture')
                  for rel in p.RUST_PAYLOAD}
        for rel in ('libkernel.rmeta','core.o','libmacros.so','bindings/bindings_generated.rs',
                    'libsyn.rlib','exports_bindings_generated.h'):
            files=dict(complete)
            files.pop(prefix+rel)
            self.make_deb(path,pkg,arch,VERSION,rust_layout=files)
            with self.subTest(missing=rel),self.assertRaises(ValueError):
                p.payload(path,pkg,KREL)
        files=dict(complete)
        files[prefix+'libkernel.rmeta']=''
        self.make_deb(path,pkg,arch,VERSION,rust_layout=files)
        with self.assertRaises(ValueError): p.payload(path,pkg,KREL)

    def test_wrong_rust_abi_or_directory_refused(self):
        name,(pkg,arch)=next((n,v) for n,v in EXPECTED.items() if v[0].startswith('linux-lib-rust-'))
        path=self.src/name
        for prefix in ('usr/src/linux-headers-'+KREL+'/rust/',
                       'usr/src/linux-lib-rust-7.0.0-4344-generic/rust/'):
            files={prefix+rel:'fixture' for rel in p.RUST_PAYLOAD}
            self.make_deb(path,pkg,arch,VERSION,rust_layout=files)
            with self.assertRaises(ValueError): p.payload(path,pkg,KREL)

    def test_validation_reports_multiple_failed_archives(self):
        bad=[]
        for prefix,omit in (('linux-image-unsigned-','vmlinuz'),
                            ('linux-lib-rust-','libkernel.rmeta')):
            name,(pkg,arch)=next((n,v) for n,v in EXPECTED.items() if v[0].startswith(prefix))
            self.make_deb(self.src/name,pkg,arch,VERSION,omit=omit)
            bad.append(name)
        with self.assertRaises(ValueError) as caught:
            p.validate_packages(self.src,ABI)
        self.assertTrue(all(name in str(caught.exception) for name in bad))

    def test_abi_boundaries(self):
        for abi in ('4344', '44', '9999', '4345;bad', '04345'):
            with self.assertRaises(ValueError): p.bundle_spec(abi)
        self.assertEqual(p.bundle_spec('4999')[0], '7.0.0-4999-generic')

    def test_private_stage_required(self):
        self.dest.chmod(0o755)
        with self.assertRaises(ValueError): self.verify()
        self.dest.chmod(0o700)
        (self.dest / 'old').touch()
        with self.assertRaises(ValueError): self.verify()

    def test_secure_boot_states(self):
        root = Path(self.tmp.name) / 'fake-root'
        (root / 'proc').mkdir(parents=True)
        cmd = root / 'proc/cmdline'
        cmd.write_text('quiet')
        self.assertEqual(p.secure_boot(root), 'legacy-BIOS-candidate')
        efi = root / 'sys/firmware/efi/efivars'
        efi.mkdir(parents=True)
        var = efi / 'SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c'
        with self.assertRaises(OSError): p.secure_boot(root)
        for value in (b'\x07\0\0\0\x01', b'bad'):
            var.write_bytes(value)
            with self.assertRaises(ValueError): p.secure_boot(root)
        var.write_bytes(b'\x07\0\0\0\x00')
        self.assertEqual(p.secure_boot(root), 'UEFI-Secure-Boot-off')
        cmd.write_text('efi=noruntime')
        with self.assertRaises(ValueError): p.secure_boot(root)

    def test_apt_exact_plan(self):
        good = '\n'.join(f'{action} {pkg} ({VERSION} local-deb [{arch}])' for action in ('Inst','Conf') for pkg, arch in EXPECTED.values())
        p.check_simulation(good, EXPECTED, VERSION)
        for bad in (good + '\nRemv unrelated [1]', good + '\nInst extra (1 local-deb [amd64])', good.replace(VERSION, 'old', 1), good.split('\n',1)[1]):
            with self.assertRaises(ValueError): p.check_simulation(bad, EXPECTED, VERSION)

    def test_archive_only_dependency_rejected(self):
        name, (pkg, arch) = next((n, v) for n, v in EXPECTED.items() if v[0].startswith('linux-modules-'))
        for dep in ('linux-main-modules-zfs-' + KREL,
                    'linux-main-modules-v4l2loopback-' + KREL,
                    'linux-main-modules-unknown-' + KREL):
            self.make_deb(self.src / name, pkg, arch, VERSION, depends=dep)
            with tempfile.TemporaryDirectory(dir=self.root) as stage, self.assertRaises(ValueError):
                p.stage_bundle(self.src, Path(stage), ABI, self.reseal())

    def test_real_apt_simulation(self):
        if not shutil.which('apt-get'):
            self.skipTest('apt-get unavailable')
        result = p.run(['apt-get', '-s', '--no-remove', '--no-download', '--no-install-recommends', 'install', *[str(self.good / n) for n in EXPECTED]])
        p.check_simulation(result, EXPECTED, VERSION)


class CompanionBaseline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mounts = self.root / 'proc/self/mountinfo'
        self.mounts.parent.mkdir(parents=True)
        self.mounts.write_text('24 1 8:1 / / rw - ext4 /dev/sda1 rw\n')
        self.fstab = self.root / 'etc/fstab'
        self.fstab.parent.mkdir()
        self.fstab.write_text('UUID=example / ext4 defaults 0 1\n')
        self.modules = self.root / 'sys/module'
        self.modules.mkdir(parents=True)
        (self.modules / 'amdgpu').mkdir()

    def test_clean_baseline(self):
        self.fstab.write_text('# tank/data /data zfs defaults 0 0\n\nUUID=example / ext4 defaults 0 1 # zfs\n')
        self.mounts.write_text('24 1 8:1 / / rw - ext4 /dev/zfs-named-disk rw\n')
        p.check_companion_baseline(self.root)

    def test_mounted_zfs(self):
        with self.mounts.open('a') as f:
            f.write('25 24 0:42 / /data rw - zfs tank/data rw\n')
        with self.assertRaisesRegex(ValueError, 'ZFS filesystem mounted'):
            p.check_companion_baseline(self.root)

    def test_configured_zfs(self):
        self.fstab.write_text('tank/data /data zfs noauto 0 0\n')
        with self.assertRaisesRegex(ValueError, 'ZFS filesystem configured'):
            p.check_companion_baseline(self.root)

    def test_loaded_companions(self):
        for name in ('zfs', 'v4l2loopback'):
            with self.subTest(module=name):
                module = self.modules / name
                module.mkdir()
                with self.assertRaisesRegex(ValueError, 'omitted companion module'):
                    p.check_companion_baseline(self.root)
                module.rmdir()

    def test_missing_evidence(self):
        for path in (self.mounts, self.fstab, self.modules):
            with self.subTest(path=path):
                moved = path.with_name(path.name + '.saved')
                path.rename(moved)
                try:
                    with self.assertRaises(OSError):
                        p.check_companion_baseline(self.root)
                finally:
                    moved.rename(path)

    def test_malformed_evidence(self):
        original = self.mounts.read_text()
        for text in ('', 'malformed mountinfo\n', '24 1 8:1 / / rw - ext4\n'):
            with self.subTest(mountinfo=text), self.assertRaises(ValueError):
                self.mounts.write_text(text)
                p.check_companion_baseline(self.root)
        self.mounts.write_text(original)
        self.fstab.write_text('tank/data /data\n')
        with self.assertRaises(ValueError):
            p.check_companion_baseline(self.root)

    def test_preflight_stops_before_package_manager(self):
        self.fstab.write_text('tank/data /data zfs defaults 0 0\n')
        real_check = p.check_companion_baseline
        with patch.object(p, 'validate_packages', return_value=[]),              patch.object(p, 'secure_boot', return_value='legacy-BIOS-candidate'),              patch.object(p, 'check_companion_baseline', side_effect=lambda: real_check(self.root)) as check,              patch.object(p, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'ZFS filesystem configured'):
                p.preflight(self.root, ABI)
            check.assert_called_once_with()
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
