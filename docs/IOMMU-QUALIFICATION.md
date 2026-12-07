# Correction 7 — IOMMU and safe boot defaults

Status: development source, synthetic tests passed. Exact Ubuntu build,
physical storage, VFIO isolation and peer performance remain unqualified.
The existing releases have not been rebuilt.

## Default policy

Retain translated DMA. Do not automatically add or remove kernel command
line arguments, modify GRUB defaults, change IOMMU groups, bind devices,
enable unsafe VFIO modes, or enable the ACS, native/guest P2PDMA or V620
experimental options during installation.

| Environment | Expected baseline |
|---|---|
| Mac Pro 2019 native | Translated default and translated Apple NVMe group evidence |
| Other native Intel/AMD | Translated default; normal platform-specific IOMMU setup |
| Hypervisor host | Protected VFIO/IOMMU assignment; host configuration independently qualified |
| Ubuntu guest | No requirement to expose a virtual IOMMU; host isolation remains mandatory |
| Container or uncertain environment | Installation refused; build-only workflow is separate |

Linux v7.0 implements `iommu=nopt` as a request for translated default
DMA domains. It is not an IOMMU disable switch and does not prohibit
VFIO assignment. A device-specific domain, including a VFIO domain, is
not the global default. Do not equate `iommu=pt` with PCI passthrough:
it selects identity DMA by default. `iommu.passthrough=0` is the modern
equivalent of selecting the translated default; `iommu.strict=1`
requests synchronous invalidation of DMA mappings. Explicit lazy
invalidation is outside this conservative boot-option policy. A stock
kernel compiled with translated lazy DMA is accepted, not described as
strict; evaluate its isolation/performance separately.

References: [Linux v7.0 x86 parser](https://github.com/torvalds/linux/blob/v7.0/arch/x86/kernel/pci-dma.c),
[IOMMU core](https://github.com/torvalds/linux/blob/v7.0/drivers/iommu/iommu.c),
[default-domain Kconfig](https://github.com/torvalds/linux/blob/v7.0/drivers/iommu/Kconfig),
[kernel parameters](https://github.com/torvalds/linux/blob/v7.0/Documentation/admin-guide/kernel-parameters.txt).

## Mac Pro 2019 storage caution

Historical testing in this project recorded Apple T2 ANS2 NVMe failure
with global iommu=pt/off. Do not use these flags, including on a fallback
kernel. Do not infer that all Mac Pro firmware or storage configurations
are identical.

The read-only audit identifies MacPro7,1 DMI and Apple NVMe candidates
(106b:2005 or Apple NVMe class 010802). For visible Apple controllers it
requires a reported DMA/DMA-FQ group. On a native MacPro7,1 or a system
with a visible Apple controller it requires evidence of a translated
compiled default or explicit nopt/passthrough=0. If storage is not visible,
it is not qualified. DMI, command-line and group type are diagnostic
evidence, not proof of controller integrity or effective DMA isolation.

No automatic IOMMU or per-device identity-domain switching is provided.
The historical V620 recipe using manually selected identity groups is
not a qualified default and conflicts with the translated endpoint
requirement for the current ACS planner. Reproduce performance with a
safe baseline first; any alternative requires separate qualification,
not a bypass of the installer or ACS audit.

## Read-only audit

Before installing packages, run on the intended Ubuntu system:

```bash
sudo python3 scripts/iommu_policy.py --check-install
sudo bash scripts/configure-gpu-p2p.sh --check-clean
```

The first command checks the running command line, known GRUB and
/etc/kernel/cmdline files, known modprobe.d directories, loaded unsafe
VFIO parameters, active experimental V620 option, current kernel
configuration when available, virtualization detection and relevant PCI
group evidence. The second checks known ACS boot sources. Both refuse
known conflicting settings; neither modifies files. The IOMMU literal
parser accepts a conservative set of exact reviewed options and rejects
duplicates or unknown IOMMU values, including unsafe prefixes accepted
by upstream early parsers.

Review all boot sources manually, including custom GRUB scripts, initramfs
contents, bootloader-specific entries, loaded configuration, and device
ownership. A literal scan cannot resolve arbitrary shell expressions,
GRUB variables, firmware settings or a hidden hypervisor. A clean report
means no known unqualified option was detected, not an isolation PASS.
Missing/unreadable evidence may exclude previously working systems.

Retire unsafe persistent options manually with backups and a recovery
console. Do not blindly substitute flags in global GRUB settings.
Regenerate and inspect boot entries using the distribution procedure;
boot a known-good stock baseline first. Do not alter unrelated settings,
especially on a production hypervisor.

## Kernel image configuration

The builder and installer check the target modules package as part of
[package qualification](PACKAGE-QUALIFICATION.md), before accepting the
sealed bundle or invoking dpkg. Both require
IOMMU support, Intel and AMD IOMMU drivers and interrupt remapping built
in, exactly one translated default domain, and no forced or nonempty
built-in command line. The audit reads the exact regular boot/config
member using dpkg-deb/tar without extracting files or executing scripts.

```bash
python3 scripts/package_integrity.py verify --abi 4345 --directory /path/to/debs --manifest-sha256 TRUSTED_SHA256
python3 scripts/iommu_policy.py --check-config /path/to/kernel.config
```

This checks declared configuration, not image authenticity or agreement
between package metadata and the running binary. Package integrity and
rollback hardening are separate corrections. If the pinned Ubuntu
configuration does not pass, stop; do not silently rewrite it.

## Physical qualification

Use a maintenance console and known-good fallback. First boot with
ordinary translated defaults and all experimental options absent.
Where a Mac Pro needs an explicit translated default, qualify a temporary
`iommu=nopt` argument on only the intended trial kernel. Never change
global flags on a working hypervisor just to improve a benchmark.

Capture uname -r, /proc/cmdline, /boot/config-$(uname -r), lspci -Dnnk,
actual IOMMU groups and group types, DMAR/AMD-Vi and interrupt-remapping
kernel logs, driver bindings, and storage health/read-only filesystem
checks. On a Proxmox host independently verify exclusive device ownership,
all relevant functions and IOMMU groups, interrupt remapping, guest
assignment and actual host mappings. Guest evidence cannot attest host
isolation. Do not enable unsafe interrupts or no-IOMMU VFIO merely to
make a VM start.

| Scenario | Required evidence |
|---|---|
| Mac Pro native cold/warm boot | Apple NVMe remains visible, translated and healthy; no new IOMMU/storage faults |
| Ordinary Intel and AMD native | Expected default DMA domain and interrupt remapping; no unrelated device regression |
| Protected VFIO with translated host default | Guest start/stop, exclusive assignments and stable devices |
| Guest without virtual IOMMU | Normal guest boot; host mappings verified independently |
| Known unsafe or duplicate argument | Preflight refuses before package/boot mutation |
| Compiled identity default or built-in boot argument | Image rejected |
| Fallback after failed trial | Original boot entry and storage operation preserved |

Run numerical HIP/RCCL checks and compare throughput only after storage,
boot and isolation gates pass. Stop on faults, storage loss or unexpected
group changes; return to the known-good configuration. Do not test unsafe
DMA by targeting unassigned devices. No physical test is implied by
these synthetic regressions.

```bash
python3 tests/test-iommu-policy.py
python3 tests/test-acs-policy.py
```

Mark untested configurations NOT TESTED. Full pinned-source build,
actual package installation and boot/rollback verification are pending.
