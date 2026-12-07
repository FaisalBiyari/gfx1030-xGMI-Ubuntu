#!/usr/bin/env bash
# =============================================================================
# gfx1030-xGMI-Ubuntu — pinned from-scratch builder
# =============================================================================
# Builds the MacPro2019LocalAI IFLB + PCI-barrier kernel suite against an
# EXACT, pinned Ubuntu 26.04 kernel source revision. Everything version-
# sensitive is hardcoded below and verified at runtime: if Ubuntu moves on,
# this script still reproduces the SAME kernel (or fails loudly).
#
# What this kernel suite adds over stock Ubuntu generic:
#   1. IFLB        — Sienna Cichlid (Navi 21) XGMI hive on the Mac Pro 2019:
#                    gmc_v10_0 XGMI enablement, gfxhub framebuffer aperture,
#                    hive node discovery + function-table hook.
#   2. PCI chain   — 11 upstream bridge-window/resource-allocation fixes
#                    (full torvalds/linux commit SHAs in patches/pci-series.txt).
#   3. ALIGN fix   — pbus_size_mem(): pad mandatory composite windows with
#                    ALIGN(max(r_size, align), align) (N. Britton's analysis
#                    for commit 3958bf16e2fe, first shipped in Linux 7.0).
#                    Conservatively pads nested windows; can over-reserve
#                    MMIO. Physical allocation and boot tests are required.
#
# Build host requirements: Ubuntu 26.04 (resolute) amd64, ~50 GiB free disk,
# sudo (build deps only). Bare-metal, VM, or container all fine. This script
# ONLY BUILDS .deb packages; it installs nothing and changes nothing except
# the build workspace. Install only with the current install-debs.sh workflow.
#
# Usage:  sudo apt-get update && ./build-kernel.sh [workspace-dir]
# Output: ./out/*.deb + SHA256SUMS + MANIFEST.txt  (workspace/out)
# =============================================================================
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive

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
PATCH_DIR_REPO="${PATCH_DIR_REPO:-$ROOT/patches}"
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
  die "Ubuntu 26.04 ($UBUNTU_CODENAME) required; found ${PRETTY_NAME:-unknown}. Pinned builder refuses other releases."
[[ "$(uname -m)" == x86_64 && "$(dpkg --print-architecture)" == amd64 ]] || die 'amd64 required'
[[ "$(id -u)" != 0 ]] || die 'run as a normal sudo-capable user, not root'
for t in sudo apt-get dpkg-deb dpkg-parsechangelog fakeroot git curl python3 rsync bc bison flex; do
  command -v "$t" >/dev/null || die "missing tool: $t"
done
mkdir -p "$WORK/out" "$WORK/src"
WORK=$(realpath "$WORK"); OUT="$WORK/out"
[[ "$WORK" != *' '* ]] || die 'workspace path must not contain spaces'
FREE_KIB=$(df -Pk "$WORK" | awk 'NR==2{print $4}')
[[ -n "${FREE_KIB:-}" && $FREE_KIB -ge $((45*1024*1024)) ]] || die 'need >= 45 GiB free at workspace'
[[ -s "$PATCH_DIR_REPO/SHA256SUMS" ]] || die "patches/ tree with SHA256SUMS not found next to this script"

PATCH_DIR_REPO=$(realpath "$PATCH_DIR_REPO")
# verify vendored patches against checksums
(cd "$PATCH_DIR_REPO" && sha256sum -c SHA256SUMS) || die 'vendored patch checksum mismatch — do not build'
ok 'vendored patches verified'

# --------------------------------------------------------- build deps -------
banner 'BUILD DEPENDENCIES (official Ubuntu archive only)'
# deb-src for the pinned pocket (idempotent)
if ! apt-cache showsrc linux 2>/dev/null | grep -q '^Package: linux$'; then
  info 'enabling official deb-src repositories'
  printf '%s\n' \
    'Types: deb-src' "URIs: https://archive.ubuntu.com/ubuntu/" \
    "Suites: $UBUNTU_CODENAME $UBUNTU_CODENAME-updates" \
    'Components: main restricted universe multiverse' \
    'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg' '' \
    'Types: deb-src' "URIs: https://security.ubuntu.com/ubuntu/" \
    "Suites: $UBUNTU_CODENAME-security" \
    'Components: main restricted universe multiverse' \
    'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg' \
    | sudo tee /etc/apt/sources.list.d/gfx1030-xgmi-kernel-deb-src.sources >/dev/null
fi
sudo apt-get update -qq
if apt-cache policy | grep -q "$UBUNTU_CODENAME-proposed"; then die 'do-proposed pocket enabled: disable it for a stable LTS build'; fi

sudo apt-get install -y -qq \
  build-essential fakeroot dpkg-dev devscripts debhelper bc bison flex \
  libssl-dev libelf-dev libncurses-dev dwarves pahole rsync git curl \
  ca-certificates patch zstd lz4 cpio kmod pciutils python3 dkms >/dev/null ||
  die 'core build prerequisites failed'
sudo apt-get build-dep -y "linux=$PIN_SOURCE_VERSION" >/dev/null ||
  sudo apt-get build-dep -y linux >/dev/null || die 'Ubuntu linux build dependencies failed'
sudo apt-get install -y -qq "$PIN_CLANG_PACKAGE" "$PIN_LLVM_DEV_PACKAGE" "$PIN_RUST_PACKAGE" >/dev/null ||
  die "pinned toolchain packages unavailable ($PIN_CLANG_PACKAGE, $PIN_LLVM_DEV_PACKAGE, $PIN_RUST_PACKAGE)"
ok 'build dependencies installed (pinned toolchain packages present)'

# ------------------------------------------------------------ source --------
banner "SOURCE: canonical linux=$PIN_SOURCE_VERSION"
SRC_PARENT="$WORK/src"
mkdir -p "$SRC_PARENT"
SRC="$SRC_PARENT/linux-${PIN_SOURCE_VERSION%.*}-$PIN_SOURCE_VERSION" # conservative guess, re-derived below
if [[ -d "$SRC_PARENT" ]] && find "$SRC_PARENT" -maxdepth 2 -name debian.master -type d | grep -q .; then
  SRC=$(dirname "$(find "$SRC_PARENT" -maxdepth 2 -name debian.master -type d | head -1)")
  info "reusing existing source tree: $SRC"
else
  ( cd "$SRC_PARENT" && apt-get source -qq "linux=$PIN_SOURCE_VERSION" ) ||
    die "pinned source $PIN_SOURCE_VERSION no longer fetchable from the archive.
     Fallback: clone the Ubuntu kernel git and check out the matching tag:
       git clone --depth=1 https://github.com/ubuntu/linux --branch Ubuntu-${PIN_SOURCE_VERSION%.*}.44 ubuntu-linux
     then place it at: $SRC_PARENT/linux-<version>/"
  SRC=$(dirname "$(find "$SRC_PARENT" -maxdepth 2 -name debian.master -type d | head -1)")
fi
[[ -n "${SRC:-}" && -f "$SRC/debian.master/changelog" &&
   -f "$SRC/drivers/pci/setup-bus.c" &&
   -f "$SRC/drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c" ]] || die 'unexpected Ubuntu source layout'
cd "$SRC"
ACTUAL=$(dpkg-parsechangelog -l debian.master/changelog -S Version)
[[ "$ACTUAL" == "$PIN_SOURCE_VERSION" ]] || die "source version drift: $ACTUAL != $PIN_SOURCE_VERSION"
ok "source verified: $ACTUAL"

# keep a pristine copy for provenance diffs (safe to delete afterwards)
if [[ ! -d "$WORK/pristine" ]]; then
  mkdir -p "$WORK/pristine"
  for f in drivers/pci/setup-bus.c drivers/pci/setup-res.c drivers/pci/probe.c \
           kernel/resource.c drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c \
           drivers/gpu/drm/amd/amdgpu/gfxhub_v2_1.c \
           drivers/gpu/drm/amd/amdgpu/amdgpu_xgmi.c drivers/pci/p2pdma.c \
           drivers/gpu/drm/amd/pm/swsmu/smu11/sienna_cichlid_ppt.c \
           drivers/gpu/drm/amd/pm/swsmu/inc/amdgpu_smu.h; do
    mkdir -p "$WORK/pristine/$(dirname $f)"; cp "$f" "$WORK/pristine/$f"
  done
fi

# ------------------------------------------------------------- clean --------
banner 'CLEAN'
fakeroot debian/rules clean > "$WORK/clean.log" 2>&1 || { tail -20 "$WORK/clean.log" >&2; die 'debian/rules clean failed'; }
ok 'source cleaned'

# ------------------------------------------------------------- IFLB ---------
banner 'IFLB (XGMI hive) — vendored patch'
if git apply --reverse --check "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" 2>/dev/null; then
  info 'exact IFLB patch already applied'
elif git apply --check "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" 2>/dev/null; then
  git apply "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" || die 'IFLB patch apply failed'
else
  die 'IFLB patch neither applies nor reverses cleanly; use a fresh pinned source tree (old or partial IFLB trees are not accepted)'
fi
git apply --reverse --check "$PATCH_DIR_REPO/suite/iflb-xgmi-hive.patch" ||
  die 'IFLB post-apply verification failed'
ok 'IFLB patch in place'

# ---------------------------------------------------- PCI upstream chain ----
banner 'PCI resource fix series (11 pinned upstream commits + local ALIGN patch)'
python3 "$HERE/apply-pci-series.py" --source "$SRC" --patch-dir "$PATCH_DIR_REPO" \
  --report "$OUT/PCI-SERIES.json" || die 'PCI series failed; discard source workspace and inspect the log'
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

# ------------------------------------------ archive-only dep stripping -----
# linux-modules for a CUSTOM ABI would otherwise depend on
# linux-main-modules-{zfs,v4l2loopback}-<custom-abi> companion packages that
# only exist for stock Canonical ABIs. v07 stripped these at install; the
# pinned builder now strips them at build (control rewrite), matching the
# v1.1.0 release semantics for all future ABIs.

# --------------------------------------------------- custom ABI version -----
banner "ABI -> $KREL"
CHANGELOG='debian.master/changelog'
ORIG=$(dpkg-parsechangelog -l "$CHANGELOG" -S Version)
if grep -q "(${NEW_VERSION})" "$CHANGELOG"; then
  info 'changelog already carries custom version'
else
  CHANGELOG="$CHANGELOG" NEW_VERSION="$NEW_VERSION" python3 - <<'CHLOG_PY'
from pathlib import Path
import os, re
p = Path(os.environ['CHANGELOG'])
lines = p.read_text().splitlines()
updated, n = re.subn(r'\([^)]*\)', '(' + os.environ['NEW_VERSION'] + ')', lines[0], count=1)
if n != 1 or not updated.startswith('linux ('):
    raise SystemExit('unexpected changelog header format')
lines[0] = updated
p.write_text('\n'.join(lines) + '\n')
CHLOG_PY
fi
[[ "$(dpkg-parsechangelog -l "$CHANGELOG" -S Version)" == "$NEW_VERSION" ]] || die 'custom version not applied'
fakeroot debian/rules debian/control > "$WORK/control-generation.log" 2>&1 ||
  { tail -20 "$WORK/control-generation.log" >&2; die 'control regeneration failed'; }
for pkg in "linux-modules-$KREL" "linux-image-unsigned-$KREL" "linux-headers-$KREL"; do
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
case "$CV" in *'version 21.'*) ;; *) die "clang drift: $CV (pinned: LLVM 21)" ;; esac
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
f = Path('debian/rules.d/0-common-vars.mk')
lines = f.read_text().splitlines(True)
anchor = next((i for i,l in enumerate(lines) if 'KBUILD_BUILD_VERSION="$(uploadnum)"' in l), None)
if anchor is None:
    raise SystemExit('identity anchor KBUILD_BUILD_VERSION not found — packaging drift')
pad = lines[anchor][:len(lines[anchor]) - len(lines[anchor].lstrip())]
lines[anchor+1:anchor+1] = [f'{pad}KBUILD_BUILD_USER="builder" \\\n',
                            f'{pad}KBUILD_BUILD_HOST="localhost" \\\n']
f.write_text(''.join(lines))
print('IDENTITY=INJECTED at line', anchor+2)
IDENT_PY
fi
grep -q 'KBUILD_BUILD_HOST="localhost"' "$IDENTF" || die 'identity injection failed'

CPUS=$(nproc); MEMK=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
JOBS=$((MEMK/2621440)); (( JOBS<1 )) && JOBS=1; (( JOBS>CPUS )) && JOBS=$CPUS; (( JOBS>16 )) && JOBS=16
export DEB_BUILD_OPTIONS="parallel=$JOBS"
export DEBFULLNAME='gfx1030-xGMI-Ubuntu' DEBEMAIL='build@localhost'
info "JOBS=$JOBS"
BUILD_LOG="$WORK/build-$KREL.log"
set +e
fakeroot debian/rules binary-headers binary-generic binary-perarch > "$BUILD_LOG" 2>&1
rc=$?
set -e
[[ $rc -eq 0 ]] || { tail -30 "$BUILD_LOG" >&2; die "build failed rc=$rc (log: $BUILD_LOG)"; }
ok 'packages built'

# ------------------------------------------------------------- output -------
banner 'COLLECT'
shopt -s nullglob
found=0
for want in "linux-headers-$HDRBASE" "linux-headers-$KREL" "linux-modules-$KREL" \
            "linux-image-unsigned-$KREL" "linux-lib-rust-$KREL"; do
  deb=$(find "$WORK/src" -maxdepth 2 -name "${want}_*.deb" | head -1)
  [[ -n "$deb" ]] || die "missing package: $want"
  if [[ "$want" == "linux-image-unsigned-$KREL" ]]; then
    IOMMU_BUILD_POLICY=$(python3 "$HERE/iommu_policy.py" --check-image "$deb") ||
      die 'built image IOMMU defaults are unqualified; do not distribute this build'
    info "$IOMMU_BUILD_POLICY"
  fi
  cp -f "$deb" "$OUT/"; found=$((found+1))
done
# provenance diff (suite patch regenerated if working pristine copy exists)
if [[ -d "$WORK/pristine" ]]; then
  ( cd "$SRC" && for f in $(cd "$WORK/pristine" && find . -type f); do
      diff -u "$WORK/pristine/$f" "$f" > /dev/null 2>&1 || diff -u "$WORK/pristine/$f" "$f" \
        | sed "s|$WORK/pristine/||;s|^+++ .*$|+++ $f|;s|^--- .*$|--- $f|"
    done ) > "$OUT/all-patches-vs-pristine.diff" || true
fi
banner 'custom-ABI dep strip (stock-only linux-main-modules companions)'
OUT="$OUT" python3 - <<'STRIP_PY'
import subprocess, glob, os, shutil
from pathlib import Path
for deb in glob.glob(os.environ["OUT"] + "/linux-modules-*.deb"):
    root = deb + ".root"
    subprocess.run(["dpkg-deb", "-R", deb, root], check=True)
    ctl = Path(root, "DEBIAN/control"); s = ctl.read_text()
    if "main-modules" not in s:
        shutil.rmtree(root); print("STRIP: nothing to do in", os.path.basename(deb)); continue
    outl = []
    for line in s.splitlines():
        if line.startswith("Depends:"):
            keep = [d.strip() for d in line[len("Depends:"):].split(",") if "main-modules" not in d]
            if keep: outl.append("Depends: " + ", ".join(keep))
        else:
            outl.append(line)
    ctl.write_text("\n".join(outl) + "\n")
    subprocess.run(["dpkg-deb", "-b", root, deb], check=True)
    shutil.rmtree(root)
    print("STRIPPED", os.path.basename(deb))
STRIP_PY
ok 'deps stripped for custom ABI'

( cd "$OUT" && sha256sum ./*.deb > SHA256SUMS )
{
  echo "kernel=$KREL"; echo "debian_version=$NEW_VERSION"
  echo "iommu_policy=$IOMMU_BUILD_POLICY"; echo "base_source=$PIN_SOURCE_VERSION"; echo "toolchain=rustc-$RV/llvm-$RL/$CV"
  echo "built_utc=$(date -u +%FT%TZ)"; echo "host=builder-localhost"
  echo "pci_series_manifest_sha256=$(sha256sum "$PATCH_DIR_REPO/pci-series.txt" | cut -d" " -f1)"; echo "pci_series_report=PCI-SERIES.json"; echo "align_fix=yes"; echo "iflb=yes"; echo "v620_powercap_floor=experimental_opt_in_default_off"; echo "p2pdma_vm_guest=explicit_boot_bound_pairs"; echo "p2pdma_bare_force=explicit_native_gpu_pairs"
} > "$OUT/MANIFEST.txt"
ok "$found debs + SHA256SUMS + MANIFEST.txt in $OUT"
echo; echo "DONE. Install on the same-class machine:"
echo "  sudo ./install-debs.sh $OUT"
