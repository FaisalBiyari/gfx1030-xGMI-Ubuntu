#!/usr/bin/env python3
"""Read-only boot policy checks for development kernels; not an isolation attestation."""
import argparse
import json
from pathlib import Path
import platform
import re
import subprocess
import tarfile

# Linux v7.0's x86 and vendor early parsers use prefix matches. Allow exact
# reviewed values rather than trying to blacklist every unsafe prefix.
ALLOWED = {
    'iommu': {'nopt', 'noforce'},
    'iommu.passthrough': {'0'},
    'iommu.strict': {'1'},
    'intel_iommu': {'on', 'strict', 'sp_off'},
    'amd_iommu': {'force_isolation', 'fullflush'},
    'intremap': {'on', 'nopost'},
    'vfio.enable_unsafe_noiommu_mode': {'0', 'n', 'N', 'false'},
    'vfio_iommu_type1.allow_unsafe_interrupts': {'0', 'n', 'N', 'false'},
}
LIST_KEYS = {'iommu', 'intel_iommu', 'amd_iommu', 'intremap'}
UNSAFE_MODULES = {
    'vfio': 'enable_unsafe_noiommu_mode',
    'vfio_iommu_type1': 'allow_unsafe_interrupts',
}
LOCAL = re.compile(r"(?<![\w.-])(?:p2pdma[_-](?:force[_-]host[_-]bridge|vm[_-]pair|bare[_-](?:gpu|pair))|amdgpu\.v620[_-]min[_-]powercap[_-]120w)(?==|\s|$|[;])")
KEY = re.compile(r'(?<![\w.-])((?:iommu(?:[._-][\w.-]+)?|intel[_-]iommu|amd[_-]iommu|intremap|vfio\.enable[_-]unsafe[_-]noiommu[_-]mode|vfio[_-]iommu[_-]type1\.allow[_-]unsafe[_-]interrupts))(?==|\s|$|[;])(?:=([^\s;]+))?')


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def normalize(text):
    return re.sub(r'\\([^\n])', r'\1', text).replace('"', '').replace("'", '')


def check_options(text):
    """Conservative literal audit, not a shell/GRUB interpreter."""
    seen = {}
    for m in KEY.finditer(normalize(text)):
        key = m[1].replace('-', '_')
        value = m[2]
        require(key in ALLOWED and value is not None,
                f'unreviewed or missing IOMMU option value: {key}')
        values = value.split(',') if key in LIST_KEYS else [value]
        require(all(v in ALLOWED[key] for v in values) and len(set(values)) == len(values),
                f'unqualified IOMMU/isolation option: {key}={value}')
        require(key not in seen, f'duplicate IOMMU option: {key}')
        seen[key] = values
    return seen


def check_baseline(text):
    check_options(text)
    require(not LOCAL.search(normalize(text)),
            'local experimental option in baseline; use a temporary qualified trial only')


def check_config(text, target=True):
    """Check the packaged target's default domain and built-in command line."""
    entries = re.findall(r'^(CONFIG_\w+)=(.*)
    require(cfg.get('CONFIG_IOMMU_SUPPORT') == 'y', 'IOMMU support missing from kernel config')
    require(cfg.get('CONFIG_CMDLINE_OVERRIDE') != 'y' and cfg.get('CONFIG_CMDLINE_FORCE') != 'y',
            'forced built-in command line is unqualified')
    builtin = cfg.get('CONFIG_CMDLINE', '""')
    require(builtin.startswith('"'), 'unreadable built-in command line')
    builtin = json.loads(builtin)
    check_options(builtin)
    modes = [k for k in ('CONFIG_IOMMU_DEFAULT_DMA_STRICT', 'CONFIG_IOMMU_DEFAULT_DMA_LAZY',
                         'CONFIG_IOMMU_DEFAULT_PASSTHROUGH') if cfg.get(k) == 'y']
    require(len(modes) == 1, 'unknown or ambiguous kernel default IOMMU domain')
    translated = modes[0] != 'CONFIG_IOMMU_DEFAULT_PASSTHROUGH'
    if target:
        require(translated, 'target kernel defaults to identity DMA')
        require(not builtin.strip(), 'target kernel contains built-in boot arguments')
        for key in ('CONFIG_INTEL_IOMMU', 'CONFIG_AMD_IOMMU', 'CONFIG_IRQ_REMAP'):
            require(cfg.get(key) == 'y', f'target kernel lacks {key}=y')
    return modes[0]


def audit_boot_sources(root):
    paths = [root / 'etc/default/grub', root / 'boot/grub/grub.cfg', root / 'etc/kernel/cmdline']
    paths += sorted((root / 'etc/default/grub.d').glob('*.cfg'))
    for p in paths:
        if not p.exists():
            require(not p.is_symlink() and p != root / 'boot/grub/grub.cfg', f'missing boot source: {p}')
            continue
        # Do not source executable config. Handle literal shell continuations.
        for i, line in enumerate(p.read_text().replace('\\\n', '').splitlines(), 1):
            if line.lstrip().startswith('#'):
                continue
            try:
                check_baseline(line)
            except ValueError as exc:
                raise ValueError(f'{p}:{i}: {exc}') from exc
    # Inspect known module configuration locations; do not execute modprobe.
    for directory in ('etc', 'run', 'usr/local/lib', 'usr/lib', 'lib'):
        for p in sorted((root / directory / 'modprobe.d').glob('*.conf')):
            for i, line in enumerate(p.read_text().replace('\\\n', '').splitlines(), 1):
                fields = line.split('#', 1)[0].replace('"', '').replace("'", '').split()
                if len(fields) < 2 or fields[0] != 'options':
                    continue
                module = fields[1].replace('-', '_')
                if module == 'amdgpu':
                    require(not any(arg.replace('-', '_').split('=', 1)[0] == 'v620_min_powercap_120w'
                                    for arg in fields[2:]), f'{p}:{i}: persistent V620 opt-in')
                if module in UNSAFE_MODULES:
                    for arg in fields[2:]:
                        if arg.replace('-', '_').split('=', 1)[0] == UNSAFE_MODULES[module]:
                            try:
                                check_options(module + '.' + arg)
                            except ValueError as exc:
                                raise ValueError(f'{p}:{i}: {exc}') from exc


def audit_loaded_modules(root):
    for module, param in UNSAFE_MODULES.items():
        path = root / 'sys/module' / module / 'parameters' / param
        if path.exists():
            require(path.read_text().strip() in ('0', 'N', 'n', 'false'),
                    f'unsafe live module parameter: {module}.{param}')


def detect_profile():
    try:
        results = [subprocess.run(['/usr/bin/systemd-detect-virt', flag], capture_output=True,
                                  text=True, timeout=5) for flag in ('--vm', '--container')]
        if any(r.returncode == 0 and r.stdout.strip() not in ('', 'none') for r in results):
            return 'guest-or-container'
        if all(r.returncode == 1 and r.stdout.strip() == 'none' and not r.stderr.strip() for r in results):
            return 'native-candidate'
    except (OSError, subprocess.SubprocessError):
        pass
    return 'unknown'


def audit_runtime(root, release, profile):
    opts = check_options((root / 'proc/cmdline').read_text())
    audit_loaded_modules(root)
    dmi = root / 'sys/class/dmi/id/product_name'
    macpro = dmi.exists() and dmi.read_text().strip() == 'MacPro7,1'
    cfg = root / 'boot' / ('config-' + release)
    mode = check_config(cfg.read_text(), target=False) if cfg.is_file() else 'UNKNOWN'
    explicit = 'nopt' in opts.get('iommu', []) or opts.get('iommu.passthrough') == ['0']
    if profile != 'guest-or-container' and mode == 'CONFIG_IOMMU_DEFAULT_PASSTHROUGH':
        require(explicit, 'running native/unknown kernel defaults to identity DMA')
    print(f'IOMMU_PROFILE={profile} MACPRO7_1={int(macpro)} CONFIG_DEFAULT={mode}')
    apple_nvme = 0
    bus = root / 'sys/bus/pci/devices'
    require(bus.is_dir(), 'PCI inventory unavailable')
    for p in sorted(bus.iterdir()):
        vendor = int((p / 'vendor').read_text(), 16)
        cls = int((p / 'class').read_text(), 16)
        device = int((p / 'device').read_text(), 16)
        apple = vendor == 0x106b and (device == 0x2005 or cls == 0x010802)
        if not apple and not (vendor == 0x1002 and cls >> 16 == 3):
            continue
        typ = p / 'iommu_group/type'
        group_type = typ.read_text().strip() if typ.is_file() else 'UNKNOWN'
        print(f'IOMMU_DEVICE={p.name} type={group_type} role={"apple-nvme" if apple else "amd-display"}')
        if apple:
            apple_nvme += 1
            require(group_type in ('DMA', 'DMA-FQ'), 'Apple NVMe lacks translated DMA group evidence')
    if apple_nvme or (macpro and profile != 'guest-or-container'):
        require(explicit or mode in ('CONFIG_IOMMU_DEFAULT_DMA_STRICT', 'CONFIG_IOMMU_DEFAULT_DMA_LAZY'),
                'Mac Pro/T2 requires translated default-domain evidence; qualify iommu=nopt separately')
        if not apple_nvme:
            print('T2_NVME=NOT_VISIBLE; storage qualification pending')
    print('IOMMU_POLICY=NO_KNOWN_UNQUALIFIED_OPTIONS (not proof of DMA isolation)')


def check_image(path):
    package = subprocess.run(['dpkg-deb', '-f', str(path), 'Package'], check=True,
                             capture_output=True, text=True, timeout=30).stdout.strip()
    require(re.fullmatch(r'linux-image-unsigned-7\.0\.0-4[0-9]{3}-generic', package),
            'unexpected kernel image package identity')
    name = 'boot/config-' + package.removeprefix('linux-image-unsigned-')
    # Read only the exact regular archive member; do not extract files or run scripts.
    proc = subprocess.Popen(['dpkg-deb', '--fsys-tarfile', str(path)], stdout=subprocess.PIPE)
    config = None
    try:
        with tarfile.open(fileobj=proc.stdout, mode='r|') as tar:
            for member in tar:
                if member.name not in (name, './' + name):
                    continue
                require(config is None and member.isfile() and 0 < member.size <= 2 * 1024 * 1024,
                        'duplicate, nonregular or oversized target config')
                config = tar.extractfile(member).read().decode('utf-8')
        while proc.stdout.read(65536):
            pass
        require(proc.wait(timeout=30) == 0 and config is not None, 'target image config unavailable')
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    return check_config(config)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--report', action='store_true')
    mode.add_argument('--check-install', action='store_true')
    mode.add_argument('--check-config', type=Path)
    mode.add_argument('--check-image', type=Path)
    args = parser.parse_args()
    try:
        if args.check_config:
            print('IOMMU_TARGET_DEFAULT=' + check_config(args.check_config.read_text()))
        elif args.check_image:
            print('IOMMU_TARGET_DEFAULT=' + check_image(args.check_image))
        else:
            if args.check_install:
                audit_boot_sources(Path('/'))
                check_baseline(Path('/proc/cmdline').read_text())
            audit_runtime(Path('/'), platform.release(), detect_profile())
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'IOMMU_POLICY=FAIL: {exc}\n')


if __name__ == '__main__':
    main()
, text, re.M)
    cfg = dict(entries)
    require(len(entries) == len(cfg), 'duplicate kernel config entries')
    require(cfg.get('CONFIG_IOMMU_SUPPORT') == 'y', 'IOMMU support missing from kernel config')
    require(cfg.get('CONFIG_CMDLINE_OVERRIDE') != 'y' and cfg.get('CONFIG_CMDLINE_FORCE') != 'y',
            'forced built-in command line is unqualified')
    builtin = cfg.get('CONFIG_CMDLINE', '""')
    require(builtin.startswith('"'), 'unreadable built-in command line')
    opts = check_options(json.loads(builtin))
    modes = [k for k in ('CONFIG_IOMMU_DEFAULT_DMA_STRICT', 'CONFIG_IOMMU_DEFAULT_DMA_LAZY',
                         'CONFIG_IOMMU_DEFAULT_PASSTHROUGH') if cfg.get(k) == 'y']
    require(len(modes) == 1, 'unknown or ambiguous kernel default IOMMU domain')
    translated = modes[0] != 'CONFIG_IOMMU_DEFAULT_PASSTHROUGH'
    if target:
        require(translated, 'target kernel defaults to identity DMA')
        require(not opts, 'target kernel contains built-in IOMMU policy arguments')
    return modes[0]


def audit_boot_sources(root):
    paths = [root / 'etc/default/grub', root / 'boot/grub/grub.cfg', root / 'etc/kernel/cmdline']
    paths += sorted((root / 'etc/default/grub.d').glob('*.cfg'))
    for p in paths:
        if not p.exists():
            require(not p.is_symlink() and p != root / 'boot/grub/grub.cfg', f'missing boot source: {p}')
            continue
        # Do not source executable config. Handle literal shell continuations.
        for i, line in enumerate(p.read_text().replace('\\\n', '').splitlines(), 1):
            if line.lstrip().startswith('#'):
                continue
            try:
                check_options(line)
            except ValueError as exc:
                raise ValueError(f'{p}:{i}: {exc}') from exc
    # Inspect known module configuration locations; do not execute modprobe.
    for directory in ('etc', 'run', 'usr/local/lib', 'usr/lib', 'lib'):
        for p in sorted((root / directory / 'modprobe.d').glob('*.conf')):
            for i, line in enumerate(p.read_text().replace('\\\n', '').splitlines(), 1):
                fields = line.split('#', 1)[0].replace('"', '').replace("'", '').split()
                if len(fields) < 2 or fields[0] != 'options':
                    continue
                module = fields[1].replace('-', '_')
                if module in UNSAFE_MODULES:
                    for arg in fields[2:]:
                        if arg.replace('-', '_').split('=', 1)[0] == UNSAFE_MODULES[module]:
                            try:
                                check_options(module + '.' + arg)
                            except ValueError as exc:
                                raise ValueError(f'{p}:{i}: {exc}') from exc


def audit_loaded_modules(root):
    for module, param in UNSAFE_MODULES.items():
        path = root / 'sys/module' / module / 'parameters' / param
        if path.exists():
            require(path.read_text().strip() in ('0', 'N', 'n', 'false'),
                    f'unsafe live module parameter: {module}.{param}')


def detect_profile():
    try:
        results = [subprocess.run(['/usr/bin/systemd-detect-virt', flag], capture_output=True,
                                  text=True, timeout=5) for flag in ('--vm', '--container')]
        if any(r.returncode == 0 and r.stdout.strip() not in ('', 'none') for r in results):
            return 'guest-or-container'
        if all(r.returncode == 1 and r.stdout.strip() == 'none' and not r.stderr.strip() for r in results):
            return 'native-candidate'
    except (OSError, subprocess.SubprocessError):
        pass
    return 'unknown'


def audit_runtime(root, release, profile):
    opts = check_options((root / 'proc/cmdline').read_text())
    audit_loaded_modules(root)
    dmi = root / 'sys/class/dmi/id/product_name'
    macpro = dmi.exists() and dmi.read_text().strip() == 'MacPro7,1'
    cfg = root / 'boot' / ('config-' + release)
    mode = check_config(cfg.read_text(), target=False) if cfg.is_file() else 'UNKNOWN'
    explicit = 'nopt' in opts.get('iommu', []) or opts.get('iommu.passthrough') == ['0']
    print(f'IOMMU_PROFILE={profile} MACPRO7_1={int(macpro)} CONFIG_DEFAULT={mode}')
    apple_nvme = 0
    bus = root / 'sys/bus/pci/devices'
    require(bus.is_dir(), 'PCI inventory unavailable')
    for p in sorted(bus.iterdir()):
        vendor = int((p / 'vendor').read_text(), 16)
        cls = int((p / 'class').read_text(), 16)
        device = int((p / 'device').read_text(), 16)
        apple = vendor == 0x106b and (device == 0x2005 or cls == 0x010802)
        if not apple and not (vendor == 0x1002 and cls >> 16 == 3):
            continue
        typ = p / 'iommu_group/type'
        group_type = typ.read_text().strip() if typ.is_file() else 'UNKNOWN'
        print(f'IOMMU_DEVICE={p.name} type={group_type} role={"apple-nvme" if apple else "amd-display"}')
        if apple:
            apple_nvme += 1
            require(group_type in ('DMA', 'DMA-FQ'), 'Apple NVMe lacks translated DMA group evidence')
    if apple_nvme or (macpro and profile != 'guest-or-container'):
        require(explicit or mode in ('CONFIG_IOMMU_DEFAULT_DMA_STRICT', 'CONFIG_IOMMU_DEFAULT_DMA_LAZY'),
                'Mac Pro/T2 requires translated default-domain evidence; qualify iommu=nopt separately')
        if not apple_nvme:
            print('T2_NVME=NOT_VISIBLE; storage qualification pending')
    print('IOMMU_POLICY=NO_KNOWN_UNQUALIFIED_OPTIONS (not proof of DMA isolation)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--report', action='store_true')
    mode.add_argument('--check-install', action='store_true')
    mode.add_argument('--check-config', type=Path)
    args = parser.parse_args()
    try:
        if args.check_config:
            print('IOMMU_TARGET_DEFAULT=' + check_config(args.check_config.read_text()))
        else:
            if args.check_install:
                audit_boot_sources(Path('/'))
            audit_runtime(Path('/'), platform.release(), detect_profile())
    except (OSError, ValueError) as exc:
        parser.exit(1, f'IOMMU_POLICY=FAIL: {exc}\n')


if __name__ == '__main__':
    main()
