# NovaPSX 0.21.15

## Implemented

Six-page German/English setup guide with controller navigation, language selection and actions opening existing Controller, BIOS, Memory Card and Audio screens or library rescan. Startup for fresh configurations only; existing pre-wizard profiles treated as established. Completion is an acknowledgement, not a hardware/BIOS readiness flag. Atomic completion save; failure preserves configuration and guide state. Reopen via Nova Centre or `--setup`.

Clean pi-gen stage preparation pins the upstream recipe revision, records source hashes, refuses personal assets and existing outputs, and uses an installer mode which does not start hardware services in the build. SSH is disabled and shared administrative passwords are not shipped. Prototype image recipe only: no actual IMG built or boot-tested.

## Changed files

- `novapsx/first_run.py` (new), `novapsx/ui.py`, `novapsx/config.py`, `novapsx/main.py`, `novapsx/__init__.py`.
- `novapsx/translations/en.json`, `config/novapsx.json`.
- `scripts/install-debian.sh`, `scripts/prepare-pi-image.py` (new).
- `image/stage-novapsx/prerun.sh`, `image/stage-novapsx/EXPORT_IMAGE`, `image/stage-novapsx/00-install/00-run.sh` (new).
- `tests/test_first_run.py`, `tests/test_pi_image.py` (new).
- `.github/workflows/tests.yml`, `README.md`, `README.de.md`, `CHANGELOG.md`, `docs/PI_IMAGE.md`, this report.

## Validation

286 passed, 0 failed, 0 skipped on Linux/Python 3.12.14/pygame 2.6.1. Baseline 272 retained; fourteen added tests cover fresh boot configuration, upgrade preservation, completion failure, navigation, translations, reopened guide cancellation, malformed setup flags and preparation safety.

Twelve setup pages rendered headlessly in both languages, text-width checks passed, welcome and save guidance views visually inspected. Compilation, JSON parsing, public-source and shell syntax checks passed. Preparation executed against actual pinned pi-gen checkout; generated source payload, manifest and configuration inspected. Freshly extracted final ZIP tested separately before delivery.

## Not verified / limitations

No image build, real first boot, ARM64 package installation, new controller/hardware measurements or GitHub CI run. Core nightly download remains a public-image release gate pending pinning and matching source. No GUI WLAN credential entry, admin account creation or automatic BIOS import. Existing custom backup timers remain untouched; a scheduled timer is not created automatically.

Next step is image build and fresh-card Pi 5 validation, not a 1.0 RC1 declaration.
