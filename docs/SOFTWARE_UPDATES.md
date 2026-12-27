# Menu software updates (v0.21.23)

The public repository is https://github.com/MRFloyd84/NOVApsx.
Open **System → NOVA Hub → Software update**. Checking and downloading only use this repository's latest non-draft, non-prerelease GitHub Release. An explicit confirmation is required to install. No token, root access, apt, emulator replacement or automatic installation is used.

The ZIP and SHA-256 asset are checked before staging. HTTPS and the repository's release permissions are the trust boundary; a matching checksum is not an independent digital signature. Only Python source, translations and default configuration are accepted; paths, sizes, duplicate entries and version are checked. The menu continues to render while checking/downloading. The existing stable launcher runs the pending version in a separate runtime directory and promotes it after 120 rendered menu frames. A failed startup or interrupted probation selects the previous active version on service restart. Application data, private media, BIOS, system services, emulator binaries, and user settings are shared or left untouched. A successful menu boot is not proof of game compatibility; a later gameplay problem requires a manual rollback.

## Existing v0.21.22 appliance

Use the complete public source ZIP, not the runtime-only ZIP. Extract on the Pi and run `sudo bash scripts/install-menu-updater.sh` from the extracted source directory. The one-time bootstrap installs only the stable launcher, creates a staged runtime and restarts the console service. It keeps existing source v0.21.22, private media, config and saves, and does not invoke apt. It does not reboot the Pi. Archive creation is local; no network access is needed for this bootstrap. Do not run during gameplay.

After the menu returns, open the Nova Hub and verify the installed version. If startup fails, the service restarts the v0.21.22 installation automatically. Inspect `sudo journalctl -u novapsx.service -n 100 --no-pager` for the result. The original boot script is stored as `/opt/novapsx/scripts/start-novapsx.before-updater.sh`.

For troubleshooting after a successful boot, an administrator can return to the original installation (v0.21.22): log in through SSH, stop the service, write the update state with active and pending null as the service user, and start the service. This does not revert user data. Do not do this during gameplay. Retained version directories are not automatically deleted; manage them only after a stable run.

## Public branding

From 0.22.2, the full Source code ZIP includes the reviewed original public branding directory. Runtime-only updates do not ship binary media and leave original personal media, bootstrap and boot scripts untouched. An older installation without both private and public media needs the full source branding directory to use the new fallback.

## Release publishing

Run the manually triggered **Publish stable runtime update** GitHub Actions workflow on main after the version has been incremented and tested, or explicitly advance the dedicated `publish-runtime` branch to that tested main commit. The publishing step verifies that its commit is still the current main head. Ordinary main pushes do not publish releases. It checks public-source hygiene, runs the test suite, builds a runtime-only ZIP and checksum, then creates the stable version tag and release with both assets. Do not dispatch for an untested revision. The menu ignores source-only GitHub tags and prereleases. New dependencies, system helpers or core changes require a separate reviewed installer; the runtime updater is intentionally not an OS updater.

The new workflow, updater and rollback must be hardware-tested on the Pi before publishing the first stable release.
