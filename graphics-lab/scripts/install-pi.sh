#!/usr/bin/env bash
# Installs Lab code only. Does not stop services, replace NOVApsx, or install dependencies.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Bitte mit sudo ausführen." >&2; exit 2; }
id novapsx >/dev/null 2>&1 || { echo "NOVApsx-Dienstbenutzer fehlt." >&2; exit 2; }
source_dir="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
dest=/opt/nova-graphics-lab-0.3.0
if [[ -e "$dest" ]]; then
  echo "Installationspfad existiert bereits: $dest. Keine automatische Überschreibung." >&2
  exit 2
fi
stage=$(mktemp -d /opt/.nova-graphics-lab.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
chmod 0755 "$stage"
install -m 0755 "$source_dir/nova_graphics.py" "$stage/nova_graphics.py"
install -d -m 0755 "$stage/scripts" "$stage/docs" "$stage/shaders"
for f in build-core.sh build-frontend.sh pi-test.sh play.sh; do install -m 0755 "$source_dir/scripts/$f" "$stage/scripts/$f"; done
install -m 0644 "$source_dir/README.md" "$source_dir/LICENSE" "$source_dir/THIRD_PARTY.md" "$stage/"
install -m 0644 "$source_dir/docs/"*.md "$stage/docs/"
install -m 0644 "$source_dir/shaders/"* "$stage/shaders/"
mv -- "$stage" "$dest"
trap - EXIT
echo "Separater Lab-Code installiert: $dest"
echo "Vorhandenes NOVApsx wurde nicht verändert; Vorhandene Lab-Core- und Vulkan-Frontend-Builds werden wiederverwendet."
