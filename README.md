# gfx1030-xGMI-Ubuntu

A patched Ubuntu 26.04 LTS kernel for AMD Navi 21 (gfx1030) GPUs — Radeon Pro
W6800X, W6800X Duo, W6900X, W6800, V620 and RX 6800/6900 class hardware, developed on the
Mac Pro 2019 and validated under Proxmox VFIO.

**Purpose:** The stock Ubuntu 26.04 kernel does not enable XGMI hive logic for
Sienna Cichlid and mis-sizes PCIe bridge windows, so multi-die GPU pairs cannot
form an Infinity Fabric hive and the second die of each Duo loses its 32 GiB
Resizable BAR. This kernel restores both:

- **XGMI hive** — candidate support for Apple Radeon Pro W6800X / W6800X Duo and W6900X MPX GPUs with active Infinity Fabric links (jumper or bridge). The development patch validates fabric geometry and hive membership; gfx1030 alone does not establish XGMI capability. Other Navi 21 cards use the PCIe path.
- **32 GiB ReBAR** — full framebuffer aperture on every die, cold boot and warm reboot, specific for Duo MPX GPUs
- **PCI resource fixes** — 11 upstream bridge-window/resource commits plus the checksummed local conservative sizing patch (see [PCI qualification](docs/PCI-QUALIFICATION.md))
- **GPU peer-to-peer over PCIe** — candidate direct peer transfers for configurations without Infinity Fabric links, such as Radeon Pro V620. The development guest exception is off by default and requires explicit host-qualified, identity-bound GPU pairs; see [VM qualification](docs/VM-P2PDMA-QUALIFICATION.md).
- **V620 power flexibility** — experimental opt-in to extend a qualifying reference board's reported 250 W minimum PPT down to 120 W. Stock limits remain the default; no cap is automatically applied. Exact PCI and SMU identity, live range checks and physical qualification are required. See [V620 power qualification](docs/V620-POWER-QUALIFICATION.md).

## Installation

**Development status:** the source on `main` contains unreleased XGMI, PCI resource-allocation, guest/native P2PDMA policy, V620 power-limit, ACS, IOMMU, package-integrity, managed GRUB, legacy automation retirement and hardware evidence verification changes.
Historical v1.0.0–v1.3.0 binaries do not contain these changes.
Their complete corresponding-source evidence has not yet been verified,
and their installation guidance is superseded. Do not use them for new
installations. The v1.2.0 modules archive also fails its published
checksum manifest (independently confirmed). See
[licensing and release qualification](docs/LICENSING-QUALIFICATION.md).
Development builds default to ABI 4345, separate from release ABI 4344. Do not
assume they have been qualified on physical hardware yet. See
the [XGMI](docs/XGMI-QUALIFICATION.md), [PCI](docs/PCI-QUALIFICATION.md) and
[VM P2PDMA](docs/VM-P2PDMA-QUALIFICATION.md) and
[native P2PDMA](docs/BARE-P2PDMA-QUALIFICATION.md), and
[V620 power](docs/V620-POWER-QUALIFICATION.md), and
[ACS](docs/ACS-QUALIFICATION.md), and [IOMMU](docs/IOMMU-QUALIFICATION.md)
qualification plans.

The experimental V620 range extension requires the driver-load option
`amdgpu.v620_min_powercap_120w=1`. It does not establish that 120 W is
accepted by firmware or safe for a particular workload. Keep the option off
until the qualification procedure is approved for the hardware.

The development native override now requires an explicit `p2pdma_force_host_bridge=1`
plus exact GPU identities and approved pair edges; the old flag alone does
not enable it. See the native qualification guide before migrating.

Stock ACS is the default on host and guest. The installer never applies
ACS overrides; `--no-p2p` is retained for compatibility only. It rejects
known legacy overrides before installation. Read the ACS migration guide
first. Translated DMA is the supported baseline; do not use global
`iommu=pt` or `iommu=off`, particularly on Mac Pro 2019 T2 storage.
`iommu=nopt` selects translation and does not disable protected VFIO.
The installer audits known boot sources and the target modules-package configuration;
it never rewrites IOMMU settings. See the IOMMU guide before installation.
The managed boot workflow requires a qualified known-good fallback before
installation. See [GRUB qualification](docs/GRUB-QUALIFICATION.md).
Existing installations must first retire known legacy systemd automation,
helpers and pending state using [legacy migration](docs/LEGACY-MIGRATION.md).
The current tools do not install an automatic promotion service.

### Method 1 — approved development packages (qualification only)

Requirements: Ubuntu 26.04 amd64, a qualified stock security baseline,
known-good fallback and an existing boot policy that permits unsigned
kernels. No corrected development release is yet qualified. Historical
release ABIs are not accepted by the installer on main.

Verify the exact five-package bundle with an independently trusted
manifest SHA-256, not a digest calculated from an untrusted download:

```bash
python3 scripts/package_integrity.py verify --abi 4345 \
  --directory /path/to/debs --manifest-sha256 TRUSTED_SHA256
```

Follow [package qualification](docs/PACKAGE-QUALIFICATION.md) and
[GRUB qualification](docs/GRUB-QUALIFICATION.md) before any installation.
On a disposable qualification system only, first review the legacy
migration guide and run the read-only conflict audit:

```bash
sudo python3 scripts/legacy_policy.py --check-clean
```

Resolve any conflicts before continuing. Establish the documented saved
default and recovery prerequisites, then run:

```bash
sudo python3 scripts/manage_boot.py probe
```

After reviewing the one-time selection, manually reboot into the known-good
kernel and run:

```bash
sudo python3 scripts/manage_boot.py confirm-baseline
```

Only after successful baseline confirmation:

```bash
sudo bash scripts/install-debs.sh --abi 4345 \
  --manifest-sha256 TRUSTED_SHA256 /path/to/debs
```

The installer stages and checks all packages, refuses an existing target
ABI, simulates dependencies and verifies installed metadata and holds.
The installer verifies that the fallback remains the saved default.
Use `manage_boot.py trial` separately, review the temporary selection,
and manually reboot. `confirm-trial` verifies the observed boot;
`promote` additionally requires an operator-reviewed qualification receipt.
Use `rollback` to restore the recorded fallback without removing kernels.
Kernel hooks may still change boot state; on errors, stop and inspect the
journal and recovery state. See the GRUB guide for the complete procedure.

### Method 2 — controlled build from pinned source

Follow [build reproducibility](docs/BUILD-REPRODUCIBILITY.md) to acquire
the authenticated Ubuntu 26.04 source archives, separately prepare the
approved dependency environment, and review all source, version and
binary archive lock digests.
The builder accepts only a clean reviewed checkout and new workspace.
It does not run sudo, modify APT sources or install dependencies.

The source lock pins linux 7.0.0-44.44 from the 2026-11-25 archive
snapshot. Rust 1.93.1, LLVM/Clang 21.1.8, vendored patch checksums
and the exact installed dependency inventory are validated. All 412
binary dependency archives have been byte- and identity-verified;
independent prepared-source reproduction has passed. The five-package
bundle is sealed with SHA256SUMS and full source-tree, toolchain and
artifact provenance, including archive lock evidence when supplied.
Offline environment installation and matching prepared-source
reproduction have passed. Complete compilation, paired package-byte
reproduction and boot tests remain distinct, unqualified gates. Do not install unreviewed development artifacts.

The historical all-in-one filename
`patches/suite/MacPro2019LocalAI-AllInOne-v07.sh` contains only an inert
retirement notice. Its original implementation remains in Git history.
Do not run older versions for migration. Use the current builder, package
installer and explicit boot manager; there is no automatic reboot or
systemd promotion workflow.
The current read-only ACS report is available on qualified native hosts:

```bash
sudo bash scripts/configure-gpu-p2p.sh --report
```

See [ACS qualification and migration](docs/ACS-QUALIFICATION.md) for explicit
GPU approval, snapshot-bound trial planning and post-boot verification.

## Hardware verification

Use the read-only verifier on the approved development trial kernel.
First discover the hardware; then prepare independently reviewed local
expectations using the illustrative profiles in
[hardware qualification](docs/HARDWARE-QUALIFICATION.md).

```bash
sudo ./scripts/verify-kernel.sh
sudo ./scripts/verify-kernel.sh --expect /path/to/local-expectations.json
sudo ./scripts/verify-p2p.sh --expect /path/to/local-expectations.json
```

The kernel verifier returns 0 for metadata PASS, 1 for FAIL and 2 for
INCOMPLETE, including discovery without expectations. The P2P wrapper
returns 1 on metadata failure or 2 with P2P=NOT_TESTED; it does not
execute numerical peer-transfer tests. Standalone GPUs
need no XGMI hive and BAR/VRAM minima are per device. A metadata PASS
is not physical qualification or authorization for permanent promotion.

## Numerical peer-transfer validation

After the independent hardware and isolation reviews, use the separate
HIP worker and explicit directed-pair plan in
[numerical P2P qualification](docs/NUMERICAL-P2P-QUALIFICATION.md).
Build with a reviewed ROCm toolchain, inspect the plan, stop workloads
and confirm exclusive GPU access before executing as an unprivileged user.
The runner checks deterministic payloads and guards for SM reads/writes,
runtime peer copies, peer-SDMA controls, bidirectional transfers and
explicit host-staged references. A numerical PASS does not prove physical
DMA routing or actual SDMA engine execution. Real hardware qualification
remains pending for the corrected development kernel.

## ROCm, RCCL and workload qualification

After hardware and raw peer-memory qualification, use the independent
[RCCL and workload guide](docs/ROCM-RCCL-WORKLOAD-QUALIFICATION.md).
The RCCL worker checks four collectives across INT32, FP32, FP16 and
BF16, communicator lifecycle, rank identity and a sharded FP32 GEMM
workload. The offline vLLM harness captures repeated token/logprob
evidence using a reviewed local model and compares a known-good
single-GPU reference against a multi-GPU candidate. Model integrity,
versions and PCI/HIP identities are explicit. Host-only tests and
compile-only success do not establish actual GPU, installed vLLM or
physical routing qualification. No production tuning or permanent boot
promotion is performed by these tools.

## Documentation
- `docs/BUILD-REPRODUCIBILITY.md` — authenticated source/dependency inputs, offline build and paired-output verification
- `docs/ROCM-RCCL-WORKLOAD-QUALIFICATION.md` — collective, compute and offline inference evidence
- `docs/NUMERICAL-P2P-QUALIFICATION.md` — HIP build, directed-pair plans, numerical results and engine/routing evidence
- `docs/HARDWARE-QUALIFICATION.md` — expectation schema, examples, verifier exit codes and physical qualification boundaries

- `docs/TECHNICAL.md` — what the patches change and why
- `docs/COMPATIBILITY.md` — supported hardware, VM notes, health checks
- `docs/VM-P2PDMA-QUALIFICATION.md` — explicit guest-pair policy and host/guest qualification
- `docs/BARE-P2PDMA-QUALIFICATION.md` — explicit native-pair policy, migration and qualification
- `docs/LEGACY-MIGRATION.md` — controlled retirement of legacy installers and boot automation
- `docs/GRUB-QUALIFICATION.md` — known-good boot probe, trial, promotion and rollback
- `docs/PACKAGE-QUALIFICATION.md` — exact bundle integrity, installation preflight and recovery gates
- `docs/IOMMU-QUALIFICATION.md` — translated DMA defaults, T2 storage and guest/host qualification
- `docs/ACS-QUALIFICATION.md` — stock isolation, legacy migration and read-only trial planning
- `docs/V620-POWER-QUALIFICATION.md` — experimental opt-in and power/thermal qualification
- `AGENT.md` — build environment notes, references, known issues
- `CHANGELOG.md` — release baselines

## License

See [LICENSE](LICENSE) (GNU GPL version 2). Preserve original kernel
and Ubuntu copyright notices, per-file license terms and exceptions.
See the [licensing qualification record](docs/LICENSING-QUALIFICATION.md)
for upstream attribution, third-party license distinctions and unresolved
corresponding-source evidence. No new binary distribution is qualified
by the existence of this source repository alone.
Not affiliated with Canonical, Apple, AMD, or the Linux kernel project.

## v1.3.0 (historical release baseline)
Reported bare-metal V620 P2P: 12.2 GiB/s same-backplane. These are historical
results, not qualification of the development policies. Do not reproduce
the old isolation-reducing boot or service recipe on the current workflow.
