# Correction 15 — Licensing and corresponding-source qualification (in progress)

This is an engineering evidence record, not a legal opinion or a
declaration that all distributed artifacts comply. The repository is
public. Source development and binary publication are separate gates.
Do not publish a new kernel bundle until its corresponding source,
third-party notices and provenance have been qualified.

## License scope

The root [LICENSE](../LICENSE) contains GNU GPL version 2. Linux as a
whole is GPL version 2 only, with its documented syscall exception;
individual kernel files can have different compatible licenses and
exceptions. Keep original copyright, license and exception notices
in the corresponding source and preserve upstream authorship.
Do not replace the kernel's COPYING or LICENSES/ hierarchy with this
repository's root license. Independently review the Ubuntu packaging,
Rust-related payloads, generated headers, firmware if included, and
any other bundled material for their actual terms.

References: [Linux kernel licensing rules](https://docs.kernel.org/process/license-rules.html)
and [GNU GPL version 2](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html).
GPLv2 section 3 governs object-code distribution and provides alternative
source-delivery mechanisms. In particular, a version tag and an upstream
URL do not by themselves demonstrate that the source supplied corresponds
to the distributed modified executable. Prefer equivalent access to
complete corresponding source alongside every published binary bundle.
Do not assert a valid written source offer unless its actual terms,
duration, delivery capability and accompanying notice are established.

## Upstream attribution inventory

The eleven vendored upstream patch commit identities in
[patches/pci-series.txt](../patches/pci-series.txt) were checked against
the torvalds/linux GitHub commit metadata on 2026-12-13. Their original
author and subject match the preserved mail-format patch headers.

| Upstream commit | Author |
| --- | --- |
| [92427ab4](https://github.com/torvalds/linux/commit/92427ab4378faa168d6953d0f8574b8fc1edcc14) | Ahmed Naseef |
| [edfaa81d](https://github.com/torvalds/linux/commit/edfaa81d5da5fbfe3c73fece3ca0417a04cc4ba2) | Ilpo Järvinen |
| [f699bcc8](https://github.com/torvalds/linux/commit/f699bcc8bcdf99565928a7b1fc7ee656f6c81815) | Ilpo Järvinen |
| [66475b5d](https://github.com/torvalds/linux/commit/66475b5dc4e4f88f1ed6f403067e08bd90286af5) | Ilpo Järvinen |
| [0734cb24](https://github.com/torvalds/linux/commit/0734cb2412f5fdc06fac6c1e6f3046085a4fdf23) | Ilpo Järvinen |
| [4dd6e1aa](https://github.com/torvalds/linux/commit/4dd6e1aa35dcf616805eaf330bd731fd8f0da6d1) | Ilpo Järvinen |
| [3fa40d30](https://github.com/torvalds/linux/commit/3fa40d305ba185882479ee90ff71b9034622bf85) | Ilpo Järvinen |
| [38ec53e1](https://github.com/torvalds/linux/commit/38ec53e16fe51c427bd1c7ed50be2bcc3db4f01a) | Ilpo Järvinen |
| [8bbe8cec](https://github.com/torvalds/linux/commit/8bbe8cec891f88dd3de8cae44812a884e10f1446) | Ilpo Järvinen |
| [9036bd0e](https://github.com/torvalds/linux/commit/9036bd0efcb6162a77f3bf9bacbafba7686c7275) | Ilpo Järvinen |
| [8cb08166](https://github.com/torvalds/linux/commit/8cb081667377709f4924ab6b3a88a0d7a761fe91) | Ilpo Järvinen |

Preserve all sign-off, review and other attribution trailers, not just
the primary author. This metadata comparison is not an independent
byte-for-byte comparison with the original upstream patch objects.

Local changes are distinguished from upstream commits:

- IFLB/XGMI: local AMDGPU changes. Recover original contribution
  history and notices, including the historical all-in-one builder.
- PCI child-window alignment: local adaptation credited in the patch
  to N. Britton's bridge-window analysis and Ilpo Järvinen's alignment
  proposals. Keep the discussion links in its header. Verify the
  precise originating revisions and retain applicable notices.
- VM and bare-metal P2PDMA: local changes to upstream Linux PCI code;
  retain underlying kernel notices and review historical contributions.
- V620 power range: attributed in the patch to
  [BlivionIaG/v620_toolbox](https://github.com/blivioniag/v620_toolbox).
  Its publicly visible README distinguishes the repository's GPLv3
  license from its GPLv2 kernel patches and refers to a per-file NOTICE.
  The exact historical originating revision and NOTICE have not yet
  been retrieved and verified. Do not assume that the toolbox's other
  scripts or documentation can be relicensed as GPLv2-only.

The repository's own path history was also reviewed. Earliest visible
commits for each local patch or script are recorded below; these establish
repository introduction, not original authorship or proof of external
license permission.

| Path within patches/suite | First visible commit |
| --- | --- |
| iflb-xgmi-hive.patch | dc31e136ac23ab25d94e28eccf7b1d597343b970 |
| MacPro2019LocalAI-AllInOne-v07.sh | dc31e136ac23ab25d94e28eccf7b1d597343b970 |
| v620-powercap-min-120W.patch | 7a90e0e2f5369b71be576312d1bc15ddd0626e41 |
| p2pdma-vm-guest.patch | 248070b7f6f569b3b99e7cfe8925ce91a8b57a83 |
| p2pdma-bare-force.patch | 6dc33255f468fecd5139c96d9d3784fc35aa6149 |
| pci-child-window-align.patch | 14b0b49d22a3f4f2b64e994376651cee2a6c7212 |

The visible V620 toolbox README contains the original historical
function and PCI identity conditions; the hunk metadata differs.
The originating patch file and per-file NOTICE remained inaccessible
through both GitHub and public web retrieval on 2026-12-13. Preserve
the existing attribution and obtain those exact notices and revision
before treating external provenance as complete.

Do not invent copyright holders or sign-offs. Add precise SPDX notices
to project-owned files only after reviewing provenance and authority.
Preserve any different terms on incorporated material.

## Existing public binary releases — unresolved

The [historical asset inventory](../release-audit/historical-assets.json)
records the observed GitHub release IDs, tag commits, asset IDs, sizes
and GitHub-reported SHA-256 digests. It is metadata, not a download,
payload audit, proof of authenticity, or proof of source correspondence.

The subsequent [historical package inspection](../release-audit/historical-package-inspection.json)
records successful runs 49077710482 and 49077971613. Both independently
downloaded all 29 assets (920,305,369 bytes), checked sizes and SHA-256
against the inventory, verified all 21 Debian control identities and
streamed both control and payload archives without extracting them or
running their scripts. All 21 packages contain regular files whose names
indicate license/copyright notices. Generic headers and modules packages
contain configuration files for all four ABIs. Notice contents, buildinfo
completeness, licensing conclusions and source correspondence still require
review. This is not a package safety or install qualification.

**v1.2.0 manifest discrepancy (confirmed twice):**
`linux-modules-7.0.0-4145-generic_7.0.0-44.44_amd64.deb`.

- Published SHA-256: `937bdc1e969a15fd50c863f29ce3d1125c590f6fb9f2534800e5471f0188aaab`
- Actual archive SHA-256: `0f909159bd277cea83ee66133786ad8dce3809eaa935ec6532bdc6f488f41f85`

The actual bytes match the GitHub-reported digest but not the release's
own manifest. The other 20 Debian archives match their release manifests.
The audit workflow passing means the inspection completed, not that all
release manifests passed. The cause of the mismatch is not established;
do not infer tampering or merely overwrite the historical checksum.
Preserve and investigate both records and suspend recommendation of
the affected binary. No historical release asset has been changed.

| Tag | ABI | Debian archives | Other assets | Tag commit |
| --- | --- | ---: | ---: | --- |
| v1.0.0 | 4044 | 6 | 2 | dc31e136ac23ab25d94e28eccf7b1d597343b970 |
| v1.1.0 | 4144 | 5 | 3 | 7a90e0e2f5369b71be576312d1bc15ddd0626e41 |
| v1.2.0 | 4145 | 5 | 1 | 7d0a1d7df863e03ed83b9d38e99e55cb1ee0462a |
| v1.3.0 | 4344 | 5 | 2 | 6dc33255f468fecd5139c96d9d3784fc35aa6149 |

All four tags retain patches and build/installation scripts. No complete
Ubuntu source archive or independently verified corresponding-source
bundle was identified in these release assets or tagged trees. The
v1.1.0 partial source diff is not sufficient evidence of completeness.
The older builders permitted source-tree reuse and unversioned
dependency fallback; the v1.3.0 builder also rewrites module package
dependencies after building. The historical binaries are not outputs of
the current locked builder. The currently verified Ubuntu source lock
is a candidate base for reconstruction, not proof of the exact
historical source, configuration, packaging transformations or binaries.

Source correspondence status for all 21 historical Debian archives:
UNVERIFIED. The existing release notes also contain superseded
installation and isolation-reducing advice. Do not recommend these
binaries for new installations. Prior availability, current source
development or a warning alone cannot resolve source-delivery
obligations for an existing distribution.

Maintainer direction (2026-12-13): keep the source repository and all
existing historical binary downloads public and available while
remediation continues. Preserve all existing asset identities, checksum
manifests, release descriptions and tags. Do not suspend, delete,
silently replace or republish a historical binary or move a tag during
this audit. Availability is not a compliance or safety determination;
the documented checksum defect and unresolved source-delivery obligations
remain open. Prioritize making complete matching source available and
review applicable licensing obligations, including prior distributions,
with qualified counsel as appropriate.

## Required corresponding-source record for each ABI

For each historical distribution, recover the exact original source
archives or full source tree, every local modification and generated
configuration/packaging input, build and installation scripts, original
license/copyright notices and any separately licensed material.
Obtain the original build workspace or other primary evidence where
possible. Independently download and hash each actual release asset,
inspect Debian control and payloads without installing them, and
correlate the recovered source, packaging and build identity with
the distributed files. Record differences and unresolved inputs.
A reconstruction using today's corrected scripts is not evidence of
what produced an earlier release.

The new [historical reconstruction workflow](../.github/workflows/historical-source.yml)
uses the three verified Ubuntu source archives and the four pinned tag
commits, stages exact historical checksummed patches, applies the ten
original upstream commits in order, and reproduces the recorded inline
PCI alignment, master-only changelog and (where applicable) neutral
build-identity edits. It never executes a legacy installer or builder.
The resulting source tree and delta are candidate evidence only: strict
patch application can reveal historical drift; generated control,
actual build configuration, post-build repacking and binary
correspondence are not established. Workflow 49077910927 completed
successfully for all four candidates, including six regression tests.
All four pristine inventories match the authenticated base reference.
The complete candidate fingerprints are in
[historical-source-candidates.json](../release-audit/historical-source-candidates.json).
The ten original upstream patches were either applied or verified as
already present (edfaa81d), and all historical local patches applied.
The source-tree delta includes 22, 24, 25 and 25 changed paths,
respectively, for ABIs 4044, 4144, 4145 and 4344.

The extended read-only correlation workflow checks reconstructed source
against actual regular common-header file bytes, fingerprints exact
generic-header and boot configurations and inventories notice hashes.
It does not extract or run the package scripts. Successful run
49083548572 verified 17,568 regular common-header files per release
(70,272 comparisons total), with zero differences or unmatched regular
header paths. The two modified headers include/linux/ioport.h and
include/linux/pci.h matched for every release. Generic-header and
modules-package configuration bytes matched within each ABI. All four
candidate tree/delta hashes reproduced the earlier candidate evidence.
See [historical-source-correlation.json](../release-audit/historical-source-correlation.json).
Header overlap and configuration agreement provide supporting evidence; neither
proves what produced the binary kernel or resolves all third-party
terms. The correlation implementation does not recover the full
historical build workspace, generated packaging or repack history.
Retain recovered original build evidence and compare it before offering
any candidate as corresponding source.

### Retrieve and reconstruct a historical source candidate

The public repository and authenticated Ubuntu snapshot already make
the candidate inputs retrievable. On a disposable Ubuntu 26.04 amd64
environment with git, Python 3, curl and dpkg-dev, use a clean clone
including all historical tags. Run the following from its root.
The acquisition directory and reconstruction workspace must not exist.

~~~bash
mkdir -m 700 "$HOME/gfx1030-historical-base"
for f in linux_7.0.0-44.44.dsc linux_7.0.0-44.44.diff.gz linux_7.0.0.orig.tar.gz; do
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --max-filesize 255000000 --retry 2 --max-time 600 \
    "https://snapshot.ubuntu.com/ubuntu/20261125T000000Z/pool/main/l/linux/$f" \
    --output "$HOME/gfx1030-historical-base/$f" || exit 1
done
python3 scripts/build_inputs.py verify-source \
  --lock build-locks/linux-7.0.0-44.44.json \
  --sha256 209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2 \
  --bundle "$HOME/gfx1030-historical-base" || exit 1
python3 scripts/reconstruct-historical-source.py --repo "$PWD" \
  --bundle "$HOME/gfx1030-historical-base" --tag v1.3.0 \
  --workspace "$HOME/gfx1030-source-candidate-v1.3.0"
~~~

Select v1.0.0, v1.1.0, v1.2.0 or v1.3.0 and a distinct new
workspace for each candidate. The complete reconstructed tree is under
the workspace's linux/ directory. Compare the recorded candidate tree
and delta fingerprints against the checked-in evidence. A different
dpkg-source or filesystem environment can change inventory metadata;
investigate differences rather than waive them. Do not build, install
or boot the historical candidate as part of this retrieval procedure.
This is source-candidate access, not a declaration that GPL section 3
has been satisfied. The exact historical build inputs and licensing
review still need to be completed.

For future binaries, retain the verified base source archives and
complete prepared source, repository commit, all scripts/configuration,
license notices and build evidence before sealing the distribution.
Verify that an independently obtained complete corresponding-source
bundle can be unpacked and used to reconstruct the reviewed source,
and that the publication mechanism gives recipients access to the
matching source. Record exact source and binary identities and
validate the final publication links. Keep signed provenance and
hardware qualification as separate gates.

## Mechanical gate for future source distributions

The read-only [source distribution verifier](../scripts/verify-source-distribution.py)
requires a complete sealed development binary output, its independently
approved BUILD-PROVENANCE.json SHA-256, and an independently approved
SOURCE-REVIEW.json SHA-256. Historical ABI distributions are not
accepted by this development gate. The source distribution directory
must contain exactly:

- base/: the exact original Ubuntu source archives verified against
  the binary build's source lock and the matching Git object.
- prepared-source.tar.gz: complete prepared source tree at archive
  root, with original file modes, regular file bytes and symbolic links.
  Capture before compilation or reproduce the independently recorded
  preparation from the exact build commit.
- project-source.tar: git archive --format=tar of the exact build
  commit, including all tracked build/installation scripts, lock
  records, project license and notices. The verifier compares file
  contents and executable/symlink modes to the actual Git tree.
- kernel.config: exact bytes from both the distributed generic-header
  .config and modules-package boot/config-<kernel release>.
- additional-source.tar.gz, if needed: reviewed additional corresponding
  source, generated inputs, scripts, vendored dependencies or notices
  not covered by the other archives. This must be included in the
  reviewed file inventory when present.
- SOURCE-REVIEW.json: the accountable human review, bound to the binary
  provenance hash, exact build commit and sizes/SHA-256 of each archive
  and configuration file. Original Ubuntu files are bound separately
  through the source lock.

For example, from the exact build checkout, create the prepared
source archive outside the source tree using GNU tar with
--hard-dereference (hardlink entries are not accepted by this gate).
Do not archive the entire post-build workspace, private signing
material, credentials, Git metadata, cache directories or unrelated
executables. Review the preferred form of all generated or
third-party source and preserve the applicable notices.

The following is the review record shape, not an approved review.
Supply the actual 40-character commit, independently computed
provenance digest and size/hash for every required file (including
the optional additional-source archive when used). All four review
fields must remain PENDING until an accountable reviewer actually
establishes the relevant evidence.

~~~json
{
  "schema": 1,
  "repo_commit": "REPLACE_WITH_EXACT_BUILD_COMMIT",
  "binary_provenance_sha256": "REPLACE_WITH_APPROVED_DIGEST",
  "source_files": {
    "prepared-source.tar.gz": {"size": 0, "sha256": "REPLACE"},
    "project-source.tar": {"size": 0, "sha256": "REPLACE"},
    "kernel.config": {"size": 0, "sha256": "REPLACE"}
  },
  "reviewer": "REPLACE_WITH_ACCOUNTABLE_REVIEWER",
  "source_correspondence": "PENDING",
  "generated_source_and_scripts": "PENDING",
  "third_party_notices": "PENDING",
  "source_delivery": "PENDING",
  "review_notes": "REPLACE_WITH_REVIEW_EVIDENCE_AND_DELIVERY_PLAN"
}
~~~

After actual review, use APPROVED_BY_REVIEWER for each qualified
field and approve the review digest through an independent trusted
channel. Do not publish private review information. Run:

~~~bash
python3 scripts/verify-source-distribution.py \
  --source /path/to/reviewed-source-distribution \
  --binary-output /path/to/sealed-binary-output \
  --repo /path/to/reviewed-repository \
  --approved-build-sha256 APPROVED_BUILD_PROVENANCE_SHA256 \
  --approved-review-sha256 APPROVED_SOURCE_REVIEW_SHA256
~~~

The verifier rehashes the actual sealed binaries, checks all three
build locks against the exact Git commit, streams and checks both
source archives against prepared source and Git inventories, verifies
the distributed config bytes and rejects unsafe, duplicate or
unexpected archive entries. It performs no archive extraction or
publication. A human review digest is not a signature, attestation
or automated legal determination. Additional source completeness
and legal terms require actual review. Independently test retrieval
and safe unpacking on a clean host and validate final public source
access alongside the matching binary distribution. No real source
distribution or release is approved by the synthetic gate tests.

## Current gates

- Done: historical tag/asset identity inventory, independent byte and
  Debian identity inspection of all 29 assets and 21 packages, notice
  filename inventory, upstream patch author/subject metadata checks,
  four successful historical patch-layer source reconstructions, and
  exact common-header/configuration correlation for all four releases.
- Implemented and synthetic-tested: future source distribution structural
  verifier with independently approved review and provenance inputs.
- Open: v1.2.0 manifest remediation, exact historical source
  correspondence, actual notice content and third-party origin review,
  source-delivery compliance remediation, and actual complete source
  distribution verification, independent human review and delivery for
  a future release.
- No new binary release is authorized by this document.
