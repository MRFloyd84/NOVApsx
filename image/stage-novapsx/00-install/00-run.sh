#!/bin/bash -e
# SPDX-License-Identifier: GPL-3.0-only
install -d "${ROOTFS_DIR}/opt/novapsx"
cp -a files/novapsx/. "${ROOTFS_DIR}/opt/novapsx/"
on_chroot <<'CHROOT'
NOVAPSX_IMAGE_BUILD=1 bash /opt/novapsx/scripts/install-debian.sh
# No shared administrative password or inherited user data in published images.
# The temporary pi-gen build password is replaced completely, not merely prefixed.
usermod --password '!' nova-admin
usermod --password '!' novapsx
systemctl disable ssh.service ssh.socket
systemctl mask ssh.socket
install -d -m 0755 /usr/share/novapsx-build
cp /opt/novapsx/image/build-inputs.json /usr/share/novapsx-build/
dpkg-query -W > /usr/share/novapsx-build/packages.txt
sha256sum /usr/local/lib/libretro/pcsx_rearmed_libretro.so > /usr/share/novapsx-build/core.sha256
rm -f /etc/ssh/ssh_host_*
# Application config must be created by its service user on the first real boot.
test ! -e /home/novapsx/.config/novapsx/config.json
CHROOT
