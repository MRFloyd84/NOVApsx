#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Bitte mit sudo ausführen: sudo ./scripts/install-debian.sh" >&2
    exit 1
fi

with_graphics=0
if [[ "${1:-}" == "--with-graphics" ]]; then
    with_graphics=1
    shift
fi
if [[ $# -ne 0 ]]; then
    echo "Usage: sudo ./scripts/install-debian.sh [--with-graphics]" >&2
    exit 2
fi

image_build="${NOVAPSX_IMAGE_BUILD:-0}"

source_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
install_dir="/opt/novapsx"
service_user="novapsx"
core_dir="/usr/local/lib/libretro"
core_file="$core_dir/pcsx_rearmed_libretro.so"
core_url="https://buildbot.libretro.com/nightly/linux/aarch64/latest/pcsx_rearmed_libretro.so.zip"

# Preserve a previously configured SSH service when updating an existing console.
ssh_was_active=0
if systemctl is-active --quiet ssh.service || systemctl is-active --quiet ssh.socket; then
    ssh_was_active=1
fi
apt-get update
apt-get install -y python3 python3-pygame mpv util-linux udisks2 joystick retroarch curl unzip file sudo polkitd network-manager openssh-server iw wireless-regdb bluez rfkill smartmontools poppler-utils

if [[ "$(dpkg --print-architecture)" != "arm64" ]]; then
    echo "Dieser Installer erwartet ein 64-Bit-ARM-System (arm64)." >&2
    exit 1
fi

# Opt-in build prerequisites only. The user starts the unprivileged,
# pinned build later from the Graphics Manager; no ARM build during image creation.
if [[ "$with_graphics" == "1" ]]; then
    apt-get install -y --no-install-recommends git build-essential pkg-config libdrm-dev libgbm-dev libegl-dev libgles-dev libvulkan-dev libudev-dev libasound2-dev libfreetype-dev
fi

if [[ ! -s "$core_file" ]]; then
    core_temp_dir="$(mktemp -d)"
    trap 'rm -rf "$core_temp_dir"' EXIT
    curl --fail --location --retry 3 "$core_url" -o "$core_temp_dir/pcsx_rearmed.zip"
    unzip -tq "$core_temp_dir/pcsx_rearmed.zip"
    unzip -j "$core_temp_dir/pcsx_rearmed.zip" pcsx_rearmed_libretro.so -d "$core_temp_dir"
    if ! file "$core_temp_dir/pcsx_rearmed_libretro.so" | grep -q "ARM aarch64"; then
        echo "Der geladene PCSX-ReARMed-Core ist nicht für ARM64 gebaut." >&2
        exit 1
    fi
    install -d -m 0755 "$core_dir"
    install -m 0755 "$core_temp_dir/pcsx_rearmed_libretro.so" "$core_file"
fi

if ! id "$service_user" >/dev/null 2>&1; then
    useradd --create-home --shell /bin/bash "$service_user"
fi
usermod -a -G audio,video,input,render,plugdev "$service_user"
if getent group bluetooth >/dev/null 2>&1; then
    usermod -a -G bluetooth "$service_user"
fi

# Release the existing shell before replacing its Python modules.
if [[ "$image_build" != "1" ]] && systemctl is-active --quiet novapsx.service; then
    systemctl stop novapsx.service
fi
install -d -m 0755 "$install_dir"
if [[ "$source_dir" != "$install_dir" ]]; then
    cp -a "$source_dir"/. "$install_dir"/
fi
install -d -o "$service_user" -g "$service_user" -m 0755 "$install_dir/media"
chown -R "$service_user:$service_user" "$install_dir"
chmod +x "$install_dir/scripts/start-novapsx.sh"
chmod +x "$install_dir/scripts/configure-quiet-boot.sh"

install -m 0440 "$install_dir/system/novapsx-power" /etc/sudoers.d/novapsx-power
visudo -cf /etc/sudoers.d/novapsx-power >/dev/null
install -o root -g root -m 0755 "$install_dir/system/novapsx-bluetooth" \
    /usr/local/sbin/novapsx-bluetooth
install -m 0440 "$install_dir/system/novapsx-bluetooth-sudoers" \
    /etc/sudoers.d/novapsx-bluetooth
visudo -cf /etc/sudoers.d/novapsx-bluetooth >/dev/null
install -o root -g root -m 0755 "$install_dir/system/novapsx-connectivity" /usr/local/sbin/novapsx-connectivity
install -m 0440 "$install_dir/system/novapsx-connectivity-sudoers" /etc/sudoers.d/novapsx-connectivity
visudo -cf /etc/sudoers.d/novapsx-connectivity >/dev/null
systemctl enable NetworkManager.service
if [[ "$image_build" == "1" ]]; then
    systemctl disable ssh.service ssh.socket
    systemctl mask ssh.socket
elif [[ "$ssh_was_active" == "0" ]]; then
    systemctl disable --now ssh.service ssh.socket
fi
install -o root -g root -m 0755 "$install_dir/system/novapsx-smart" \
    /usr/local/sbin/novapsx-smart
install -m 0440 "$install_dir/system/novapsx-smart-sudoers" \
    /etc/sudoers.d/novapsx-smart
visudo -cf /etc/sudoers.d/novapsx-smart >/dev/null
install -o root -g root -m 0755 "$install_dir/system/novapsx-performance" \
    /usr/local/sbin/novapsx-performance
install -m 0440 "$install_dir/system/novapsx-performance-sudoers" \
    /etc/sudoers.d/novapsx-performance
visudo -cf /etc/sudoers.d/novapsx-performance >/dev/null
install -m 0644 "$install_dir/system/49-novapsx-storage.rules" \
    /etc/polkit-1/rules.d/49-novapsx-storage.rules
if [[ "$image_build" == "1" ]]; then
    systemctl enable bluetooth.service
else
    systemctl restart polkit.service 2>/dev/null || true
    systemctl start udisks2.service 2>/dev/null || true
    systemctl enable --now bluetooth.service 2>/dev/null || true
fi

"$install_dir/scripts/configure-quiet-boot.sh"

install -m 0644 "$install_dir/systemd/novapsx.service" /etc/systemd/system/novapsx.service
if [[ "$image_build" == "1" ]]; then
    systemctl disable getty@tty1.service
    systemctl enable novapsx.service
else
    systemctl disable --now getty@tty1.service 2>/dev/null || true
    systemctl daemon-reload
    systemctl enable novapsx.service
    systemctl restart novapsx.service
fi

if [[ "$image_build" == "1" ]]; then
    echo "NovaPSX für ersten Image-Boot installiert; keine Dienste gestartet."
else
    echo "NovaPSX wurde installiert und gestartet. Für den vollständig stillen Boot einmal neu starten."
fi
echo "PCSX-ReARMed-Core: $core_file"
echo "Status: systemctl status novapsx"
