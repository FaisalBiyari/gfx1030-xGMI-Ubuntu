#!/usr/bin/env bash
# Install exactly one approved development kernel bundle. Boot scheduling
# and promotion are separate explicit operations in manage_boot.py.
set -Eeuo pipefail
export LC_ALL=C
unset PYTHONPATH PYTHONHOME PYTHONSTARTUP APT_CONFIG DPKG_ROOT DPKG_ADMINDIR
export PYTHONNOUSERSITE=1
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077

die(){ printf '[ERROR] %s\n' "$*" >&2; exit 1; }
usage(){
  cat <<'EOF'
Usage: sudo ./scripts/install-debs.sh --manifest-sha256 TRUSTED_SHA256 [--abi 4345] DIRECTORY
       ./scripts/install-debs.sh --help
Install a new ABI only; requires an independently approved manifest digest.
--no-p2p is a compatibility no-op. Qualify the fallback with manage_boot.py first.
No automatic trial scheduling, reboot or promotion.
EOF
}

ABI=4345; DIR=; DIGEST=; ABI_SEEN=0
while (( $# )); do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --manifest-sha256)
      [[ -z "$DIGEST" && $# -ge 2 ]] || die 'one manifest digest required'
      DIGEST="$2"; shift 2 ;;
    --abi)
      [[ "$ABI_SEEN" == 0 && $# -ge 2 ]] || die 'one ABI required'
      ABI="$2"; ABI_SEEN=1; shift 2 ;;
    --no-p2p) shift ;;
    --trial|--default) die 'use manage_boot.py for explicit trial scheduling and promotion; install only' ;;
    -*) die "unknown option: $1" ;;
    *) [[ -z "$DIR" ]] || die 'one package directory required'; DIR="$1"; shift ;;
  esac
done
[[ "$DIGEST" =~ ^[a-f0-9]{64}$ && -n "$DIR" ]] || { usage >&2; die 'approved digest and directory required'; }
[[ "$ABI" =~ ^4[0-9]{3}$ && "$ABI" -ge 4345 ]] || die 'unqualified ABI'
[[ "$(id -u)" == 0 ]] || die 'run with sudo'
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ -f "$SCRIPT_DIR/package_integrity.py" ]] || die 'package validator missing'

# Trust this checkout as privileged executable code. Never run it from
# an unreviewed or concurrently writable checkout.
. /etc/os-release
[[ "${ID:-}" == ubuntu && "${VERSION_ID:-}" == 26.04 &&
   "$(uname -m)" == x86_64 && "$(dpkg --print-architecture)" == amd64 ]] ||
  die 'Ubuntu 26.04 amd64 required'
for t in python3 dpkg dpkg-deb dpkg-query apt-get apt-mark depmod modinfo flock grub-editenv grub-probe grub-mkrelpath grub-script-check findmnt lsblk systemctl; do
  command -v "$t" >/dev/null || die "missing tool: $t"
done
# Cooperative lock for this installer, not a replacement for dpkg locks.
# The lock directory is shared with the Python boot manager.
python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import boot_state as b; b.secure_dir(b.LOCK.parent)' "$SCRIPT_DIR" ||
  die 'cannot establish private installer lock directory'
[[ ! -L /run/gfx1030-xgmi/install.lock ]] || die 'unsafe installer lock'
exec 9>>/run/gfx1030-xgmi/install.lock
flock -n 9 || die 'another project install or boot operation is running'
GRUB_ENV=$(grub-editenv /boot/grub/grubenv list) || die 'cannot read GRUB environment'
if grep -q '^next_entry=.' <<< "$GRUB_ENV"; then
  die 'one-time boot already pending; resolve before installation'
fi

python3 "$SCRIPT_DIR/legacy_policy.py" --check-clean || die 'legacy automation audit failed; see docs/LEGACY-MIGRATION.md'
python3 "$SCRIPT_DIR/gpu-p2p-detect.py" --check-clean || die 'ACS audit failed'
python3 "$SCRIPT_DIR/iommu_policy.py" --check-install || die 'IOMMU audit failed'
STAGE=$(mktemp -d /var/tmp/gfx1030-install.XXXXXXXX)
cleanup(){ rm -rf -- "$STAGE"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

python3 "$SCRIPT_DIR/package_integrity.py" stage --abi "$ABI" --directory "$DIR" \
  --stage "$STAGE" --manifest-sha256 "$DIGEST"
NAMES=$(python3 "$SCRIPT_DIR/package_integrity.py" names --abi "$ABI")
mapfile -t BASENAMES <<< "$NAMES"
(( ${#BASENAMES[@]} == 5 )) || die 'invalid validated package list'
DEBS=(); HOLD_PKGS=()
for name in "${BASENAMES[@]}"; do
  DEBS+=("$STAGE/$name")
  HOLD_PKGS+=("$(dpkg-deb -f "$STAGE/$name" Package)")
done
KREL="7.0.0-$ABI-generic"
python3 "$SCRIPT_DIR/package_integrity.py" preflight --abi "$ABI" --directory "$STAGE"
python3 "$SCRIPT_DIR/manage_boot.py" install-begin --abi "$ABI" --manifest-sha256 "$DIGEST" || die 'qualified fallback journal required'

# No apt repair, forced dependencies, removal, upgrade, or package download.
# The simulation is not transactional; normal kernel maintainer scripts
# can change initramfs and GRUB. Stop on errors, never claim automatic rollback.
echo "[INFO] Installing validated $KREL; kernel maintainer scripts may update boot files."
dpkg -i "${DEBS[@]}" || die 'dpkg failed; partial package or boot changes possible; do not reboot'
python3 "$SCRIPT_DIR/package_integrity.py" installed --abi "$ABI" ||
  die 'post-install package verification failed; do not reboot'
depmod -a "$KREL" || die 'depmod failed; do not reboot'
[[ -s "/boot/vmlinuz-$KREL" && -s "/boot/initrd.img-$KREL" && -s "/boot/config-$KREL" ]] ||
  die 'target boot files missing; do not reboot'
modinfo -k "$KREL" amdgpu >/dev/null || die 'AMDGPU module missing; do not reboot'
python3 "$SCRIPT_DIR/iommu_policy.py" --check-config "/boot/config-$KREL" ||
  die 'installed target configuration invalid; do not reboot'
apt-mark hold "${HOLD_PKGS[@]}" || die 'package hold failed; do not reboot'
HELD=$(apt-mark showhold) || die 'cannot verify package holds; do not reboot'
for pkg in "${HOLD_PKGS[@]}"; do
  grep -Fxq -- "$pkg" <<< "$HELD" || die "package hold missing: $pkg; do not reboot"
done
python3 "$SCRIPT_DIR/package_integrity.py" installed --abi "$ABI"
python3 "$SCRIPT_DIR/manage_boot.py" install-finish --abi "$ABI" ||
  die 'post-install boot state not verified; inspect journal and recover before reboot'
echo '[OK] Packages installed and held; known-good saved default verified.'
echo '[NOTICE] Use manage_boot.py trial separately; no boot has been scheduled.'
