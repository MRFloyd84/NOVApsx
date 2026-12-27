# NovaPSX 0.21.16 — console connectivity setup

PS1-only. No emulator accuracy/performance or controller mapping defaults changed.

- Nine-page first-run wizard with dedicated Bluetooth, Wi-Fi and SSH steps.
- Controller-operated masked on-screen keyboard; optional physical keyboard input.
- Visible WPA/WPA2 Personal/open Wi-Fi; regulatory country choice (22 countries).
- Root-only persistent NetworkManager profiles; validation and failed-profile cleanup.
- Optional personal SSH administrator password entered twice; `nova-admin` login,
  password-required sudo, IP display, service/socket disable. No common password.
- Fixed Bluetooth pairing lifecycle: wait, verify paired state, trust/connect,
  verify connected state. Return to the wizard after pairing.
- Main-thread commits of asynchronous system results; no new gameplay polling.
- Existing profiles/saves retained; existing configs do not force the wizard again.
- Image builder now requires the explicit verified original intro/logo pack and
  includes its hashes. Source ZIP stays media-free. Reviewed pi-gen loop helper
  normalized for Docker export; multi-digit minor numbers preserved.

## Validation

Baseline: 286 tests passed, no failures/skips after installing pygame in the test
runtime. Final suite: 318 tests passed, 0 failures, 0 skipped. 10 new DE/EN
connectivity screens rendered headlessly; password screen visually inspected.
All setup guidance lines checked against available width. Installer shell syntax
and public-source guard passed. No real wireless pairing, SSH connection, image
build or Pi boot of this new version performed here.

## Hardware checks / limits

See PI_IMAGE.md for the short Pi test and full laptop commands. Test failed and
successful Wi-Fi connection plus persistence after reboot, direct Bluetooth without
receiver, controller reconnect, SSH enable/reboot/disable and absence of socket
reactivation. PIN-based pairing, hidden networks, enterprise Wi-Fi and WPA3-only
are not supported by this wizard. WPA2/WPA3 transition networks may use WPA2.
A USB cable or keyboard is required to select a device before first Bluetooth pairing.
Media licenses and the currently unpinned nightly core still need release review.

## Changed files (relative to 0.21.15)

- `README.md`
- `docs/PI_IMAGE.md`
- `image/stage-novapsx/00-install/00-run.sh`
- `novapsx/__init__.py`
- `novapsx/connectivity.py`
- `novapsx/first_run.py`
- `novapsx/services.py`
- `novapsx/system_setup_ui.py`
- `novapsx/translations/en.json`
- `novapsx/ui.py`
- `scripts/install-debian.sh`
- `scripts/prepare-pi-image.py`
- `system/novapsx-bluetooth`
- `system/novapsx-connectivity`
- `system/novapsx-connectivity-sudoers`
- `tests/test_connectivity.py`
- `tests/test_first_run.py`
- `tests/test_pi_image.py`
- `docs/RELEASE-v0.21.16.md`
