# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

from .config import load_config
from .drives import discover_drives, mount_drive, write_cache


def main() -> int:
    try:
        config = load_config()
        storage = config["storage"]
        labels = storage.get("preferred_labels", [])
        drives = discover_drives(labels)
        errors: list[str] = []
        if storage.get("auto_mount", True):
            for drive in drives:
                if not drive.mountpoint:
                    try:
                        mount_drive(drive, bool(storage.get("mount_read_only", False)))
                    except RuntimeError as exc:
                        errors.append(str(exc))
            drives = discover_drives(labels)
        write_cache(drives, " · ".join(errors))
        return 1 if errors else 0
    except Exception as exc:
        write_cache([], str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
