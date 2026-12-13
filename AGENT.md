# AGENT.md — engineering record

Detailed notes for maintainers, automation agents, and anyone reproducing this
work. Kept out of the user-facing README on purpose. No private hostnames,
addresses, or paths appear here.

## Release engineering

- Correction 15 is in progress independently of the active Correction 14
  compilation. See `docs/LICENSING-QUALIFICATION.md` and
  `release-audit/historical-assets.json`. The four public historical
  releases contain 21 Debian archives and eight other assets. Reported
  asset identities and all eleven upstream commit author/subject records
  were checked; actual historical asset bytes and complete corresponding
  source are unverified. Preserve all original notices and do not publish
  new binaries until the matching-source distribution gate is qualified.
  Historical releases require prompt maintainer review; their assets and
  release notes have not been changed.
- Historical audit runs 49077710482 and 49077971613 verified all 29
  downloaded asset digests, 21 Debian control identities and streamed
  payload/control archives. v1.2.0 modules differs from its published
  SHA256SUMS; see release-audit/historical-package-inspection.json.
  Do not overwrite historical checksums or infer the cause. Candidate
  reconstruction uses pinned tag patches and verified Ubuntu source
  without executing historical scripts. Actual build configuration,
  generated packaging, repacking, original notice contents and source
  correspondence remain open. No new binary publication is authorized.
- Maintainer direction 2026-12-13: keep all existing historical binaries
  publicly available. Do not suspend, delete, replace or republish them,
  alter historical manifests or move tags during correction work.
  Preserve warnings and pursue source-delivery remediation.
  Run 49077910927 reconstructed all four historical patch-layer
  candidates; six regression tests passed. Evidence is recorded in
  release-audit/historical-source-candidates.json. The extended
  read-only correlation compares actual common-header bytes and exact
  kernel configuration fingerprints, not binary build correspondence.
  Run 49083548572 matched all 70,272 regular common-header file
  comparisons and all four per-ABI config pairs. Candidate overlap
  remains distinct from exact compiled binary correspondence.
  The source-distribution verifier mechanically checks source archive
  contents, exact Git commit, three input locks and actual package
  config bytes, and requires independently approved provenance and
  human review digests. Seven synthetic gate tests passed; no actual
  release approval or legal certification is implied.
  Regression run 49120367443 passed 204 Python tests and both C++
  reference tests.

### Development build recipe

- Historical ABIs are retained; current development ABI 4345–4999 is
  explicitly distinct from historical packages. Use the exact bundle
  names and ABI constraints in `scripts/package_integrity.py`.
- Source: authenticated Ubuntu linux 7.0.0-44.44 from the 20261125T000000Z
  archive snapshot, with .dsc, orig tarball and diff SHA-256/size pinned
  in `build-locks/linux-7.0.0-44.44.json`. Two acquisition/extraction
  runs verified the exact archive bytes (49030896349, 49031023262).
- Prepare dependencies outside the builder using the exact source
  version and a reviewed snapshot environment. Approve the complete
  installed package inventory separately; no fallback to unversioned
  linux build-dep, sudo, automatic APT mutation or reused source.
  Reference lock: 412 installed packages in
  `build-locks/resolute-amd64-dependencies.json` (SHA-256
  a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576).
  Actual preparation emitted PASS in run 49031203563, superseded during
  cleanup; independent run 49031579553 completed successfully with matching
  dependency inventory, source inventories, delta and toolchain hashes.
- Binary archive lock: 412 exact archive sizes, SHA-256 values and
  Debian identities, all from the authenticated primary snapshot.
  Runs 49033328714 and 49033535523 verified all 600,766,878 bytes.
  Pin build-locks/resolute-amd64-archives.json SHA-256
  748b5be15692b131566cf639ce05a5b2c64f6715baf21976dae8acf7c50e669b.
  Use read-only archives in the network-isolated disposable container;
  the builder records verified archive evidence when both archive inputs
  are supplied. Without it, outputs are version-locked probes only.
  Run 49033920028 successfully installed the exact verified archives in
  a disconnected container and reproduced the four reference source/
  delta/toolchain hashes. Run 49034872172 also passed the shared
  acquisition and archive-bound preparation path against all four
  fixed reference hashes. The read-only package difference diagnostic
  reports member content, metadata and ordering changes on a failed
  paired comparison without waiving strict byte equality.
  Run 49033507427 returned a successful build command but failed exact
  common-header package collection; no sealed bundle was retained.
  Probe 49070336528 generated the correct common-header name and
  architecture but stock Debian version 7.0.0-44.44. Synchronize both
  master and dpkg changelogs; preserve timestamp, require exact custom
  version and verify the actual common-header archive before compiling
  the remaining packages. Never rename a wrong-version archive.
  Runs 49071658564 and 49071648653 independently reproduced all four
  revised preparation hashes. Run 49071648653 generated the exact
  corrected common-header archive and passed payload/identity checks.
  The revised reference is pinned in build-locks/prepared-source.SHA256SUMS;
  canonical ABI 4345 full builds require it before compilation.
  Full-build probe 49072867170 completed compilation and collection of
  all five archives, but failed strict Rust payload verification due to
  incorrect directory assumptions. Actual archive and Ubuntu rule
  investigation 49119976920 established the exact Rust package layout;
  49120190904 validated all four historical Rust payloads with the
  corrected 32-member gate. Report all final package defects together.
  Corrected archive-bound build 49120480862 is launched; no sealed
  full build or paired byte match is yet claimed.
  Run 49071684726 passed 193 Python methods and both C++ reference tests.
  Public CI must not upload unqualified binaries or full diagnostics.
  Paired runners each rehash their actual five-package bundle and
  publish minimal hash/size evidence; the public comparison is not a
  separate raw-archive rehash. Private qualification may retain and
  rehash both full bundles. Do not claim package reproducibility
  from matching source preparation alone.
- Build with explicit ABI and fixed job count, Rust 1.93.1 and LLVM/
  Clang 21.1.8. Inject neutral build user, host and source-derived
  timestamp into recursive kernel make commands. Record complete
  pristine/prepared source inventories, source delta, toolchain and
  output hashes. Build provenance is not publisher attestation.
- Correction 8 requests do_linux_main_modules_depends=false during
  Ubuntu control generation and build. Refuse unresolved companion
  dependencies during sealing; never rewrite finished packages.
- See `docs/BUILD-REPRODUCIBILITY.md`. Paired clean-room complete builds,
  package payload verification and actual boot remain release gates.
  The historical kernel pin must be reviewed against security updates.

### Patch provenance
- `patches/suite/iflb-xgmi-hive.patch` — generated as the exact diff of the
  patched tree against the pristine `orig.tar.gz` files (`linux-7.0/...` is
  the tarball root; note: `linux-7.0`, not `linux-7.0.0`).
- `patches/upstream/*.patch` — eleven upstream commit bodies verified against
  torvalds/linux; full identities/order pinned in `patches/pci-series.txt`.
  The additional `8cb081667377...` fixes head-fill accounting. The historical
  Ubuntu 44 base had `edfaa81d...` already present. Staging verifies forward
  or reverse applicability in order; overlapping later patches can prevent
  reruns on a fully patched tree, so use fresh source.
- Alignment fix — `patches/suite/pci-child-window-align.patch`, checksummed
  and staged after the upstream chain. It retains conservative padding and
  rejects invalid alignment before bit scanning. `PCI-SERIES.json` records
  patch statuses, hashes and source-file digests.

### Scripting pitfalls found and handled
- `set -e` + command substitution: a failing `grep` inside
  `VAR="$(... | tail -1 | grep -oE ...)"` silently kills the script (the
  substitution inherits the failure). Guard all such substitutions. With
  `pipefail` enabled this also fires when the pipeline's last command
  succeeds but an earlier `grep` found nothing (`rc=0` printed, script gone).
- `patch -p1 /path/x.patch` (patch file as POSITIONAL argument) with stdin at
  EOF exits 0 while applying nothing — `--dry-run` lies the same way under
  `-s`. Always use `patch -i /path/x.patch`. This repo's builder verifies
  in-source marker strings after every apply for exactly this reason.
- `sudo -v` fails without a TTY even when `sudo -n` is permitted by sudoers;
  transient systemd units must use `sudo -n true` (or run unprivileged with
  pre-authorized commands).
- `unattended-upgrades` holds `/var/lib/dpkg/lock-frontend` unpredictably;
  build scripts should wait for the lock rather than abort.
- `rsync --delete` into a git working tree destroys `.git` unless
  `--exclude=.git` is used. Conversely, plain `rsync` re-adds files deleted
  upstream — always reconcile with `git status` after syncing.
- Script-generated patch content must be byte-verified against the intended
  C source: `
` inside string literals survives shell and Python escaping
  layers inconsistently (tabs may survive while `
` silently becomes a real
  newline, splitting the literal). The result is a syntactically valid diff
  that compiles with `error: unterminated string literal`. Verify generated
  patch bodies with `cat -A` (or diff against the published original) and
  let the compile itself be the last line of defense, never the first.
- Historical v07 `--build-only` was defective (uninitialized
  `ALL_GPUS_BEFORE`). The retired filename now only prints a notice and
  exits 2. Use the maintained `build-kernel.sh` instead.

## Validation method (how PASS is defined)

1. Use the managed stock-policy trial and known-good fallback workflow in
   `docs/GRUB-QUALIFICATION.md`; never use a metadata verdict to authorize
   automatic permanent promotion.
2. Prepare independent hardware expectations as documented in
   `docs/HARDWARE-QUALIFICATION.md`. Run the kernel verifier as root
   with `--expect`; 0 means metadata PASS only, 1 means FAIL and 2 means
   INCOMPLETE. No universal hive size or BAR requirement applies.
3. The P2P wrapper returns 1 for failed evidence or 2 with P2P=NOT_TESTED.
   ROCm accessibility/topology and kernel logs are diagnostic, not
   numerical correctness or physical routing tests.
4. Independently qualify boot, storage, GPU, IOMMU, workload and fallback
   gates, including cold/warm boot cycles. Promotion requires a reviewed
   receipt tied to the observed trial and exact package bundle.
5. Use the separate HIP worker and directed-pair runner documented in
   `docs/NUMERICAL-P2P-QUALIFICATION.md` for actual peer-memory validation.
   Numerical PASS is distinct from observed SDMA/physical routing;
   use `docs/ROCM-RCCL-WORKLOAD-QUALIFICATION.md` for the separate
   collective, compute and application evidence gates.

## Known issues and open questions

- Correction 13 (unreleased): single-process RCCL collective worker
  exercises all-reduce/all-gather/reduce-scatter/broadcast in INT32,
  FP32, FP16 and BF16, communicator identity/lifecycle and an FP32
  sharded GEMM. Explicit version-bound rank-group supervisor and
  independent offline vLLM capture/comparator require reviewed
  model, software and GPU identity, exact greedy token agreement and
  predeclared logprob tolerance. Host-only run 49028823502 passed
  149 Python methods plus two C++ reference tests. Compile-only run
  47967654936 built both gfx1030 workers with distribution HIP/RCCL 7.1
  and Clang 21.1.8. Actual GPU transfers/collectives, real installed
  vLLM compatibility, multi-process production workloads and physical
  routing/isolation remain unqualified. Offline settings are not a
  sandbox; use a network-isolated reviewed test environment. See
  `docs/ROCM-RCCL-WORKLOAD-QUALIFICATION.md`.

- Correction 12 (unreleased): explicit directed-pair HIP numerical
  validation in `validation/`. Independent SM writes/reads, HIP peer copies
  with peer SDMA requested on/off, staged reference and bidirectional
  transfers; exact before/after payload and guard checks. The runner
  rejects missing or malformed evidence, identity changes and incomplete
  coverage. Actual engine and route remain UNVERIFIED. Synthetic run
  47908361957 passed 119 Python methods plus the C++ pattern test.
  Compile-only run 47910139798 built the gfx1030 HIP worker using Ubuntu
  26.04 distribution HIP 7.1 and Clang 21.1.8. First compile-only run
  reached binary inspection but lacked the file utility; replaced it
  with readelf and pinned the observed Ubuntu image digest. Physical
  GPU execution and independent routing evidence are still required.
  See `docs/NUMERICAL-P2P-QUALIFICATION.md`.

- Correction 11 (unreleased): the shared read-only hardware verifier
  compares exact release/package/config/module evidence, PCI identity,
  assigned BARs, VRAM, KFD mapping and registered XGMI hive membership
  against explicit expectations. It repeats inventory samples and reports
  missing evidence, known faults and policy failures without treating
  topology as proof of a working peer transfer. Both checked-in example
  profiles are illustrative and regression-tested. GitHub Actions run
  47893216940 completed the six synthetic suites (103 tests total, 26
  hardware tests), including profile tests. Full patched-kernel build,
  real sysfs/driver integration and physical qualification remain pending.
  See `docs/HARDWARE-QUALIFICATION.md`; the metadata wrapper still
  reports numerical P2P as NOT_TESTED.

- Correction 10 (unreleased): the historical v07 filename is an inert
  retirement notice; its original implementation remains in Git history.
  Only the maintained builder, installer and explicit boot manager are
  supported. The read-only `scripts/legacy_policy.py` checks known systemd
  artifacts, helper references, pending state and live manager evidence.
  Installation, managed boot transitions (including rollback), and
  native ACS report/plan/verify refuse known conflicts or unavailable
  evidence. No automatic service removal, reboot or promotion is provided.
  Follow `docs/LEGACY-MIGRATION.md` for controlled retirement and manual
  recovery. Tests: `python3 tests/test-legacy-policy.py` (13 tests); all
  five relevant suites passed (77 tests). Real Ubuntu systemd migration
  remains unqualified; literal scans do not attest arbitrary automation.

- Correction 9 (unreleased): `scripts/grub_policy.py` verifies saved-default
  semantics, stable advanced IDs, boot paths, filesystem UUID and exact
  running arguments; only reviewed plain ext4 GRUB layouts are supported.
  `scripts/boot_state.py` stores a root-private fsync/rename journal;
  `scripts/manage_boot.py` manages a known-good one-shot probe, install
  intent/confirmation, trial, explicit promotion, rollback and archival.
  The installer and boot manager share a lock. Promotion requires a
  matching operator qualification receipt; it is not hardware attestation.
  No automatic reboot, kernel deletion, raw environment restoration or
  global GRUB rewrite. Full bootloader, package hook and recovery testing
  remain pending. See `docs/GRUB-QUALIFICATION.md` and
  `tests/test-grub-policy.py` (14 synthetic tests).

- Correction 8 (unreleased): the installer requires an independently
  trusted SHA-256 of exactly one checksum manifest for five exact
  development packages, a single ABI/version, matching control metadata
  and required payloads. Validate the IOMMU configuration in the modules
  package, not the unsigned image. Install only from private staging.
  Refuse existing target ABI, unresolved companions, detected ZFS or
  loaded omitted companion modules, unqualified Secure Boot state,
  incomplete dpkg state, pending boot trial and unexpected APT actions.
  Verify installed metadata, target boot files, AMDGPU and package holds.
  APT simulation is not atomic; package hooks may change boot state.
  The separate managed boot workflow requires a known-good probe and
  journal before installation; no automatic reboot or promotion.
  Tests: `python3 tests/test-package-integrity.py`. See
  `docs/PACKAGE-QUALIFICATION.md`. Exact pinned build and actual package
  installation, hook behavior and recovery remain unqualified. A manifest
  digest is not a publisher signature or proof of build provenance.

- Correction 7 (unreleased): preserve translated default DMA; never add or
  rewrite IOMMU/ACS boot arguments, unsafe VFIO settings or per-device
  domain types automatically. `iommu=nopt` selects translated defaults,
  not a prohibition on protected VFIO. Historical global pt/off caused
  Mac Pro T2 storage failures. The read-only `scripts/iommu_policy.py`
  audits known boot and module sources, current options and Apple NVMe
  evidence; the builder and installer also inspect the modules-package config for
  translated defaults, built-in IOMMU/interrupt-remapping support and
  absence of built-in boot arguments. Compiled translated lazy DMA is
  accepted, not an explicit lazy override. Containers and uncertain
  virtualization environments are not eligible for installation.
  Guest checks do not establish host isolation; no virtual IOMMU is
  mandatory in a guest. Tests: `python3 tests/test-iommu-policy.py` and
  `python3 tests/test-acs-policy.py`. See
  `docs/IOMMU-QUALIFICATION.md`; full build, boot, storage and physical
  VFIO qualification remain pending. Literal source scans do not resolve
  dynamic bootloader expressions or attest actual mappings.

- Correction 4 (unreleased): native P2PDMA exception defaults off and
  requires a single explicit `p2pdma_force_host_bridge=1`, exact indexed GPU
  identities, and independently qualified pair edges. Zero disables it;
  malformed, duplicate or unresolved policies are rejected. Both endpoints
  must be eligible same-host-bridge devices successfully bound to AMDGPU.
  The PCI bus notifier revokes future local grants on unbind/removal or
  non-AMDGPU ownership; no automatic reauthorization on rebind. No change
  to ACS/IOMMU, upstream routes, or in-flight DMA mappings. The composed
  VM/native mock regression suite is `tests/test-p2pdma-vm.py`. Full pinned
  kernel compile and physical/lifecycle qualification remain pending; see
  `docs/BARE-P2PDMA-QUALIFICATION.md`. Historical release binaries unchanged.

- Correction 3 (unreleased): guest P2PDMA exception defaults off. Exact
  `p2pdma_vm_pair` entries bind to referenced PCI device objects at late
  init in detected x86 KVM. No guest topology/identity check attests host
  routing, exclusive ownership or DMA isolation. Do not auto-authorize
  pairs or weaken ACS/IOMMU isolation to make tests pass. The separate native-only pair policy is described in Correction 4. Tests: `python3 tests/test-p2pdma-vm.py`.
  See `docs/VM-P2PDMA-QUALIFICATION.md`; full compile, driver-probe ordering,
  physical numerical transfers and lifecycle qualification remain pending.
  Existing DMA mappings are not revoked by the new pair policy.

- Correction 1 (unreleased): the IFLB patch now limits candidates to Apple
  Navi 21 MPX IDs 73ab/73a2 with subsystem vendor 106b, excludes SR-IOV VFs,
  and checks active register geometry and membership. Use a fresh pinned
  source tree; builder rejects the previous IFLB patch or partial application.
  Mock tests are in `tests/test-iflb.py`; full build and hardware gates in
  `docs/XGMI-QUALIFICATION.md` are pending. The historical v07 implementation remains in Git history only;
  the filename on main is an inert retirement notice.

- Correction 5 (unreleased): the experimental V620 minimum PPT extension
  defaults off; `amdgpu.v620_min_powercap_120w=1` is read-only after driver
  load. Requires exact reference board/ASIC/SMU identity, AC, eligible
  non-VF device, live PPT query and coherent stock 250 W floor. Only the
  minimum changes. Per-SMU state guards below-stock setter requests;
  original firmware errors propagate. No automatic cap write or thermal
  change. The previous patch had historical compile/boot evidence, not
  physical V620 qualification. The revised patch has mock tests only;
  exact pinned build, physical firmware, cooling and reset/resume gates
  remain pending. See `docs/V620-POWER-QUALIFICATION.md`.

- Correction 2: the 11-commit PCI chain plus conservative local alignment
  patch remains a stopgap, not a general placement rewrite. It can reserve
  more MMIO than necessary; optional/hotplug sizing and real exhaustion
  behavior require qualification. See `docs/PCI-QUALIFICATION.md`.
- Hardware verifier BAR checks use PCI sysfs resource rows, not lspci
  text; actual Ubuntu 26.04 sysfs compatibility still needs physical testing.
- Custom ABIs are deliberately `apt-mark hold`-ed: security updates to the
  Ubuntu base are NOT auto-applied; re-cut a release on each base bump that
  matters.
- Correction 6 (unreleased): ACS is never configured by the installer.
  The old global GRUB drop-in is refused; known persistent sources and
  the running command line are audited. The helper is read-only and
  requires a reviewed snapshot, explicit native GPU approvals, AMDGPU
  ownership, closed translated DMA/DMA-FQ endpoint groups and GPU-only
  switch paths. Root ports and external/hotplug paths are excluded.
  A trial uses semicolon-separated function-path selectors and compares
  scoped ACS controls after boot. This is not physical isolation proof
  or runtime enforcement. See `docs/ACS-QUALIFICATION.md`.
  Regression suite: `python3 tests/test-acs-policy.py` (16 synthetic tests).
  Physical qualification and boot/lifecycle tests are pending.
- vfio close-reset on QEMU exit performs a bus reset regardless of a blanked
  `reset_method`; VFIO device reset blocking and hive-safe VM lifecycle
  management are hypervisor-side concerns outside this repo.

## References

- PCIe sizing regression report and analysis (Mac Pro 2019, W6800X Duo):
  lore.kernel.org/linux-pci — N. Britton, 2026-09-03
  (`20260903063124.9316-1-nbritton@exabit.io`); amd-gfx mirror
  `lists.freedesktop.org/archives/amd-gfx/2026-October/154219.html`.
  As of 2026-11: no formal `[PATCH]` submitted; reporter's one-line analysis
  adopted here; maintainers' general rework (`[PATCH v5 00/14] PCI: Resource
  placement algorithm fixes`, I. Järvinen, 2026-11-06) unmerged — not carried.
- Defective commit first shipped: `3958bf16e2fe` ("PCI: Stop over-estimating
  bridge window size").
- Mac Pro 2019 Ubuntu AI/ML platform guide (Reddit, maintainer-authored):
  referenced in the historical v07 source header in Git history.
- V620 powercap floor patch provenance: content per
  `github.com/BlivionIaG/v620_toolbox` (`powertuning/patches/`), which its own
  NOTICE declares GPL-2.0 as a kernel-derived work. The upstream published
  `.patch` is malformed (hunk header `-670,6 +682,27` vs 15 added lines;
  `git apply` rejects it), so `patches/suite/v620-powercap-min-120W.patch`
  was historically regenerated against `7.0.0-44.44`. Correction 5 retains
  attribution but changes semantics to an explicit, guarded opt-in. Its
  context was checked against upstream Linux v7.0; exact Ubuntu source
  applicability and compilation still require validation.
- Historical four-gate P2P diagnostic methodology: same reference project's
  `pcie_p2p` knowledge base; implementation here is independent. Its
  `CONFIG_PCIE_P2P_LINK` claim was verified against Linux 7.0.0 and current
  upstream: the symbol does not exist; it is not used here.
- Upstream kernel: torvalds/linux commit SHAs pinned in
  `scripts/build-kernel.sh`; Ubuntu kernel packaging conventions
  (Debian Kernel Handbook, kernel-team docs).

## Public identity policy

This repository contains the maintainer's GitHub identity only (account name,
profile picture, and the `macpro2019localai` project branding in version
strings). Build machines, internal hostnames, network addresses and private
paths are intentionally excluded from source, metadata, debs (via injected
build identity) and documentation.
