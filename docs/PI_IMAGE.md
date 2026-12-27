# Raspberry Pi image preparation — 0.21.22

This source ZIP does not contain a built image. Software tests and headless UI rendering
have been run; this version has not been built or boot-tested on a Pi here.
The previous 0.21.15 image was successfully built and booted by the user.

## Laptop build (also works from Fish)

Download the source ZIP and the explicit NovaPSX-Design-Restore.zip intro/logo pack.
The source ZIP does not grant media redistribution rights. Use this pack for your
personal test image; settle the media licenses before public image distribution.

```sh
mkdir -p ~/novapsx-image-0222
cd ~/novapsx-image-0222
unzip -q ~/Downloads/NOVApsx-0.22.2.zip
git clone --branch arm64 https://github.com/RPi-Distro/pi-gen.git pi-gen
git -C pi-gen checkout d346cd53562b3c6b4f94c9155175f814258c456d
python3 NOVApsx-0.22.2/scripts/prepare-pi-image.py --pi-gen pi-gen
cd pi-gen
sudo env CONTAINER_NAME=novapsx_v0222 PRESERVE_CONTAINER=1 ./build-docker.sh -c config.novapsx
ls -lh deploy/
```

Use a fresh directory and a separate Docker container; keep the previous working build.
No heredocs are needed in Fish. The preparation patches the reviewed pi-gen loop helper,
stripping annotations such as `(lost)` and preserving full loop minor numbers.
Image preparation now REQUIRES a verified intro/logo pack rather than silently omitting
these parts of the console design. Both assets are included in the image input manifest.
BIOS, games, user config, saves and Wi-Fi credentials are never taken from the host.

## First boot

- Locked `novapsx` service and `nova-admin` accounts initially; SSH service and socket
  disabled. No shared admin password. SSH host keys removed from the image.
- Nine-page DE/EN setup; USB controller/cable or keyboard is needed to select a Bluetooth
  controller before its first pairing. No USB wireless receiver is required.
- Bluetooth: discover devices, pair with a NoInputNoOutput agent, wait for completion,
  trust, connect, and validate the connection. Then assign player 1 and map buttons.
  Previously paired devices can be reconnected. Controllers requiring PIN entry or
  other authentication are not supported by this pairing path.
- Wi-Fi: explicitly select the actual regulatory country, scan, choose an SSID, enter
  a masked password. Supports visible open and WPA/WPA2 Personal networks.
  Enterprise/EAP, hidden SSIDs and WPA3-only are not implemented in this wizard.
  NetworkManager stores credentials in a root-only connection file, not NovaPSX config.
  The country list is currently limited to 22 countries; unsupported regions require
  system-level setup. Do not select the wrong country to bypass this limitation.
- Optional SSH: choose a password of at least 12 characters, enter it twice. The helper
  sets the `nova-admin` password, permits administrative sudo with that password,
  creates missing host keys, checks sshd configuration, then enables SSH. IP addresses
  and current SSH status are shown. Disable SSH from Connections to stop service and
  socket activation. Existing SSH configuration on an updated console is preserved by
  the installer; a fresh image starts with SSH disabled.
- Passwords are never command arguments or application configuration values. Actions
  use bounded stdin requests, fixed commands, root-owned helpers and restrictive sudo
  rules. System actions are asynchronous; UI results are applied on the main thread.
- BIOS import remains manual. The setup guide shows the runtime BIOS folder.
- Raspberry Pi Imager credential customization is not verified for this custom image.
  Use the NovaPSX on-screen setup instead.

## Short Pi 5 hardware test

1. Flash a separate SD card, boot with stable power and HDMI. Verify intro and logo.
2. With receiver disconnected, open Bluetooth using a temporary USB cable/keyboard.
   Pair controller, unplug cable, map player 1, test reconnect and reboot.
3. Choose the correct Wi-Fi country, test incorrect password then correct password.
   Reboot and verify Wi-Fi reconnect; check existing profiles were not deleted.
4. SSH initially unavailable. Test mismatch and cancelled password entry. Set password,
   connect from laptop with `ssh nova-admin@IP_ADDRESS`, test password-required sudo.
   Reboot and reconnect. Disable SSH; verify a new connection is refused.
5. Start a game, save, exit with Select+Start, then start again. Check controller mapping
   and saves remain unchanged. Network/Bluetooth setup must not poll during gameplay.

## Remaining public release gates

A current privileged Docker build and real Pi first boot of this version are still
required. Pin the PCSX-ReARMed core and retain its matching corresponding source/build
instructions before distributing an image: the installer still downloads a nightly
when no core is installed. Retain OS/core manifests and final checksums. Confirm all
included media licenses. No claim of measured latency, wireless stability or public
release readiness is made by software tests alone.

### Separate game-start video

Optionally add `--game-intro-pack NovaPSX-Game-Intro` to the preparation command.
The optional `--media-pack NovaPSX-Design-Restore` overrides the bundled boot intro and menu logo. Any supplied personal pack is checksum-verified before stage creation.
See [game start intro](GAME_START_INTRO.md).

From v0.22.2, omit --media-pack to use the verified bundled public branding. A supplied personal pack still overrides boot video and logo. The full image has not been built or boot-tested.
