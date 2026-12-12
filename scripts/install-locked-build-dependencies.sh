#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Install only the exact pre-verified archives in a disposable network-isolated
# container. No host APT state or running kernel is modified.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
[[ $# == 1 && "$1" == --disposable-container ]]
[[ -f /.dockerenv && "$(id -u)" == 0 ]]
. /etc/os-release
[[ "$VERSION_CODENAME" == resolute && "$VERSION_ID" == 26.04 && "$(dpkg --print-architecture)" == amd64 ]]
[[ -d /dependency-archives && -d /source-archives && -f /repo/scripts/build_inputs.py ]]
manifest=/repo/build-locks/resolute-amd64-archives.SHA256SUMS
[[ "$(wc -l < "$manifest")" == 412 ]]
# All local files must be regular and present in the exact manifest.
cmp <(cut -c67- "$manifest" | sort) <(find /dependency-archives -mindepth 1 -maxdepth 1 -type f -printf '%f\n' | sort)
[[ "$(find /dependency-archives -mindepth 1 -maxdepth 1 | wc -l)" == 412 ]]
(cd /dependency-archives && sha256sum --strict -c "$manifest")
# No remote archive source is configured or accessible. The workflow mounts
# the verified inputs read-only and runs the container with --network none.
# Reinstall existing base packages too; do not permit removals or downgrades.
# APT's --no-download can discard the absolute pathname of a local .deb
# on this release. Use its local-file acquisition path instead, with empty
# source lists and index directories inside the disconnected container.
: > /tmp/locked-empty.list
mkdir /tmp/locked-empty.d /tmp/locked-empty-lists
mkdir /tmp/locked-empty-lists/partial
apt-get -y --no-install-recommends --no-remove --reinstall \
  -o Dir::Etc::sourcelist=/tmp/locked-empty.list \
  -o Dir::Etc::sourceparts=/tmp/locked-empty.d \
  -o Dir::State::lists=/tmp/locked-empty-lists \
  install /dependency-archives/*.deb
python3 /repo/scripts/dependency_archives.py \
  --dependency-lock /repo/build-locks/resolute-amd64-dependencies.json \
  --dependency-sha256 a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576 \
  verify --archive-lock /repo/build-locks/resolute-amd64-archives.json \
  --archive-sha256 748b5be15692b131566cf639ce05a5b2c64f6715baf21976dae8acf7c50e669b \
  --directory /dependency-archives
python3 /repo/scripts/build_inputs.py verify-dependencies \
  --lock /repo/build-locks/resolute-amd64-dependencies.json \
  --sha256 a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576
python3 /repo/scripts/build_inputs.py verify-source \
  --lock /repo/build-locks/linux-7.0.0-44.44.json \
  --sha256 209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2 \
  --bundle /source-archives
echo 'OFFLINE_REFERENCE_ENVIRONMENT=LOCKED_ARCHIVES_AND_VERSIONS_VERIFIED'
