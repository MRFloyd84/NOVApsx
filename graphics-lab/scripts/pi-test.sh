#!/usr/bin/env bash
# Explicitly requested one-off TV test: pauses NovaPSX and restores it afterwards.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Bitte via sudo ausführen." >&2; exit 2; }
[[ $# -ge 1 ]] || { echo "Aufruf: $0 /pfad/Spiel.chd [--profile hd] [--renderer vulkan]" >&2; exit 2; }
id novapsx >/dev/null 2>&1 || { echo "Dienstbenutzer fehlt." >&2; exit 2; }
game=$(realpath -- "$1")
shift
if [[ ! -f "$game" ]]; then echo "Spiel fehlt: $game" >&2; exit 2; fi
lab="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
if [[ "$lab" != /opt/nova-graphics-lab-0.3.0 ]]; then
  echo "Zuerst install-pi.sh ausführen und danach die installierte pi-test.sh verwenden." >&2
  exit 2
fi
service=novapsx.service
[[ "$(systemctl show "$service" -p LoadState --value)" == loaded ]] || { echo "NOVApsx-Dienst fehlt." >&2; exit 2; }
home=/home/novapsx
root="$home/.local/share/nova-graphics-lab"
core="$root/cores/swanstation_libretro.so"
extra=()
if [[ -f "$home/.config/novapsx/retroarch-generated.cfg" ]]; then
  extra+=(--base-config "$home/.config/novapsx/retroarch-generated.cfg")
fi
if [[ -d "$home/.local/share/novapsx/bios" ]]; then
  extra+=(--bios-dir "$home/.local/share/novapsx/bios")
fi
# Validate before stopping the existing console. Dry-run only creates isolated Lab data.
sudo -u novapsx -H test -r "$game" || { echo "Spiel ist für novapsx nicht lesbar." >&2; exit 2; }
# Reject flags that would override the controlled directories, build, dry-run or core.
for arg in "$@"; do
  case "$arg" in --base-config|--base-config=*|--bios-dir|--bios-dir=*|--core|--core=*|--retroarch|--retroarch=*|--dry-run) echo "Option in pi-test nicht zulässig: $arg" >&2; exit 2;; esac
done
sudo -u novapsx -H python3 "$lab/nova_graphics.py" --root "$root" run "$game" --core "$core" "${extra[@]}" "$@" --dry-run >/dev/null
exec 8>/run/lock/nova-graphics-lab.lock
flock -n 8 || { echo "Ein TV-Test läuft bereits." >&2; exit 2; }
if pgrep -u novapsx -f '(^|/)retroarch( |$)|(^|/)[Dd]uck[Ss]tation' >/dev/null; then
  echo "Ein Emulator läuft noch. Spiel normal beenden und erst dann den Lab-Test starten." >&2
  exit 2
fi
unit="nova-graphics-lab-test-$$.service"
was_active=0
if systemctl is-active --quiet "$service"; then was_active=1; fi
restore() {
  local status=$?
  trap - EXIT
  systemctl stop "$unit" >/dev/null 2>&1 || true
  if [[ "$was_active" == 1 ]]; then
    systemctl start "$service" || { echo "NOVApsx konnte nicht automatisch neu starten. sudo systemctl start $service" >&2; exit 3; }
  fi
  exit "$status"
}
trap restore EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
echo "NOVApsx wird für den Lab-Test pausiert. Die Spieldateien und Einstellungen bleiben unverändert."
if [[ "$was_active" == 1 ]]; then systemctl stop "$service"; fi
systemd-run --wait --collect --unit="$unit" --service-type=exec \
  --uid=novapsx --gid=novapsx \
  --property=TTYPath=/dev/tty1 --property=StandardInput=tty \
  --property=StandardOutput=journal --property=StandardError=journal \
  --property=TTYReset=yes --property=TTYVHangup=yes --property=TTYVTDisallocate=yes \
  --property=Conflicts=getty@tty1.service \
  --property=TimeoutStopSec=15 --property=KillMode=control-group \
  --setenv=HOME="$home" --setenv=SDL_VIDEODRIVER=kmsdrm --setenv=SDL_AUDIODRIVER=alsa \
  --working-directory="$root" \
  /usr/bin/python3 "$lab/nova_graphics.py" --root "$root" run "$game" --core "$core" "${extra[@]}" "$@"
