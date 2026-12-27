# SPDX-License-Identifier: GPL-3.0-only
"""Unprivileged, bounded, explicit-release updater for the NovaPSX shell."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError

from . import __version__
from .storage import atomic_write, sync_directory

REPOSITORY = "MRFloyd84/NOVApsx"
ASSET = "novapsx-runtime.zip"
VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", re.ASCII)
MAX_ARCHIVE = 8 * 1024 * 1024
MAX_EXPANDED = 24 * 1024 * 1024
HOSTS = {"api.github.com", "github.com", "objects.githubusercontent.com",
         "release-assets.githubusercontent.com", "github-releases.githubusercontent.com"}

class UpdateError(RuntimeError):
    pass

def version_tuple(version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise UpdateError("Ungültige Versionsnummer.")
    return tuple(map(int, version.split(".")))

@dataclass(frozen=True)
class Release:
    version: str
    url: str
    notes: str = ""

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlsplit
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname not in HOSTS or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise UpdateError("Unsichere Weiterleitung blockiert.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def fetch(url, limit):
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in HOSTS or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise UpdateError("Unsichere Download-Adresse.")
    request = urllib.request.Request(url, headers={"User-Agent": "NovaPSX-Updater/1", "Accept": "application/vnd.github+json" if parsed.hostname == "api.github.com" else "application/octet-stream"})
    with urllib.request.build_opener(SafeRedirect()).open(request, timeout=15) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise UpdateError("Download zu groß.")
    return payload

def check_release(current=__version__, downloader=fetch):
    try:
        raw = downloader(f"https://api.github.com/repos/{REPOSITORY}/releases/latest", 512 * 1024)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise UpdateError("Keine stabile Freigabe.")
    tag = data.get("tag_name", "")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise UpdateError("Ungültiger Release-Tag.")
    version = tag[1:]
    if version_tuple(version) <= version_tuple(current):
        return None
    names = [a.get("name") for a in data.get("assets", []) if isinstance(a, dict)]
    if not {ASSET, ASSET + ".sha256"}.issubset(names):
        raise UpdateError("Release enthält kein vollständiges Updatepaket.")
    notes = data.get("body") or ""
    notes = "".join(c for c in notes if c.isprintable() or c == "\n")[:2400] if isinstance(notes, str) else ""
    return Release(version, f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}", notes)

def install_root():
    return Path(os.environ.get("NOVAPSX_INSTALL_ROOT", "/opt/novapsx")).resolve()

def state_path(root):
    return root / ".updates" / "state.json"

def read_state(root):
    path = state_path(root)
    if not path.exists():
        return {"active": None, "pending": None}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise UpdateError("Ungültiger Updatezustand.")
    for key in ("active", "pending"):
        if data.get(key) is not None:
            version_tuple(data[key])
    return data

def write_state(root, state):
    atomic_write(state_path(root), (json.dumps(state) + "\n").encode())

def allowed_path(name):
    parts = name.split("/")
    return (len(parts) == 2 and parts[0] == "novapsx" and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*\.py", parts[1])
            or name == "novapsx/translations/en.json" or name == "config/novapsx.json")

def _local_runtime(root, version):
    """Check a locally staged runtime, not arbitrary paths or links."""
    version_tuple(version)
    target = root / ".updates" / "releases" / version
    if target.is_symlink() or not target.is_dir():
        return None
    required = ("novapsx/__init__.py", "novapsx/__main__.py", "novapsx/ui.py",
                "novapsx/updates.py", "config/novapsx.json", "novapsx/translations/en.json")
    for name in required:
        path = target / name
        if not path.is_file() or path.is_symlink() or any(
            parent.is_symlink() for parent in path.parents if parent != target and target in parent.parents
        ):
            return None
    try:
        if not re.search(r'^__version__ = "' + re.escape(version) + r'"$', (target / required[0]).read_text(), re.M):
            return None
    except OSError:
        return None
    return target


def local_versions(root):
    """Local staged versions; existence is not proof of gameplay or prior boot."""
    directory = root / ".updates" / "releases"
    if not directory.is_dir() or directory.is_symlink():
        return ()
    return tuple(sorted((p.name for p in directory.iterdir()
                         if VERSION.fullmatch(p.name) and _local_runtime(root, p.name)),
                        key=version_tuple, reverse=True))


def stage_local_rollback(root, current, target):
    """Use the existing launcher's probation handshake even for a downgrade."""
    state = read_state(root)
    if state.get("active") != current or state.get("pending"):
        raise UpdateError("Aktive Version oder Updatezustand hat sich geändert.")
    if version_tuple(target) >= version_tuple(current) or not _local_runtime(root, target):
        raise UpdateError("Vorherige Version nicht verfügbar.")
    write_state(root, {"active": current, "pending": target})
    return target


def stage_archive(root, payload, version, checksum):
    version_tuple(version)
    if len(payload) > MAX_ARCHIVE or not re.fullmatch(r"[0-9a-f]{64}", checksum) or hashlib.sha256(payload).hexdigest() != checksum:
        raise UpdateError("SHA-256-Prüfung fehlgeschlagen.")
    release_dir = root / ".updates" / "releases"
    release_dir.mkdir(parents=True, exist_ok=True)
    target = release_dir / version
    state = read_state(root)
    if state.get("pending"):
        raise UpdateError("Ein Update wartet bereits auf Neustart.")
    if state.get("active") == version:
        raise UpdateError("Diese Version ist bereits vorhanden.")
    temp = Path(tempfile.mkdtemp(prefix=".incoming-", dir=release_dir))
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            members = archive.infolist()
            if len(members) > 160 or sum(m.file_size for m in members) > MAX_EXPANDED:
                raise UpdateError("Updatepaket zu groß.")
            names = set()
            for item in members:
                if item.filename in names or not allowed_path(item.filename) or item.is_dir() or stat.S_ISLNK(item.external_attr >> 16):
                    raise UpdateError("Unzulässiger Archivinhalt.")
                names.add(item.filename)
                destination = temp / item.filename
                destination.parent.mkdir(parents=True, exist_ok=True)
                contents = archive.read(item)
                if destination.suffix == ".py":
                    compile(contents, item.filename, "exec")
                else:
                    json.loads(contents)
                with destination.open("wb") as stream:
                    stream.write(contents)
                    stream.flush()
                    os.fsync(stream.fileno())
            required = {"novapsx/__init__.py", "novapsx/__main__.py", "novapsx/ui.py", "novapsx/updates.py", "config/novapsx.json", "novapsx/translations/en.json"}
            if not required <= names:
                raise UpdateError("Updatepaket unvollständig.")
        init = (temp / "novapsx/__init__.py").read_text()
        match = re.search(r'^__version__ = "([^"]+)"$', init, re.M)
        if not match or match[1] != version:
            raise UpdateError("Paketversion stimmt nicht überein.")
        # Runtime roots share original media/private BIOS, but never package them.
        for name in ("media", "private"):
            (temp / name).symlink_to(root / name, target_is_directory=True)
        for directory in (temp / "novapsx/translations", temp / "novapsx", temp / "config", temp):
            sync_directory(directory)
        if target.exists():
            if not _local_runtime(root, version):
                raise UpdateError("Vorhandene Version ist unvollständig.")
            # Retained releases can be reactivated only if every runtime source
            # matches the freshly downloaded, checksum-verified archive.
            existing = {p.relative_to(target).as_posix() for p in target.rglob("*")
                        if p.is_file() and allowed_path(p.relative_to(target).as_posix())}
            if existing != names or any((target / name).is_symlink() or
                    (target / name).read_bytes() != (temp / name).read_bytes() for name in names):
                raise UpdateError("Vorhandene Version stimmt nicht mit dem Release überein.")
        else:
            os.replace(temp, target)
            sync_directory(release_dir)
        write_state(root, {"active": state.get("active"), "pending": version})
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return target

def download_and_stage(release, root=None, downloader=fetch):
    if version_tuple(release.version) <= version_tuple(__version__):
        raise UpdateError("Keine neuere Version.")
    expected_url = f"https://github.com/{REPOSITORY}/releases/download/v{release.version}/{ASSET}"
    if release.url != expected_url:
        raise UpdateError("Falsche Release-Adresse.")
    checksum_text = downloader(expected_url + ".sha256", 1024).decode("ascii").strip()
    match = re.fullmatch(r"([0-9a-f]{64})\s+\*?novapsx-runtime\.zip", checksum_text)
    if not match:
        raise UpdateError("Ungültige SHA-256-Datei.")
    payload = downloader(expected_url, MAX_ARCHIVE)
    return stage_archive(root or install_root(), payload, release.version, match[1])

def mark_ready():
    token = os.environ.get("NOVAPSX_BOOT_TOKEN", "")
    if re.fullmatch(r"[0-9a-f]{32}", token):
        root = install_root()
        atomic_write(root / ".updates" / ("ready-" + token), b"ready\n")
