# Contributing to NovaPSX

Contributions are welcome under GPL-3.0-only. No copyright assignment is
requested; contributors retain their rights and submit changes under the project
license. Do not include code or assets you cannot contribute under compatible terms.

## Product scope

NovaPSX is exclusively a dedicated PlayStation 1 environment. The primary target
is Raspberry Pi 5 with 4 GB of RAM and controller-only TV operation. Do not add
other consoles or general multi-system scaffolding.

Priorities: reliable launch, correct controllers, safe saves, disc switching,
clean emulator exit and menu return, original speed/accuracy, stable frame pacing.

## Local checks

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest discover -s tests -v
python -m compileall -q novapsx
bash -n scripts/*.sh
python scripts/check-public-source.py
```

All BIOS tests use generated synthetic bytes and temporary test-only hash
registration. Never add real firmware, ROMs, saves, covers or private media as
fixtures. Keep production hashing and region detection unchanged.

For a fix, describe the trigger, cause and resulting behaviour. Add a regression
test for a real failure when practical. Keep controller mappings and existing save
identities backward-compatible. Never overwrite saves to simplify a migration.

For hardware results, report OS/core versions, game region and format, controller,
output mode, and the actual evidence. Mark unavailable measurements as unavailable;
do not infer FPS or input latency from CPU load. See `docs/HARDWARE_TESTS.md`.

Submit a focused pull request. Software tests are required; actual GitHub workflow
results will only exist after the repository is uploaded and the workflow runs.
