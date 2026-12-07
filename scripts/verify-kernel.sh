#!/usr/bin/env bash
# =============================================================================
# gfx1030-xGMI-Ubuntu — post-boot verification (read-only, exit 0 = PASS)
# =============================================================================
# Checks the four things this kernel exists for:
#   1. you are booted on a custom 7.0.0-4xxx-generic ABI
#   2. IFLB hive discovery is alive (dmesg "XGMI: node N of M-node hive")
#   3. every AMD display GPU is bound to amdgpu with a real BAR0
#   4. BAR0 reaches ReBAR size (>= MIN_BAR_GIB, default 32) when expected
# Optional ROCm cross-check if rocm-smi exists.
# Env: MIN_BAR_GIB=32  HIVE_MIN_NODES=4  REQUIRE_BAR=1
# =============================================================================
set -Eeuo pipefail
MIN_BAR_GIB=${MIN_BAR_GIB:-32}
HIVE_MIN_NODES=${HIVE_MIN_NODES:-4}
REQUIRE_BAR=${REQUIRE_BAR:-1}
issues=0

POLICY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! python3 "$POLICY_DIR/iommu_policy.py" --report; then
  echo '[FAIL] IOMMU policy audit failed; see docs/IOMMU-QUALIFICATION.md'
  issues=$((issues+1))
fi

echo "KERNEL=$(uname -r)"
uname -r | grep -Eq '^7\.0\.0-4[0-9]{3}-generic$' || { echo "[FAIL] not a custom gfx1030-xGMI ABI"; issues=$((issues+1)); }

# --- IFLB hive ---
HIVE_LINES=$(sudo dmesg | grep -c 'MacPro2019LocalAI IFLB\|XGMI: node .* hive detected' || true)
HIVE_MAX=$(sudo dmesg | grep -o 'of [0-9]*-node hive' | grep -o '[0-9]*' | sort -n | tail -1 || true)
echo "IFLB_HIVE_LINES=$HIVE_LINES HIVE_NODES=${HIVE_MAX:-0}"
if [[ -n "${HIVE_MAX:-}" ]] && (( HIVE_MAX >= HIVE_MIN_NODES )); then
  echo "[OK] hive of $HIVE_MAX nodes discovered"
else
  echo "[WARN] expected hive >= $HIVE_MIN_NODES nodes (set HIVE_MIN_NODES=1 on single GPUs)"
  issues=$((issues+1))
fi

# --- GPUs bound + BAR sizing ---
TOTAL=0; BOUND=0; BAROK=0
while read -r bdf; do
  [[ -n "$bdf" ]] || continue
  TOTAL=$((TOTAL+1))
  drv=none
  [[ -L /sys/bus/pci/devices/$bdf/driver ]] && drv=$(basename "$(readlink -f /sys/bus/pci/devices/$bdf/driver)")
  [[ "$drv" == amdgpu ]] && BOUND=$((BOUND+1))
  # biggest 64-bit prefetchable BAR across ALL regions (Navi21 32 GiB aperture is
  # BAR1 on bare metal; VFIO guests may expose it as Region 0 — position varies)
  maxgib=$(lspci -vvs "$bdf" 2>/dev/null | grep -E 'Region [0-9]+: Memory at .*64-bit, prefetchable' \
           | grep -oE 'size=[0-9]+[KMGT]?' | sed 's/size=//' \
           | awk '{v=$0; u=substr(v,length(v)); g=(u=="G")?v+0:(u=="M")?(v+0)/1024:(u=="T")?(v+0)*1024:(v+0)/1048576; if(g>m)m=g} END{printf "%d", m}')
  echo "GPU $bdf driver=$drv bigBAR=${maxgib:-0}GiB"
  (( ${maxgib:-0} >= MIN_BAR_GIB )) && BAROK=$((BAROK+1))
done < <(lspci -Dn -d 1002: | awk '$2 ~ /^03/ {print $1}')
echo "AMD_GPUS=$TOTAL AMDGPU_BOUND=$BOUND BIGBAR_>=${MIN_BAR_GIB}GIB=$BAROK"
(( TOTAL > 0 )) || { echo '[WARN] no AMD GPU visible to PCI'; issues=$((issues+1)); }
(( TOTAL == BOUND )) || { echo '[FAIL] some AMD GPUs not bound to amdgpu'; issues=$((issues+1)); }
if [[ "$REQUIRE_BAR" == 1 && $TOTAL -gt 0 ]]; then
  (( TOTAL == BAROK )) || { echo '[FAIL] BAR0 undersized (ReBAR/alignment regression?)'; issues=$((issues+1)); }
fi

# --- PSP/kdb health (the fatal amdgpu init symptom on broken setups) ---
KDB=$(sudo dmesg | grep -ci 'PSP load kdb failed' || true)
echo "PSP_KDB_FAILURES=$KDB"
(( KDB == 0 )) || { echo '[FAIL] PSP kdb failure — GPUs may drop under FLR/reset'; issues=$((issues+1)); }

# --- ACS: disabled is a valid default; cmdline presence is not evidence. ---
VSURE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if grep -Eq '(^|[ ,])((pci=)?(disable_acs_redir|config_acs)=|pcie_acs_override)' /proc/cmdline; then
  if [[ -n "${ACS_PLAN:-}" ]] && bash "$VSURE_DIR/configure-gpu-p2p.sh" --verify-plan "$ACS_PLAN"; then
    echo '[INFO] ACS trial plan verified; physical isolation and P2P not tested'
  else
    echo '[FAIL] active ACS override requires a verified trial plan (ACS_PLAN=path)'
    issues=$((issues+1))
  fi
else
  echo '[INFO] no explicit ACS override detected; stock ACS is valid'
fi

# --- optional ROCm view ---
if command -v rocm-smi >/dev/null 2>&1; then
  rocm-smi --showtopo 2>/dev/null | sed -n '1,20p' || true
fi

if (( issues == 0 )); then echo 'VERIFICATION=PASS'; else echo "VERIFICATION=FAIL issues=$issues"; exit 1; fi
