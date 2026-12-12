#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Reference environment preparation ONLY for a disposable Ubuntu container.
# Never run this on an installed production system.
set -Eeuo pipefail
[[ $# == 1 && "$1" == --disposable-container ]] || { echo 'explicit disposable-container confirmation required' >&2; exit 1; }
[[ -f /.dockerenv && "$(id -u)" == 0 ]] || { echo 'root inside disposable Docker container required' >&2; exit 1; }
. /etc/os-release
[[ "$VERSION_CODENAME" == resolute && "$VERSION_ID" == 26.04 && "$(dpkg --print-architecture)" == amd64 ]]
[[ -f /snapshot-ca.pem && -f /repo/scripts/build_inputs.py ]]
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
snapshot=20261125T000000Z
printf '%s\n' 'Types: deb deb-src' "URIs: https://snapshot.ubuntu.com/ubuntu/$snapshot/" \
  'Suites: resolute resolute-updates resolute-security' 'Components: main restricted universe multiverse' \
  'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg' \
  'Check-Valid-Until: no' > /tmp/kernel.sources
opts=(-o Dir::Etc::sourcelist=/tmp/kernel.sources -o Dir::Etc::sourceparts=- -o Acquire::https::CaInfo=/snapshot-ca.pem)
apt-get "${opts[@]}" update -qq
apt-get "${opts[@]}" install -y --no-install-recommends \
  build-essential fakeroot dpkg-dev devscripts debhelper bc bison flex \
  libssl-dev libelf-dev libncurses-dev dwarves pahole rsync git curl \
  ca-certificates patch zstd lz4 cpio kmod pciutils python3 dkms \
  clang-21 llvm-21-dev rustc-1.93
apt-get "${opts[@]}" build-dep -y --no-install-recommends linux=7.0.0-44.44
mkdir -m 755 /tmp/source
(cd /tmp/source && apt-get "${opts[@]}" source --download-only linux=7.0.0-44.44)
python3 /repo/scripts/build_inputs.py verify-source \
  --lock /repo/build-locks/linux-7.0.0-44.44.json \
  --sha256 209c0cf6da7b54f3d207f983900cf39cd3162ed5a9b1e42aa6aeac6bed8410a2 --bundle /tmp/source
python3 /repo/scripts/build_inputs.py verify-dependencies \
  --lock /repo/build-locks/resolute-amd64-dependencies.json \
  --sha256 a2014bc7e112c8c2ea5dd75f789a311046fa89633501ca7a1a970792a2de4576
apt-get clean
echo 'REFERENCE_ENVIRONMENT=VERSION_LOCK_VERIFIED'
