# Correction 14 — reproducible kernel build and packaging

The development builder now separates acquisition, approval, preparation,
compilation and artifact comparison. It is not a package installer and
must never modify a production host's APT configuration. Historical
release binaries are not produced by this revised workflow.

## Pinned source

Ubuntu 26.04 (resolute) amd64, source package linux=7.0.0-44.44,
snapshot 20261125T000000Z. The checked-in
[source lock](../build-locks/linux-7.0.0-44.44.json) was obtained from
Ubuntu's authenticated Sources indices, then independently downloaded,
SHA-256/size checked and extracted in runs 49030896349 and 49031023262.
Its SHA-256 is:

    209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2

The lock covers the exact .dsc, original tarball and Ubuntu diff archive.
Review the checked-out commit and the approved digest independently.
A matching version or upstream Git tag alone is not accepted. The
historical snapshot is a reproducibility input, not a claim that this
old kernel or its build dependencies are current or secure. Review
superseding security updates before public release.

## Prepare an isolated build environment

Use a disposable Ubuntu 26.04 amd64 VM/container with a normal build
user, adequate memory and at least 45 GiB free for a full build (8 GiB
for source preparation only). Do not use the production GPU host.
Prepare and approve the exact build environment separately. For the
reference acquisition procedure see
[the preparation workflow](../.github/workflows/kernel-prepare.yml).
The workflow uses a digest-pinned Ubuntu base image and the historical
archive with signed Ubuntu metadata. Disable expiry checks only for
that explicitly historical snapshot; keep APT signature verification
enabled. Do not mix current archive packages with a historical lock.

The archive snapshot can be selected using a deb822 source in a disposable
environment. Example (requires a working TLS CA bundle):

~~~
Types: deb deb-src
URIs: https://snapshot.ubuntu.com/ubuntu/20261125T000000Z/
Suites: resolute resolute-updates resolute-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
Check-Valid-Until: no
~~~

Use explicit APT source-list options to restrict acquisition to this
source and no source-parts directories. Review the base image identity,
APT trust roots and full dependency resolution. The reference workflow
uses the runner's CA bundle for HTTPS rather than installing a newer
bootstrap package from the live archive.

Install the exact kernel build dependencies using
apt-get build-dep linux=7.0.0-44.44, never unversioned linux.
The core tools and Rust/LLVM packages are listed in the reference
workflow. Resolve and review dependency changes before installing;
do not use unauthenticated archives or force downgrades to hide drift.
The version lock records the entire installed dpkg package inventory
(including transitive dependencies), not only the direct build deps.

Download the source archives using the same authenticated snapshot:

~~~bash
mkdir /path/to/new-source-bundle
cd /path/to/new-source-bundle
apt-get -o Dir::Etc::sourcelist=/path/to/snapshot.sources \
  -o Dir::Etc::sourceparts=- source --download-only linux=7.0.0-44.44
~~~

Only the three approved source archives may be present in the bundle.
The source verification helper rejects unexpected, missing, modified,
symlinked or nonregular objects. Keep source archives immutable and
retain the authenticated source metadata for provenance. Source-record
parsing is not a substitute for authenticating the APT indices.

The checked-in [reference dependency lock](../build-locks/resolute-amd64-dependencies.json)
contains the 412 installed package versions observed after authenticated
snapshot preparation. Its SHA-256 is:

    a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576

The dependency inventory and actual source preparation were observed
in run 49031203563, including every patch group, regenerated control,
pinned toolchain and the complete source inventory/delta. That run
emitted SOURCE_PREPARATION=PASS before being cancelled during cleanup
by a superseding run; the overall workflow was not a successful
completion. Independent run 49031579553 completed successfully:
the exact 412-package inventory, pristine and prepared source trees,
complete source delta and toolchain fingerprints all matched across
distinct workspaces (PAIRED_SOURCE_PREPARATION=MATCH).

From the reviewed repository, record and compare the environment
before any build:

~~~bash
python3 scripts/build_inputs.py dependency-record > /path/to/dependency-lock.json
sha256sum /path/to/dependency-lock.json
cmp build-locks/resolute-amd64-dependencies.json /path/to/dependency-lock.json
~~~

Review the resulting inventory and approve its digest independently
before using it. The same environment and approved dependency lock
must be used for paired builds; do not generate a new lock merely to
make a mismatched environment pass. Exact installed versions are
necessary but not sufficient to prove package binary authenticity.
Preserve the base image and signed repository metadata/archive
acquisition evidence, including the package payload hashes, for release
provenance. The current checks do not verify every installed file.
No full build is yet qualified.

## Approved binary archives and offline preparation

The checked-in [binary archive lock](../build-locks/resolute-amd64-archives.json)
binds the entire version inventory to exact Debian archive identities,
sizes and SHA-256 digests. All 412 archives (600,766,878 bytes) were
resolved using authenticated Ubuntu indices and actually downloaded,
hashed and checked against Debian control metadata in successful run
49033328714. The independent re-acquisition at the committed lock,
run 49033535523, also succeeded. All entries are from the primary
20261125T000000Z snapshot. Archive lock SHA-256:

    748b5be15692b131566cf639ce05a5b2c64f6715baf21976dae8acf7c50e669b

The [bootstrap checksum manifest](../build-locks/resolute-amd64-archives.SHA256SUMS)
is derived from the same JSON lock and regression-checked for exact equality.
Acquire in a new directory on a connected, trusted acquisition host:

~~~bash
bash scripts/fetch-locked-build-inputs.sh /path/to/new-locked-inputs
~~~

Use the digest-pinned Ubuntu 26.04 amd64 base image specified by
[offline qualification](../.github/workflows/kernel-locked-environment.yml).
Mount the repository at /repo, the verified dependency-archives directory
at /dependency-archives and the verified source-archives directory at
/source-archives, all read-only. Run the disposable container with
Docker --network none and no privileged or GPU device access.
Inside that container only, as root, run:

~~~bash
bash /repo/scripts/install-locked-build-dependencies.sh --disposable-container
~~~

The script checks the exact 412-file set and every SHA-256 before APT.
It uses only local absolute .deb paths, empty source/index directories,
and no-removal/no-downgrade defaults, then verifies archive bytes,
control identities, installed versions and source bytes again. It is
never a production-host provisioning script. Local-file acquisition
must not be confused with allowing remote package downloads.
The initial offline run 49033702252 failed on Ubuntu APT's local-path
handling under --no-download; the revised script retains network
isolation and uses APT's local-file acquisition path instead.
Revised run 49033920028 completed successfully: all 412 archives
were verified, the exact installed package inventory matched, and
the network-isolated preparation emitted OFFLINE_PREPARATION=PASS.
The pristine/prepared source, transformation delta and toolchain
hashes also matched the previously observed reference. A nonfatal
update-alternatives warning about a missing Bash manual page was
observed; it did not invalidate those checks. Independent run 49034872172 also completed successfully using the
shared bounded acquisition script, explicit archive-bound builder inputs,
and mandatory comparison with all four reference hashes.
OFFLINE_ARCHIVE_BOUND_PREPARATION=MATCH establishes preparation only;
neither run constitutes full compilation.

A matching installed inventory, archive lock and toolchain fingerprint
is evidence of the prescribed preparation process, not proof of every
installed file or signed publisher attestation.

## Prepare/build

Use a clean, independently reviewed Git checkout (tracked and
nonignored untracked changes are refused) and a new workspace path.
Keep the source bundle and approved locks outside the workspace.
Both supplied lock files must match the checked-in reference bytes.
The builder must be run as an unprivileged user. It requires already
prepared dependencies and never calls sudo or APT. It stages verified
archives, extracts a fresh source tree, checks the base changelog,
applies the ordered checksummed patch suite, regenerates Debian
control metadata and checks build dependencies. No reused source,
unversioned source/dependency fallback or mutable patch override
is accepted.

~~~bash
export SOURCE_BUNDLE=/path/to/new-source-bundle
export SOURCE_LOCK="$PWD/build-locks/linux-7.0.0-44.44.json"
export SOURCE_LOCK_SHA256=209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2
export DEPENDENCY_LOCK="$PWD/build-locks/resolute-amd64-dependencies.json"
export DEPENDENCY_LOCK_SHA256=a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576
export DEPENDENCY_ARCHIVE_BUNDLE=/path/to/new-locked-inputs/dependency-archives
export DEPENDENCY_ARCHIVE_LOCK_SHA256=748b5be15692b131566cf639ce05a5b2c64f6715baf21976dae8acf7c50e669b
export CUSTOM_ABI_NUM=4345
export BUILD_JOBS=8
BUILD_PREPARE_ONLY=1 bash scripts/build-kernel.sh /path/to/new-preparation
~~~

Supply both archive inputs together. The builder verifies the complete
archive bundle before a build and again before sealing, and records
DEPENDENCY-ARCHIVES.json. Omitting both is supported only as a
version-locked development probe, not as archive-bound release evidence.

Use a distinct, nonexistent workspace for the actual build:

~~~bash
BUILD_PREPARE_ONLY=0 bash scripts/build-kernel.sh /path/to/new-build
~~~

The preparation-only mode performs source and packaging preparation,
not full compilation or package generation. A successful preparation
does not prove that the kernel compiles, boots, or works on hardware.
The builder uses a restricted environment, UTC, a source-derived
SOURCE_DATE_EPOCH and KBUILD_BUILD_TIMESTAMP, fixed neutral identity,
and explicit build parallelism (1–16, default 8). Rust 1.93.1 with
LLVM 21.1.8 and Clang 21.1.8 are required. Do not choose a higher
parallelism than the environment can support. Workspace paths must
contain only simple ASCII path characters. Use a network-isolated
build environment; the environment allowlist is not a sandbox.

The complete pristine and prepared source inventories include file
hashes, sizes, modes, directories and symlink targets. Their delta
covers the applied patches and generated packaging changes, not only
a selected list of C files. Keep the verified original source archives,
repository commit and prepared tree to make all transformations
reconstructible. The inventory intentionally excludes timestamps and
does not attest ownership, xattrs or runtime-loaded dependencies.

## Output and verification

The five development .deb files are still sealed with the existing
package integrity tool and exact ABI/version/architecture gates.
Never rewrite finished .deb files to make them match. Output also
includes SOURCE-LOCK.json, DEPENDENCY-LOCK.json, SOURCE-TREE-PRISTINE.json,
SOURCE-TREE-PREPARED.json, SOURCE-DELTA.json, TOOLCHAIN.json,
PCI-SERIES.json, MANIFEST.txt and BUILD-PROVENANCE.json, plus
DEPENDENCY-ARCHIVES.json when archive inputs are supplied. The package
SHA256SUMS retains its existing exact five-package format for the
installer. The separate provenance record hashes every output file
except itself and records the commit, source and dependency lock
digests, tree/delta/toolchain digests, source epoch and job count.

~~~bash
python3 scripts/build_provenance.py verify --out /path/to/new-build/out
~~~

A verified local provenance record is not a signed publisher attestation.
Protect logs and source metadata; review paths and other private details
before any publication. Retain complete corresponding source and review
license obligations separately. See
[package qualification](PACKAGE-QUALIFICATION.md) for the installer
workflow; installing still requires an independently approved manifest
digest and the managed known-good fallback process.

## Paired clean-room reproducibility

Build twice from the same reviewed commit, exact approved archives and
dependency inventory, using independently created disposable environments,
the same neutral configuration and the same job count. Use different
workspace paths to expose path dependence. Capture complete toolchain,
source and artifact evidence. Compare the actual output directories:

~~~bash
python3 scripts/build_provenance.py compare --require-archive-lock \
  /path/to/build-a/out /path/to/build-b/out
~~~

The comparator rehashes all files in each directory, checks the package
manifest, validates exact five-package metadata and required payloads, and requires equal
source/dependency/toolchain inputs, archive lock evidence and identical
package bytes. The explicit archive gate refuses legacy probe outputs
without the binary dependency archive record.
MATCH describes this pair of outputs only; it does not prove independent
provenance, signature authenticity or actual GPU execution. Investigate
differences with diffoscope and inspect embedded timestamps, paths,
debug/BTF data, compiler flags, module compression and package archive
ordering. Do not strip or normalize differences after build just to
report MATCH.

Use the read-only package difference diagnostic on two intact sealed
output directories:

~~~bash
python3 scripts/diagnose-package-differences.py \
  /path/to/build-a/out /path/to/build-b/out \
  --report /path/to/new-package-difference-report.json
~~~

It verifies both sealed bundles before streaming the control and
payload tar members, without extracting or executing package scripts.
The report identifies differing approved inputs, added/removed members,
content and metadata changes, and ordering differences. Matching
semantic inventories with different package bytes suggest an encoding,
compression or archive-header/padding difference; they do not identify
its exact cause. The report bounds example lists, is created privately
outside the input bundles, and returns 0 for MATCH, 2 for DIFFERENT or
1 for invalid evidence. It is diagnostic only; the original strict
paired qualification remains failed on any byte difference. The paired
workflow retains this report only when the repository is private.
Review it before public sharing.

The [full patched kernel build probe](../.github/workflows/kernel-full-build.yml)
is explicitly triggered. The original run used a version-locked
environment prepared from the authenticated snapshot, with offline
compilation; the revised workflow uses verified binary archives.
Run 49033507427 finished with a successful kernel build command, but
package collection failed because the exact common-header archive
candidate count was not one. The expected five-package bundle was
not sealed and no binary artifact was retained. Successful targeted
probe 49070336528 generated linux-headers-7.0.0-4345 with architecture
all but Debian version 7.0.0-44.44 rather than the approved custom
version. The original builder edited debian.master/changelog while
the dpkg-facing debian/changelog retained the stock version.

The corrected builder synchronizes both changelogs from the exact
pinned source version, checks source identity and original timestamp,
and verifies the default dpkg changelog after control regeneration.
All five expected control package names are required. It builds the
common headers first and validates their exact archive name, control
identity and required payload before invoking binary-generic and
binary-perarch. Recheck versions after compilation; never rename a
stock-version package to conceal incorrect metadata. Collection failure
prints observed archive names and counts. Regression run 49071684726
passed 193 Python tests plus both C++ reference tests.

The preparation hashes necessarily change for the intentional
changelog correction; preserve the earlier matching preparation
evidence as historical. Runs 49071658564 and 49071648653 reproduced
identical revised pristine/prepared trees, transformation delta and
toolchain hashes in separate environments. The latter also generated
the exact custom-version common-header archive and passed metadata
and required payload validation (COMMON_HEADER_PROBE=PASS).
The four revised fingerprints are pinned in
[prepared-source.SHA256SUMS](../build-locks/prepared-source.SHA256SUMS).
The canonical ABI 4345 full builder checks this reference before
compilation; other development ABIs have different preparation
fingerprints and are not covered by that canonical reference.
Preparation-only runs may establish a new reference after a reviewed
source change; update the reference only with independently matched
observations and review the associated regression expectations.

The revised single full-build probe 49072867170 uses the same verified
archive acquisition and offline environment as the paired workflow.
On a public repository it retains only minimal hash evidence, not raw
binary artifacts. Run 49072867170 completed the kernel build and
collected all five expected custom-version packages, but failed sealing
because the Rust payload verifier assumed an incorrect archive layout.
Run 49119976920 inspected actual historical archives and the pinned
Ubuntu packaging rules. Rust payloads are installed in
usr/src/linux-lib-rust-<kernel release>/rust/, and the kernel Rust
metadata is represented by .rmeta and .o files rather than a kernel
.rlib. Require all 32 observed regular Rust members, including generated
bindings, objects, metadata and macro dependencies; permit only the
observed empty exports_bindings_generated.h. Run 49120190904 passed the
corrected Rust payload verifier on all four actual historical Rust
packages without making them eligible for installation. Final bundle
validation now reports defects in all five packages rather than stopping
at the first failing archive. Run 49120367443 passed 204 Python tests
and both C++ reference tests.

The corrected full-build probe 49120480862 has been launched.
A completed sealed full build and paired reproduction remain required.

The [paired offline build workflow](../.github/workflows/kernel-paired-build.yml)
uses two independent runners, different workspace paths, identical
job counts, reviewed commit and read-only verified inputs.
On a public repository, raw binary bundles and full failure
diagnostics are not uploaded. Each runner independently rehashes
and validates its actual five-package output and emits only a
strict, bounded hash-and-size record via scripts/build_ci_evidence.py.
The comparison job checks exact commit, ABI, canonical lock digests,
toolchain and source fingerprints and every expected package hash
and size. PAIRED_KERNEL_HASHES=MATCH would establish agreement of
the independent runners' rehashed evidence; it does not constitute
a third party rehash of both raw archives or signed attestation.
The public evidence contains no arbitrary paths or full inventories.

In a private repository, both sealed bundles can instead be retained
for three days for an independent raw-archive rehash and semantic
difference diagnosis. For independent private qualification outside
GitHub, use the direct directory comparator described above.
Do not run expensive full builds on every commit. No complete
source tree, signing key or arbitrary executable is uploaded as
a failure diagnostic. No successful sealed full build or completed
paired reproduction is yet established. Boot and hardware
qualification remain separate gates.
