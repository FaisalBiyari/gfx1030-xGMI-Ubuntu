#!/usr/bin/env python3
"""MacPro2019LocalAI/FaisalBiyari: conservative GPU-only ACS discovery.

Data only: emits a TSV of bridge BDF/vendor/device and a human-readable report.
A matching PCI class 0x03 device is a GPU, regardless of GPU vendor or model.
A bridge is eligible only in a subtree containing >=2 same-vendor GPUs,
without unrelated endpoint functions, active VFs or VFIO ownership.
Unrelated Thunderbolt, NIC and storage branches are deliberately excluded.

ACS steering enables *possible* P2P; it does not prove peer accessibility,
correct transfers, or cache coherency. PCI bus numbering may change on boot:
post-boot verification must recheck every BDF and its vendor/device identity.
"""
from __future__ import annotations
import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys

BDF = re.compile(r'^[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]$')

@dataclass(frozen=True)
class Device:
    bdf: str
    path: Path
    vendor: str
    device: str
    cls: int
    driver: str
    vfs: int

    @property
    def is_gpu(self):
        return self.cls >> 16 == 0x03

    @property
    def is_bridge(self):
        return self.cls >> 8 == 0x0604

    @property
    def audio(self):
        return self.cls >> 8 == 0x0403


def read_hex(path):
    return int(path.read_text().strip(), 16)


def inventory(sys_root):
    items = []
    for entry in sorted(sys_root.iterdir()):
        if not BDF.fullmatch(entry.name):
            continue
        real = entry.resolve(strict=True)
        driver_link = entry / 'driver'
        driver = driver_link.resolve().name if driver_link.is_symlink() else 'none'
        vf_path = entry / 'sriov_numvfs'
        vfs = int(vf_path.read_text().strip()) if vf_path.exists() else 0
        items.append(Device(entry.name.lower(), real,
                            f'{read_hex(entry / "vendor"):04x}',
                            f'{read_hex(entry / "device"):04x}',
                            read_hex(entry / 'class'), driver, vfs))
    if not items:
        raise ValueError('No readable PCI sysfs devices')
    return items


def under(dev, bridge):
    return bridge.path == dev.path or bridge.path in dev.path.parents


def clean_gpu_subtree(bridge, devices, gpus):
    children = [d for d in devices if under(d, bridge)]
    group = [g for g in gpus if under(g, bridge)]
    if len(group) < 2:
        return False, group, 'less than two GPUs'
    vendors = {g.vendor for g in group}
    if len(vendors) != 1:
        return False, group, 'mixed GPU vendors'
    for d in children:
        if d.vfs > 0 or d.driver == 'vfio-pci':
            return False, group, 'active SR-IOV/VFIO device'
        if d.is_bridge or d.is_gpu:
            continue
        # Ordinary HDMI/DP audio function belonging to the same GPU slot.
        same_slot = any(g.bdf.rsplit('.', 1)[0] == d.bdf.rsplit('.', 1)[0]
                        and g.vendor == d.vendor for g in group)
        if d.audio and same_slot:
            continue
        return False, group, 'unrelated endpoint ' + d.bdf
    return True, group, ''


def acs_capability(bdf, lspci):
    p = subprocess.run([lspci, '-vv', '-s', bdf], capture_output=True,
                       text=True, timeout=15)
    if p.returncode:
        raise RuntimeError(f'lspci failed for {bdf}: {p.stderr.strip()}')
    cap = bool(re.search(r'^\s*ACSCap:', p.stdout, re.M))
    ctl = re.search(r'^\s*ACSCtl:\s*(.+)$', p.stdout, re.M)
    if cap and not ctl:
        raise RuntimeError(f'ACS capability/control inconsistent at {bdf}')
    return cap, (ctl.group(1) if ctl else '')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sys_root', type=Path)
    ap.add_argument('targets', type=Path)
    ap.add_argument('report', type=Path)
    ap.add_argument('--lspci', default='/usr/bin/lspci')
    args = ap.parse_args()
    devices = inventory(args.sys_root)
    gpus = [d for d in devices if d.is_gpu]
    bridges = [d for d in devices if d.is_bridge]
    if not gpus:
        raise ValueError('No PCI display/3D GPUs detected')
    lines = ['MacPro2019LocalAI / FaisalBiyari - dynamic ACS topology',
             'GPU inventory (vendor IDs, no model assumptions):']
    for gpu in gpus:
        lines.append(f'  GPU {gpu.bdf} {gpu.vendor}:{gpu.device} driver={gpu.driver}')
    candidates = {}
    rejected = []
    for bridge in bridges:
        suitable, group, reason = clean_gpu_subtree(bridge, devices, gpus)
        if suitable:
            candidates[bridge.bdf] = (bridge, group)
        elif len(group) >= 2:
            rejected.append(f'{bridge.bdf} ({len(group)} GPUs): {reason}')
    # Keep maximal *GPU-only* subtrees. Ancestors containing Thunderbolt, NIC,
    # unrelated functions, or a different GPU vendor are never eligible.
    maximal = []
    for bridge, group in candidates.values():
        if not any(other.path in bridge.path.parents
                   for other, _ in candidates.values()):
            maximal.append((bridge, group))
    targets = {}
    for root, group in sorted(maximal, key=lambda x: x[0].bdf):
        group_names = ','.join(sorted(g.bdf for g in group))
        lines.append(f'GPU-ONLY-GROUP {root.bdf}: {len(group)} GPUs [{group_names}]')
        for child in bridges:
            if not under(child, root):
                continue
            if not any(under(g, child) for g in group):
                continue
            cap, ctl = acs_capability(child.bdf, args.lspci)
            if not cap:
                continue
            if child.bdf in targets and targets[child.bdf] != child:
                raise RuntimeError('Conflicting bridge identity ' + child.bdf)
            targets[child.bdf] = child
            lines.append(f'  ACS-BRIDGE {child.bdf} {child.vendor}:{child.device} {ctl}')
    for item in sorted(set(rejected)):
        lines.append('EXCLUDED-SHARED-BRANCH ' + item)
    with args.targets.open('w') as out:
        for child in sorted(targets.values(), key=lambda d: d.bdf):
            out.write(f'{child.bdf}\t{child.vendor}\t{child.device}\n')
    lines.append('ACS_MODE=' + ('SELECTED' if targets else 'NONE'))
    lines.append(f'ACS_TARGET_COUNT={len(targets)}')
    lines.append('P2P_CORRECTNESS=NOT_TESTED')
    lines.append('SECURITY=ACS REDIRECTION LOWERS PCIe ISOLATION ON SELECTED BRIDGES')
    args.report.write_text('\n'.join(lines) + '\n')
    print(f'GPU_COUNT={len(gpus)}')
    print(f'GPU_ONLY_GROUPS={len(maximal)}')
    print(f'ACS_TARGET_COUNT={len(targets)}')
    print('ACS_MODE=' + ('SELECTED' if targets else 'NONE'))

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print('ACS_DISCOVERY=FAIL: ' + str(exc), file=sys.stderr)
        sys.exit(1)
