# Changes

## 0.23.0

- Multiplayer check in the controller settings and individual game profiles, including effective launch port overrides, connected device identity, SDL and RetroArch udev indices, missing and duplicate mappings, and game-specific Multitap guidance.
- Read-only snapshot updates on demand and when controllers connect or disconnect; no auto-remapping or saved configuration changes. Autoconfig-only layouts are reported as unverified, not broken.
- Live controller test identifies the device, player and logical PlayStation button; Circle can be tested with a short press, or held for 1.2 seconds to exit.
- Existing emulator launch mapping policy, games, saves, OS and branding retained. Physical multiplayer compatibility still needs testing per game.

## 0.22.2

- Bundled original NOVApsx public branding for clean installations: logo, 4.5-second boot animation, 3-second game intro and ambient menu loop.
- Personal media and explicit custom paths retain priority; the public design is only a fallback.
- Full source installs and optional Pi image preparation include reviewed assets; runtime-only updates remain source-only and do not replace installed media.
- Public source guard checks the exact approved media SHA-256 digests and continues rejecting private media, firmware and game files.

## 0.22.1

- Automatic per-game compatibility assessment from retained completed sessions, with retroactive evaluation and separate manual observations.
- Two successful sessions and 15 minutes qualify as working; five and 60 minutes as stable. Short launches, interrupted sessions and missing metrics never count as confirmed gameplay.
- Recent launch/exit/menu failures and repeated recorded warnings are flagged; PAL and low native FPS are not misclassified.
- The Game Room displays the assessment and its source; manual status can be switched back to Auto. Known differing launch profiles are evaluated separately.

## 0.22.0

- Per-game compatibility status, issue categories and keyboard notes; controller-operated graphics presets with confirmation.
- Compare up to 20 recorded sessions, with measured metrics and launch settings; missing measurements remain unavailable.
- Local read-only maintenance snapshot, system/backup service state, mounted external archive age and explicit sanitized JSON export.
- Update notes and local runtime history; previous staged version can be restarted with existing boot probation. Older updaters may reject reinstalling a retained release.
- No changes to emulator binaries, game files, memory cards, OS or system services.

## 0.21.24

- Linux pidfd-based emulator wait reduces idle monitoring wakeups during games; portable fallback retained.
- Constant-space, interval-weighted CPU averages and robust /proc process-name parsing.
- Diagnostic log reads bounded to the last 2 MB; preparation, performance setup and menu restore durations recorded.
- Removed misleading fixed FPS warning for PAL/50 Hz and games with lower native frame rates.
- No changes to emulator settings, BIOS, memory cards, save handling, OS or controller mapping.

## 0.21.23

- Manual GitHub stable-release update screen in Nova Hub, DE/EN.
- Runtime-only package and SHA-256 verification; explicit install confirmation.
- Unprivileged staged boot with automatic startup fallback; initial lightweight bootstrap for v0.21.22.
- No emulator, BIOS, user data or OS changes.

## 0.21.15 public

- Six-page controller-operated German/English first-run guide, with links to existing settings.
- Existing pre-wizard configurations migrate as already established; mappings and saves retained.
- Completion persisted atomically; failures stay in the guide. Reopen through Nova Centre or `--setup`.
- Pinned pi-gen stage preparation with clean source payload, disabled SSH and locked administrative accounts. No IMG built or boot-tested.
- Installer image mode enables services without attempting to start them during construction.
- Fourteen new tests for setup, migration, completion failures and image preparation; 286 total passed locally.

## 0.21.14 public

- Public source package excludes firmware, games and private media.
- Optional bundled-BIOS staging disabled in public defaults; user BIOS and mappings preserved.
- BIOS tests use generated synthetic fixtures and retain actual checksum, region and overwrite checks.
- BIOS information and CLI diagnostics inspect region-specific checksum-recognised files rather than requiring the previous private SCPH-1001 asset. UI results cached for five seconds.
- GPL-3.0-only license, English documentation, contribution templates and GitHub Actions workflow added.
- Public-source release guard rejects firmware/game/save/private-media artifacts.

## 0.21.13

- Persistent German/English menu selection.
- Collision-resistant generated playlist names with verified legacy-name reuse.
- PCSX-ReARMed direct disc selection through complete playlist and disc-index state.
- Conservative adoption of legacy per-disc Memory Cards.

Earlier work hardened PS1 launch/exit, controller assignment, saves, multi-disc lifecycle and performance management. See tests for executable coverage; this changelog does not claim complete hardware certification.
