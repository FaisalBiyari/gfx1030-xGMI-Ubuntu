#!/usr/bin/env bash
# configure-gpu-p2p.sh — GPU peer-to-peer over PCIe switches (default-on).
#
# Discovers GPU-only PCIe subtrees with scripts/gpu-p2p-detect.py (conservative:
# >=2 same-vendor GPUs, no unrelated endpoints, no active VFs/VFIO) and applies
#   pci=disable_acs_redir=<per-bridge BDF list>
# through a GRUB drop-in so peer traffic between those GPUs is not forced
# through the root complex. Topologies without qualifying bridges (most
# workstations per-slot root ports, all virtual machines) are a no-op.
#
# ACS redirection lowers PCIe isolation on the selected bridges. Do not use
# with untrusted VFIO guests on the affected fabric.
#
# Usage:
#   sudo ./configure-gpu-p2p.sh            apply for current topology
#   ./configure-gpu-p2p.sh --report        read-only discovery, writes nothing
#   sudo ./configure-gpu-p2p.sh --disable  remove the override on next boot
#
# Re-run after adding/removing GPUs; verify with verify-kernel.sh.
set -Eeuo pipefail

STATE_DIR=/var/lib/gfx1030-xgmi
CFG=/etc/default/grub.d/gfx1030-xgmi-p2p.cfg
NOTE="gfx1030-xGMI-Ubuntu GPU peer-to-peer (ACS redirection) - managed file"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE=apply
case "${1:-}" in
    --report)  MODE=report ;;
    --disable) MODE=disable ;;
    "")        ;;
    *) echo "usage: $0 [--report|--disable]" >&2; exit 2 ;;
esac

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
# lspci extended config (ACSCap) needs root; auto-escalate detection when not root
DET=(python3 "$HERE/gpu-p2p-detect.py" /sys/bus/pci/devices "$TMP/targets.tsv" "$TMP/report.txt")
if [[ $EUID -ne 0 ]] && command -v sudo >/dev/null; then sudo -n true 2>/dev/null && DET=(sudo -n "${DET[@]}"); fi
"${DET[@]}"
mapfile -t BDFS < <(cut -f1 "$TMP/targets.tsv" 2>/dev/null || true)
COUNT=${#BDFS[@]}
[[ -s "$TMP/targets.tsv" ]] || COUNT=0

if [[ "$MODE" == report ]]; then
    grep -E 'GPU-ONLY-GROUP|ACS-BRIDGE|ACS_TARGET_COUNT|ACS_MODE' "$TMP/report.txt"
    exit 0
fi

if [[ $EUID -ne 0 ]]; then echo "run as root (sudo) to write GRUB config" >&2; exit 1; fi

if [[ "$MODE" == disable || $COUNT -eq 0 ]]; then
    install -d -m 0755 "$STATE_DIR" "$(dirname "$CFG")"
    printf '# %s\n# no GPU-only ACS bridges applicable (or disabled): intentionally empty\n' "$NOTE" > "$CFG.new"
    REASON=$([[ "$MODE" == disable ]] && echo disabled || echo "no qualifying bridges")
else
    SELS="$(IFS=,; echo "${BDFS[*]}")"
    install -d -m 0755 "$STATE_DIR" "$(dirname "$CFG")"
    {
        printf '# %s\n' "$NOTE"
        printf '# bridges: %s\n' "$SELS"
        printf 'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX pci=disable_acs_redir=%s"\n' "$SELS"
    } > "$CFG.new"
    cp "$TMP/targets.tsv" "$STATE_DIR/acs-targets.tsv"
    REASON="$COUNT bridges"
fi
cp "$TMP/report.txt" "$STATE_DIR/report.txt"

if [[ -f "$CFG" ]] && cmp -s "$CFG.new" "$CFG"; then
    rm -f "$CFG.new"
    echo "P2P_CONFIG=unchanged ($REASON)"
    exit 0
fi
mv "$CFG.new" "$CFG"
update-grub >/dev/null
echo "P2P_CONFIG=applied ($REASON); effective on next boot"
[[ $COUNT -gt 0 && "$MODE" == apply ]] && \
    echo "NOTE: PCIe isolation reduced on the listed bridges; re-run --report after topology changes"
exit 0
