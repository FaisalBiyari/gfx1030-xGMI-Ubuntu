# Compatibility and health checks

## Supported

| Component | Requirement |
|---|---|
| OS | Ubuntu 26.04 LTS (resolute), amd64 |
| GPU (development hive candidates) | Apple MPX W6800X / W6800X Duo (1002:73ab) and W6900X (1002:73a2), subsystem vendor 106b, active fabric; see [qualification plan](XGMI-QUALIFICATION.md) |
| GPU (PCI fixes) | any PCI device; largest effect on large-BAR GPUs behind PCIe switches |
| Secure Boot | must be disabled (kernel is unsigned) |
| Historically tested platforms | Mac Pro 2019 (bare metal), Ubuntu 26.04 guests under Proxmox VFIO; development changes not yet hardware-qualified |
| Development VM P2PDMA exception | Detected x86 KVM, explicit reference V620 or Apple MPX pairs; host qualification required |
| Development native P2PDMA exception | Detected native x86; explicit eligible same-host-bridge GPU pairs, both owned by AMDGPU; host qualification required |
| Development V620 power range | Experimental, default off; exact reference board 1002:73a1:1002:0e34 and validated live SMU range; see [V620 power qualification](V620-POWER-QUALIFICATION.md) |

## XGMI vs. PCIe-only hardware

Non-MPX Navi 21 GPUs, including V620 and RX 6800/6900, are not XGMI
candidates under the revised development patch. PCIe P2P is a separate
feature and must be validated on its own. W6900X and independent hives
remain unqualified on the revised implementation. Full VFIO passthrough
can qualify; SR-IOV virtual functions cannot use this custom XGMI path.

The development hardware verifier uses explicit per-GPU expectations and
separate expected hive groups. Standalone and PCIe-only configurations
need no hive; a 32 GiB aperture is not a universal requirement. See
[hardware qualification](HARDWARE-QUALIFICATION.md) for the schema,
illustrative profiles and metadata-only verdicts.

## Development package eligibility

Existing installations must retire legacy first-boot promotion services,
bare-metal P2P automation, helpers and pending state before installation
or managed boot operations. A live, inspectable systemd manager is
required by the read-only migration audit. The retired all-in-one
installer is not an alternative, including for build-only operations.
See [legacy migration](LEGACY-MIGRATION.md). Actual systemd migration
on Ubuntu 26.04 remains unqualified; a clean audit is not proof of
absence of arbitrary local automation.


Only the exact approved five-package development bundle for a fresh
ABI 4345 through 4999 is eligible for the current installer. Historical
release ABIs are not accepted. Detected ZFS mounts or configured ZFS
filesystems and loaded ZFS/v4l2loopback modules are excluded; independently
review all storage and boot dependencies. The target modules package
must pass the translated IOMMU configuration checks.

See [package qualification](PACKAGE-QUALIFICATION.md) and
[GRUB qualification](GRUB-QUALIFICATION.md). The managed boot workflow
requires a known-good one-time boot probe, a plain ext4 GRUB environment
on a disk/partition, stable advanced entry IDs and saved-default
semantics. RAID/LVM/encrypted boot paths, unreviewed GRUB variants and
automatic initramfs retry paths are excluded. Installation does not
establish boot readiness; scheduling, confirmation, promotion and
rollback are explicit separate operations. No actual bootloader or
platform qualification has yet been established for this implementation.

## IOMMU and safe boot defaults

- Preserve translated DMA on native systems. `iommu=nopt` or
  `iommu.passthrough=0` selects translated default domains; neither
  prevents protected VFIO assignment.
- Mac Pro 2019: historical global `iommu=pt` and `iommu=off` caused
  T2 storage failures. Do not use these flags, including on fallback
  kernels. Visible Apple NVMe candidates require translated DMA group
  evidence; absent storage is not qualified.
- The development installer rejects known unsafe or ambiguous IOMMU
  and VFIO settings and persistent experimental options. It never
  changes these settings automatically. Its target modules-package gate accepts
  translated strict or lazy compiled defaults, not identity DMA.
- A guest need not expose a virtual IOMMU; its host must independently
  qualify ownership, mappings and interrupt remapping. Containers and
  uncertain virtualization environments are excluded from installation.

Run the read-only preflight and review
[IOMMU qualification](IOMMU-QUALIFICATION.md) before installation.
The policy audit is not a physical DMA isolation test.

```bash
sudo python3 scripts/iommu_policy.py --check-install
```

## Virtualization notes

- Pass all dies of one hive to the same VM.
- The hypervisor host kernel must not be affected by the bridge-window
  defect (see `docs/TECHNICAL.md` section 4).
- Use a controlled development trial boot with a recovery console, not
  permanent promotion. Installation preserves stock ACS; `--no-p2p` is
  a compatibility no-op. Known existing ACS overrides must be retired
  before installation. The native ACS planner refuses guests. The
  installer and boot workflow still require their own safety review.
- The custom guest exception is off by default. `p2pdma_vm_pair` authorizes
  an explicit pair of boot-enumerated GPU devices, not an entire virtual
  bridge. Host ownership, physical routing and DMA mappings must be
  qualified before enabling it.
- Follow [VM P2PDMA qualification](VM-P2PDMA-QUALIFICATION.md) for exact
  syntax and positive/negative tests. Existing generic verifier verdicts
  and ROCm accessibility flags are diagnostic, not proof of DMA integrity
  or host isolation.

## Health checks

Run read-only discovery, review the evidence against the intended hardware,
and prepare a local expectation file as described in
[hardware qualification](HARDWARE-QUALIFICATION.md).

```bash
sudo ./scripts/verify-kernel.sh
sudo ./scripts/verify-kernel.sh --expect /path/to/local-expectations.json
sudo ./scripts/verify-p2p.sh --expect /path/to/local-expectations.json
```

The kernel verifier returns 0 for a metadata PASS, 1 for FAIL, and 2 for
INCOMPLETE (including discovery without expectations). The peer verifier
returns 1 on failed metadata checks or 2 for NOT_TESTED; it does not
execute numerical peer transfers. Use the separate [numerical qualification
procedure](NUMERICAL-P2P-QUALIFICATION.md) after hardware/isolation review. The historical `--strict` flag is a
compatibility no-op. No metadata result proves peer DMA, physical
isolation, workload correctness or eligibility for permanent promotion.

For independently scoped ACS trials, use the reviewed ACS plan and the
dedicated qualification guide. ROCm topology and accessibility output can
provide additional diagnostic evidence, but cannot prove that data travels
directly between GPUs.

## Native P2PDMA override

The development kernel does not accept the historical global bypass.
`p2pdma_force_host_bridge=1` must be accompanied by exact GPU declarations
and individually qualified pair edges; zero disables the local exception.
Only AMDGPU-owned eligible devices qualify. A device unbind, removal or
non-AMDGPU ownership revokes its local grants for the boot.
See [native qualification](BARE-P2PDMA-QUALIFICATION.md) for migration
and the required physical isolation and data-integrity evidence.

## GPU peer-to-peer runtime

P2P depends on multiple layers beyond the kernel patches. The current
`scripts/verify-p2p.sh` reports metadata and topology only; actual peer
transfers and runtime behavior need independent numerical validation.
The separate HIP runner exercises approved directed GPU pairs with SM
reads/writes, peer-copy controls and explicit host-staged references.
Its numerical verdict does not prove physical DMA routing or actual
SDMA execution; both require independent evidence.

- Kernel config (`HSA_AMD_P2P`, `PCI_P2PDMA`, …) — Ubuntu generic ships these
  enabled; the verifier confirms rather than assumes.
- Path topology — a shared switch may allow a direct path; actual routing
  depends on ACS, host bridges, IOMMU mappings and other platform details.
- BAR and ACS — full-VRAM aperture is required where the peer path needs it.
  Stock ACS is preserved by default. Only dedicated native hosts with
  explicit approved GPU-only switch scopes, AMDGPU ownership and translated
  endpoint IOMMU groups may prepare a read-only ACS trial plan. See
  [ACS qualification](ACS-QUALIFICATION.md). Host isolation must not be
  weakened simply to obtain a positive P2P result.
- Runtime — review driver options and ROCm accessibility for the intended
  pairs. Accessibility is not evidence of numerical correctness or direct
  routing, and a partial pair matrix may be legitimate.

Historical RDNA2 qualification used `HSA_FORCE_FINE_GRAIN_PCIE=1` for
PCIe-only pairs. Its effect depends on ROCm version, GPU and platform.
Record the setting and compare approved configurations independently;
neither this setting nor bandwidth proves a direct copy path.
Mixed-architecture GPU inventories can also encounter KFD registration
problems; the numerical runner deliberately requires all visible AMD
display GPUs to match an independently reviewed gfx1030 inventory.

## ROCm and RCCL qualification

The development qualification tools are intentionally limited to an
explicitly reviewed gfx1030 inventory, with no visibility masks or
architecture overrides. Compile-only CI has built the HIP and RCCL
workers using Ubuntu 26.04 distribution HIP/RCCL 7.1 and Clang 21.1.8;
this does not certify other ROCm versions, installed runtime behavior
or all hardware combinations. Use the independent
[ROCm, RCCL and workload guide](ROCM-RCCL-WORKLOAD-QUALIFICATION.md)
for actual collective, sharded computation and offline vLLM
reference/candidate tests. Physical GPU execution and application
compatibility on the corrected kernel remain unqualified.

## Kernel management

- Custom packages are held by the installer. Review the package and boot
  state before changing holds or removing any kernel.
- Use the explicit managed rollback workflow in
  [GRUB qualification](GRUB-QUALIFICATION.md). If managed recovery is
  unavailable, use the documented recovery console procedure. Do not
  replace the saved selection with an unverified menu title.
- A metadata PASS is only one part of the operator-reviewed qualification
  receipt; preserve the known-good fallback and complete real boot,
  storage, GPU, isolation and workload qualification before promotion.
