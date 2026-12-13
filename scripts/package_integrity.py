#!/usr/bin/env python3
"""Verify one pinned development kernel bundle before privileged installation."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import tarfile

from iommu_policy import check_config

DEFAULT_ABI = '4345'
VERSION_SUFFIX = '.44+macpro2019localai+iflbpcidyn10'
MANIFEST_NAMES = ('SHA256SUMS', 'SHA256SUMS.txt')
DIGEST = re.compile(r'[0-9a-f]{64}')
SUM_LINE = re.compile(r'([0-9a-f]{64}) [ *](?:\./)?([a-zA-Z0-9+_.~-]+\.deb)')
MAX_DEB = 4 * 1024**3

# Exact regular Rust payload observed in all four historical Ubuntu
# 7.0.0-44.44 builds. The pinned debian/rules.d/2-binary-arch.mk moves
# hdrdir/rust into rustdir (linux-lib-rust-<ABI>-<flavour>), not headers.
# Kernel metadata is .rmeta + .o; only some proc-macro dependencies use .rlib.
RUST_PAYLOAD = (
    'bindings/bindings_generated.rs', 'bindings/bindings_helpers_generated.rs',
    'bindings.o', 'build_error.o', 'compiler_builtins.o', 'core.o',
    'exports_bindings_generated.h', 'exports_core_generated.h',
    'exports_helpers_generated.h', 'exports_kernel_generated.h', 'ffi.o',
    'helpers/helpers.o', 'kernel/generated_arch_reachable_asm.rs',
    'kernel/generated_arch_static_branch_asm.rs', 'kernel/generated_arch_warn_asm.rs',
    'kernel.o', 'libbindings.rmeta', 'libbuild_error.rmeta',
    'libcompiler_builtins.rmeta', 'libcore.rmeta', 'libffi.rmeta',
    'libkernel.rmeta', 'libmacros.so', 'libpin_init.rmeta', 'libpin_init_internal.so',
    'libproc_macro2.rlib', 'libquote.rlib', 'libsyn.rlib',
    'libuapi.rmeta', 'pin_init.o', 'uapi/uapi_generated.rs', 'uapi.o',
)
# This generated export list is legitimately empty on the pinned source.
RUST_EMPTY_ALLOWED = 'rust:exports_bindings_generated.h'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def bundle_spec(abi):
    require(re.fullmatch(r'4[0-9]{3}', abi) and int(abi) >= 4345,
            'development ABI must be 4345 through 4999; historical releases are not eligible')
    base = '7.0.0-' + abi
    krel = base + '-generic'
    version = base + VERSION_SUFFIX
    # Order: common headers, generic headers, Rust, modules, image.
    packages = [('linux-headers-' + base, 'all'), ('linux-headers-' + krel, 'amd64'),
                ('linux-lib-rust-' + krel, 'amd64'), ('linux-modules-' + krel, 'amd64'),
                ('linux-image-unsigned-' + krel, 'amd64')]
    return krel, version, {f'{p}_{version}_{a}.deb': (p, a) for p, a in packages}


def run(args, timeout=90):
    return subprocess.run(args, check=True, capture_output=True, text=True,
                          env={**os.environ, 'LC_ALL': 'C'}, timeout=timeout).stdout


def control_fields(text):
    fields = {}
    key = None
    for line in text.splitlines():
        if line.startswith((' ', '\t')):
            require(key is not None, 'orphan control continuation')
            fields[key] += '\n' + line
        else:
            require(':' in line, 'malformed or multiple control paragraphs')
            name, value = line.split(':', 1)
            key = name.lower()
            require(key not in fields, 'duplicate control field: ' + key)
            fields[key] = value.strip()
    return fields


def metadata(path, package, arch, version):
    f = control_fields(run(['dpkg-deb', '-f', str(path)]))
    require((f.get('package'), f.get('architecture'), f.get('version')) == (package, arch, version),
            f'package metadata mismatch: {path.name}')
    require(f.get('source') in ('linux', f'linux ({version})'), f'unexpected source: {path.name}')
    require(re.fullmatch(r'[0-9]+', f.get('installed-size', '')) and int(f['installed-size']) > 0,
            f'invalid Installed-Size: {path.name}')
    return f


def parse_manifest(data, expected, approved_digest):
    require(DIGEST.fullmatch(approved_digest) and hashlib.sha256(data).hexdigest() == approved_digest,
            'manifest does not match the independently approved SHA-256')
    require(0 < len(data) <= 16384, 'manifest size out of bounds')
    sums = {}
    for line in data.decode('ascii').splitlines():
        match = SUM_LINE.fullmatch(line)
        require(match is not None, 'malformed or unsafe manifest entry')
        digest, name = match.groups()
        require(name in expected and name not in sums, 'unexpected or duplicate manifest entry: ' + name)
        sums[name] = digest
    require(sums.keys() == expected.keys(), 'manifest must cover exactly the five expected packages')
    return sums


def open_regular(fd, name, limit):
    stream = os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), 'rb')
    st = os.fstat(stream.fileno())
    if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= limit:
        stream.close()
        raise ValueError(f'not a nonempty regular file within size limit: {name}')
    return stream


def stage_bundle(source, dest, abi, approved_digest):
    krel, version, expected = bundle_spec(abi)
    st = dest.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and st.st_mode & 0o077 == 0
            and not any(dest.iterdir()), 'staging directory must be private, owned and empty')
    fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        names = set(os.listdir(fd))
        manifests = names.intersection(MANIFEST_NAMES)
        require(len(manifests) == 1, 'exactly one SHA256SUMS or SHA256SUMS.txt required')
        require({n for n in names if n.endswith('.deb')} == expected.keys(), 'missing or extra .deb files')
        with open_regular(fd, manifests.pop(), 16384) as stream:
            data = stream.read(16385)
        sums = parse_manifest(data, expected, approved_digest)
        for name, digest in sums.items():
            h = hashlib.sha256()
            count = 0
            with open_regular(fd, name, MAX_DEB) as inp, (dest / name).open('xb') as out:
                while chunk := inp.read(1024 * 1024):
                    count += len(chunk)
                    require(count <= MAX_DEB, 'package grew beyond size limit: ' + name)
                    h.update(chunk)
                    out.write(chunk)
            require(h.hexdigest() == digest, 'package checksum mismatch: ' + name)
        (dest / 'SHA256SUMS').write_bytes(data)
    finally:
        os.close(fd)
    validate_packages(dest, abi)
    return krel


def payload(path, pkg, krel):
    """Inspect required payload members without extracting or running scripts."""
    base = krel.removesuffix('-generic')
    hdr = 'usr/src/linux-headers-'
    module = re.compile(r'(?:usr/)?lib/modules/' + re.escape(krel) +
                        r'/kernel/drivers/gpu/drm/amd/amdgpu/amdgpu\.ko(?:\.(?:zst|xz|gz))?')
    required = {}
    if pkg.startswith('linux-image-unsigned-'):
        required['image'] = lambda n: n == 'boot/vmlinuz-' + krel
    elif pkg.startswith('linux-modules-'):
        required['config'] = lambda n: n == 'boot/config-' + krel
        required['system-map'] = lambda n: n == 'boot/System.map-' + krel
        required['amdgpu'] = lambda n: module.fullmatch(n) is not None
    elif pkg == 'linux-headers-' + krel:
        required['release'] = lambda n: n == hdr + krel + '/include/config/kernel.release'
        required['symvers'] = lambda n: n == hdr + krel + '/Module.symvers'
    elif pkg == 'linux-headers-' + base:
        required['common-header'] = lambda n: n == hdr + base + '/include/linux/module.h'
    elif pkg == 'linux-lib-rust-' + krel:
        prefix = 'usr/src/' + pkg + '/rust/'
        required.update({'rust:' + rel: (lambda n, expected=prefix + rel: n == expected)
                         for rel in RUST_PAYLOAD})
    else:
        raise ValueError('unsupported package payload identity: ' + pkg)
    found = set()
    proc = subprocess.Popen(['dpkg-deb', '--fsys-tarfile', str(path)], stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=proc.stdout, mode='r|') as tar:
            for member in tar:
                name = member.name.removeprefix('./')
                require(not name.startswith('/') and '..' not in name.split('/'), 'unsafe archive member: ' + name)
                for role, matches in required.items():
                    if not matches(name):
                        continue
                    require(role not in found and member.isfile() and
                            (member.size > 0 or (role == RUST_EMPTY_ALLOWED and member.size == 0)),
                            'invalid or duplicate required payload: ' + name)
                    found.add(role)
                    if role in ('config', 'release'):
                        require(member.size <= 2 * 1024**2, 'oversized config or release member')
                        value = tar.extractfile(member).read().decode('utf-8')
                        if role == 'config':
                            check_config(value)
                        else:
                            require(value.strip() == krel, 'headers kernel.release mismatch')
        while proc.stdout.read(65536):
            pass
        require(proc.wait(timeout=30) == 0 and found == required.keys(),
                f'missing or unreadable payload in {path.name}: {sorted(required.keys() - found)}')
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def check_common_header(path, abi):
    krel, version, expected = bundle_spec(abi)
    name = next(name for name, (_, arch) in expected.items() if arch == "all")
    require(path.name == name, "common header archive filename mismatch")
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= MAX_DEB,
            "invalid common header archive")
    pkg, arch = expected[name]
    metadata(path, pkg, arch, version)
    payload(path, pkg, krel)


def validate_packages(directory, abi):
    krel, version, expected = bundle_spec(abi)
    require({p.name for p in directory.iterdir() if p.name.endswith('.deb')} == expected.keys(),
            'package directory is not the exact expected set')
    fields = []
    failures = []
    for name, (pkg, arch) in expected.items():
        path = directory / name
        try:
            require(stat.S_ISREG(path.lstat().st_mode), 'nonregular package: ' + name)
            f = metadata(path, pkg, arch, version)
            require(not any('linux-main-modules-' in f.get(key, '') for key in ('depends', 'pre-depends')),
                    'unresolved archive-only companion dependency: ' + name)
            payload(path, pkg, krel)
            fields.append(f)
        except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as exc:
            # Check every expected archive in one pass so a failed expensive
            # build reports all independently detected package failures.
            failures.append(f'{name}: {exc}')
    require(not failures, 'package validation failed: ' + '; '.join(failures))
    return fields


def seal(directory, abi):
    validate_packages(directory, abi)
    require(not any(os.path.lexists(directory / name) for name in MANIFEST_NAMES), 'manifest already exists')
    _, _, expected = bundle_spec(abi)
    entries = []
    for name in sorted(expected):
        with (directory / name).open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        entries.append(f'{digest}  {name}\n')
    data = ''.join(entries).encode('ascii')
    with (directory / 'SHA256SUMS').open('xb') as f:
        f.write(data)
    return hashlib.sha256(data).hexdigest()


def secure_boot(root=Path('/')):
    cmdline = (root / 'proc/cmdline').read_text().split()
    require(not any(t == 'noefi' or t.startswith('efi=') and 'noruntime' in t[4:].split(',') for t in cmdline),
            'EFI runtime visibility disabled; cannot establish Secure Boot state')
    efi = root / 'sys/firmware/efi'
    if not efi.exists():
        return 'legacy-BIOS-candidate'
    require(efi.is_dir(), 'EFI state unavailable')
    data = (efi / 'efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c').read_bytes()
    require(len(data) == 5 and data[4] == 0, 'Secure Boot enabled or state unknown; unsigned image unqualified')
    return 'UEFI-Secure-Boot-off'


def target_paths(root, krel):
    return [root / 'boot' / (prefix + krel) for prefix in ('vmlinuz-', 'initrd.img-', 'config-', 'System.map-')] + [
        root / 'lib/modules' / krel, root / 'usr/lib/modules' / krel,
        root / 'usr/src' / ('linux-headers-' + krel),
        root / 'usr/src' / ('linux-headers-' + krel.removesuffix('-generic'))]


def check_simulation(text, expected, version):
    want = {p for p, _ in expected.values()}
    actions = {'Inst': set(), 'Conf': set()}
    for line in text.splitlines():
        match = re.match(r'^(Inst|Conf|Remv|Purg)\s+(\S+)(.*)$', line)
        if not match:
            continue
        action, pkg, rest = match.groups()
        if ':' in pkg:
            pkg, arch = pkg.split(':', 1)
            require(arch == dict(expected.values()).get(pkg), 'APT selected another architecture')
        require(action in actions and pkg in want and pkg not in actions[action], 'unexpected APT action: ' + line)
        require(rest.lstrip().startswith('(' + version + ' '), 'APT selected another version: ' + line)
        actions[action].add(pkg)
    require(all(values == want for values in actions.values()), 'APT plan must install/configure exactly five packages')


def check_companion_baseline(root=Path('/')):
    """Refuse detected dependencies on omitted companions; read-only evidence."""
    mounts = (root / 'proc/self/mountinfo').read_text().splitlines()
    require(mounts, 'mountinfo is empty; storage baseline unknown')
    for line in mounts:
        before, sep, after = line.partition(' - ')
        fields = after.split()
        require(sep and len(before.split()) >= 6 and len(fields) >= 3,
                'malformed mountinfo; storage baseline unknown')
        require(fields[0] != 'zfs',
                'ZFS filesystem mounted; custom companion modules are unqualified')
    for line in (root / 'etc/fstab').read_text().splitlines():
        fields = line.split('#', 1)[0].split()
        if not fields:
            continue
        require(len(fields) >= 3, 'malformed fstab; storage baseline unknown')
        require(fields[2] != 'zfs',
                'ZFS filesystem configured; custom companion modules are unqualified')
    modules = {p.name for p in (root / 'sys/module').iterdir()}
    require(not modules.intersection(('zfs', 'v4l2loopback')),
            'omitted companion module in use; independently qualify a supported kernel')


def preflight(directory, abi):
    krel, version, expected = bundle_spec(abi)
    fields = validate_packages(directory, abi)
    print('BOOT_MODE=' + secure_boot())
    check_companion_baseline()
    require(not run(['dpkg', '--audit']).strip(), 'dpkg reports incomplete package state')
    existing = run(['dpkg-query', '-W', '-f=${binary:Package}\t${Status}\n'])
    want = {pkg for pkg, _ in expected.values()}
    require(not any(line.split('\t', 1)[0].split(':', 1)[0] in want for line in existing.splitlines()),
            'target ABI has existing package state; choose a fresh ABI, do not overwrite')
    require(not any(os.path.lexists(p) for p in target_paths(Path('/'), krel)), 'target ABI files already exist')
    current = os.uname().release
    require(current != krel and all(p.is_file() and p.stat().st_size > 0 for p in
            (Path('/boot/vmlinuz-' + current), Path('/boot/initrd.img-' + current))),
            'running kernel has no verified fallback boot files')
    size = sum(int(f['installed-size']) for f in fields) * 1024
    require(shutil.disk_usage('/boot').free >= 256 * 1024**2, 'less than 256 MiB free on /boot')
    require(shutil.disk_usage('/usr').free >= 2 * size, 'insufficient conservative package space on /usr')
    paths = [str(directory / name) for name in expected]
    result = run(['apt-get', '-s', '--no-remove', '--no-download', '--no-install-recommends',
                  'install', *paths], timeout=120)
    check_simulation(result, expected, version)
    print('PACKAGE_PREFLIGHT=PASS (simulation only; not an atomic installation)')


def verify_installed(abi):
    _, version, expected = bundle_spec(abi)
    for pkg, arch in expected.values():
        actual = run(['dpkg-query', '-W', '-f=${Status}\t${Version}\t${Architecture}', pkg]).strip()
        require(actual == f'install ok installed\t{version}\t{arch}' or
                actual == f'hold ok installed\t{version}\t{arch}', 'installed package mismatch: ' + pkg)
    require(not run(['dpkg', '--audit']).strip(), 'dpkg reports incomplete package state')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('names', 'verify', 'stage', 'seal', 'preflight', 'installed', 'check-common-header'))
    p.add_argument('--abi', default=DEFAULT_ABI)
    p.add_argument('--directory', type=Path)
    p.add_argument('--file', type=Path)
    p.add_argument('--stage', type=Path)
    p.add_argument('--manifest-sha256')
    args = p.parse_args()
    try:
        _, _, expected = bundle_spec(args.abi)
        if args.action == 'names':
            print('\n'.join(expected))
        elif args.action in ('verify', 'stage'):
            require(args.directory is not None and args.manifest_sha256 is not None, 'directory and approved manifest SHA-256 required')
            if args.action == 'verify':
                with tempfile.TemporaryDirectory(prefix='gfx1030-verify-') as tmp:
                    stage_bundle(args.directory, Path(tmp), args.abi, args.manifest_sha256)
            else:
                require(args.stage is not None, 'private stage required')
                stage_bundle(args.directory, args.stage, args.abi, args.manifest_sha256)
            print('PACKAGE_INTEGRITY=PASS')
        elif args.action == 'seal':
            require(args.directory is not None, 'directory required')
            print('MANIFEST_SHA256=' + seal(args.directory, args.abi))
        elif args.action == 'preflight':
            require(os.geteuid() == 0 and args.directory is not None, 'root and private staged directory required')
            preflight(args.directory, args.abi)
        elif args.action == 'check-common-header':
            require(args.file is not None, 'common header archive required')
            check_common_header(args.file, args.abi)
            print('COMMON_HEADER_PACKAGE=PASS')
        elif args.action == 'installed':
            verify_installed(args.abi)
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        p.exit(1, f'PACKAGE_INTEGRITY=FAIL: {exc}\n')


if __name__ == '__main__':
    main()
