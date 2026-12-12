#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Fetch immutable source and binary dependency inputs into a new directory.
# This acquisition step is separate from all network-isolated builds.
set -Eeuo pipefail
umask 022
[[ $# == 1 ]] || { echo 'usage: fetch-locked-build-inputs.sh NEW-DIRECTORY' >&2; exit 2; }
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST=$(realpath -m -- "$1")
[[ ! -e "$DEST" && ! -L "$DEST" ]]
mkdir -m 700 -- "$DEST"
mkdir -m 755 -- "$DEST/source-archives"
python3 "$ROOT/scripts/dependency_archives.py" \
  --dependency-lock "$ROOT/build-locks/resolute-amd64-dependencies.json" \
  --dependency-sha256 a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576 \
  fetch --archive-lock "$ROOT/build-locks/resolute-amd64-archives.json" \
  --archive-sha256 748b5be15692b131566cf639ce05a5b2c64f6715baf21976dae8acf7c50e669b \
  --directory "$DEST/dependency-archives"
chmod 755 "$DEST/dependency-archives"
base=https://snapshot.ubuntu.com/ubuntu/20261125T000000Z/pool/main/l/linux
for entry in linux_7.0.0-44.44.dsc:7845 linux_7.0.0-44.44.diff.gz:6286278 linux_7.0.0.orig.tar.gz:254937830; do
  f="${entry%:*}"; size="${entry##*:}"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --max-filesize "$size" --retry 2 --max-time 600 "$base/$f" --output "$DEST/source-archives/$f"
done
python3 "$ROOT/scripts/build_inputs.py" verify-source \
  --lock "$ROOT/build-locks/linux-7.0.0-44.44.json" \
  --sha256 209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2 \
  --bundle "$DEST/source-archives"
echo "LOCKED_BUILD_INPUTS=VERIFIED"
