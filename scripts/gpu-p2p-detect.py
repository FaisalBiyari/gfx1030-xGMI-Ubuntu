#!/usr/bin/env python3
"""Read-only native GPU ACS planning. Never write PCI, GRUB or driver state."""
import argparse
from dataclasses import dataclass, asdict
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

from iommu_policy import check_options as check_iommu_options, audit_loaded_modules, audit_boot_sources
from legacy_policy import require_clean as require_legacy_clean

BDF = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]$")
REDIR = ("ReqRedir", "CmpltRedir", "EgressCtrl")
ACS_BITS = ("SrcValid", "TransBlk", *REDIR, "UpstreamFwd", "DirectTrans")
LEGACY = Path("/etc/default/grub.d/gfx1030-xgmi-p2p.cfg")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return path.read_text().strip()


def hexfield(path, maximum=0xffff):
    n = int(read(path), 16)
    require(0 <= n <= maximum, f"invalid PCI field: {path}")
    return n


@dataclass(frozen=True)
class Device:
    bdf: str
    ancestry: tuple
    vendor: int
    device: int
    subvendor: int
    subdevice: int
    revision: int
    external: bool
    cls: int
    driver: str
    override: str
    vf: bool
    vfs: int
    group: tuple
    group_type: str

    @property
    def bridge(self):
        return self.cls >> 8 == 0x0604

    @property
    def gpu(self):
        return self.cls >> 16 == 3

    @property
    def qualified_gpu(self):
        return self.gpu and self.vendor == 0x1002 and (
            (self.device == 0x73a1 and self.subvendor == 0x1002 and self.subdevice == 0x0e34)
            or (self.device in (0x73ab, 0x73a2) and self.subvendor == 0x106b)
        )

    @property
    def selector(self):
        # Match the physical function path rather than a reusable leaf BDF.
        return "/".join((self.ancestry[0], *(a.rsplit(":", 1)[1] for a in self.ancestry[1:])))


def inventory(root):
    devices = {}
    for p in sorted(root.iterdir()):
        require(BDF.fullmatch(p.name), f"unexpected PCI entry: {p.name}")
        real = p.resolve(strict=True)
        if root == Path("/sys/bus/pci/devices"):
            require(real.is_relative_to(Path("/sys/devices")), f"unexpected PCI path: {p.name}")
        ancestry = tuple(a for a in real.parts if BDF.fullmatch(a))
        require(ancestry and ancestry[-1] == p.name and len(set(ancestry)) == len(ancestry),
                f"invalid physical path for {p.name}")
        driver = (p / "driver").resolve(strict=True).name if (p / "driver").is_symlink() else ""
        override = read(p / "driver_override")
        if override == "(null)":
            override = ""
        vf = (p / "physfn").is_symlink()
        vfs_file = p / "sriov_numvfs"
        vfs = int(read(vfs_file)) if vfs_file.exists() else 0
        require(vfs >= 0, f"invalid VF count: {p.name}")
        vfs = max(vfs, len(list(p.glob("virtfn*"))))
        external = any(read(p / name) != '0' for name in ('external_facing', 'untrusted')
                       if (p / name).exists())
        group = ()
        group_type = ""
        if (p / "iommu_group").is_symlink():
            group_path = (p / "iommu_group").resolve(strict=True)
            group_dir = group_path / "devices"
            if (group_path / "type").exists():
                group_type = read(group_path / "type")
            members = sorted(group_dir.iterdir())
            require(all(BDF.fullmatch(m.name) and m.resolve(strict=True) == (root / m.name).resolve(strict=True)
                        for m in members), f"inconsistent IOMMU group at {p.name}")
            group = tuple(m.name for m in members)
            require(p.name in group, f"missing self in IOMMU group: {p.name}")
        devices[p.name] = Device(p.name, ancestry, hexfield(p / "vendor"), hexfield(p / "device"),
                                 hexfield(p / "subsystem_vendor"), hexfield(p / "subsystem_device"),
                                 hexfield(p / "revision", 0xff), external,
                                 hexfield(p / "class", 0xffffff), driver, override, vf, vfs, group, group_type)
    require(devices, "no PCI devices detected")
    for d in devices.values():
        require(all(a in devices and devices[a].bridge for a in d.ancestry[:-1]),
                f"incomplete bridge ancestry: {d.bdf}")
        require(all(a in devices and devices[a].group == d.group and devices[a].group_type == d.group_type
                    for a in d.group),
                f"inconsistent IOMMU membership: {d.bdf}")
    return devices


def native_check():
    require(os.geteuid() == 0, "root required for complete read-only PCI evidence")
    require(platform.machine() == "x86_64", "only native x86_64 qualified")
    for option in ("--vm", "--container"):
        result = subprocess.run(["/usr/bin/systemd-detect-virt", option],
                                capture_output=True, text=True, timeout=5)
        require(result.returncode == 1 and result.stdout.strip() == "none" and not result.stderr.strip(),
                f"virtualization detected or uncertain: {option}")
    require(not Path("/sys/hypervisor/type").exists(), "hypervisor interface present")
    flags = re.findall(r"^flags\s*:\s*(.+)$", read(Path("/proc/cpuinfo")), re.M)
    require(flags and all("hypervisor" not in f.split() for f in flags), "hypervisor flag or missing CPU flags")


def has_acs_option(text):
    return bool(re.search(r"disable[-_]acs[-_]redir|config[-_]acs|pcie[-_]acs[-_]override|acs[-_]override", text))


def check_cmdline(cmdline, expected=None):
    """Allow only the exact standalone planned ACS token; reject known bypasses."""
    check_iommu_options(cmdline)
    found = []
    for token in cmdline.split():
        if has_acs_option(token):
            require(expected is not None and token == expected,
                    "unexpected or malformed ACS override")
            found.append(token)
        # Do not accept ambiguous quoting or aliases for security-sensitive options.
        normalized = token.replace('"', '').replace("'", '').replace('-', '_')
        key, _, value = normalized.partition('=')
        require(not (key.startswith(("vfio", "pcie_acs_override")) or
                     (key in ("rd.driver.pre", "rd.driver.blacklist", "modprobe.blacklist") and
                      ("vfio" in value or "amdgpu" in value)) or
                     (key == "iommu.passthrough" and value not in ("0", "false", "n", "no")) or
                     (key in ("intel_iommu", "amd_iommu") and "off" in value.split(','))),
                f"conflicting ownership/isolation option: {token}")
        if key == "iommu":
            require(not set(value.split(",")) & {"off", "soft", "pt"},
                    f"unqualified IOMMU policy: {token}")
    require(found == ([expected] if expected else []), "missing or duplicate ACS override")


@lru_cache(maxsize=None)
def read_config(bdf):
    result = subprocess.run(["/usr/bin/lspci", "-Dnnvv", "-s", bdf],
                            capture_output=True, text=True, timeout=15, env={"LC_ALL": "C"})
    require(result.returncode == 0 and result.stdout.startswith(bdf + " ")
            and not result.stderr and "<access denied>" not in result.stdout.lower()
            and "<unreadable>" not in result.stdout.lower()
            and "<unknown>" not in result.stdout.lower(), f"unreadable PCI config: {bdf}")
    return result.stdout


def acs_registers(d, config):
    s = config(d.bdf)
    types = re.findall(r"^\s*Capabilities:.*\bExpress \(v\d+\) ([^\n]+)$", s, re.M)
    allowed = ("Root Port", "Upstream Port", "Downstream Port") if d.bridge else ("Endpoint",)
    require(len(types) == 1 and types[0].startswith(allowed),
            f"unsupported or unreadable PCIe type: {d.bdf}")
    require(not re.search(r"\b(?:HotPlug|Surprise)\+", s), f"hotplug/surprise-capable device: {d.bdf}")
    cap = re.findall(r"^\s*ACSCap:\s*(.+)$", s, re.M)
    ctl = re.findall(r"^\s*ACSCtl:\s*(.+)$", s, re.M)
    if not cap and not ctl:
        require("Access Control Services" not in s, f"unreadable ACS fields: {d.bdf}")
        return {"cap": [], "ctl": []}
    require(len(cap) == len(ctl) == 1, f"missing or ambiguous ACS fields: {d.bdf}")
    supported, enabled = [], []
    for name in ACS_BITS:
        a = re.findall(r"\b" + name + r"([+-])", cap[0])
        b = re.findall(r"\b" + name + r"([+-])", ctl[0])
        require(len(a) == len(b) == 1 and not (a == ["-"] and b == ["+"]),
                f"inconsistent ACS {name}: {d.bdf}")
        if a == ["+"]:
            supported.append(name)
        if b == ["+"]:
            enabled.append(name)
    return {"cap": supported, "ctl": enabled}


def config_state(d, config):
    return tuple(bit for bit in acs_registers(d, config)["ctl"] if bit in REDIR)


def check_host_ownership(devices):
    for d in devices.values():
        require(not d.vf and not d.vfs and "vfio" not in d.driver and d.driver not in ("pci-stub", "xen-pciback"),
                f"host has VF/SR-IOV or passthrough ownership: {d.bdf}")
        require("vfio" not in d.override and d.override not in ("pci-stub", "xen-pciback"),
                f"host has passthrough driver override: {d.bdf}")


def evaluate(root, devices, config):
    require(root in devices and devices[root].bridge, f"not a PCI bridge: {root}")
    children = [d for d in devices.values() if root in d.ancestry]
    # External/hotplug paths cannot qualify merely by selecting a deeper root.
    for a in devices[root].ancestry[:-1]:
        ancestor = devices[a]
        require(ancestor.driver in ("", "pcieport") and not ancestor.override and not ancestor.external,
                f"non-native ancestor ownership: {a}")
        config_state(ancestor, config)
    gpus = [d for d in children if d.gpu]
    require(len(gpus) >= 2, f"fewer than two GPUs under {root}")
    allowed_group = {d.bdf for d in children} | set(devices[root].ancestry[:-1])
    for a in devices[root].ancestry[:-1]:
        require(set(devices[a].group) <= allowed_group, f"ancestor IOMMU group escapes scope: {a}")
    bridges, targets = [], []
    for d in children:
        require(not d.override and not d.external, f"driver override or external/untrusted device: {d.bdf}")
        require(set(d.group) <= allowed_group, f"IOMMU group escapes selected subtree: {d.bdf}")
        if d.bridge:
            require(d.driver in ("", "pcieport"), f"non-native bridge driver: {d.bdf}")
            require(any(d.bdf in g.ancestry for g in gpus), f"unused bridge branch: {d.bdf}")
        else:
            require(d.group and d.group_type in ("DMA", "DMA-FQ"),
                    f"endpoint lacks a translated DMA IOMMU group: {d.bdf}")
            audio = (d.cls >> 8 == 0x0403 and d.vendor == 0x1002 and d.device == 0xab28
                     and d.driver == "snd_hda_intel"
                     and any(g.bdf[:-1] == d.bdf[:-1] and g.ancestry[:-1] == d.ancestry[:-1]
                             for g in gpus))
            require((d.qualified_gpu and d.driver == "amdgpu") or audio,
                    f"unsupported endpoint or ownership: {d.bdf}")
        active = config_state(d, config)
        if d.bridge:
            # Only switch ports may be selected, even when verifying a saved plan.
            if not re.search(r"Express \(v\d+\) Root Port", config(d.bdf)):
                bridges.append(d.selector)
                if active:
                    targets.append(d.selector)
        else:
            require(not active, f"endpoint ACS redirection unsupported: {d.bdf}")
    return sorted(bridges), sorted(targets)


def fingerprint(devices):
    rows = []
    for d in sorted(devices.values(), key=lambda d: d.bdf):
        row = asdict(d)
        row.pop("group")  # ACS can legitimately merge groups; verify closure anew.
        row.pop("group_type")  # Require translated endpoint groups on every collection.
        rows.append(row)
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def snapshot_digest(devices, config, cmdline):
    # Only stable topology/capability fields; volatile counters are not consent inputs.
    data = {"inventory": [asdict(d) for d in sorted(devices.values(), key=lambda d: d.bdf)],
            "config": {d.bdf: [line.strip() for line in config(d.bdf).splitlines()
                              if re.search(r"Express \(v\d+\)|SltCap:|ACSCap:|ACSCtl:|Access Control Services", line)]
                       for d in devices.values() if d.bridge or d.gpu or d.cls >> 8 == 0x0403},
            "cmdline": cmdline}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def collect(roots, devices, config):
    check_host_ownership(devices)
    require(roots and len(roots) == len(set(roots)), "explicit unique roots required")
    require(all(BDF.fullmatch(r) and r in devices for r in roots), "invalid root BDF")
    for a in roots:
        require(not any(b != a and b in devices[a].ancestry for b in roots),
                "overlapping selected subtrees")
    bridges, targets = set(), set()
    for root in sorted(roots):
        b, t = evaluate(root, devices, config)
        bridges.update(b)
        targets.update(t)
    return sorted(bridges), sorted(targets)


def affected_gpus(roots, devices):
    return sorted(d.bdf for d in devices.values() if d.gpu and any(r in d.ancestry for r in roots))


def scoped_acs(roots, devices, config):
    # Include the selected subtree and every ancestor, even untargeted root ports.
    scope = {a for root in roots for a in devices[root].ancestry}
    scope.update(d.bdf for d in devices.values() if any(r in d.ancestry for r in roots))
    return {devices[b].selector: acs_registers(devices[b], config) for b in sorted(scope)}


def make_plan(roots, approved_gpus, devices, config):
    bridges, targets = collect(roots, devices, config)
    require(sorted(approved_gpus) == affected_gpus(roots, devices),
            "explicit GPU approvals must exactly match affected GPUs")
    require(targets, "no active bridge redirection to disable")
    option = "pci=disable_acs_redir=" + ";".join(targets)
    require(len(option) < 2048, "ACS option exceeds x86 command-line budget")
    return {"schema": 1, "roots": sorted(roots), "gpus": sorted(approved_gpus), "fingerprint": fingerprint(devices),
            "bridges": bridges, "targets": targets, "trial_option": option,
            "baseline_acs": scoped_acs(roots, devices, config)}


def verify_plan(plan, devices, config, cmdline):
    require(isinstance(plan, dict) and set(plan) == {"schema", "roots", "gpus", "fingerprint", "bridges",
                                                    "targets", "trial_option", "baseline_acs"} and plan["schema"] == 1,
            "invalid plan schema")
    require(all(isinstance(plan[k], list) and all(isinstance(v, str) for v in plan[k])
                for k in ("roots", "gpus", "bridges", "targets")), "invalid plan lists")
    require(plan["fingerprint"] == fingerprint(devices), "PCI topology/identity/ownership changed")
    bridges, active = collect(plan["roots"], devices, config)
    require(plan["gpus"] == affected_gpus(plan["roots"], devices), "approved GPUs changed")
    require(bridges == plan["bridges"] and plan["targets"] and
            plan["targets"] == sorted(set(plan["targets"])) and set(plan["targets"]) <= set(bridges),
            "invalid or changed target bridge set")
    expected = "pci=disable_acs_redir=" + ";".join(plan["targets"])
    require(plan["trial_option"] == expected, "plan option does not match targets")
    check_cmdline(cmdline, expected)
    require(not active, "ACS redirect still active on selected switch ports")
    actual = scoped_acs(plan["roots"], devices, config)
    baseline = plan["baseline_acs"]
    require(isinstance(baseline, dict) and baseline.keys() == actual.keys(), "missing ACS baseline")
    for selector, now in actual.items():
        old = baseline[selector]
        require(isinstance(old, dict) and set(old) == {"cap", "ctl"} and
                all(isinstance(old[k], list) and all(b in ACS_BITS for b in old[k])
                    and len(old[k]) == len(set(old[k])) for k in ("cap", "ctl")),
                "invalid baseline ACS fields")
        target = selector in plan["targets"]
        require(not target or any(bit in REDIR for bit in old["ctl"]), "target lacked active baseline redirect")
        expected_ctl = [bit for bit in old["ctl"] if not target or bit not in REDIR]
        require(now["cap"] == old["cap"] and now["ctl"] == expected_ctl,
                f"unexpected ACS capability/control change: {selector}")


def check_boot_sources(root=Path("/")):
    paths = [root / "etc/default/grub", root / "boot/grub/grub.cfg", root / "etc/kernel/cmdline"]
    paths += sorted((root / "etc/default/grub.d").glob("*.cfg"))
    for path in paths:
        if not path.exists():
            require(not path.is_symlink() and path != root / "boot/grub/grub.cfg",
                    f"missing boot evidence: {path}")
            continue
        for line in path.read_text().splitlines():
            if not line.lstrip().startswith("#"):
                require(not has_acs_option(line),
                        f"existing ACS configuration in {path}; review and retire before trial")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    modes = ap.add_mutually_exclusive_group()
    modes.add_argument("--report", action="store_true")
    modes.add_argument("--check-clean", action="store_true")
    modes.add_argument("--plan", action="store_true")
    modes.add_argument("--verify-plan", type=Path)
    ap.add_argument("--root", action="append", default=[])
    ap.add_argument("--gpu", action="append", default=[])
    ap.add_argument("--snapshot")
    ap.add_argument("--accept-acs-risk", action="store_true")
    args = ap.parse_args()
    require(args.plan or not (args.root or args.gpu or args.snapshot or args.accept_acs_risk), "plan options require --plan")
    require(os.geteuid() == 0, "root required for complete read-only boot evidence")
    require(not os.path.lexists(LEGACY), "legacy managed ACS drop-in exists; retire it before trials")
    check_boot_sources()
    cmdline = read(Path("/proc/cmdline"))
    if args.check_clean:
        require(not has_acs_option(cmdline),
                "active ACS override; return to clean baseline")
        print("ACS_BOOT_SOURCES=NO_KNOWN_OVERRIDE (not attestation)")
        return
    require_legacy_clean()
    native_check()
    audit_boot_sources(Path('/'))
    audit_loaded_modules(Path('/'))
    devices = inventory(Path("/sys/bus/pci/devices"))
    check_host_ownership(devices)
    if args.verify_plan:
        plan = json.loads(read(args.verify_plan))
        verify_plan(plan, devices, read_config, cmdline)
        read_config.cache_clear()
        check_boot_sources()
        verify_plan(plan, inventory(Path("/sys/bus/pci/devices")), read_config, read(Path("/proc/cmdline")))
        print("ACS_PLAN=VERIFIED (not proof of isolation or P2P correctness)")
    elif args.plan:
        require(args.accept_acs_risk, "explicit --accept-acs-risk required")
        check_cmdline(cmdline)
        before = snapshot_digest(devices, read_config, cmdline)
        require(args.snapshot == before, "review a fresh report and supply its snapshot digest")
        plan = make_plan(args.root, args.gpu, devices, read_config)
        read_config.cache_clear()
        check_boot_sources()
        require(snapshot_digest(inventory(Path("/sys/bus/pci/devices")), read_config,
                                read(Path("/proc/cmdline"))) == before,
                "PCI/ACS snapshot changed during planning")
        require(len(cmdline.encode()) + 1 + len(plan["trial_option"]) < 2048, "boot command line too long")
        print(json.dumps(plan, indent=2, sort_keys=True))
    else:
        check_cmdline(cmdline)
        for d in devices.values():
            print(f"PCI {d.bdf} {d.vendor:04x}:{d.device:04x}:{d.subvendor:04x}:{d.subdevice:04x} "
                  f"rev={d.revision:02x} driver={d.driver or 'none'} group={','.join(d.group)} "
                  f"group_type={d.group_type or 'unknown'} path={d.selector} "
                  f"override={d.override!r} vf={d.vf} vfs={d.vfs} external={d.external}")
        print(f"SNAPSHOT_SHA256={snapshot_digest(devices, read_config, cmdline)}")
        all_targets = set()
        for d in devices.values():
            if d.bridge and sum(g.gpu and d.bdf in g.ancestry for g in devices.values()) >= 2:
                try:
                    _, targets = evaluate(d.bdf, devices, read_config)
                    print(f"ACS-CANDIDATE {d.bdf} gpus={','.join(affected_gpus([d.bdf], devices))} targets={';'.join(targets)}")
                    all_targets.update(targets)
                except ValueError as exc:
                    print(f"ACS-EXCLUDED {d.bdf}: {exc}")
        print(f"ACS_TARGET_COUNT={len(all_targets)}")
        print("ACS_MODE=REPORT_ONLY")
    print("P2P_CORRECTNESS=NOT_TESTED", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"ACS_DISCOVERY=FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
