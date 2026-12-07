#!/usr/bin/env python3
"""Read-only, explicit-inventory kernel/GPU diagnostics; never certify peer DMA."""
import argparse
from dataclasses import dataclass
import gzip
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
import stat

BDF = re.compile(r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]')
PCI_ID = re.compile(r'(?:[0-9a-f]{4}:){3}[0-9a-f]{4}')
RELEASE = re.compile(r'7\.0\.0-(4[0-9]{3})-generic')
PREF64 = 0x00102200  # MEM | PREFETCH | MEM_64
BAD_FLAGS = 0x30000000  # DISABLED | UNSET
U64 = (1 << 64) - 1
HERE = Path(__file__).resolve().parent


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(path):
    return path.read_text().strip()


def number(path, base=10, maximum=U64):
    value = int(read(path), base)
    require(0 <= value <= maximum, 'out-of-range numeric evidence: ' + str(path))
    return value


def optional(path):
    # Missing is distinct from an unreadable or broken attribute.
    return os.path.lexists(path)


@dataclass
class GPU:
    bdf: str
    pci_id: str
    driver: str
    vf: bool
    ancestry: tuple
    bars: tuple = ()
    vram: int = 0
    visible: int = 0
    hive: int = 0
    node: int = 0
    physical: int = -1
    members: tuple = ()
    hive_path: str = ''

    @property
    def mpx(self):
        return (not self.vf and self.pci_id.split(':')[1] in ('73ab', '73a2')
                and self.pci_id.split(':')[2] == '106b')


def parse_bars(text):
    """Only standard assigned endpoint memory BARs, not ROM or bridge windows."""
    lines = text.splitlines()
    require(len(lines) >= 6, 'incomplete PCI resource evidence')
    bars = []
    for index, line in enumerate(lines[:6]):
        fields = line.split()
        require(len(fields) == 3, 'malformed PCI resource row')
        start, end, flags = (int(x, 16) for x in fields)
        require(all(0 <= x <= U64 for x in (start, end, flags)), 'resource value out of range')
        if flags & PREF64 != PREF64 or flags & 0x1f00 != 0x200 or flags & BAD_FLAGS:
            continue
        require(start > 0 and end >= start and index < 5, 'invalid assigned 64-bit BAR')
        size = end - start + 1
        require(size & (size - 1) == 0 and start % size == 0,
                'misaligned or non-power-of-two assigned BAR')
        bars.append((index, start, end))
    require(all(b[0] != a[0]+1 for a, b in itertools.pairwise(bars)),
            'overlapping 64-bit BAR register indices')
    return tuple(bars)


def identity(path):
    return ':'.join(f'{number(path / k, 16, 0xffff):04x}' for k in
                    ('vendor', 'device', 'subsystem_vendor', 'subsystem_device'))


def inventory(root):
    bus = root / 'sys/bus/pci/devices'
    result = {}
    for p in sorted(bus.iterdir()):
        require(BDF.fullmatch(p.name), 'invalid PCI directory identity')
        if number(p / 'vendor', 16, 0xffff) != 0x1002 or number(p / 'class', 16, 0xffffff) >> 16 != 3:
            continue
        real = p.resolve(strict=True)
        require(real.name == p.name and real.is_relative_to((root / 'sys/devices').resolve()),
                'PCI path does not identify expected device')
        driver = (p / 'driver').resolve(strict=True).name if optional(p / 'driver') else ''
        d = GPU(p.name, identity(p), driver, optional(p / 'physfn'),
                tuple(x for x in real.parts if BDF.fullmatch(x) or re.fullmatch(r'pci[0-9a-f]{4}:[0-9a-f]{2}', x)))
        if driver == 'amdgpu':
            d.bars = parse_bars(read(p / 'resource'))
            # PCI_COMMAND_MEMORY must be enabled, independently of resource flags.
            with (p / 'config').open('rb') as stream:
                header = stream.read(6)
            require(len(header) == 6 and int.from_bytes(header[:2], 'little') == 0x1002
                    and int.from_bytes(header[2:4], 'little') == int(d.pci_id.split(':')[1], 16)
                    and int.from_bytes(header[4:6], 'little') & 2,
                    'unreadable PCI header, identity mismatch or memory decode disabled: ' + p.name)
            d.vram = number(p / 'mem_info_vram_total')
            d.visible = number(p / 'mem_info_vis_vram_total')
            require(0 < d.visible <= d.vram, 'invalid VRAM evidence: ' + p.name)
            hive = p / 'xgmi_hive_info'
            attrs = (hive, p / 'xgmi_device_id', p / 'xgmi_physical_id')
            if any(optional(a) for a in attrs):
                require(all(optional(a) for a in attrs), 'partial XGMI evidence: ' + p.name)
                d.hive = number(hive / 'xgmi_hive_id')
                d.node = number(p / 'xgmi_device_id')
                d.physical = number(p / 'xgmi_physical_id')
                d.hive_path = str(hive.resolve(strict=True))
                require(d.hive and d.node, 'zero XGMI identity: ' + p.name)
                members = []
                for n in sorted(hive.iterdir()):
                    if re.fullmatch(r'node[0-9]+', n.name):
                        dest = n.resolve(strict=True)
                        require(BDF.fullmatch(dest.name) and dest == (bus / dest.name).resolve(strict=True)
                                and number(n / 'xgmi_device_id') > 0, 'invalid hive member link')
                        members.append(dest.name)
                require(len(set(members)) == len(members) and p.name in members,
                        'duplicate or missing self hive membership')
                d.members = tuple(sorted(members))
        result[d.bdf] = d
    return result


def properties(text):
    result = {}
    for line in text.splitlines():
        fields = line.split()
        require(len(fields) == 2 and fields[0] not in result, 'malformed or duplicate KFD property')
        result[fields[0]] = fields[1]
    return result


def kfd_inventory(root, devices):
    base = root / 'sys/devices/virtual/kfd/kfd/topology/nodes'
    nodes, ids = {}, set()
    for p in sorted(base.iterdir()):
        if not p.name.isdecimal():
            continue
        gpu_id = number(p / 'gpu_id', maximum=0xffffffff)
        if not gpu_id:  # CPU node
            continue
        props = properties(read(p / 'properties'))
        keys = ('domain', 'location_id', 'vendor_id', 'device_id', 'drm_render_minor', 'hive_id', 'gfx_target_version')
        require(all(k in props for k in keys), 'missing KFD identity property')
        domain, location, vendor, device, minor, hive, gfx = (int(props[k]) for k in keys)
        require(0 <= domain <= 0xffff and 0 <= location <= 0xffff and 128 <= minor <= 0xffff and 0 <= hive <= U64 and 0 < gfx <= 0xffffffff,
                'invalid KFD domain/location/render identity')
        bdf = f'{domain:04x}:{location >> 8:02x}:{location >> 3 & 31:02x}.{location & 7}'
        render = root / 'sys/class/drm' / f'renderD{minor}' / 'device'
        require(bdf in devices and render.resolve(strict=True) ==
                (root / 'sys/bus/pci/devices' / bdf).resolve(strict=True),
                'KFD node does not map to an AMD display GPU: ' + bdf)
        d = devices[bdf]
        require(vendor == 0x1002 and device == int(d.pci_id.split(':')[1], 16)
                and gpu_id not in ids and bdf not in nodes and (not d.hive or hive == d.hive),
                'duplicate or inconsistent KFD GPU/hive identity: ' + bdf)
        nodes[bdf] = {'node': int(p.name), 'gpu_id': gpu_id, 'render_minor': minor,
                      'reported_kfd_hive_id': hive, 'gfx_target_version': gfx}
        ids.add(gpu_id)
    return nodes


def load_expected(path):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            require(k not in result, 'duplicate expectation field: ' + k)
            result[k] = v
        return result
    st = path.stat()
    require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= 65536,
            'expectation must be a bounded regular file')
    data = json.loads(path.read_text(), object_pairs_hook=unique)
    require(isinstance(data, dict) and set(data) == {'schema', 'release', 'gpus', 'hives'}
            and type(data['schema']) is int and data['schema'] == 1, 'invalid expectation schema')
    match = RELEASE.fullmatch(data['release']) if isinstance(data['release'], str) else None
    require(match and int(match[1]) >= 4345, 'expect exact development kernel release')
    require(isinstance(data['gpus'], dict) and 1 <= len(data['gpus']) <= 64, 'expected GPU inventory required')
    for bdf, gpu in data['gpus'].items():
        require(BDF.fullmatch(bdf) and isinstance(gpu, dict) and
                set(gpu) == {'pci_id', 'min_bar_bytes', 'min_vram_bytes', 'min_visible_vram_bytes', 'gfx_target_version'} and isinstance(gpu['pci_id'], str)
                and PCI_ID.fullmatch(gpu['pci_id']) and gpu['pci_id'].startswith('1002:')
                and all(type(gpu[k]) is int and 0 < gpu[k] <= U64 for k in
                        ('min_bar_bytes', 'min_vram_bytes', 'min_visible_vram_bytes'))
                and gpu['min_visible_vram_bytes'] <= gpu['min_vram_bytes']
                and type(gpu['gfx_target_version']) is int and 0 < gpu['gfx_target_version'] <= 0xffffffff,
                'invalid expected GPU identity, BAR or VRAM requirement')
    require(isinstance(data['hives'], list), 'expected hives must be a list')
    seen = set()
    for group in data['hives']:
        require(isinstance(group, list) and 2 <= len(group) <= 4 and
                all(isinstance(x, str) and x in data['gpus'] for x in group)
                and len(set(group)) == len(group) and not seen.intersection(group), 'invalid expected hive group')
        seen.update(group)
    return data


def check_inventory(devices, nodes, expected):
    require(set(devices) == set(expected['gpus']), 'visible AMD display inventory differs from expectation')
    require(set(nodes) == set(devices), 'KFD GPU inventory differs from PCI inventory')
    ranges = []
    for bdf, d in devices.items():
        e = expected['gpus'][bdf]
        require(d.pci_id == e['pci_id'] and d.driver == 'amdgpu' and not d.vf,
                'GPU identity, driver or VF mismatch: ' + bdf)
        require(nodes[bdf]['gfx_target_version'] == e['gfx_target_version'],
                'KFD target architecture differs from expectation: ' + bdf)
        require(d.bars and max(end-start+1 for _, start, end in d.bars) >= e['min_bar_bytes'],
                'assigned BAR smaller than expectation: ' + bdf)
        require(d.vram >= e['min_vram_bytes'] and d.visible >= e['min_visible_vram_bytes'],
                'total or CPU-visible VRAM smaller than expectation: ' + bdf)
        ranges.extend((start, end, bdf, index) for index, start, end in d.bars)
    for a, b in itertools.pairwise(sorted(ranges)):
        require(a[1] < b[0], 'overlapping assigned GPU BAR ranges')
    groups = {}
    for d in devices.values():
        if d.hive:
            require(d.mpx and nodes[d.bdf]['gfx_target_version'] == 100300,
                    'non-MPX/gfx1030 hive outside project verification scope: ' + d.bdf)
            groups.setdefault(d.hive, []).append(d)
    observed = set()
    for members in groups.values():
        names = tuple(sorted(d.bdf for d in members))
        require(2 <= len(names) <= 4 and len({d.hive_path for d in members}) == 1
                and len({d.node for d in members}) == len(names)
                and set(d.physical for d in members) == set(range(len(names)))
                and all(d.members == names for d in members),
                'incomplete or inconsistent live hive membership: ' + ','.join(names))
        observed.add(names)
    require(observed == {tuple(sorted(g)) for g in expected['hives']},
            'live hive partition differs from expectation')


def pair_evidence(a, b):
    if a.hive and a.hive == b.hive and a.hive_path == b.hive_path and b.bdf in a.members and a.bdf in b.members:
        return 'reported-shared-hive'
    # Common prefix, not matching later components.
    common = list(itertools.takewhile(lambda pair: pair[0] == pair[1], zip(a.ancestry, b.ancestry)))
    if not common:
        return 'different-pci-roots'
    return 'shared-pci-ancestor:' + common[-1][0]


FAULT = re.compile(r'PSP load kdb failed|XGMI: (?:invalid|rejecting|Failed to add)|'
                   r'amdgpu.*(?:GPU reset|ring .*timeout|failed to initialize|fatal|probe.*failed|page fault)|'
                   r'(?:DMAR|AMD-Vi|IOMMU).*(?:fault|IO_PAGE_FAULT)|'
                   r'BAR [0-5]:.*(?:failed to assign|can.t assign|no space)|'
                   r'bridge window.*(?:failed to assign|can.t assign|no space)', re.I)


def log_evidence(log, devices):
    faults = [line for line in log.splitlines() if FAULT.search(line)]
    covered = all(any(d.bdf in line and 'amdgpu' in line.lower() for line in log.splitlines())
                  for d in devices.values())
    return faults, bool(devices) and covered


GEOMETRY = re.compile(r'\b([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])\b.*?'
                      r'XGMI: node ([0-9]+) of ([0-9]+)-node hive detected')


def check_geometry(log, devices):
    evidence = {}
    for bdf, physical, count in GEOMETRY.findall(log):
        evidence.setdefault(bdf, set()).add((int(physical), int(count)))
    missing = []
    for d in devices.values():
        observed = evidence.get(d.bdf, set())
        if d.hive:
            if not observed:
                missing.append(d.bdf)
            else:
                require(observed == {(d.physical, len(d.members))},
                        'reported fabric geometry differs from registered hive: ' + d.bdf)
        else:
            require(not observed, 'fabric discovery without current registered hive: ' + d.bdf)
    return missing


def run(args, timeout=90):
    return subprocess.run(args, check=True, text=True, capture_output=True, timeout=timeout,
                          env={**os.environ, 'LC_ALL': 'C'}).stdout


def verify_running_version(root, version):
    signature = read(root / 'proc/version_signature').split()
    require(len(signature) == 3 and signature[0] == 'Ubuntu' and
            signature[1] == version + '-generic' and
            re.fullmatch(r'7\.0(?:\.\d+)?(?:[-.][A-Za-z0-9.+-]+)?', signature[2]),
            'running Ubuntu version signature does not match expected package version')
    return ' '.join(signature)


def verify_config(root, release):
    from iommu_policy import check_config
    boot = read(root / 'boot' / ('config-' + release))
    check_config(boot)
    signatures = re.findall(r'^CONFIG_VERSION_SIGNATURE=(.*)$', boot, re.M)
    require(len(signatures) == 1 and json.loads(signatures[0]) ==
            read(root / 'proc/version_signature'), 'running and configured version signatures differ')
    entries = re.findall(r'^CONFIG_(\w+)=', boot, re.M)
    require(len(set(entries)) == len(entries), 'duplicate config symbol')
    live = root / 'proc/config.gz'
    if optional(live):
        with gzip.open(live, 'rt') as stream:
            actual = stream.read()
        check_config(actual)
        def settings(s):
            return sorted(l for l in s.splitlines() if l.startswith(('CONFIG_', '# CONFIG_')))
        require(settings(boot) == settings(actual), 'installed and live kernel configs differ')
    for key in ('CONFIG_HSA_AMD', 'CONFIG_HSA_AMD_SVM', 'CONFIG_HSA_AMD_P2P',
                'CONFIG_PCI_P2PDMA', 'CONFIG_DEVICE_PRIVATE', 'CONFIG_ZONE_DEVICE'):
        require(re.search(r'^' + key + r'=y$', boot, re.M), 'missing config symbol: ' + key)
    require(re.search(r'^CONFIG_DRM_AMDGPU=m$', boot, re.M), 'expected packaged AMDGPU module')
    return 'installed config matches live config' if optional(live) else 'installed config only; live config not exposed'


class Report:
    def __init__(self):
        self.fail = self.missing = 0

    def emit(self, status, label, value):
        self.fail += status == 'FAIL'
        self.missing += status == 'INCOMPLETE'
        print(f'[{status}] {label}: {value}')

    def check(self, label, func):
        try:
            result = func()
        except (FileNotFoundError, PermissionError, subprocess.SubprocessError) as exc:
            self.emit('INCOMPLETE', label, exc)
            return False
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.emit('FAIL', label, exc)
            return False
        self.emit('PASS', label, result if result is not None else 'evidence matches')
        return True

    def finish(self, p2p=False):
        result = 'FAIL' if self.fail else 'INCOMPLETE' if self.missing else 'PASS'
        print('VERIFICATION=' + result)
        if p2p:
            print('P2P=' + ('FAIL' if self.fail else 'NOT_TESTED'))
        return 1 if self.fail else 2 if self.missing or p2p else 0


def main(argv=None, root=Path('/')):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expect', type=Path)
    parser.add_argument('--acs-plan', type=Path, default=os.environ.get('ACS_PLAN'))
    parser.add_argument('--p2p', action='store_true')
    parser.add_argument('--strict', action='store_true', help='compatibility no-op; failures always nonzero')
    args = parser.parse_args(argv)
    report = Report()
    release = os.uname().release
    print('KERNEL=' + release)
    print('SCOPE=kernel/hardware metadata only; no numerical peer transfer or DMA isolation test')
    if os.geteuid() != 0:
        report.emit('INCOMPLETE', 'privilege', 'root required for full PCI and log evidence')
        return report.finish(args.p2p)
    if any(k in os.environ for k in ('MIN_BAR_GIB', 'HIVE_MIN_NODES', 'REQUIRE_BAR')):
        report.emit('INCOMPLETE', 'legacy expectations', 'use an explicit --expect JSON; old global overrides retired')
    expected = None
    if args.expect:
        def expectation():
            nonlocal expected
            candidate = load_expected(args.expect)
            require(release == candidate['release'], 'running release differs from expected release')
            expected = candidate
        report.check('expected release/inventory', expectation)
    else:
        report.emit('INCOMPLETE', 'expected inventory', 'no --expect file; discovery only')
    match = RELEASE.fullmatch(release)
    if match and int(match[1]) >= 4345:
        def package():
            from package_integrity import verify_installed, bundle_spec
            verify_installed(match[1])
            _, version, _ = bundle_spec(match[1])
            return verify_running_version(root, version)
        report.check('running version signature and installed metadata (not binary attestation)', package)
        report.check('kernel config', lambda: verify_config(root, release))
        def module():
            vermagic = run(['modinfo', '-k', release, '-F', 'vermagic', 'amdgpu']).split()
            require(vermagic and vermagic[0] == release, 'AMDGPU vermagic mismatch')
            loaded = read(root / 'sys/module/amdgpu/srcversion')
            require(loaded and loaded == run(['modinfo', '-k', release, '-F', 'srcversion', 'amdgpu']).strip(),
                    'loaded AMDGPU srcversion mismatch')
        report.check('AMDGPU module metadata', module)
    else:
        report.emit('FAIL', 'kernel release', 'not a supported development ABI')
    for label, script, option in (('legacy audit', 'legacy_policy.py', '--check-clean'),
                                  ('IOMMU audit', 'iommu_policy.py', '--report')):
        # Nonzero is a policy refusal, not a silently missing check.
        try:
            output = run(['/usr/bin/python3', str(HERE / script), option]).strip()
            print(output)
            if label == 'IOMMU audit' and (not re.search(r'^IOMMU_PROFILE=(?:native-candidate|guest) ', output, re.M)
                                          or 'T2_NVME=NOT_VISIBLE' in output):
                report.emit('INCOMPLETE', label, 'platform or expected storage evidence unavailable')
            else:
                report.emit('PASS', label, 'audit returned success; not isolation proof')
        except subprocess.CalledProcessError as exc:
            report.emit('FAIL', label, exc.stderr or exc.stdout or str(exc))
        except (OSError, subprocess.SubprocessError) as exc:
            report.emit('INCOMPLETE', label, exc)
    def acs():
        cmdline = read(root / 'proc/cmdline')
        if re.search(r'disable[-_]acs[-_]redir|config[-_]acs|pcie[-_]acs[-_]override|acs[-_]override', cmdline):
            require(args.acs_plan is not None, 'active ACS option requires approved trial plan')
            try:
                print(run(['bash', str(HERE / 'configure-gpu-p2p.sh'), '--verify-plan', str(args.acs_plan)]))
            except subprocess.CalledProcessError as exc:
                raise ValueError('ACS plan rejected: ' + (exc.stderr or exc.stdout or str(exc))) from exc
            return 'plan verified; not isolation proof'
        return 'no explicit override detected; actual routing untested'
    report.check('ACS option/plan', acs)
    def experimental():
        from iommu_policy import LOCAL, normalize
        active = LOCAL.search(normalize(read(root / 'proc/cmdline')))
        power = root / 'sys/module/amdgpu/parameters/v620_min_powercap_120w'
        if active or (optional(power) and read(power) != '0'):
            raise FileNotFoundError('experimental boot or power option requires separate qualification')
        return 'no known local experimental P2PDMA/power option detected'
    report.check('experimental policy', experimental)
    devices, nodes = {}, {}
    def collect():
        devices.update(inventory(root))
        require(devices, 'no AMD display GPUs found')
        for d in devices.values():
            print('GPU=' + json.dumps(vars(d), sort_keys=True))
    if report.check('PCI/VRAM discovery', collect):
        def kfd():
            nodes.update(kfd_inventory(root, devices))
            require(nodes and set(nodes) == set(devices), 'KFD GPU inventory differs from PCI')
            print('KFD=' + json.dumps(nodes, sort_keys=True))
        kfd_ok = report.check('KFD identity mapping', kfd)
        if expected and kfd_ok:
            report.check('exact GPU/BAR/hive expectations', lambda: check_inventory(devices, nodes, expected))
        if args.p2p and len(devices) < 2:
            report.emit('INCOMPLETE', 'peer pairs', 'at least two GPUs required for peer testing')
        for a, b in itertools.combinations(devices.values(), 2):
            print(f'PAIR={a.bdf},{b.bdf} topology={pair_evidence(a,b)} transfer=NOT_TESTED')
        try:
            log = run(['dmesg', '--color=never'])
            faults, covered = log_evidence(log, devices)
            if faults:
                for line in faults:
                    print('KERNEL_FAULT=' + line)
                report.emit('FAIL', 'kernel log', 'known fault patterns detected')
            elif not covered:
                report.emit('INCOMPLETE', 'kernel log', 'missing per-GPU AMDGPU log evidence')
            else:
                report.emit('PASS', 'kernel log', 'no known patterns in readable retained log; not proof of absence')
            def geometry():
                missing = check_geometry(log, devices)
                if missing:
                    raise FileNotFoundError('missing per-member fabric geometry: ' + ','.join(missing))
                return 'consistent with live membership; not a transfer test'
            report.check('fabric geometry corroboration', geometry)
        except (OSError, subprocess.SubprocessError) as exc:
            report.emit('INCOMPLETE', 'kernel log', exc)
        # Detect common enumeration/ownership changes during sampling.
        report.check('inventory stability', lambda: require(inventory(root) == devices,
                                                            'PCI/GPU evidence changed during verification'))
        if kfd_ok:
            report.check('KFD stability', lambda: require(kfd_inventory(root, devices) == nodes,
                                                        'KFD evidence changed during verification'))
    print('NUMERICAL_P2P=NOT_TESTED')
    return report.finish(args.p2p)


if __name__ == '__main__':
    raise SystemExit(main())
