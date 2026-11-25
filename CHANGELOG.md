# Changelog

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
