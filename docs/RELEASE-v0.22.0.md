# NOVApsx 0.22.0
## Controller navigation
- Game Room → Compatibility: mark a game untested, working, issue observed or unplayable; select issue category. Notes accept a keyboard, but categories and profile choices need only the controller. The profile action overrides only this game's graphics options, with cancellation selected by default. Safe Mode still takes precedence.
- Session comparison: browse the latest 20 completed records and compare each with its predecessor. Values are samples/recorded metrics, not continuous frame timings. Missing values remain N/V; older sessions lack exact launch settings.
- System → NOVA Hub → Maintenance: on-demand read-only snapshot of system metrics, available cores/backends, visible controllers, service state and mounted external backup archives. The filename/mtime check does not verify archive contents. No automatic backup is triggered, no disk mounted, no system service changed. An explicit local JSON export excludes raw logs, game names, paths, addresses and serials.
- Software update: release notes, retained local versions, explicit previous-version confirmation. The existing stable launcher trials the selected earlier version and keeps the current version if startup fails. Retained local versions are not certified hardware-compatible. Shared user data is not rolled back; the catalog changes are additive. Older versions (including 0.21.24) reject reinstalling a version already present; after reverting to one of them a later new release or administrator-assisted reactivation is needed. No automatic deletion or overwriting of retained releases.
## Hardware acceptance
1. Install through v0.21.24 update menu, verify v0.22.0 and first menu frames.
2. Select a compatibility category for a game, cancel a graphics preset, reboot and verify persistence.
3. Play and save normally, compare a pair of finished sessions; N/V is expected when a metric was not reported.
4. Open maintenance with the backup disk mounted, confirm service/timer/archive date; export only if desired.
5. On a disposable/test setup validate rollback and failed-boot fallback; do not roll back a working production Pi merely to test the button.
6. Verify controller-only navigation and both languages, then test in-game save/load and menu return.
