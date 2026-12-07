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

**Development status:** the source on `main` contains unreleased XGMI, PCI resource-allocation, guest/native P2PDMA policy, V620 power-limit, ACS and IOMMU safety changes.
Existing v1.3.0 binaries are unchanged and do not contain these changes.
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
The installer audits known boot sources and the target image configuration;
it never rewrites IOMMU settings. See the IOMMU guide before installation.
Do not automatically promote the development kernel: installer and GRUB
safety still require separate review.

### Method 1 — release packages (recommended)

Requirements: Ubuntu 26.04, amd64, Secure Boot disabled (unsigned kernel).

1. Download the `.deb` files and `SHA256SUMS` from [Releases](../../releases).
2. Install with a one-time trial boot (the current default kernel is unchanged):

   ```bash
   sudo ./scripts/install-debs.sh --trial /path/to/debs
   sudo reboot
   ```

3. Verify after the reboot:

   ```bash
   ./scripts/verify-kernel.sh        # expect: VERIFICATION=PASS
   ./scripts/verify-p2p.sh           # expect: P2P=PASS (four gates)
   ```

4. On PASS, make the new kernel the permanent default:

   ```bash
   sudo ./scripts/install-debs.sh --default
   ```

   If the trial boot fails for any reason, reboot normally; the previous kernel
   loads by itself. Installed packages are automatically `apt-mark hold`-ed;
   existing kernels are never removed. ACS is not modified by installation.
   An ACS trial is a separate, optional procedure for independently
   qualified dedicated native hardware only. No persistent apply is provided.

### Method 2 — reproducible build from source

```bash
git clone <this repo> && cd gfx1030-xGMI-Ubuntu
./scripts/build-kernel.sh           # 1-2 h, ~50 GB free, sudo for build deps
```

All versions are pinned and verified at runtime: Ubuntu kernel source
`7.0.0-44.44` (GA pockets only), rustc 1.93.1 (LLVM 21.1.8), clang 21, and the
exact upstream commit set under `patches/` behind a SHA256 gate. If the Ubuntu
archive drifts, the script stops and reports what changed. Output debs,
checksums and a manifest are written to `build-*/out/`; install with
`scripts/install-debs.sh` as above.

The historical bare-metal Mac Pro 2019 all-in-one script is retained at
`patches/suite/MacPro2019LocalAI-AllInOne-v07.sh` for reference. Its embedded
XGMI implementation predates the current patch and its installation workflow is
disabled for execution on main. Use `scripts/build-kernel.sh` for new builds.
The current read-only ACS report is available on qualified native hosts:

```bash
sudo bash scripts/configure-gpu-p2p.sh --report
```

See [ACS qualification and migration](docs/ACS-QUALIFICATION.md) for explicit
GPU approval, snapshot-bound trial planning and post-boot verification.

## Documentation

- `docs/TECHNICAL.md` — what the patches change and why
- `docs/COMPATIBILITY.md` — supported hardware, VM notes, health checks
- `docs/VM-P2PDMA-QUALIFICATION.md` — explicit guest-pair policy and host/guest qualification
- `docs/BARE-P2PDMA-QUALIFICATION.md` — explicit native-pair policy, migration and qualification
- `docs/IOMMU-QUALIFICATION.md` — translated DMA defaults, T2 storage and guest/host qualification
- `docs/ACS-QUALIFICATION.md` — stock isolation, legacy migration and read-only trial planning
- `docs/V620-POWER-QUALIFICATION.md` — experimental opt-in and power/thermal qualification
- `AGENT.md` — build environment notes, references, known issues
- `CHANGELOG.md` — release baselines

## License

GPL-2.0 (derived from the Linux kernel). Ubuntu and upstream copyrights retained.
Not affiliated with Canonical, Apple, AMD, or the Linux kernel project.

## v1.3.0 (current)
Bare-metal V620 P2P: p2pdma_force_host_bridge flag — 12.2 GiB/s same-backplane verified. See CHANGELOG.md for the four-element recipe.
