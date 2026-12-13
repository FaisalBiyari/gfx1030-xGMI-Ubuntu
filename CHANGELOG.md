# Changelog

## Unreleased
- Correction 14: run 49072867170 compiled the kernel and collected all
  five exact archives but failed Rust payload validation. Pinned
  packaging rule and actual archive investigation corrected the
  verifier's directory assumption; require all 32 observed Rust
  members, and report all failed packages together. Run 49120190904
  verified the corrected Rust payload rules on all four historical
  archives. Launch corrected full-build probe 49120480862.
- Correction 15: run 49083548572 matched 70,272 actual common-header
  files and all four per-ABI configuration pairs. Record evidence.
  Add structural source-distribution gate for future binaries with
  exact source archives, Git tree, package configs and independent
  approved review/provenance digests. No actual distribution approved.
  Run 49120367443 passed 204 Python tests and two C++ reference tests.
  Keep all historical releases, assets and manifests unchanged.
- Correction 15: independently download/hash all 29 historical assets
  (920,305,369 bytes), verify all 21 Debian control identities, and
  inventory notice/configuration files without installing packages.
  Runs 49077710482 and 49077971613 confirm one published checksum
  mismatch: the v1.2.0 modules archive. Record both digests; do not
  change release assets or manifests. Add strict historical source
  candidate reconstruction from pinned tags and verified Ubuntu source;
  generated packaging and actual binary correspondence remain unverified.
- Run 49077910927 reconstructed all four historical patch-layer
  candidates; pin their tree/delta fingerprints. Extend historical
  inspection to common-header byte overlap and exact config hashes.
  Retain all historical binary downloads as directed by the maintainer;
  preserve original assets, manifests and tags while addressing the
  outstanding integrity and source-delivery obligations.
- Correction 15 (in progress): record historical release and asset
  metadata (21 Debian archives, eight other assets), verify all eleven
  upstream commit author/subject identities, document original license
  preservation and the unresolved corresponding-source requirement.
  Warn against historical binary installation. No release asset or tag
  changed; full source correspondence and third-party provenance remain
  open. Correction 14 full-build qualification continues independently.
- Correction 14 (in progress): replace the mutable builder source
  acquisition with an authenticated Ubuntu 7.0.0-44.44 source archive
  lock from snapshot 20261125T000000Z. Source qualification runs
  49030896349 and 49031023262 downloaded, checked and extracted the
  exact source archives. Require a fresh private workspace, clean Git
  checkout, approved complete dependency inventory, exact toolchain
  and explicit parallelism; no automatic APT changes or dependency
  installation by the builder.
- Record complete pristine/prepared source inventories and delta,
  source-derived kernel timestamp, neutral build identity, toolchain
  digests and complete output provenance. Preserve the five-package
  installer manifest; compare actual output bytes and required package
  metadata/payloads between independent builds.
- Add source acquisition and preparation CI, synthetic regression
  coverage and the build reproducibility guide. The observed 412-package
  reference closure is committed; run 49031203563 reached
  SOURCE_PREPARATION=PASS before cancellation during cleanup. Independent
  run 49031579553 passed matching source/tree/delta/toolchain checks.
- Pin all 412 binary dependency archives (600,766,878 bytes), verified
  from authenticated indices and actual archive bytes/metadata in runs
  49033328714 and 49033535523. Add exact shell bootstrap checksums,
  bounded acquisition, isolated local-only dependency preparation and
  archive-bound sealed provenance. The paired workflow requires both
  full independently built five-package bundles and rehashes them.
  Offline environment run 49033920028 passed with all four reference
  source/delta/toolchain hashes matching. Enhanced archive-bound run
  49034872172 also passed all four reference hash checks. Add bounded
  failure logs and read-only package member difference diagnostics;
  these do not waive strict package byte equality. Regression run
  49035274471 passed 182 Python methods plus two C++ reference tests.
  Full-build probe 49033507427 returned a successful kernel build
  command but failed exact common-header package collection; no sealed
  bundle was retained. Targeted run 49070336528 produced the expected
  common-header package name but the stock Debian version 7.0.0-44.44.
- Synchronize master and dpkg-facing changelogs, preserve timestamp,
  verify all five control names, and validate the actual common-header
  archive before full kernel compilation. Keep strict bundle checks
  and report observed filenames on failure. Revised preparation hashes
  independently matched in runs 49071658564 and 49071648653; pin all
  four fingerprints and check them before canonical full compilation.
  Run 49071648653 generated and validated the exact corrected common
  header archive. Launch full-build probe 49072867170 using the
  complete verified offline dependency archive environment.
  Run 49071684726 passed 193 Python tests plus both C++ reference tests.
- Public build workflows withhold unqualified binary bundles and full
  diagnostic artifacts. Independently rehash actual packages on each
  runner and compare strict allowlisted hash-and-size evidence; retain
  raw-archive comparison for private qualification. Run 49070455774
  passed 186 Python methods plus both C++ reference tests.
  Full sealed build and paired package reproduction remain outstanding.
  Do not treat the historical source pin as a current security baseline.
- Correction 13: add version-bound, explicit rank-group RCCL
  correctness tests for all-reduce, all-gather, reduce-scatter and
  broadcast in INT32, FP32, FP16 and BF16, with communicator identity
  and lifecycle checks, poisoned buffers and an exact CPU oracle.
  Exercise an independent GPU FP32 sharded GEMM and verify partial
  and reduced output. Route and application certification remain separate.
- Add an offline vLLM capture and strict reference/candidate comparator
  for reviewed local model manifests, software versions, PCI/HIP
  inventory, worker identity, exposed engine profile, repeated greedy
  tokens and predeclared logprob tolerance. Refuse missing, altered
  or inconsistent evidence. MATCH is not application attestation.
- Add examples and the ROCm/RCCL/workload guide. Host-only run
  49028823502 passed 149 Python methods and both C++ reference tests;
  compile-only run 47967654936 linked the gfx1030 HIP and RCCL workers.
  Real GPU execution, installed vLLM compatibility, physical routing,
  multi-process workloads and platform qualification remain release gates.
- Correction 12: add a separate HIP raw peer-memory numerical worker
  and bounded directed-pair runner. Check deterministic changing payloads
  and source/destination guard regions before and after each transfer;
  exercise SM reads/writes, peer copies with SDMA requested on/off,
  explicit host-staged controls and bidirectional submissions.
- Require exact development release, PCI and HIP identity evidence,
  explicit test/skip pair classification, finite timing and complete
  checked-word counts. Stop on failed cases, malformed evidence, timeouts
  or sampled identity changes; skipped pairs or missing bidirectional
  coverage cannot produce a full numerical PASS. Write exclusive private
  evidence reports. Physical route and actual copy engine remain UNVERIFIED.
- Add the numerical qualification guide, example plan and host-only
  regression tests. Run 47908361957 passed 119 Python methods and the
  compiled C++ pattern regression. Compile-only run 47910139798 built and
  linked the gfx1030 worker using Ubuntu 26.04 distribution HIP 7.1 and
  Clang 21.1.8. Real GPU execution, SDMA and physical routing, patched
  kernel build/boot and workload qualification remain release gates.
- Correction 11: replace heuristic kernel and P2P verdicts with shared
  read-only explicit-inventory evidence checks. Validate exact running
  release, package/config/module metadata, PCI identity, assigned BAR
  geometry, VRAM, KFD identity, reciprocal registered hive membership,
  geometry logs and stable repeated inventory. Report missing evidence,
  policy failures and experimental options separately. No universal
  four-node hive or 32 GiB BAR requirement remains.
- Require a reviewed expectation JSON for metadata PASS. Return 1 for
  failure and 2 for incomplete evidence; the P2P wrapper never certifies
  transfers and reports NOT_TESTED unless metadata fails. Retire the
  global BAR/hive overrides; --strict remains a compatibility no-op.
- Add standalone V620 and independent-hive example profiles, regression
  coverage and the hardware qualification guide. GitHub Actions run
  47893216940 passed six synthetic suites (103 tests, including 26
  hardware tests). Actual kernel build, boot, driver integration, physical
  qualification and numerical peer transfers remain unverified.
- Correction 10: replace the disabled all-in-one installer body with an
  inert retirement notice; preserve its original implementation in Git
  history. No project systemd promotion service is installed or enabled.
- Add a read-only legacy automation audit of known unit files, activation
  links, aliases, helper references, pending state and live systemd manager
  evidence. Require a clean audit for installation, managed boot operations
  and native ACS discovery/planning/verification. Keep retirement manual
  and document recovery when managed rollback is blocked by a conflict.
- Add the legacy migration guide and 13 synthetic tests. All five relevant
  regression suites pass (77 tests). Actual Ubuntu systemd migration and
  boot recovery remain unqualified. Historical release assets unchanged.
- Correction 9: add stable GRUB entry and boot-file validation, conservative
  saved-default layout checks and a persistent root-private boot journal.
  Require an observed known-good one-shot boot before package installation;
  record install intent and verify the saved fallback after hooks.
- Provide separate trial scheduling, trial confirmation, promotion with
  operator-approved qualification receipt, rollback and journal archival.
  Preserve both kernels and never reboot automatically. Reject unexpected
  boot identity, configuration, entry or environment changes. Add 14
  synthetic regression tests and the GRUB qualification guide. Actual GRUB,
  package-hook and boot/recovery qualification remain pending.
- Correction 8: require a trusted SHA-256 of the exact five-package checksum
  manifest, validate pinned ABI/version, architecture, control metadata and
  required payloads, and install only from private staging. Check the modules
  package's IOMMU configuration. Reject stale or existing target ABIs, unsafe
  boot state, unresolved companion dependencies, detected omitted-module use
  and unexpected APT actions; verify actual installed packages and holds.
- Fix builder report staging, require fresh output and exact package selection,
  and request the Ubuntu companion-dependency build switch rather than
  repacking finished archives. Add package qualification and 24 synthetic
  regression tests, including fail-closed storage evidence and omitted
  companion module checks. Boot management is separate (Correction 9).
  Full pinned build, real installation and hook/boot
  recovery qualification remain pending; historical releases unchanged.
- Correction 7: preserve translated default DMA and add a read-only IOMMU
  baseline audit. Reject known unsafe or ambiguous boot and VFIO options,
  persistent experimental options and unqualified installation environments.
  Check Mac Pro T2/Apple NVMe translated-domain evidence; distinguish protected
  VFIO assignment from global identity DMA. No automatic boot-policy changes.
- Inspect the target image configuration in the builder and installer;
  require translated defaults, built-in IOMMU/interrupt-remapping support
  and no forced/nonempty built-in command line. Share policy checks with
  ACS planning and existing verifiers. Add the IOMMU qualification guide
  and 10 synthetic tests; the existing 16 ACS tests still pass.
  Full pinned build, package installation, physical storage, VFIO and boot
  qualification remain pending. Historical release binaries are unchanged.
- Correction 6: preserve stock ACS by default; remove automatic and persistent
  ACS apply paths, disable historical v07 execution, and audit known legacy
  boot sources before installation. Provide a read-only native ACS planner
  with explicit GPU approval, PCI/ACS snapshot, exact identity/ownership,
  closed translated endpoint groups and switch-only path selectors.
- Verify expected scoped ACS control transitions after a temporary boot;
  do not equate an ACS option or diagnostic result with correct peer DMA.
  Add 16 synthetic regression tests and ACS qualification/migration guide.
  Physical isolation, performance and boot/lifecycle tests remain pending.
- Correction 5: make the reference V620 120 W minimum PPT extension
  experimental and default off. Require explicit driver-load opt-in, exact
  PCI/ASIC/SMU identity, eligible AC non-VF operation, successful live PPT
  query and coherent stock 250 W minimum. Preserve current/default/maximum
  limits and original SMU setter error handling; guard below-stock requests.
- Verify the two-file patch in a staging tree, update its checksum and
  provenance, add C mock regression coverage and power qualification guide.
  No automatic cap write, existing binary change or physical qualification.
- Correction 4: replace the global native P2PDMA whitelist bypass with strict
  0/1 parsing, exact indexed GPU identities and explicit unordered pair edges.
  Require native x86, the same host bridge, eligible endpoints and successful
  AMDGPU ownership. Revoke future local grants on unbind, removal or other
  driver ownership; do not cache the local exception by BDF.
- Extend the composed VM/native regression tests and document migration and
  physical qualification. The old flag alone no longer enables the bypass.
  Existing binaries are unchanged; no new kernel build or physical validation.
- Correction 3: replace automatic guest host-bridge relaxation with explicit
  `p2pdma_vm_pair` opt-in for detected x86 KVM and selected AMD GPUs. Validate
  all pair identities before binding, reject invalid policies, hold device
  references, avoid caching exceptional grants by BDF, and prevent the legacy
  native-host force override in detected guests.
- Stage both P2PDMA patches in order; add a C mock regression harness and
  VM qualification guide. Existing releases do not implement the new policy;
  full pinned kernel compilation and physical qualification remain pending.
- Correction 2: add upstream PCI commit 8cb081667377 (head alignment for
  composite resources); retain the conservative large-BAR workaround as a
  checksummed patch and validate alignment before bit scanning.
- Stage the ordered full-SHA PCI series before changing the source, verify
  its manifest and file digests, and emit PCI-SERIES.json. Add executable
  arithmetic/staging regression tests and a hardware qualification plan.
- Correction 1: restrict Navi 21 XGMI discovery to Apple MPX candidates,
  validate active fabric geometry and local VRAM, reject inconsistent or
  duplicate hive membership, and require actual shared hive registration.
- Refresh IFLB patch SHA256 and verify exact forward/reverse application.
- Add mock-register C regression tests and a physical qualification plan.
  The v1.3.0 release binaries are unchanged; compile and hardware gates remain pending.

## v1.3.0 (2026-11-27)
- ABI 4344 (`7.0.0-4344-generic`), builder `CUSTOM_ABI_NUM` now env-overridable.
- NEW: `patches/suite/p2pdma-bare-force.patch` — `p2pdma_force_host_bridge` boot flag
  (default OFF, upstream behavior unchanged without it): relaxes the P2PDMA host-bridge
  gate for bare-metal rigs whose switch/bridge combo is absent from the kernel whitelist.
  VALIDATED on Mac Pro 2019 + 8x V620: same-backplane P2P 12.22-12.23 GiB/s SM copies
  (10.47 GiB/s SDMA), cross-backplane control 6.11 GiB/s = carrier x8 Gen3 uplink physics.
  Required combo: per-device identity IOMMU groups + hardware ACS redirect clear +
  `iommu=nopt` cmdline (global pt/off panics the T2 ANS2 NVMe on this platform).
- Carries v1.2.0's `p2pdma-vm-guest.patch` (hypervisor-gated; in-VM peer copies
  4.2-4.9 GiB/s — VM ceiling is topology-bound).
- Builder: custom-ABI dependency strip (stock-only `linux-main-modules-{zfs,v4l2loopback}`
  deps removed from `linux-modules` debs pre-checksum) — fixes `dpkg -i` failures.
- Kernel is one of FOUR required elements for >10 GiB/s bare-metal P2P; boot-time
  surgery automation was referred to as `bare-p2p.service` in the historical
  notes. No maintained unit is supplied on main; see legacy migration.
  This historical recipe is not a supported development configuration.

## v1.2.0
- p2pdma VM-guest patch, ABI 4145, in-VM P2P enablement (host half: gfx1030-xGMI-pve repo).

## v1.1.0 / v1.0.0
- IFLB XGMI hive suite, V620 power floor, PCI bridge-window fixes.
