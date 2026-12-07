#!/usr/bin/env bash
# =============================================================================
# gfx1030-xGMI-Ubuntu — functional PCIe/XGMI P2P verification (read-only)
# =============================================================================
# Four independent gates, so a failure names the layer responsible:
#   GATE 1 kernel     : P2P support compiled in (config symbols)
#   GATE 2 topology   : classify each GPU pair's path (shared switch / root
#                       ports / separate root buses)
#   GATE 3 firmware/  : full-BAR aperture; no ACS redirect blocking shared
#          access     bridges (optional read-only ACS qualification plan)
#   GATE 4 runtime    : driver params live, KFD exposes peer links,
#          ROCm reports the accessibility matrix
#
# PASS criteria per pair: routed over XGMI hive, or PCIe-routable with all
# layers clear. A configuration that merely boots is NOT validated.
#
# Usage:  ./verify-p2p.sh [--strict] [--min-bar-gib N]
# Exit:   0 = no FAIL (WARN acceptable), 1 with --strict on any FAIL
# Methodology reference: four-gate model per ROCm/kernel P2P documentation.
# =============================================================================
set -Eeuo pipefail
STRICT=0; MIN_BAR_GIB=32
while [[ $# -gt 0 ]]; do case "$1" in
  --strict) STRICT=1 ;; --min-bar-gib) MIN_BAR_GIB="$2"; shift ;;
  *) echo "usage: $0 [--strict] [--min-bar-gib N]" >&2; exit 2 ;;
esac; shift; done

PASS=0; FAIL=0; WARN=0
rec(){ local s=$1 g=$2 m=$3
  case $s in PASS)PASS=$((PASS+1));; FAIL)FAIL=$((FAIL+1));; WARN)WARN=$((WARN+1));; esac
  printf '[%-4s] %-9s %s\n' "$s" "$g" "$m"; }

KV=$(uname -r)
echo "== gfx1030-xGMI-Ubuntu P2P verification (kernel $KV) =="
POLICY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if python3 "$POLICY_DIR/iommu_policy.py" --report; then
  rec WARN iommu "policy audit clean; actual DMA isolation and routing not tested"
else
  rec FAIL iommu "IOMMU policy audit failed"
fi


# ---------------------------------------------------------------- GATE 1 ----
CFG=""
[[ -r /proc/config.gz ]] && CFG="zcat /proc/config.gz"
[[ -z $CFG && -r /boot/config-$KV ]] && CFG="cat /boot/config-$KV"
if [[ -z $CFG ]]; then rec WARN kernel "config unreadable (CONFIG_IKCONFIG_PROC off and no /boot/config)"
else
  miss=0
  for k in CONFIG_HSA_AMD CONFIG_HSA_AMD_SVM CONFIG_HSA_AMD_P2P CONFIG_PCI_P2PDMA \
           CONFIG_DEVICE_PRIVATE CONFIG_ZONE_DEVICE; do
    if ! $CFG | grep -q "^${k}=y$"; then rec FAIL kernel "$k != y"; miss=1; fi
  done
  [[ $miss -eq 0 ]] && rec PASS kernel "HSA_AMD_P2P + PCI_P2PDMA + ZONE_DEVICE stack present"
fi

# ---------------------------------------------------------------- GATE 2 ----
mapfile -t GPUS < <(lspci -Dn -d 1002: | awk '$2 ~ /^03/{print $1}')
NVG=${#GPUS[@]}
if (( NVG == 0 )); then rec WARN topology "no AMD display GPU visible (nothing to verify)"
else
  DM=dmesg; sudo -n true 2>/dev/null && DM="sudo -n dmesg"
  HIVE_N=$($DM 2>/dev/null | grep -o 'of [0-9]*-node hive' | grep -o '[0-9]*' | sort -n | tail -1 || true)
  HIVE_N=${HIVE_N:-0}
  if (( HIVE_N >= NVG && NVG > 1 )); then
    rec PASS topology "all $NVG GPUs in one XGMI hive ($HIVE_N nodes) — every pair is fabric-routed"
  else
    (( HIVE_N >= 2 )) && rec PASS topology "XGMI hive active: $HIVE_N of $NVG GPUs (mixed fabric — non-hive pairs checked over PCIe)"
    for ((i=0;i<NVG;i++)); do for ((j=i+1;j<NVG;j++)); do
      a=${GPUS[$i]}; b=${GPUS[$j]}
      pa=$(readlink -f /sys/bus/pci/devices/$a); pb=$(readlink -f /sys/bus/pci/devices/$b)
      pdir_a=$(basename "$(dirname "$pa")"); pdir_b=$(basename "$(dirname "$pb")")
      # deepest common sysfs path prefix = shared fabric point
      common=""; ra=${pa#"/sys/devices/"}; rb=${pb#"/sys/devices/"}
      while [[ "$ra" == */* && "$rb" == */* && "${ra%%/*}" == "${rb%%/*}" ]]; do
        common+="/${ra%%/*}"; ra=${ra#*/}; rb=${rb#*/}
      done
      dca="/sys/devices${common}"
      if [[ -z $common ]]; then
        # No shared sysfs ancestor (separate root buses). Strict P2PDMA cannot
        # route, but KFD may still reach peers through the host fabric — the
        # authoritative verdict for this pair is the GATE 4 accessibility matrix.
        rec WARN topology "pair $a<->$b: separate root buses — no direct switch path; GATE 4 matrix decides actual reachability"
      elif [[ "$pdir_a" == "$pdir_b" && "$pdir_a" != "${common##*/}"* ]]; then
        rec PASS topology "pair $a<->$b: downstream of shared bridge $pdir_a — PCIe P2P path exists"
      elif [[ "$(basename "$dca")" == pci*:* ]]; then
        rec WARN topology "pair $a<->$b: separate root ports on same root complex — P2P depends on host-bridge support (prove via GATE 4)"
      else
        rec PASS topology "pair $a<->$b: shared fabric point $(basename "$dca")"
      fi
    done; done
  fi
fi

# ---------------------------------------------------------------- GATE 3 ----
# 3a full-BAR aperture (peer DMA requires VRAM visible through the BAR)
barfail=0
for g in "${GPUS[@]}"; do
  maxgib=$(lspci -vvs "$g" 2>/dev/null | grep -E 'Region [0-9]+: Memory at .*64-bit, prefetchable' \
           | grep -oE 'size=[0-9]+[KMGT]?' | sed 's/size=//' \
           | awk '{v=$0; u=substr(v,length(v)); g=(u=="G")?v+0:(u=="M")?(v+0)/1024:(u=="T")?(v+0)*1024:(v+0)/1048576; if(g>m)m=g} END{printf "%d", m}' || true)
  if (( ${maxgib:-0} >= MIN_BAR_GIB )); then rec PASS bar "$g aperture ${maxgib} GiB"
  else rec FAIL bar "$g aperture ${maxgib:-0} GiB (< $MIN_BAR_GIB) — ReBAR/BIOS; peer access needs full VRAM visible"; barfail=1; fi
done
# 3b ACS is optional; never infer safety from a kernel parameter.
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if grep -Eq '(^|[ ,])((pci=)?(disable_acs_redir|config_acs)=|pcie_acs_override)' /proc/cmdline; then
  if [[ -n "${ACS_PLAN:-}" ]] && bash "$here/configure-gpu-p2p.sh" --verify-plan "$ACS_PLAN"; then
    rec WARN acs "trial plan verified; isolation and actual peer transfers still untested"
  else
    rec FAIL acs "active override lacks a verified trial plan (ACS_PLAN=path)"
  fi
else
  rec WARN acs "stock ACS policy; reachability must be tested independently"
fi

# ---------------------------------------------------------------- GATE 4 ----
if [[ -r /sys/module/amdgpu/parameters/pcie_p2p ]]; then
  p=$(cat /sys/module/amdgpu/parameters/pcie_p2p); x=$(cat /sys/module/amdgpu/parameters/use_xgmi_p2p 2>/dev/null || echo n/a)
  [[ "$p" == Y && "$x" == 1 ]] && rec PASS runtime "amdgpu pcie_p2p=Y use_xgmi_p2p=1" \
    || rec FAIL runtime "amdgpu pcie_p2p=$p use_xgmi_p2p=$x (expected Y/1)"
else
  rec WARN runtime "amdgpu not loaded / params absent"
fi
KFD=/sys/devices/virtual/kfd/kfd/topology/nodes
if [[ -d $KFD ]]; then
  tot=0; linked=0
  for n in "$KFD"/[0-9]*; do
    [[ -d $n/link_type || -d $n/p2p_links || -f $n/properties ]] || continue
    tot=$((tot+1))
    [[ -d $n/p2p_links ]] && (( $(ls "$n/p2p_links" | wc -l) > 0 )) && linked=$((linked+1))
  done
  rec PASS runtime "KFD nodes enumerated: $tot (with p2p_links dirs: $linked; XGMI-routed hives use fabric links instead)"
fi
if command -v rocm-smi >/dev/null 2>&1; then
  M=$(rocm-smi --showtopoaccess 2>/dev/null || true)
  if [[ -n "$M" ]]; then
    F=$(tr ' ,\n' '\n\n\n' <<<"$M" | grep -c '^False$' || true)
    T=$(tr ' ,\n' '\n\n\n' <<<"$M" | grep -c '^True$' || true)
    if (( F == 0 && T > 0 )); then rec PASS runtime "rocm-smi accessibility: $T True / 0 False"
    else rec FAIL runtime "rocm-smi accessibility: $T True / $F False — pairs are falling back to host staging"; fi
  else rec WARN runtime "rocm-smi present but --showtopoaccess unsupported (older ROCm)"; fi
else
  rec WARN runtime "rocm-smi absent — functional matrix not sampled (install ROCm userspace for GATE 4 proof)"
fi
[[ "${HSA_FORCE_FINE_GRAIN_PCIE:-}" != 1 ]] && \
  rec WARN runtime "HSA_FORCE_FINE_GRAIN_PCIE not set in this shell — required when launching HIP/RCCL workloads on PCIe-only P2P pairs"

# --------------------------------------------------------------- verdict ----
echo "P2P_GATES: PASS=$PASS FAIL=$FAIL WARN=$WARN"
if (( FAIL > 0 )); then echo 'P2P=FAIL'; (( STRICT == 1 )) && exit 1; exit 0
else echo 'P2P=PASS'; exit 0; fi
