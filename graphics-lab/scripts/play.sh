#!/usr/bin/env bash
# Start a registered local game with the Pi remastered baseline.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Bitte via sudo ausführen." >&2; exit 2; }
[[ $# -ge 1 ]] || { echo "Aufruf: $0 KURZNAME [--sharpen] [weitere Testoptionen]" >&2; exit 2; }
lab="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
[[ "$lab" = /opt/nova-graphics-lab-0.3.0 ]] || { echo "Zuerst install-pi.sh ausführen." >&2; exit 2; }
game=$(sudo -u novapsx -H python3 "$lab/nova_graphics.py" resolve "$1")
shift
exec "$lab/scripts/pi-test.sh" "$game" --profile remastered "$@"
