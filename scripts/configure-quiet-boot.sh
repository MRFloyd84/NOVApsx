#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Bitte mit sudo ausführen." >&2
    exit 1
fi

boot_root="${NOVAPSX_BOOT_ROOT:-/boot/firmware}"
cmdline_file="$boot_root/cmdline.txt"
config_file="$boot_root/config.txt"

if [[ ! -f "$cmdline_file" || ! -f "$config_file" ]]; then
    echo "Kein Raspberry-Pi-Bootverzeichnis gefunden; Quiet-Boot übersprungen."
    exit 0
fi

for option in quiet loglevel=0 systemd.show_status=false rd.systemd.show_status=false vt.global_cursor_default=0; do
    if ! grep -qw -- "$option" "$cmdline_file"; then
        sed -i "1s/[[:space:]]*$//; 1s/$/ $option/" "$cmdline_file"
    fi
done

if grep -Eq '^[#[:space:]]*disable_splash=' "$config_file"; then
    sed -i -E 's/^[#[:space:]]*disable_splash=.*/disable_splash=1/' "$config_file"
else
    printf '\n# NovaPSX console boot\ndisable_splash=1\n' >> "$config_file"
fi

echo "Quiet-Boot für NovaPSX konfiguriert."
