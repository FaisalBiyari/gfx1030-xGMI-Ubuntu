#!/usr/bin/env bash
# Read-only ACS discovery and explicit trial-plan preparation.
set -Eeuo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "${1:---report}" in
  --report|--plan|--verify-plan|--check-clean|--help|-h)
    exec python3 "$HERE/gpu-p2p-detect.py" "$@"
    ;;
  --disable)
    echo 'No settings changed. Remove any trial ACS options at the next boot.' >&2
    echo 'For legacy persistent settings follow docs/ACS-QUALIFICATION.md.' >&2
    exit 2
    ;;
  *)
    echo 'Unsupported option. Use --report, --plan or --verify-plan; no persistent apply mode.' >&2
    exit 2
    ;;
esac
