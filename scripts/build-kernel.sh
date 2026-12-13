#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Offline, exact-input development kernel builder. No APT mutation or sudo.
# See docs/BUILD-REPRODUCIBILITY.md for acquisition, approval and preparation.
set -Eeuo pipefail
# Re-execute with an explicit environment allowlist. This is reproducibility
# hygiene, not a sandbox against an already compromised host.
if [[ "${BUILD_ENV_CLEAN:-}" != 1 ]]; then
  exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C TZ=UTC BUILD_ENV_CLEAN=1 \
    SOURCE_BUNDLE="${SOURCE_BUNDLE:-}" SOURCE_LOCK="${SOURCE_LOCK:-}" \
    SOURCE_LOCK_SHA256="${SOURCE_LOCK_SHA256:-}" DEPENDENCY_LOCK="${DEPENDENCY_LOCK:-}" \
    DEPENDENCY_LOCK_SHA256="${DEPENDENCY_LOCK_SHA256:-}" CUSTOM_ABI_NUM="${CUSTOM_ABI_NUM:-4345}" \
    DEPENDENCY_ARCHIVE_BUNDLE="${DEPENDENCY_ARCHIVE_BUNDLE:-}" DEPENDENCY_ARCHIVE_LOCK_SHA256="${DEPENDENCY_ARCHIVE_LOCK_SHA256:-}" \
    BUILD_JOBS="${BUILD_JOBS:-8}" BUILD_PREPARE_ONLY="${BUILD_PREPARE_ONLY:-0}" \
    /bin/bash "$0" "$@"
fi
export LC_ALL=C TZ=UTC DEBIAN_FRONTEND=noninteractive
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
umask 022

# ---------------------------------------------------------------- pinned ----
UBUNTU_CODENAME='resolute'                 # refuses silently-codename-drift
EXPECTED_SERIES='7.0.0'
PIN_SOURCE_VERSION='7.0.0-44.44'           # exact Canonical ABI this suite is validated against
PIN_STOCK_KREL='7.0.0-44-generic'
CUSTOM_ABI_NUM="${CUSTOM_ABI_NUM:-4345}"   # unreleased Correction 1; coexists with v1.3.0 ABI 4344
LOCAL_SUFFIX='macpro2019localai+iflbpcidyn10'
PIN_RUST_VERSION='1.93.1'                  # rustc-1.93 package
PIN_RUST_LLVM='21.1.8'
PIN_CLANG_PACKAGE='clang-21'
PIN_LLVM_DEV_PACKAGE='llvm-21-dev'
PIN_RUST_PACKAGE='rustc-1.93'
# Ordered full commit IDs and local correction are in patches/pci-series.txt.
# ----------------------------------------------------------------------------

KREL="${EXPECTED_SERIES}-${CUSTOM_ABI_NUM}-generic"
HDRBASE="${EXPECTED_SERIES}-${CUSTOM_ABI_NUM}"
_VERSION_TAIL="${PIN_SOURCE_VERSION#*-}"; _VERSION_TAIL="${_VERSION_TAIL#*.}"   # 7.0.0-44.44 -> 44
NEW_VERSION="${EXPECTED_SERIES}-${CUSTOM_ABI_NUM}.${_VERSION_TAIL}+${LOCAL_SUFFIX}"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# repo root = parent of scripts/ if we're in scripts/, else HERE itself
if [[ "$(basename "$HERE")" == scripts ]]; then ROOT="$(dirname "$HERE")"; else ROOT="$HERE"; fi
PATCH_DIR_REPO="$ROOT/patches"
WORK="${1:-$PWD/build-$KREL}"
OUT="$WORK/out"

ok(){ printf '[OK]   %s\n' "$*"; }
info(){ printf '[INFO] %s\n' "$*"; }
die(){ printf '[ERROR] %s\n' "$*" >&2; exit 1; }

banner(){ printf '\n============================================================\n %s\n============================================================\n' "$*"; }

# ------------------------------------------------------------- preflight ----
banner 'PREFLIGHT'
. /etc/os-release
[[ "${VERSION_CODENAME:-}" == "$UBUNTU_CODENAME" && "${VERSION_ID:-}" == "26.04" ]] ||
  die "Ubuntu 26.04 ($UBUNTU_CODENAME) required"
[[ "$(uname -m)" == x86_64 && "$(dpkg --print-architecture)" == amd64 ]] || die 'amd64 required'
[[ "$(id -u)" != 0 ]] || die 'run as an unprivileged build user'
(( $# <= 1 )) || die 'usage: build-kernel.sh [new-workspace]'
[[ "${BUILD_JOBS:-}" =~ ^([1-9]|1[0-6])$ ]] || die 'BUILD_JOBS must be 1–16'
[[ "${BUILD_PREPARE_ONLY:-}" == 0 || "${BUILD_PREPARE_ONLY:-}" == 1 ]] || die 'invalid BUILD_PREPARE_ONLY'
for t in dpkg-source dpkg-deb dpkg-parsechangelog dpkg-checkbuilddeps fakeroot git python3 rsync bc bison flex sha256sum clang-21; do
  command -v "$t" >/dev/null || die "missing prepared tool: $t"
done
for v in SOURCE_BUNDLE SOURCE_LOCK SOURCE_LOCK_SHA256 DEPENDENCY_LOCK DEPENDENCY_LOCK_SHA256; do
  [[ -n "${!v:-}" ]] || die "required approved input: $v"
done
python3 "$HERE/package_integrity.py" names --abi "$CUSTOM_ABI_NUM" >/dev/null || die 'invalid development ABI'
[[ "$(git -C "$ROOT" rev-parse --show-toplevel)" == "$ROOT" ]] || die 'reviewed Git checkout required'
[[ -z "$(git -C "$ROOT" status --porcelain --untracked-files=all)" ]] || die 'repository must be clean'
REPO_COMMIT=$(git -C "$ROOT" rev-parse HEAD)
SOURCE_BUNDLE=$(realpath -s -- "$SOURCE_BUNDLE")
SOURCE_LOCK=$(realpath -s -- "$SOURCE_LOCK")
DEPENDENCY_LOCK=$(realpath -s -- "$DEPENDENCY_LOCK")
if [[ -n "$DEPENDENCY_ARCHIVE_BUNDLE" || -n "$DEPENDENCY_ARCHIVE_LOCK_SHA256" ]]; then
  [[ -n "$DEPENDENCY_ARCHIVE_BUNDLE" && -n "$DEPENDENCY_ARCHIVE_LOCK_SHA256" ]] || die 'both archive bundle and approved digest required'
  DEPENDENCY_ARCHIVE_BUNDLE=$(realpath -s -- "$DEPENDENCY_ARCHIVE_BUNDLE")
fi
WORK=$(realpath -m -- "$WORK"); OUT="$WORK/out"
[[ "$WORK" =~ ^/[a-zA-Z0-9_./+-]+$ ]] || die 'workspace path must use simple ASCII path characters'
[[ ! -e "$WORK" && ! -L "$WORK" ]] || die 'workspace must not exist; never reuse source or outputs'
mkdir -m 700 -- "$WORK" || die 'cannot create fresh private workspace'
mkdir -- "$OUT" "$WORK/src" "$WORK/input" "$WORK/home" "$WORK/tmp"
export HOME="$WORK/home" TMPDIR="$WORK/tmp"
FREE_KIB=$(df -Pk "$WORK" | awk 'NR==2{print $4}')
MIN_FREE_GIB=45
[[ "$BUILD_PREPARE_ONLY" == 1 ]] && MIN_FREE_GIB=8
[[ -n "${FREE_KIB:-}" && $FREE_KIB -ge $((MIN_FREE_GIB*1024*1024)) ]] || die "need >= $MIN_FREE_GIB GiB free at workspace"
[[ -s "$PATCH_DIR_REPO/SHA256SUMS" ]] || die 'patch manifest missing'
(cd "$PATCH_DIR_REPO" && sha256sum -c SHA256SUMS) || die 'vendored patch checksum mismatch'
ok 'reviewed repository and patch checksums verified'

banner 'EXACT APPROVED INPUTS (offline; no host package changes)'
python3 "$HERE/build_inputs.py" verify-source --lock "$SOURCE_LOCK" --sha256 "$SOURCE_LOCK_SHA256" --bundle "$SOURCE_BUNDLE"
python3 "$HERE/build_inputs.py" verify-dependencies --lock "$DEPENDENCY_LOCK" --sha256 "$DEPENDENCY_LOCK_SHA256"
cp --no-dereference -- "$SOURCE_LOCK" "$WORK/input/SOURCE-LOCK.json"
cp --no-dereference -- "$DEPENDENCY_LOCK" "$WORK/input/DEPENDENCY-LOCK.json"
cmp -s -- "$WORK/input/SOURCE-LOCK.json" "$ROOT/build-locks/linux-7.0.0-44.44.json" ||
  die 'source lock differs from the reviewed repository pin'
cmp -s -- "$WORK/input/DEPENDENCY-LOCK.json" "$ROOT/build-locks/resolute-amd64-dependencies.json" ||
  die 'dependency lock differs from the reviewed reference environment'
if [[ -n "$DEPENDENCY_ARCHIVE_BUNDLE" ]]; then
  cp --no-dereference -- "$ROOT/build-locks/resolute-amd64-archives.json" "$WORK/input/DEPENDENCY-ARCHIVES.json"
  python3 "$HERE/dependency_archives.py" --dependency-lock "$WORK/input/DEPENDENCY-LOCK.json" \
    --dependency-sha256 "$DEPENDENCY_LOCK_SHA256" verify \
    --archive-lock "$WORK/input/DEPENDENCY-ARCHIVES.json" --archive-sha256 "$DEPENDENCY_ARCHIVE_LOCK_SHA256" \
    --directory "$DEPENDENCY_ARCHIVE_BUNDLE"
else
  info 'binary dependency archives not supplied; version-locked development probe only'
fi
mkdir -- "$WORK/input/source"
cp --no-dereference -- "$SOURCE_BUNDLE"/* "$WORK/input/source/"
python3 "$HERE/build_inputs.py" verify-source --lock "$WORK/input/SOURCE-LOCK.json" --sha256 "$SOURCE_LOCK_SHA256" --bundle "$WORK/input/source"
python3 "$HERE/build_inputs.py" verify-dependencies --lock "$WORK/input/DEPENDENCY-LOCK.json" --sha256 "$DEPENDENCY_LOCK_SHA256"

banner "EXTRACT VERIFIED SOURCE: $PIN_SOURCE_VERSION"
SRC_PARENT="$WORK/src"
SRC="$SRC_PARENT/linux"
dpkg-source -x "$WORK/input/source/linux_$PIN_SOURCE_VERSION.dsc" "$SRC" > "$WORK/extract.log" 2>&1 ||
  { tail -30 "$WORK/extract.log" >&2; die 'exact source extraction failed'; }
[[ -f "$SRC/debian.master/changelog" && -f "$SRC/drivers/pci/setup-bus.c" &&
   -f "$SRC/drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c" ]] || die 'unexpected Ubuntu source layout'
cd "$SRC"
ACTUAL=$(dpkg-parsechangelog -l debian.master/changelog -S Version)
[[ "$ACTUAL" == "$PIN_SOURCE_VERSION" ]] || die "source version drift: $ACTUAL"
SOURCE_DATE_EPOCH=$(dpkg-parsechangelog -l debian.master/changelog -S Timestamp)
[[ "$SOURCE_DATE_EPOCH" =~ ^[1-9][0-9]+$ ]] || die 'invalid source changelog timestamp'
export SOURCE_DATE_EPOCH
export KBUILD_BUILD_TIMESTAMP="$(date -u -d "@$SOURCE_DATE_EPOCH" '+%a %b %d %T UTC %Y')"
export GIT_CEILING_DIRECTORIES="$SRC_PARENT"
python3 "$HERE/build_provenance.py" inventory --tree "$SRC" --output "$WORK/SOURCE-TREE-PRISTINE.json"
ok "source archives and extracted tree recorded: $ACTUAL"

# ------------------------------------------------------------- clean --------
banner 'CLEAN'
fakeroot debian/rules clean > "$WORK/clean.log" 2>&1 || { tail -20 "$WORK/clean.log" >&2; die 'debian/rules clean failed'; }
ok 'source cleaned'

# ------------------------------------------------------------- IFLB ---------
banner 'IFLB (XGMI hive) — vendored patch'
git apply --check "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" ||
  die 'IFLB patch does not apply to the freshly extracted pinned source'
git apply "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" || die 'IFLB patch apply failed'
git apply --reverse --check "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" ||
  die 'IFLB post-apply verification failed'
ok 'IFLB patch in place'

# ---------------------------------------------------- PCI upstream chain ----
banner 'PCI resource fix series (11 pinned upstream commits + local ALIGN patch)'
python3 "$HERE/apply-pci-series.py" --source "$SRC" --patch-dir "$PATCH_DIR_REPO" \
  --report "$WORK/PCI-SERIES.json" || die 'PCI series failed; discard source workspace and inspect the log'
ok 'PCI series staged, applied and byte-verified'

# ------------------------------------------------ V620 powercap floor -------
banner 'V620 experimental minimum PPT range (driver-load opt-in, default off)'
PPTC=drivers/gpu/drm/amd/pm/swsmu/smu11/sienna_cichlid_ppt.c
SMUH=drivers/gpu/drm/amd/pm/swsmu/inc/amdgpu_smu.h
V620_PATCH="$PATCH_DIR_REPO/suite/v620-powercap-min-120W.patch"
V620_STAGE=$(mktemp -d "$WORK/v620-stage.XXXXXXXX")
(
  cd "$V620_STAGE" || die 'V620 staging directory unavailable'
  git init -q || die 'V620 staging init failed'
  for f in "$PPTC" "$SMUH"; do
    mkdir -p "$(dirname "$f")" || die 'V620 staging mkdir failed'
    cp "$SRC/$f" "$f" || die 'V620 staging copy failed'
  done
  git apply --check "$V620_PATCH" ||
    die 'V620 patch does not apply cleanly; discard old or partial workspace'
  git apply "$V620_PATCH" || die 'V620 patch apply failed'
  git apply --reverse --check "$V620_PATCH" || die 'V620 reverse verification failed'
  grep -Fq 'module_param_named(v620_min_powercap_120w, v620_min_powercap_120w, uint, 0444);' "$PPTC" ||
    die 'V620 read-only opt-in missing'
  grep -Fq '.set_power_limit = sienna_cichlid_v620_set_power_limit,' "$PPTC" ||
    die 'V620 guarded setter missing'
  grep -Fq 'bool v620_min_powercap_override;' "$SMUH" ||
    die 'V620 per-device state missing'
) || { rm -rf -- "$V620_STAGE"; die 'V620 patch staging failed'; }
for f in "$PPTC" "$SMUH"; do
  cp "$V620_STAGE/$f" "$SRC/$f" || die 'V620 copy-back failed; discard source workspace'
  cmp -s "$V620_STAGE/$f" "$SRC/$f" || die 'V620 copy-back verification failed'
done
rm -rf -- "$V620_STAGE"
ok 'V620 range patch verified (default off; no cap automatically applied)'

# -------------------------------------------------- VM P2PDMA guest support -
banner 'P2PDMA policy (explicit VM and native GPU pairs)'
# The two patches share context. Validate them in their declared order in an
# isolated temporary tree; reject old, partial or already-modified sources.
P2P_STAGE=$(mktemp -d "$WORK/p2pdma-stage.XXXXXXXX")
mkdir -p "$P2P_STAGE/drivers/pci"
cp "$SRC/drivers/pci/p2pdma.c" "$P2P_STAGE/drivers/pci/p2pdma.c"
(
  cd "$P2P_STAGE"
  # A separate git work tree prevents parent-repository prefix filtering.
  git init -q
  for name in p2pdma-vm-guest.patch p2pdma-bare-force.patch; do
    git apply --check "$PATCH_DIR_REPO/suite/$name" ||
      die "$name cannot apply to pinned source; discard old or partial workspace"
    git apply "$PATCH_DIR_REPO/suite/$name" || die "$name apply failed"
    git apply --reverse --check "$PATCH_DIR_REPO/suite/$name" ||
      die "$name reverse verification failed"
  done
  grep -Fq 'early_param("p2pdma_vm_pair", p2pdma_vm_pair_setup);' drivers/pci/p2pdma.c ||
    die 'VM pair policy missing'
  grep -Fq 'early_param("p2pdma_force_host_bridge", p2pdma_force_setup);' drivers/pci/p2pdma.c ||
    die 'native opt-in missing'
  grep -Fq 'p2pdma_bare_pair(provider, client, true)' drivers/pci/p2pdma.c ||
    die 'native pair gate missing'
  grep -Fq 'p2pdma_bare_pair(pdev, client, false)' drivers/pci/p2pdma.c ||
    die 'native cache guard missing'
) || { rm -rf -- "$P2P_STAGE"; die 'P2PDMA patch staging failed'; }
cp "$P2P_STAGE/drivers/pci/p2pdma.c" "$SRC/drivers/pci/p2pdma.c"
cmp -s "$P2P_STAGE/drivers/pci/p2pdma.c" "$SRC/drivers/pci/p2pdma.c" ||
  die 'P2PDMA copy-back verification failed; discard source workspace'
rm -rf -- "$P2P_STAGE"
ok 'P2PDMA patches staged, applied and verified (local exceptions default off)'

# --------------------------------------------------- custom ABI version -----
banner "ABI -> $KREL"
python3 "$HERE/build_changelog.py" apply --source "$SRC" --abi "$CUSTOM_ABI_NUM" ||
  die 'master and dpkg-facing changelog synchronization failed'
export do_linux_main_modules_depends=false
fakeroot debian/rules debian/control do_linux_main_modules_depends=false > "$WORK/control-generation.log" 2>&1 ||
  { tail -20 "$WORK/control-generation.log" >&2; die 'control regeneration failed'; }
python3 "$HERE/build_changelog.py" verify --source "$SRC" --abi "$CUSTOM_ABI_NUM" ||
  die 'control regeneration changed the approved package version'
[[ "$(dpkg-parsechangelog -S Version)" == "$NEW_VERSION" ]] ||
  die 'dpkg default changelog version differs'
for pkg in "linux-modules-$KREL" "linux-image-unsigned-$KREL" "linux-headers-$KREL" "linux-headers-$HDRBASE" "linux-lib-rust-$KREL"; do
  grep -Fxq "Package: $pkg" debian/control || die "debian/control missing $pkg"
done
ok "package control regenerated: $NEW_VERSION"

# ------------------------------------------------------------- build --------
banner "BUILD (this takes a while) -> $KREL"
RUSTC_REAL=$(readlink -f /usr/bin/$PIN_RUST_PACKAGE)
[[ -x "$RUSTC_REAL" ]] || die "$PIN_RUST_PACKAGE missing"
RBIN="$WORK/rust-bin"; mkdir -p "$RBIN"
[[ "$(basename "$RUSTC_REAL")" == rustc ]] && RBIN=$(dirname "$RUSTC_REAL") || ln -sf "$RUSTC_REAL" "$RBIN/rustc"
export PATH="$RBIN:/usr/lib/llvm-21/bin:$PATH"
export RUSTC="$RUSTC_REAL" HOSTRUSTC="$RUSTC_REAL"
export LIBCLANG_PATH=/usr/lib/llvm-21/lib CLANG_PATH=/usr/lib/llvm-21/bin/clang
[[ -x /usr/lib/rust-1.93/bin/rustfmt ]] && export RUSTFMT=/usr/lib/rust-1.93/bin/rustfmt
[[ -d /usr/src/rustc-1.93.1/library ]] && export RUST_LIB_SRC=/usr/src/rustc-1.93.1/library
RV=$(rustc --version | awk '{print $2}'); RL=$(rustc -vV | awk '$1=="LLVM"&&$2=="version:"{print $3}')
CV=$(clang --version | head -1)
[[ "$RV" == "$PIN_RUST_VERSION" && "$RL" == "$PIN_RUST_LLVM" ]] ||
  die "toolchain drift: rustc $RV (LLVM $RL) != pinned $PIN_RUST_VERSION (LLVM $PIN_RUST_LLVM)"
case "$CV" in *'version 21.1.8 '*) ;; *) die "clang drift: $CV (pinned: LLVM 21.1.8)" ;; esac
info "toolchain locked: rustc $RV (LLVM $RL) | $CV"

# Neutral, reproducible build identity (no originating host leaks in UTS version).
# MUST be passed on the kmake command line next to KBUILD_BUILD_VERSION:
# plain env vars do not survive Ubuntu's clean-environment recursive make and
# top-level makefile variables are not exported to the kernel sub-make.
banner 'BUILD IDENTITY -> builder@localhost'
IDENTF=debian/rules.d/0-common-vars.mk
if grep -q 'KBUILD_BUILD_USER="builder"' "$IDENTF"; then
  info 'identity already injected'
else
  python3 - <<'IDENT_PY'
from pathlib import Path
import os
f = Path('debian/rules.d/0-common-vars.mk')
lines = f.read_text().splitlines(True)
anchors = [i for i,l in enumerate(lines) if 'KBUILD_BUILD_VERSION="$(uploadnum)"' in l]
if len(anchors) != 1:
    raise SystemExit('identity anchor KBUILD_BUILD_VERSION not unique — packaging drift')
anchor = anchors[0]
pad = lines[anchor][:len(lines[anchor]) - len(lines[anchor].lstrip())]
lines[anchor+1:anchor+1] = [f'{pad}KBUILD_BUILD_USER="builder" \\\n',
                            f'{pad}KBUILD_BUILD_HOST="localhost" \\\n',
                            f'{pad}KBUILD_BUILD_TIMESTAMP="{os.environ["KBUILD_BUILD_TIMESTAMP"]}" \\\n']
f.write_text(''.join(lines))
print('IDENTITY=INJECTED at line', anchor+2)
IDENT_PY
fi
grep -Fq 'KBUILD_BUILD_HOST="localhost"' "$IDENTF" && grep -Fq "KBUILD_BUILD_TIMESTAMP=\"$KBUILD_BUILD_TIMESTAMP\"" "$IDENTF" || die 'identity/timestamp injection failed'

JOBS="$BUILD_JOBS"
export DEB_BUILD_OPTIONS="parallel=$JOBS"
export DEBFULLNAME='gfx1030-xGMI-Ubuntu' DEBEMAIL='build@localhost'
dpkg-checkbuilddeps -a amd64 debian/control || die 'prepared dependencies do not satisfy regenerated source control'
python3 "$HERE/build_provenance.py" inventory --tree "$SRC" --output "$WORK/SOURCE-TREE-PREPARED.json"
python3 "$HERE/build_provenance.py" delta --before "$WORK/SOURCE-TREE-PRISTINE.json" \
  --after "$WORK/SOURCE-TREE-PREPARED.json" --output "$WORK/SOURCE-DELTA.json"
python3 "$HERE/build_provenance.py" tools --output "$WORK/TOOLCHAIN.json"
info "JOBS=$JOBS SOURCE_DATE_EPOCH=$SOURCE_DATE_EPOCH"
if [[ "$BUILD_PREPARE_ONLY" == 1 ]]; then
  python3 "$HERE/build_inputs.py" verify-dependencies --lock "$WORK/input/DEPENDENCY-LOCK.json" --sha256 "$DEPENDENCY_LOCK_SHA256"
  [[ "$(git -C "$ROOT" rev-parse HEAD)" == "$REPO_COMMIT" && -z "$(git -C "$ROOT" status --porcelain --untracked-files=all)" ]] || die 'repository changed during preparation'
  echo 'SOURCE_PREPARATION=PASS; KERNEL_BUILD=NOT_TESTED'
  exit 0
fi
# The canonical full-build ABI must reproduce the independently observed
# preparation before spending resources on compilation. Preparation-only
# runs can establish new reference evidence after a reviewed source change.
if [[ "$CUSTOM_ABI_NUM" == 4345 ]]; then
  [[ -f "$ROOT/build-locks/prepared-source.SHA256SUMS" ]] ||
    die 'canonical preparation reference missing'
  (cd "$WORK" && sha256sum --strict -c "$ROOT/build-locks/prepared-source.SHA256SUMS") ||
    die 'canonical prepared source or toolchain differs from approved reference'
  echo 'CANONICAL_PREPARATION=VERIFIED'
else
  info 'alternate ABI: canonical preparation fingerprints not applicable'
fi
banner 'COMMON HEADER PACKAGE PREFLIGHT'
HEADER_LOG="$WORK/common-headers.log"
fakeroot debian/rules binary-headers do_linux_main_modules_depends=false > "$HEADER_LOG" 2>&1 ||
  { tail -40 "$HEADER_LOG" >&2; die 'common header build failed'; }
HEADER_PACKAGE="$SRC_PARENT/linux-headers-${HDRBASE}_${NEW_VERSION}_all.deb"
[[ -f "$HEADER_PACKAGE" && ! -L "$HEADER_PACKAGE" ]] ||
  die 'common header archive missing at exact expected path/version'
python3 "$HERE/package_integrity.py" check-common-header --abi "$CUSTOM_ABI_NUM" --file "$HEADER_PACKAGE" ||
  die 'common header archive metadata or payload mismatch'
python3 "$HERE/build_changelog.py" verify --source "$SRC" --abi "$CUSTOM_ABI_NUM"
ok 'common header package version and payload verified before kernel compilation'

BUILD_LOG="$WORK/build-$KREL.log"
set +e
fakeroot debian/rules binary-generic binary-perarch do_linux_main_modules_depends=false > "$BUILD_LOG" 2>&1
rc=$?
set -e
[[ $rc -eq 0 ]] || { tail -30 "$BUILD_LOG" >&2; die "build failed rc=$rc (log: $BUILD_LOG)"; }
python3 "$HERE/build_changelog.py" verify --source "$SRC" --abi "$CUSTOM_ABI_NUM"
ok 'packages built'

# ------------------------------------------------------------- output -------
banner 'COLLECT'
# Reject stale outputs and ambiguous candidates rather than choose the first.
[[ -z "$(find "$OUT" -mindepth 1 -print -quit)" ]] || die 'output directory not empty; use a fresh workspace'
NAMES=$(python3 "$HERE/package_integrity.py" names --abi "$CUSTOM_ABI_NUM") || die 'invalid target ABI'
mapfile -t EXPECTED_DEBS <<< "$NAMES"
(( ${#EXPECTED_DEBS[@]} == 5 )) || die 'unexpected bundle specification'
found=0
for name in "${EXPECTED_DEBS[@]}"; do
  mapfile -d '' -t candidates < <(find "$WORK/src" -maxdepth 2 -type f -name "$name" -print0)
  if (( ${#candidates[@]} != 1 )); then
    info 'observed package archive names:'
    find "$WORK/src" -maxdepth 2 -type f -name '*.deb' -printf '%f\n' | LC_ALL=C sort
    die "expected exactly one candidate: $name (found ${#candidates[@]})"
  fi
  cp -- "${candidates[0]}" "$OUT/$name"
  found=$((found+1))
done
# Ubuntu 26.04 supports disabling external companion dependencies at build time.
# Fail sealing if the pinned packaging ignored that option; never rewrite finished debs.
cp -- "$WORK/PCI-SERIES.json" "$OUT/PCI-SERIES.json"
# The sealed bundle validates the IOMMU config in the modules package.
# Complete before/after tree evidence covers packaging changes, not only patch targets.
python3 "$HERE/build_inputs.py" verify-dependencies --lock "$WORK/input/DEPENDENCY-LOCK.json" --sha256 "$DEPENDENCY_LOCK_SHA256"
python3 "$HERE/build_inputs.py" verify-source --lock "$WORK/input/SOURCE-LOCK.json" --sha256 "$SOURCE_LOCK_SHA256" --bundle "$WORK/input/source"
[[ "$(git -C "$ROOT" rev-parse HEAD)" == "$REPO_COMMIT" && -z "$(git -C "$ROOT" status --porcelain --untracked-files=all)" ]] ||
  die 'repository changed during build'
if [[ -n "$DEPENDENCY_ARCHIVE_BUNDLE" ]]; then
  python3 "$HERE/dependency_archives.py" --dependency-lock "$WORK/input/DEPENDENCY-LOCK.json" \
    --dependency-sha256 "$DEPENDENCY_LOCK_SHA256" verify \
    --archive-lock "$WORK/input/DEPENDENCY-ARCHIVES.json" --archive-sha256 "$DEPENDENCY_ARCHIVE_LOCK_SHA256" \
    --directory "$DEPENDENCY_ARCHIVE_BUNDLE"
  cp -- "$WORK/input/DEPENDENCY-ARCHIVES.json" "$OUT/"
fi
cp -- "$WORK/input/SOURCE-LOCK.json" "$WORK/input/DEPENDENCY-LOCK.json" \
  "$WORK/SOURCE-TREE-PRISTINE.json" "$WORK/SOURCE-TREE-PREPARED.json" "$WORK/SOURCE-DELTA.json" "$WORK/TOOLCHAIN.json" "$OUT/"
MANIFEST_RESULT=$(python3 "$HERE/package_integrity.py" seal --abi "$CUSTOM_ABI_NUM" --directory "$OUT") || die 'package bundle validation failed'
info "$MANIFEST_RESULT"
{
  echo "kernel=$KREL"; echo "debian_version=$NEW_VERSION"; echo "$MANIFEST_RESULT"
  echo "iommu_policy=validated_in_modules_payload"; echo "linux_main_modules_depends=false"; echo "base_source=$PIN_SOURCE_VERSION"; echo "toolchain=rustc-$RV/llvm-$RL/$CV"
  echo "source_date_epoch=$SOURCE_DATE_EPOCH"; echo "host=builder-localhost"; echo "repo_commit=$REPO_COMMIT"
  echo "pci_series_manifest_sha256=$(sha256sum "$PATCH_DIR_REPO/pci-series.txt" | cut -d" " -f1)"; echo "pci_series_report=PCI-SERIES.json"; echo "align_fix=yes"; echo "iflb=yes"; echo "v620_powercap_floor=experimental_opt_in_default_off"; echo "p2pdma_vm_guest=explicit_boot_bound_pairs"; echo "p2pdma_bare_force=explicit_native_gpu_pairs"
} > "$OUT/MANIFEST.txt"
python3 "$HERE/build_provenance.py" seal --out "$OUT" --source-lock "$SOURCE_LOCK_SHA256" \
  --deps-lock "$DEPENDENCY_LOCK_SHA256" --source-tree "$(sha256sum "$WORK/SOURCE-TREE-PREPARED.json" | cut -d" " -f1)" \
  --source-delta "$(sha256sum "$WORK/SOURCE-DELTA.json" | cut -d" " -f1)" \
  --toolchain "$(sha256sum "$WORK/TOOLCHAIN.json" | cut -d" " -f1)" \
  --repo-commit "$REPO_COMMIT" --epoch "$SOURCE_DATE_EPOCH" --jobs "$JOBS" --abi "$CUSTOM_ABI_NUM"
python3 "$HERE/build_provenance.py" verify --out "$OUT"
ok "$found debs + SHA256SUMS + complete build provenance in $OUT"
echo; echo "DONE. Install on the same-class machine:"
echo "  Review the bundle and independently approve the manifest digest before installation."
echo "  See docs/PACKAGE-QUALIFICATION.md."
