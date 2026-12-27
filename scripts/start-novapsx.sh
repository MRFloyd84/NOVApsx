#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -u

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
intro_file="${NOVAPSX_INTRO:-$project_dir/media/intro.mp4}"

cd "$project_dir" || exit 1

# Only a missing default private intro falls back to public branding.
if [[ -z "${NOVAPSX_INTRO+x}" && ! -f "$intro_file" ]]; then
    intro_file="$project_dir/branding/intro.mp4"
fi

if [[ -f "$intro_file" ]] && command -v mpv >/dev/null 2>&1; then
    mpv --no-config --profile=fast --fs --really-quiet --no-terminal --keep-open=no \
        --audio-display=no --hwdec=auto-safe "$intro_file" || true
fi

# The UI performs one non-blocking discovery itself. Starting ``prime`` here
# as well duplicated lsblk/udisks work and could race while mounting the same
# USB drive. A slow or late SSD is picked up by the menu's hot-plug poll.
exec python3 "$project_dir/scripts/runtime-launch.py" "$@"
