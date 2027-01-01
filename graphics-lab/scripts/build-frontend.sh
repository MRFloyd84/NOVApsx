#!/usr/bin/env bash
# Build the isolated RetroArch upstream snapshot that fixes V3DV KHR_display.
# No system installs, package changes, source patches, or changes to NOVApsx.
set -euo pipefail
umask 077
if [[ $EUID -eq 0 ]]; then
  echo "Nicht als root bauen. sudo -u novapsx -H bash $0" >&2
  exit 2
fi
root="${NOVA_GRAPHICS_ROOT:-$HOME/.local/share/nova-graphics-lab}"
commit=1f0e70884690d4f92e28249d290ea6e51e65e4a7
repo=https://github.com/libretro/RetroArch.git
jobs="${NOVA_BUILD_JOBS:-2}"
[[ $jobs =~ ^[1-4]$ ]] || { echo "NOVA_BUILD_JOBS muss 1 bis 4 sein." >&2; exit 2; }
for x in git make cc c++ python3 pkg-config sha256sum flock timeout df tee; do
  command -v "$x" >/dev/null || { echo "Fehlendes Werkzeug: $x" >&2; exit 2; }
done
mkdir -p "$root/src" "$root/frontends" "$root/build-logs"
exec 9>"$root/frontend-build.lock"
flock -n 9 || { echo "Ein Frontend-Build läuft bereits." >&2; exit 2; }
destination="$root/frontends/retroarch-vulkan-fixed"
lab="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
if [[ -e "$destination" ]]; then
  if python3 - "$lab" "$root" <<'PY2'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from nova_graphics import patched_frontend
try:
    path, _ = patched_frontend(Path(sys.argv[2]))
    print("Bereits geprüft installiert:", path)
except Exception as exc:
    print("Vorhandener Frontend-Pfad nicht gültig:", exc, file=sys.stderr)
    raise SystemExit(1)
PY2
  then exit 0
  else
    echo "Bestehender Frontend-Pfad wird nicht überschrieben. Vor erneutem Versuch separat sichern." >&2
    exit 2
  fi
fi
# Check prerequisites before downloading. Only report missing build libraries.
missing=()
for module in egl glesv2 libdrm gbm alsa libudev vulkan freetype2; do
  pkg-config --exists "$module" || missing+=("$module")
done
if (("${#missing[@]}")); then
  printf 'Fehlende Entwicklungsbibliotheken: %s\n' "${missing[*]}" >&2
  echo 'Auf Debian/Raspberry Pi OS ggf. separat mit apt installieren:' >&2
  echo 'sudo apt install --no-install-recommends pkg-config libdrm-dev libgbm-dev libegl-dev libgles-dev libvulkan-dev libudev-dev libasound2-dev libfreetype-dev' >&2
  exit 2
fi
free_kib=$(df -Pk "$root" | awk 'END {print $4}')
if [[ $free_kib =~ ^[0-9]+$ ]] && ((free_kib < 3*1024*1024)); then
  echo "Weniger als 3 GiB freier Platz für Quellcode, Build und Frontend. Bitte Speicher freimachen." >&2
  exit 2
fi
src="$root/src/retroarch-$commit"
if [[ ! -d "$src/.git" ]]; then
  [[ ! -e "$src" ]] || { echo "Unvollständiger Quellordner: $src" >&2; exit 2; }
  staging=$(mktemp -d "$root/src/.ra-fetch.XXXXXXXX")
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
git -C "$src" diff --quiet HEAD -- || { echo "Lokale Source-Änderungen, Build verweigert." >&2; exit 2; }
grep -Fq "retrying without sampled images" "$src/gfx/common/vulkan_common.c" || { echo "Der Vulkan-Fix ist im Checkout nicht vorhanden." >&2; exit 2; }
grep -Fq "VK_CTX_FLAG_SWAPCHAIN_UNSAMPLED" "$src/gfx/common/vulkan_common.h" || { echo "Der Renderer-Fix ist unvollständig." >&2; exit 2; }
log="$root/build-logs/retroarch-$(date -u +%Y%m%dT%H%M%SZ)-$$.log"
flags=(
  "--prefix=$destination"
  --enable-kms --enable-egl --enable-vulkan --enable-vulkan_display
  --enable-opengles --enable-opengles3 --enable-opengles3_1 --disable-opengl1
  --enable-udev --enable-alsa --enable-freetype --enable-slang
  --disable-x11 --disable-wayland --disable-qt
  --disable-pulse --disable-pipewire --disable-ffmpeg
  --disable-sdl --disable-sdl2 --disable-sdl3
  --disable-discord --disable-openxr --disable-vaapi --disable-record_vulkan
)
echo "Baue den offiziellen RetroArch-Fix $commit mit $jobs Jobs."
echo "Protokoll: $log"
(
  cd "$src"
  ./configure "${flags[@]}"
  features=(VULKAN VULKAN_DISPLAY KMS EGL UDEV ALSA SLANG)
  for feature in "${features[@]}"; do
    grep -Eq "^#define HAVE_${feature} 1[[:space:]]*$" config.h ||
      { echo "Configure hat $feature nicht aktiviert. Siehe $src/config.log." >&2; exit 2; }
  done
  make -j"$jobs"
) 2>&1 | tee "$log"
[[ -s "$src/retroarch" && -x "$src/retroarch" ]] || { echo "Kein ausführbares RetroArch erzeugt." >&2; exit 2; }
stage=$(mktemp -d "$root/frontends/.ra-stage.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
install -m 0755 "$src/retroarch" "$stage/retroarch"
# Version and feature list do not start a graphical session.
timeout 20 "$stage/retroarch" --version > "$stage/version.txt" 2>&1
timeout 20 "$stage/retroarch" --features > "$stage/features.txt" 2>&1
cp -- "$src/config.h" "$stage/config.h"
printf '%s\n' "${flags[@]}" > "$stage/configure-flags.txt"
python3 - "$stage" "$src" "$commit" "$log" <<'PY2'
import datetime, hashlib, json, re, sys
from pathlib import Path
stage, source, commit, log = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
features = re.findall(r"^#define HAVE_([A-Z0-9_]+) 1\s*$", (stage/"config.h").read_text(), re.M)
h = hashlib.sha256()
with (stage/"retroarch").open("rb") as f:
    for chunk in iter(lambda: f.read(1024*1024), b""):
        h.update(chunk)
manifest = {"schema": 1, "upstream_commit": commit,
    "upstream_source": "https://github.com/libretro/RetroArch",
    "built_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "source_dir": str(source), "binary_sha256": h.hexdigest(), "configure_features": sorted(set(features)),
    "configure_flags": (stage/"configure-flags.txt").read_text().splitlines(),
    "version_output": (stage/"version.txt").read_text(),
    "features_output": (stage/"features.txt").read_text(), "build_log": log}
(stage/"build.json").write_text(json.dumps(manifest, indent=2)+"\n")
PY2
# Guard publication using the identical manifest format expected by the launcher.
python3 - "$stage" "$commit" <<'PY2'
import hashlib, json, os, sys
from pathlib import Path
d = Path(sys.argv[1]); m = json.loads((d/"build.json").read_text())
assert m["upstream_commit"] == sys.argv[2]
assert {"VULKAN", "VULKAN_DISPLAY", "KMS", "EGL", "UDEV", "ALSA"}.issubset(m["configure_features"])
assert os.access(d/"retroarch", os.X_OK)
assert hashlib.sha256((d/"retroarch").read_bytes()).hexdigest() == m["binary_sha256"]
PY2
[[ ! -e "$destination" ]] || { echo "Ziel existiert inzwischen. Keine Überschreibung." >&2; exit 2; }
mv -T -- "$stage" "$destination"
trap - EXIT
echo "Separat installiert: $destination/retroarch"
echo "System-RetroArch, Mesa und bestehender SwanStation-Core wurden nicht verändert."
echo "NOVApsx TV-Test erst danach starten."
