# debs

Binaries are not tracked in Git. Historical release assets are unchanged
and are not eligible for the development installer on main. Their complete
corresponding-source evidence has not been verified; do not recommend
them for new installations. See the
[licensing qualification record](../docs/LICENSING-QUALIFICATION.md).

A development build produces exactly five ABI-consistent .deb packages,
SHA256SUMS, MANIFEST.txt and source/dependency/toolchain/artifact
provenance in its fresh output directory. See
[build reproducibility](../docs/BUILD-REPRODUCIBILITY.md) for preparation
and independent paired-build verification. The installer
requires a separately approved SHA-256 of the checksum manifest and
verifies the staged package contents, metadata and payloads before
installation. A manifest digest is not a publisher signature.

See [package qualification](../docs/PACKAGE-QUALIFICATION.md) for the
exact supported bundle, verification command and outstanding release gates.
