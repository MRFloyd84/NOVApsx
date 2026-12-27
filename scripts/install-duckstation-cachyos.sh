#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail

case "$(uname -m)" in
  x86_64)
    asset="DuckStation-x64.AppImage"
    ;;
  aarch64|arm64)
    asset="DuckStation-arm64.AppImage"
    ;;
  armv7l)
    asset="DuckStation-arm32.AppImage"
    ;;
  *)
    echo "Nicht unterstützte Architektur: $(uname -m)" >&2
    exit 1
    ;;
esac

install_dir="${HOME}/.local/bin"
target="${install_dir}/${asset}"
url="https://github.com/stenzek/duckstation/releases/download/latest/${asset}"
mkdir -p "${install_dir}"

if command -v curl >/dev/null 2>&1; then
  curl --fail --location --retry 3 --output "${target}.part" "${url}"
elif command -v wget >/dev/null 2>&1; then
  wget --output-document="${target}.part" "${url}"
else
  echo "Weder curl noch wget wurde gefunden." >&2
  exit 1
fi

chmod a+x "${target}.part"
mv -f "${target}.part" "${target}"
echo "DuckStation wurde installiert: ${target}"
echo "NovaPSX erkennt das AppImage beim nächsten Start automatisch."
