#!/usr/bin/env bash
# Peer topology/evidence only. Numerical validation follows in Correction 12.
# Exit 1 = failed metadata checks; 2 = peer transfers not tested.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME PYTHONSTARTUP
export PYTHONNOUSERSITE=1
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec /usr/bin/python3 "$HERE/hardware_verify.py" --p2p "$@"
