# Technical notes

## 1. XGMI hive for Sienna Cichlid (IFLB)

The development patch is intentionally narrower than v1.3.0. Apple MPX
Navi 21 GPUs may expose an Infinity Fabric connection between dies or modules.
The driver must not infer a fabric solely from GC IP 10.3.0.

- `gmc_v10_0.c`: eligibility requires Sienna Cichlid, GC IP 10.3.0,
  AMD vendor 1002, Apple subsystem vendor 106b, PCI device 73ab
  (W6800X/W6800X Duo) or 73a2 (W6900X), and no SR-IOV VF.
- `gfxhub_v2_1.c`: reads the LFB control, segment-size and framebuffer
  base/top registers. PF_MAX_REGION=0 clears the custom support flag and
  leaves ordinary VRAM placement unchanged. Otherwise require 2–4 nodes,
  node ID < node count, a nonzero segment, readable registers, a PSP IP block,
  and an aperture large enough for all reported segments. The top register
  describes the inclusive final 16 MiB block. Invalid active geometry
  returns EINVAL before memory placement.
- GMC initialization validates the actual local VRAM size against the
  segment and checks the aperture against the MC address limit.
- `amdgpu_xgmi.c`: rejects duplicate physical or firmware node IDs,
  inconsistent segment/count values, and excess membership before adding
  a Navi 21 node to a hive. For Navi 21 peer access, matching firmware hive
  IDs alone are insufficient: devices must share the registered hive object.

A discovery log indicates register geometry, not successful peer traffic.
Firmware hive identity and full membership must be confirmed independently.
Multiple independent hives must never be treated as one global hive.
Full-device VFIO passthrough remains eligible if the guest sees the required
PCI identity and the complete physical hive. No special handling is enabled
for V620, standard W6800, RX 6800/6900, or other non-MPX cards by this patch.

These changes have mock-register regression coverage, not yet a completed
Ubuntu kernel compile or physical hardware qualification. See
[XGMI-QUALIFICATION.md](XGMI-QUALIFICATION.md).

## 2. Large Resizable BARs behind PCIe switches

A W6800X Duo die may require a 32 GiB prefetchable BAR; the actual BAR
requirement is hardware-dependent. The Linux 7.0 PCI bridge sizing code
introduced by `3958bf16e2fe` uses:

```c
size += max(r_size, align);
```

This can undercount gaps between composite child bridge windows. In a
simple descending-alignment layout, two child windows each 32 GiB + 2 MiB
with 32 GiB alignment need a span of 96 GiB + 2 MiB from an aligned start,
while the original sum is 64 GiB + 4 MiB.

The unreleased development suite preserves the local conservative padding
workaround as a standalone checksummed patch:

```c
size += ALIGN(max(r_size, align), align);
```

This example reserves 128 GiB, more than the minimum needed. This is
deliberately conservative, not an optimal placement algorithm; it can
reject a topology that would fit with tighter packing. Ordinary power-of-two
BAR sizes with matching alignment are unchanged. Zero/non-power-of-two
alignment is rejected before bit scanning, and the alignment order uses
`__ffs64`. The upstream limits on supported alignment orders remain.

The 11 upstream patches are ordered by full commit identity in
`patches/pci-series.txt`. The last upstream commit, [8cb081667377](https://github.com/torvalds/linux/commit/8cb081667377709f4924ab6b3a88a0d7a761fe91),
corrects head-alignment accounting so composite resources do not count as
head-fill atoms. The local patch follows it. The builder checks checksums,
stages the whole PCI series separately, checks forward/reverse applicability
at each step, and copies changed files into the source tree only after the
whole series validates. It records pre/post file digests and patch status
in `PCI-SERIES.json`. Reuse of a partially or previously patched tree may
be rejected; use a fresh pinned workspace.

Optional/hotplug resource sizing and the general upstream placement
algorithm are not redesigned by this patch. No host MMIO capacity is
created; actual aperture exhaustion must remain an allocation failure.
Full compilation and hardware qualification are required. See
[PCI-QUALIFICATION.md](PCI-QUALIFICATION.md).

## 3. Package normalization

- Custom ABI numbering: `4000 + stock ABI number` (e.g. stock `-44` becomes
  `-4044`), keeping package names distinct from archive packages while
  preserving apt metadata conventions.
- Historical release packages were repacked to omit archive-only companion
  dependencies. The development builder requests `do_linux_main_modules_depends=false`
  at control generation and build time; sealing refuses unresolved companion
  dependencies rather than rewriting the resulting packages. The exact pinned
  packaging must still be build-qualified.
- Builds are performed with `KBUILD_BUILD_USER=builder` and
  `KBUILD_BUILD_HOST=localhost` so no build-machine identity is embedded in
  the kernel banner.

## 4. VFIO / virtualization behavior

- Under VFIO passthrough the 32 GiB aperture may appear as **Region 0**
  instead of Region 1 on bare metal, depending on host-side BAR sizing;
  `verify-kernel.sh` accepts the largest 64-bit prefetchable region.
- With `rombar=0` (recommended for passthrough), the guest logs
  `ROM [??? ...]: can't assign; bogus alignment` per device. This is
  cosmetic and independent of the bridge-window fix.
- On Proxmox hosts, PVE kernels based on the same defective sizing must be
  avoided until the upstream fix lands; pin the host to a 6.x PVE kernel and
  run this kernel in the guest.

### 4.1. Development VM P2PDMA policy (Correction 3)

The historical guest patch automatically relaxed the host-bridge whitelist
for pairs under one virtual bridge. Virtual topology does not establish
physical routing, host DMA mappings or ownership. The replacement is off
by default and only adds an exception after ordinary Linux host-bridge
checks reject the path; upstream-approved paths and XGMI remain independent.

- Only detected x86 KVM guests qualify. Each endpoint requires the full
  guest BDF and vendor/device/subsystem vendor/subsystem device tuple.
  Initial candidates: reference V620 (1002:73a1:1002:0e34) and Apple MPX
  1002:73ab or 1002:73a2 with subsystem vendor 106b.
- Both endpoints must be distinct registered, connected, trusted PCIe
  display endpoints without VF identity or active VFs and share a virtual
  host bridge. These checks cannot establish host isolation or routing.
- Repeated `p2pdma_vm_pair` parameters authorize explicit unordered pairs
  (up to 32, subject to boot command-line limits). Any malformed, duplicate,
  unresolved or ineligible entry rejects the entire local policy.
- Late-init binding holds references to device objects for the boot, not
  reusable BDFs. Bound pairs are recalculated on mapping lookup; the local
  exceptional mapping result is not cached by BDF. Existing DMA mappings
  are not revoked, and upstream cache/lifecycle handling is unchanged.
- The native-host exception is separately restricted by Correction 4
  (below). Detection is not attestation; hidden hypervisor identity is
  unsupported.

Apply both P2PDMA patches in order to fresh pinned source, using the staged
builder. Full compilation, early/late driver-probe ordering, numerical
transfers and lifecycle tests remain mandatory. See
[VM-P2PDMA-QUALIFICATION.md](VM-P2PDMA-QUALIFICATION.md) for the exact
boot-option syntax, host evidence and positive/negative test gates.

### 4.2. Native P2PDMA policy (Correction 4)

The old global bypass ignored the value of its boot parameter, including
zero, and returned an erroneous nonzero success result from the early
parser. The replacement accepts exactly one 0 or 1 and requires explicit
identity-bound GPU declarations and pair edges for any local exception.

The native policy reuses the fixed-width PCI identity parser and candidate
checks from the preceding VM patch. It binds up to 16 PCI device objects
at late init and requires every declared index to have an explicit edge.
Only detected native x86 and same-physical-host-bridge pairs qualify. An
edge grants no permission to other or transitive pairs. The compact indexed
syntax permits eight GPUs and all 28 independently qualified edges within
the x86 command-line budget when sufficient bytes remain.

The policy tracks AMDGPU ownership with a PCI bus notifier. Unbound
endpoints are pending until successful AMDGPU bind; non-AMDGPU ownership,
unbind or removal permanently revokes the affected local grants for this
boot. Driver-name inspection takes place under the device lock or bound
notifier. The device references and edge table are fixed after init.
Bound edges bypass the BDF mapping cache on lookup; a local exceptional
result is not cached. The normal upstream decisions are not overridden.

These checks do not attest physical routing, DMA isolation, IOMMU groups
or in-flight mapping safety. Host qualification and cold/warm boot,
ownership lifecycle, driver ordering, numerical correctness and bandwidth
tests remain mandatory. The patch does not change ACS or IOMMU policy.
See [BARE-P2PDMA-QUALIFICATION.md](BARE-P2PDMA-QUALIFICATION.md).

## 5. GPU peer-to-peer over PCIe switches (Correction 6)

ACS request/completion redirection and egress control can prevent or
redirect direct peer transactions. Relaxing ACS may permit a switch-local
route, but can also weaken DMA isolation. Stock ACS is the default.

The installer no longer configures ACS. Its preflight audits known GRUB
sources and the running command line for legacy overrides; it does not
remove them. The v07 all-in-one filename is an inert retirement notice; the old
implementation remains in Git history.
The current configuration helper is read-only: report, clean-source check,
explicit trial plan and post-boot verification. There is no persistent
apply or runtime register-write mode.

Planning requires detected native x86_64, explicit GPU identities and
AMDGPU ownership, no active VFs or passthrough ownership on the host, and
closed, translated endpoint IOMMU groups. A selected subtree may contain
only eligible GPUs, supported companion audio and the necessary bridges.
Root-port selectors, external/hotplug paths and unrelated endpoints are
excluded. Consent is tied to a reviewed PCI/ACS snapshot. The plan uses
semicolon-separated physical PCI function paths, not a comma-separated
BDF list, and preserves the original control state for comparison.

A temporary boot-time option may be used only on independently qualified,
dedicated trusted hardware. Verification checks the exact option, unchanged
device identities/ownership, group closure and expected control changes
within the selected scope. This is not runtime isolation enforcement,
a signed authorization, or proof of routing. The path may change before
early PCI enumeration. Do not reassign or hotplug devices during trials.
Numerical peer transfers, physical isolation and performance remain
separate qualification gates.

See [ACS-QUALIFICATION.md](ACS-QUALIFICATION.md) for migration, usage and
required evidence.

## 6. V620 minimum power limit floor (Correction 5)

The historical patch unconditionally lowered the driver-computed minimum
to 120 W for the reference V620 PCI tuple. Firmware acceptance of 120 W
was not qualified by this project. The development implementation is
disabled by default and requires the read-only driver-load parameter
`amdgpu.v620_min_powercap_120w=1`.

The extension is limited to PCI tuple `1002:73a1:1002:0e34`, Sienna
Cichlid, MP1 IP 11.0.7, enabled SMU power management, AC power, and
eligible non-VF devices without active VFs, untrusted or disconnected
status. A successful live SMU PPT query, both bound outputs, a computed
stock minimum of exactly 250 W, and coherent, representable percentage
and maximum calculations are required. The checks gate only the local
extension; the existing stock calculations are not redesigned.

Only the reported minimum is lowered. Current, default and maximum
limits are unchanged by the extension, and no cap is written
automatically. There are no changes to VBIOS, firmware tables, voltage,
fan or thermal protections. An SMU-context flag records that the range
was extended. The backend setter rechecks below-stock requests against
current eligibility, the PPT feature and the cached bounds, and delegates
accepted requests to the original SMU setter, preserving firmware errors.
It does not restore a previously applied cap if eligibility changes.

Full-device VFIO is not proof of host power ownership. The parameter
applies to all eligible reference boards initialized by the driver.
The 120 W range, physical thermal behavior and reset/resume recovery
require independent qualification; do not enable the option on
unqualified hardware. See [V620-POWER-QUALIFICATION.md](V620-POWER-QUALIFICATION.md).

## 7. IOMMU policy and safe default configuration (Correction 7)

The development tools preserve translated DMA by default and do not write
IOMMU arguments, module settings, group types or device bindings. On x86,
Linux v7.0's `iommu=nopt` requests translated default DMA domains;
`iommu.passthrough=0` selects the same default-domain policy. Neither
prohibits protected VFIO device assignment. Global identity DMA
(`iommu=pt`) is distinct from device-specific VFIO domains.

The shared read-only policy module, `scripts/iommu_policy.py`, checks
reviewed literal boot options, rejects unsafe or ambiguous IOMMU/VFIO
settings, and audits known persistent GRUB and modprobe configuration.
The installer also refuses baseline experimental P2PDMA and V620 options.
Known active and persistent ACS overrides are handled by the ACS audit.
These are conservative scans, not shell interpretation or isolation
attestation; custom boot scripts and initramfs contents require review.

Both the builder and installer validate the modules package's exact regular
boot/config member as part of the sealed bundle, without extracting it. They require
built-in IOMMU support, Intel/AMD IOMMU drivers and interrupt remapping,
one translated default-domain mode, and no forced or nonempty built-in
boot arguments. A compiled translated lazy default is accepted; an
explicit lazy-invalidation override is outside the reviewed option set.
This is configuration evidence, not proof of the actual running binary.

Native MacPro7,1 and visible Apple NVMe controllers receive additional
translated-default checks. Visible Apple NVMe candidates must report
DMA/DMA-FQ group evidence; missing storage remains unqualified.
Historical T2 storage failures with global pt/off are not reproduced
by this change. A guest need not expose a virtual IOMMU; host-side
interrupt remapping, actual VFIO mappings and exclusive device ownership
must be verified independently. The installer refuses containers and
uncertain virtualization detection.

The ACS planner shares the IOMMU policy checks, and both existing
verifiers report policy findings without claiming physical isolation.
The installer and boot-entry promotion workflow still require separate
review. See [IOMMU-QUALIFICATION.md](IOMMU-QUALIFICATION.md) for exact
baseline checks, limitations and physical qualification gates.

## 8. Installer and package integrity (Correction 8)

The development bundle specifies five exact package names and architectures,
one ABI, and one version derived from the pinned source upload. The
validator checks control metadata and required payload members, including
the target modules configuration. Exactly one checksum manifest must
cover the five packages. The installer requires an independently approved
manifest digest and copies only regular files into private staging before
validation. Subsequent installation uses those staged bytes.

The builder rejects stale output, collects exactly one candidate per
package, validates payloads and seals the final bundle. It requests the
Ubuntu companion-dependency build switch instead of rewriting finished
archives. The installer refuses detected dependencies on omitted ZFS and
video companions, an existing target ABI, incomplete dpkg state,
unreadable or enabled UEFI Secure Boot, a pending boot trial and an APT
simulation with unexpected package actions. It verifies installed
metadata, expected boot files, AMDGPU module availability and holds.

Digest validation is not publisher authentication. Trusted code and
package origin, actual archive contents and full pinned build qualification
remain essential. The simulation is not transactional and normal kernel
hooks can update initramfs and GRUB. The installer does not promise
rollback. The managed boot workflow is separate and requires a known-good
probe before installation. See [PACKAGE-QUALIFICATION.md](PACKAGE-QUALIFICATION.md).

## 9. GRUB trial, promotion and rollback safety (Correction 9)

The managed boot tool checks the generated saved-default header, unique
advanced entry IDs, exact kernel/initramfs paths, filesystem UUID and
running kernel arguments. It accepts only the reviewed plain ext4 boot
layout and refuses unsupported retry paths. A known-good one-time boot
probe must be observed before installation; userspace grubenv writes
alone are not proof of bootloader consumption.

The root-private journal records the machine, boot identities, approved
package manifest, fallback and target entry snapshots and generated
configuration digest. The installer shares its lock, records intent
before dpkg, and verifies the original saved default after package hooks.
Journal writes use fsync and atomic rename; grubenv and journal writes
are not a joint transaction. Arming, installing, promoting and rollback
intent states expose interrupted operations.

Trial scheduling preserves the saved fallback. Confirmation requires a
new boot into the exact target with the one-time entry consumed.
Promotion requires a matching operator-reviewed qualification receipt
and digest from the observed trial boot, exact package metadata, holds,
boot evidence and unchanged fallback. Receipt gate values are operator
assertions, not independently executed physical tests.

Rollback checks the recorded fallback and refuses unrelated selections;
it restores the saved entry without validating the failed target or
removing packages. No automatic reboot, watchdog, raw environment restore
or global GRUB configuration rewrite is provided. Real boot, package
hook and recovery qualification remains pending. See
[GRUB-QUALIFICATION.md](GRUB-QUALIFICATION.md).

## 10. Legacy installer and systemd workflow consolidation (Correction 10)

The current branch has one maintained package installer and one explicit
boot manager. The historical all-in-one filename no longer contains
the embedded build, ACS, GRUB, systemd or reboot implementation. The
original source remains in history, and historical releases are unchanged.

The old v07 first-boot service could update GRUB and promote or restore
a kernel using its own pending state. The current workflow does not
install any replacement automatic promotion unit. A pre-existing unit
would bypass the managed journal, so the installer and every managed
boot transition require a clean legacy automation audit. The status
action remains available for inspection. Native ACS discovery, planning
and verification share the audit; the ACS clean-source check separately
checks boot parameters.

The read-only policy checks known legacy filenames, helpers, pending
state, activation links, drop-ins and literal references in system
unit paths, and inspects the live manager's loaded units, properties
and jobs. It refuses ambiguous or unavailable evidence. An inactive
definition still blocks migration; a direct mask does not conceal
underlying known artifacts. The audit does not execute discovered
helpers or stop, disable, delete or rewrite anything. It cannot attest
arbitrary administrator-created automation or prevent concurrent changes.

Retirement is a separate reviewed operator procedure with backups and
a maintenance console. Old logs and backups do not qualify a new
journal. Managed rollback is also blocked by a detected legacy
conflict; use manual recovery if the conflict cannot safely be retired.
See [LEGACY-MIGRATION.md](LEGACY-MIGRATION.md). Actual systemd/GRUB
migration remains unqualified; synthetic regressions are not a physical
or live-manager qualification.

## 11. Kernel and hardware evidence verification (Correction 11)

The shell entry points share the read-only `scripts/hardware_verify.py`
implementation. The verifier compares the observed development ABI,
package metadata, Ubuntu version signature, kernel configuration and
AMDGPU module metadata with the expected environment. It reads PCI sysfs
resource rows instead of parsing localized lspci output; memory decode,
assigned aligned 64-bit prefetchable BARs and nonoverlap are checked.
Per-device VRAM and visible-VRAM minima are independent of BAR minima.

A versioned expectation JSON identifies every visible AMD display GPU
by full BDF and PCI/subsystem identity, expected KFD architecture, minimum
aperture/VRAM and the exact partition of registered XGMI hives. The
verifier correlates PCI and KFD identities through DRM render nodes,
compares reciprocal sysfs hive membership and physical node IDs with
per-device geometry logs, and repeats the PCI/KFD samples. A KFD hive
identifier alone does not establish an actual registered hive. PCIe-only
GPUs require no hive, and no universal BAR size or hive size is assumed.

Legacy automation, IOMMU and ACS diagnostics are included, but these are
not proofs of physical isolation. Known experimental boot/power options
remain incomplete for baseline qualification. A scoped ACS trial requires
its reviewed plan and independent qualification. No peer DMA is issued.

The kernel verifier returns 0 for metadata PASS, 1 for FAIL and 2 for
INCOMPLETE. The P2P wrapper never returns a successful transfer verdict:
it returns 1 for failed metadata or 2 with P2P=NOT_TESTED. Discovery
without expectations cannot pass. The historical --strict flag is a
no-op and the global BAR/hive environment overrides are retired.

See [hardware qualification](HARDWARE-QUALIFICATION.md) for the schema,
example configurations, commands and evidence limitations. Synthetic
fixtures are not physical hardware or binary attestation. Numerical peer
transfers, collective/workload validation and actual platform
qualification remain separate release gates.

## 12. Raw GPU peer-memory numerical validation (Correction 12)

The metadata-only shell verifiers remain independent of the numerical
qualification tools in `validation/`. The HIP worker allocates separate
non-managed device buffers, validates allocation ownership, and initializes
each payload with a deterministic changing seed and a complemented target.
Independent source/target guard regions and all payload words are checked
before and after every transfer, including both directions in a
bidirectional case. Every HIP API call and synchronization must succeed.

The SM write case executes on the source GPU and writes destination VRAM;
the SM read case executes on the destination and reads source VRAM.
Runtime copy cases call hipMemcpyPeerAsync with peer SDMA requested on
or off in a fresh process. This requests a runtime policy, not an observed
engine. The staged control performs explicit device-to-pinned-host and
host-to-device copies. It cannot replace a failed peer case.

The Python scheduler binds the approved PCI identities and exact release
to explicit ordered pairs, validates HIP BDF/architecture inventory,
bounds sizes, iterations, case count and worker execution, and rejects
malformed, mismatched or partial worker results. Skips and omitted
bidirectional coverage produce an incomplete verdict. The report records
per-case checked-word counts, synchronized wall-clock throughput,
runtime options, boot and source/worker identities. It does not establish
a physical isolation boundary, continuous ownership or a signed
attestation. Every peer route is UNVERIFIED absent independent evidence.

The synthetic regressions passed (run 47908361957: 119 Python test
methods and the C++ pattern executable). Compile-only run 47910139798
built the gfx1030 worker using Ubuntu 26.04 HIP 7.1 and Clang 21.1.8,
with an observed HIP fat binary. Actual transfer execution, physical
routing, SDMA engine confirmation and workload qualification remain
unverified. See [numerical P2P qualification](NUMERICAL-P2P-QUALIFICATION.md)
for the explicit matrix, controls, exit codes and independent evidence
requirements.

## 13. ROCm, RCCL and workload qualification (Correction 13)

The single-process RCCL worker creates explicit ordered rank groups
and verifies communicator rank/count/device mapping each epoch.
It exercises all-reduce, all-gather, reduce-scatter and broadcast
in INT32, FP32, FP16 and BF16 using bounded integer-valued fingerprints,
poisoned receive buffers, independent guard regions and an exact CPU
oracle. It also executes a small FP32 GPU sharded matrix multiplication
followed by all-reduce and verifies partial and final outputs.
The supervisor checks exact development ABI, PCI identities, HIP/RCCL
runtime versions, worker digest, complete result counts, bounded
process execution and sampled inventory stability. It does not infer
physical routing, actual engine use or multi-process framework success.

The offline application capture is a separate bounded vLLM workflow.
It verifies a reviewed manifest covering the complete local model
directory, requires explicit PCI and HIP inventory and worker digest,
matches installed version strings and checks exposed engine profile
settings. Repeated fresh processes capture greedy token IDs and
selected-token logprobs. The comparator requires an independent
single-GPU known-good reference, distinct boots, identical approved
model/plan and runtime settings, and exact token agreement with
predeclared score tolerance. A comparison MATCH is not signed
attestation, proof of network isolation or application certification.

Host-only run 49028823502 passed 149 Python methods plus both C++
reference tests, including mocked vLLM API and model-manifest tests.
Compile-only run 47967654936 linked the gfx1030 HIP and RCCL workers
using Ubuntu 26.04 distribution HIP/RCCL 7.1 and Clang 21.1.8.
Actual installed vLLM execution, GPU collectives, physical routing,
multi-process workloads and platform qualification remain unverified.
See [ROCm, RCCL and workload qualification](ROCM-RCCL-WORKLOAD-QUALIFICATION.md).

## 14. Reproducible kernel build and packaging (Correction 14)

The builder consumes an independently approved archive lock and
complete installed-package inventory. Canonical source bytes are
pinned to the authenticated 20261125T000000Z Ubuntu archive snapshot,
linux 7.0.0-44.44; extraction is always fresh. It neither installs
dependencies nor changes APT configuration. The reviewed checkout,
patch checksums, exact ABI and toolchain, regenerated Debian control
and build-dependency checks are mandatory. Build identity and timestamp
are neutral and source-derived; parallelism is explicit.

Complete file/directory/symlink inventories before and after source
preparation describe the transformation, including generated packaging
files. The output preserves the five-package installer checksum format
and adds full source, dependency, toolchain and artifact provenance.
The comparator verifies real directory contents and package hashes
before comparing inputs and output bytes. It cannot establish trusted
independent provenance or hardware correctness by itself.

See [build reproducibility](BUILD-REPRODUCIBILITY.md). Authenticated
source download, archive verification and extraction passed. The 412-package
reference dependency closure and actual patch/control preparation were
observed in run 49031203563, which emitted SOURCE_PREPARATION=PASS
before cancellation during cleanup. Synthetic regressions cover input
refusal, dependency drift, source deltas and artifact comparison.
Independent locked preparation run 49031579553 passed with identical
pristine and prepared source inventories, delta and toolchain evidence.
The binary archive lock binds all 412 dependency versions to
authenticated Ubuntu archive identities and SHA-256 values; actual
archive downloads and Debian metadata passed in runs 49033328714
and 49033535523. The new disposable offline preparation path uses
only verified read-only archives and empty APT source/index lists.
Archive evidence is incorporated into sealed build provenance when
supplied; paired qualification requires matching archive locks.
The explicitly triggered paired workflow uses independent runners,
distinct workspaces and rehashes actual package bytes on each runner.
For public repositories only minimal allowlisted evidence is retained;
no raw bundles or full diagnostic artifacts are uploaded. A public
hash match is not a separate raw-archive rehash or attestation. Offline installation and source preparation passed in run 49033920028;
all four reference source/delta/toolchain hashes matched. The stricter
archive-bound preparation uses the same acquisition and archive inputs
as the paired workflow; run 49034872172 passed all four reference hash
checks. The read-only package difference diagnostic verifies both sealed
bundles and streams archive members to compare content, metadata and
ordering. Matching member inventories cannot waive differing archive
bytes; encoding differences require separate investigation. Run
49033507427 returned a successful kernel build command but failed exact
common-header package collection before bundle sealing. Targeted probe
49070336528 reproduced the problem: correct package name and architecture,
stock Debian version 7.0.0-44.44. The revised builder synchronizes the
master and active dpkg changelogs before generating control, preserving
the source timestamp, verifies all five expected control packages,
then validates the actual common-header archive before full compilation.
Runs 49071658564 and 49071648653 reproduced all four revised
preparation hashes, now pinned in build-locks/prepared-source.SHA256SUMS.
Run 49071648653 produced and validated the correct common-header
archive including its custom Debian version and required payload.
The canonical full builder checks the pinned preparation hashes before
compilation. Full-build probe 49072867170 has been launched.
Full sealed build and paired clean-room reproduction remain unqualified.
