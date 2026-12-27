#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# One-time bootstrap for the existing v0.21.22 appliance; no apt or core changes.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run using sudo bash scripts/install-menu-updater.sh"; exit 1; }
source_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
root=/opt/novapsx
[[ -f "$root/novapsx/__init__.py" ]] && grep -q '^__version__ = "0.21.22"$' "$root/novapsx/__init__.py" || { echo "Expected existing NovaPSX v0.21.22"; exit 1; }
[[ "$(systemctl show -p User --value novapsx.service)" == novapsx ]] || { echo "Unexpected service user"; exit 1; }
[[ ! -e "$root/.updates/state.json" ]] || { echo "Updater already initialized; no change"; exit 1; }
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
chmod 0755 "$stage"
python3 "$source_dir/scripts/build-runtime-update.py" "$stage"
install -d -m 0755 "$stage/src/novapsx"
install -m 0644 "$source_dir/novapsx/"*.py "$stage/src/novapsx/"
chmod 0644 "$stage"/novapsx-runtime.zip*
# Stage and verify as the service user; no downloaded code runs as root.
runuser -u novapsx -- env PYTHONPATH="$stage/src" python3 -c '
import hashlib, sys
from pathlib import Path
from novapsx import __version__
from novapsx.updates import stage_archive
p=Path(sys.argv[1])
content=p.read_bytes()
sha=p.with_suffix(".zip.sha256").read_text().split()[0]
stage_archive(Path("/opt/novapsx"), content, __version__, sha)
' "$stage/novapsx-runtime.zip"
# Save the original launch script. Install only the stable unprivileged launcher.
install -m 0755 "$root/scripts/start-novapsx.sh" "$root/scripts/start-novapsx.before-updater.sh"
install -m 0755 "$source_dir/scripts/runtime-launch.py" "$root/scripts/runtime-launch.py"
install -m 0755 "$source_dir/scripts/start-novapsx.sh" "$root/scripts/start-novapsx.sh"
systemctl restart novapsx.service
echo "Update bootstrap staged. On successful menu startup v0.21.23 is selected; otherwise v0.21.22 is retained."
