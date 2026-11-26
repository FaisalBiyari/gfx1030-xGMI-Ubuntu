# Changelog

## 1.1.0 — V620 power floor, functional P2P verification

- Base unchanged: Ubuntu `7.0.0-44.44`; custom ABI `7.0.0-4144-generic`
  (`4100+44` keeps the stock-ABI reference and co-installs with 4044 for A/B)
- Suite: adds V620 minimum-power-limit floor (120 W) for the V620 reference
  board (`1002:73a1:1002:0e34` only); all v1.0.0 patches carried unchanged
- New: `scripts/verify-p2p.sh` — four-gate functional P2P verification
  (kernel config / path topology / BAR+ACS / runtime matrix)
- New: neutral build identity (`builder@localhost`) injected by
  `build-kernel.sh` itself; `MANIFEST.txt` host field neutralized
- Docs: P2P runtime requirements (fine-grain PCIe) and gotchas in
  `docs/COMPATIBILITY.md`

## 1.0.0 — first release

- Base: Ubuntu 26.04 LTS kernel source `7.0.0-44.44` (GA pockets only)
- Custom ABI: `7.0.0-4044-generic`, version `7.0.0-44.44+macpro2019localai+iflbpcidyn07`
- Toolchain: rustc 1.93.1 (LLVM 21.1.8), clang 21.1.8, gcc 15
- Suite: IFLB XGMI hive enablement (`gmc_v10_0`, `gfxhub_v2_1`), 10 pinned upstream
  PCI resource commits, `pbus_size_mem` alignment correction
- GPU peer-to-peer ACS selection applied by the installer by default
  (`scripts/configure-gpu-p2p.sh`, per-bridge, topology-aware)
- Build identity injected as `builder@localhost` (`KBUILD_BUILD_USER/HOST`)
- Packages: unsigned image, modules (archive-only runtime deps), headers (common +
  generic), lib-rust, buildinfo — with SHA256SUMS and MANIFEST

### Baseline policy

- One pinned base per release; a new base means a new tagged release after
  re-verification with `scripts/verify-kernel.sh`.
- `build-kernel.sh` hard-fails on any version or toolchain drift; to re-baseline,
  update the `PIN_*` block and re-run the health checks in `docs/COMPATIBILITY.md`.

## v1.2.0 (in progress — ABI 4145)
- NEW `patches/suite/p2pdma-vm-guest.patch`: hypervisor-only relaxation of
  `drivers/pci/p2pdma.c` through-host-bridge gate. In a VM, `cpu_supports_p2pdma()`
  (needs AMD-family silicon) and `host_bridge_whitelist()` (only sees the emulated
  root bridge) can never pass, so amdgpu refuses PCIe P2P between passed-through
  GPUs. The patch permits `PCI_P2PDMA_MAP_THRU_HOST_BRIDGE` only when the CPUID
  hypervisor bit is set AND provider and client sit under the SAME virtual host
  bridge. Bare-metal behavior byte-identical. Enables in-VM P2P on
  VFIO/iommufd dma-buf hosts (gfx1030-xGMI-pve >= 7.0.14-31-xgmi).
- builder: `CUSTOM_ABI_NUM=4145`, suffix `+macpro2019localai+iflbpcidyn08vm01`,
  p2pdma apply-stage + provenance line `p2pdma_vm_guest=yes`.
- Builder fix (found on first 4145 build): `linux-modules-<custom-abi>.deb`
  declared Depends on `linux-main-modules-{zfs,v4l2loopback}-<custom-abi>`
  (stock-ABI-only companions) making it uninstallable; the v07 installer had
  always stripped these but `build-kernel.sh` did not. Deps now stripped.
  Cosmetic known gap: generated control Version stays `7.0.0-44.44` while the
  ABI name/suffix is correct — package name carries the ABI, co-installable.
