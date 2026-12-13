# Correction 8 — Package integrity and installation qualification

Status: unreleased development source. Synthetic Debian package tests
are not a full pinned Ubuntu build, real installation, or boot test.
Existing release binaries are not eligible for the development installer.

## Exact bundle and trust boundary

Use a reviewed checkout and a trusted build or release origin. The
installer runs privileged code and Debian maintainer scripts. Do not
run it from an untrusted or concurrently writable checkout.

The development ABI defaults to 4345; a fresh explicitly selected ABI
from 4345 through 4999 is supported by the bundle specification.
Every package must use the same version, derived from that ABI and
the pinned source upload: for 4345 it is
`7.0.0-4345.44+macpro2019localai+iflbpcidyn10`.

Exactly five .deb files are required: common headers (all), generic
headers, Rust libraries, modules, and unsigned generic image (amd64).
Both the filenames and embedded control metadata must agree. Required
payload checks include the image, modules package config and System.map,
AMDGPU module, header release and symbols, common header and Rust library.
For the pinned Ubuntu 7.0.0-44.44 packaging, the Rust package must
contain all 32 observed regular payload members at
usr/src/linux-lib-rust-<kernel release>/rust/. These include generated
bindings, Rust metadata (.rmeta), object files, procedural macro shared
libraries and the observed proc-macro dependency .rlib files. Only
exports_bindings_generated.h may be empty, as observed in all four
historical builds. The old generic-header directory assumption was
incorrect. Historical archive layout checks do not admit old ABIs to
the development installer. Final validation reports all independently
detected package failures and rejects the whole bundle if any fail.
These are structural checks, not a certification of executable content.
The expected Ubuntu packaging layout must be confirmed with the actual
pinned build; if it differs, stop and review the evidence.

Exactly one SHA256SUMS or SHA256SUMS.txt must cover exactly these five
files. Extra entries, duplicate names, paths escaping the directory,
special files, symlinks and mismatched digests are rejected. Obtain the
manifest's SHA-256 through an independently authenticated or otherwise
trusted channel. Do not use a hash calculated from an untrusted download
as evidence of its authenticity. A digest does not substitute for release
signatures, build attestation or package review.

The development builder validates output and emits SHA256SUMS and
MANIFEST.txt, including the manifest digest. The separate full build
provenance record binds source, dependency, transformation, toolchain
and output hashes. See [build reproducibility](BUILD-REPRODUCIBILITY.md).
The installer checksum manifest still contains exactly five .deb entries. Authenticate the builder's
output separately. The historical releases use different ABI/version
metadata and may have different manifest names; this installer refuses
them instead of silently interpreting them as corrected development builds.

## Read-only package verification

Replace the example values with the reviewed ABI, directory and approved
digest. This copies the packages into a temporary private directory and
verifies them without installing packages or running maintainer scripts.

```bash
python3 scripts/package_integrity.py verify --abi 4345 \
  --directory /path/to/debs --manifest-sha256 TRUSTED_SHA256
```

The builder uses Ubuntu's `do_linux_main_modules_depends=false` build
switch rather than editing finished packages. Sealing rejects unresolved
linux-main-modules dependencies if the switch is unsupported or ignored.
Do not repair a failed seal by manually rewriting dependencies or checksums.
A fresh output directory is required; stale source package outputs and
ambiguous package candidates are refused. The exact pinned packaging and
switch behavior still require a full build.

## Installation preflight and controlled install

Requirements: Ubuntu 26.04 amd64, an approved native or VM environment,
readable boot configuration and known-good fallback kernel, stock ACS
and qualified translated-DMA baseline, adequate storage, and an unsigned
kernel permitted by the platform's existing boot policy. Secure Boot
enabled or unreadable on detected UEFI is refused; legacy BIOS detection
is only a candidate classification. Do not disable security features to
bypass preflight.

The bundle does not include the archive ZFS and v4l2loopback companions.
Detected ZFS mounts, ZFS fstab entries or loaded zfs/v4l2loopback modules
cause refusal. Review other storage dependencies, initramfs hooks, DKMS,
filesystem configuration and device requirements independently. The
heuristics are not a complete inventory of future boot dependencies.

Run the IOMMU and ACS audits first. Use a maintenance window, verified
backup and recovery console. Stop other package managers and unattended
upgrades during the operation. Do not change hardware or boot policy.

```bash
sudo python3 scripts/iommu_policy.py --check-install
sudo bash scripts/configure-gpu-p2p.sh --check-clean
```

Before the fallback probe or package staging, review
[legacy migration](LEGACY-MIGRATION.md) and run:

```bash
sudo python3 scripts/legacy_policy.py --check-clean
```

The installer refuses known legacy units, helper references, pending
state and unavailable systemd evidence. It never retires those
artifacts automatically. Resolve conflicts using the maintenance
console and preserve the known-good boot path.

First complete the known-good one-time boot probe and confirmation in
[GRUB qualification](GRUB-QUALIFICATION.md). The installer refuses to
start without that journal. The install-only command, for an independently
approved bundle on a disposable qualification system, is:

```bash
sudo bash scripts/install-debs.sh --abi 4345 \
  --manifest-sha256 TRUSTED_SHA256 /path/to/debs
```

The installer uses a cooperative lock, private root staging and
mandatory digest validation. It refuses pre-existing target ABI package
state or files, incomplete dpkg state, pending one-time boot, insufficient
estimated space and an APT simulation that does not install/configure
exactly the five target packages without additional changes. It then
invokes dpkg on the staged files, verifies installed metadata and boot
files, checks the target IOMMU configuration, and verifies package holds.
There is no automatic dependency repair, package download or removal.

APT simulation is not a transaction or a lock across all package
managers. Debian hooks may regenerate initramfs/GRUB, trigger DKMS or
partially change package/boot state. On any error do not reboot or
blindly rerun; inspect dpkg state, logs, boot entries and fallback files
with the recovery console available. No automatic rollback is claimed.
The installer records intent before dpkg and checks the saved fallback
again after package hooks complete. Explicit trial scheduling, promotion
and rollback are separate operations in manage_boot.py; see the GRUB guide.
Even a successful install is not authorization to reboot or promote.

## Qualification gates

```bash
python3 tests/test-package-integrity.py
bash -n scripts/install-debs.sh
bash -n scripts/build-kernel.sh
```

Test the exact pinned Ubuntu package contents and version, independently
authenticated manifest, expected five-package simulation, installed
metadata, hooks, initramfs contents, module compatibility, holds,
unchanged fallback and failure recovery in a disposable Ubuntu VM.
Repeat on qualified native hardware with relevant storage configuration.
Test missing/tampered packages, wrong ABI/version/architecture, invalid
payloads, existing ABI, unresolved dependencies, unreadable EFI state
and interrupted installation. Record any missing scenario NOT TESTED.

Full kernel build, actual package installation, maintainer-script and
DKMS behavior, boot selection and recovery, release signing and
reproducible build provenance are separate outstanding release gates.
