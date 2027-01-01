#!/usr/bin/env bash
# Builds upstream SwanStation as an unprivileged user, in a separate Lab tree.
set -euo pipefail
umask 077
if [[ $EUID -eq 0 ]]; then
  echo "Nicht als root ausführen. Für NOVApsx: sudo -u novapsx -H bash $0" >&2
  exit 2
fi
root="${NOVA_GRAPHICS_ROOT:-$HOME/.local/share/nova-graphics-lab}"
commit=b3ba8349cb284da25ee05404818bfc533711fa47
repo=https://github.com/libretro/swanstation.git
jobs="${NOVA_BUILD_JOBS:-2}"
[[ $jobs =~ ^[1-4]$ ]] || { echo "NOVA_BUILD_JOBS muss 1 bis 4 sein." >&2; exit 2; }
for x in git make cc python3 sha256sum flock; do command -v "$x" >/dev/null || { echo "Fehlt: $x" >&2; exit 2; }; done
mkdir -p "$root/src" "$root/cores"
exec 9>"$root/build.lock"
flock -n 9 || { echo "Ein Build läuft bereits." >&2; exit 2; }
src="$root/src/swanstation-$commit"
target="$root/cores/swanstation_libretro.so"
if [[ ! -d "$src/.git" ]]; then
  [[ ! -e "$src" ]] || { echo "Quellordner existiert unvollständig: $src" >&2; exit 2; }
  staging=$(mktemp -d "$root/src/.fetch.XXXXXXXX")
  trap 'rm -rf -- "$staging"' EXIT
  git -C "$staging" init -q
  git -C "$staging" remote add origin "$repo"
  git -C "$staging" fetch --depth 1 origin "$commit"
  git -C "$staging" checkout --detach FETCH_HEAD
  [[ "$(git -C "$staging" rev-parse HEAD)" == "$commit" ]]
  mv -- "$staging" "$src"
  trap - EXIT
fi
[[ "$(git -C "$src" rev-parse HEAD)" == "$commit" ]] || { echo "Unerwarteter Source-Commit." >&2; exit 2; }
git -C "$src" diff --quiet HEAD -- || { echo "Lokale Source-Änderungen: Build verweigert." >&2; exit 2; }
echo "Baue SwanStation $commit mit $jobs Jobs."
make -C "$src" -f Makefile.libretro -j"$jobs" platform=unix
[[ -s "$src/swanstation_libretro.so" ]] || { echo "Der Build hat keinen Core erzeugt." >&2; exit 2; }
tmp=$(mktemp -d "$root/cores/.core.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
install -m 0644 "$src/swanstation_libretro.so" "$tmp/swanstation_libretro.so"
# Verify ELF class and architecture using the same Lab code before publishing.
python3 - "$(dirname "$0")/.." "$tmp/swanstation_libretro.so" <<'PY2'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from nova_graphics import validate_core
validate_core(Path(sys.argv[2]))
PY2
if [[ -f "$target" ]]; then
  backup="$target.backup-$(date -u +%Y%m%dT%H%M%SZ)-$$"
  cp --preserve=mode,timestamps -- "$target" "$backup"
fi
mv -- "$tmp/swanstation_libretro.so" "$target"
printf '%s\n' "$commit" > "$root/cores/upstream-commit.txt"
sha256sum "$target" > "$root/cores/sha256.txt"
echo "Separater Core installiert: $target"
