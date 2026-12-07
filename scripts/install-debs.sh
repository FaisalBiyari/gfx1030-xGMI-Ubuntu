#!/usr/bin/env bash
# =============================================================================
# gfx1030-xGMI-Ubuntu — install the 5 published .deb packages, safely.
# =============================================================================
# Usage:
#   sudo ./install-debs.sh [debs-dir]            install + hold, no boot change
#   sudo ./install-debs.sh --trial [debs-dir]    install + ONE-TIME boot test
#   sudo ./install-debs.sh --default [debs-dir]  install + make permanent default
#   --no-p2p                        compatibility flag; ACS is always skipped
#
# --trial:  next boot uses the new kernel exactly once (grub-reboot).
#           After reboot run:  verify-kernel.sh  (exit 0 = good)
#           then:  sudo grub-set-default saved-style promote (see README)
# Never configure ACS automatically. Review the separate, read-only ACS plan.
# Previous persistent overrides are not automatically removed.
# Nothing is removed. Previous kernels stay installed and bootable.
# =============================================================================
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
MODE=install; DIR=
for a in "$@"; do case "$a" in
  --trial) MODE=trial ;; --default) MODE=default ;; --no-p2p) : ;;
  *) DIR="$a" ;;
esac; done
DIR="${DIR:-./debs}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die(){ echo "[ERROR] $*" >&2; exit 1; }
[[ "$(id -u)" == 0 ]] || die 'run with sudo'
# An old managed drop-in can silently affect every kernel, including fallback.
if [[ -e /etc/default/grub.d/gfx1030-xgmi-p2p.cfg || -L /etc/default/grub.d/gfx1030-xgmi-p2p.cfg ]]; then
  die 'legacy ACS drop-in present; review and retire it using docs/ACS-QUALIFICATION.md before installing'
fi
# Audit known boot sources before any package or boot mutation.
[[ -f "$SCRIPT_DIR/gpu-p2p-detect.py" ]] || die 'ACS boot-source audit missing'
python3 "$SCRIPT_DIR/gpu-p2p-detect.py" --check-clean || die 'ACS boot-source audit failed; restore stock baseline first'
[[ -f "$SCRIPT_DIR/iommu_policy.py" ]] || die 'IOMMU policy audit missing'
python3 "$SCRIPT_DIR/iommu_policy.py" --check-install || die 'IOMMU policy audit failed; review docs/IOMMU-QUALIFICATION.md'
. /etc/os-release; [[ "${VERSION_ID:-}" == "26.04" ]] || die 'Ubuntu 26.04 required'
command -v grub-editenv >/dev/null || die 'grub tools missing'
if command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -qi 'enabled'; then
  die 'Secure Boot is ON — this kernel is unsigned. Disable Secure Boot first.'
fi
[[ -d "$DIR" ]] || die "no debs directory: $DIR"

mapfile -t DEBS < <(ls "$DIR"/linux-image-unsigned-7.0.0-4[0-9][0-9][0-9]-generic_*.deb \
                    "$DIR"/linux-modules-7.0.0-4[0-9][0-9][0-9]-generic_*.deb \
                    "$DIR"/linux-headers-7.0.0-4[0-9][0-9][0-9]_*.deb \
                    "$DIR"/linux-headers-7.0.0-4[0-9][0-9][0-9]-generic_*.deb \
                    "$DIR"/linux-lib-rust-7.0.0-4[0-9][0-9][0-9]-generic_*.deb 2>/dev/null)
(( ${#DEBS[@]} == 5 )) || die "expected 5 custom packages in $DIR, found ${#DEBS[@]}:
  linux-image-unsigned-*  linux-modules-*  linux-headers-common  linux-headers-generic  linux-lib-rust-*"

if [[ -s /var/lib/dpkg/info/linux-modules-*-40[0-9][0-9]-generic.list ]]; then :; fi   # informational
IMAGE_DEB=$(printf '%s\n' "${DEBS[@]}" | grep image-unsigned)
KREL=$(dpkg-deb -f "$IMAGE_DEB" Package); KREL=${KREL#linux-image-unsigned-}
echo "[INFO] installing $KREL (${#DEBS[@]} packages)"

# checksum gate if the release folder shipped SHA256SUMS
if [[ -s "$DIR/SHA256SUMS" ]]; then (cd "$DIR" && sha256sum -c SHA256SUMS) || die 'deb checksum mismatch'; fi

python3 "$SCRIPT_DIR/iommu_policy.py" --check-image "$IMAGE_DEB" || die 'target kernel IOMMU defaults are unqualified'

dpkg -i "${DEBS[@]}" || die 'dpkg failed — no boot entry changes were made'
depmod -a "$KREL" || die 'depmod failed'
[[ -s /boot/vmlinuz-$KREL && -s /boot/initrd.img-$KREL ]] || die 'boot files missing after install'
modinfo -k "$KREL" amdgpu >/dev/null || die 'amdgpu module missing from new kernel'

# hold: apt must never auto-remove/upgrade this custom ABI
HOLD_PKGS=()
for d in "${DEBS[@]}"; do HOLD_PKGS+=("$(dpkg-deb -f "$d" Package)"); done
apt-mark hold "${HOLD_PKGS[@]}" >/dev/null
echo "[OK] installed + held: ${HOLD_PKGS[*]}"

# ACS policy is independent of package installation and boot promotion.
echo '[INFO] ACS settings unchanged; use the separate read-only qualification workflow.'

CURRENT=$(uname -r)
case "$MODE" in
  trial)
    [[ "$CURRENT" != "$KREL" ]] || { echo "[INFO] already running $KREL"; exit 0; }
    command -v grub-reboot >/dev/null || die 'grub-reboot missing (grub-common)'
    if grub-editenv /boot/grub/grubenv list | grep -q '^next_entry=.'; then
      die 'a one-time boot is already pending — inspect: grub-editenv list'
    fi
    grub-reboot "Advanced options for Ubuntu>Ubuntu, with Linux $KREL" \
      || grub-reboot "Ubuntu, with Linux $KREL" \
      || die 'grub-reboot failed; install done but no trial scheduled'
    echo "[OK] ONE-TIME boot into $KREL scheduled. Current default ($CURRENT) is untouched."
    echo "     reboot now, log in, run: ./verify-kernel.sh"
    ;;
  default)
    grub-set-default "Advanced options for Ubuntu>Ubuntu, with Linux $KREL" 2>/dev/null \
      || grub-set-default "Ubuntu, with Linux $KREL" \
      || die 'grub-set-default failed'
    update-grub >/dev/null
    echo "[OK] $KREL is now the PERMANENT GRUB default (old kernels remain in the menu)."
    ;;
  *)
    echo "[OK] installed only. Boot options:  sudo ./install-debs.sh --trial   or   --default"
    ;;
esac
