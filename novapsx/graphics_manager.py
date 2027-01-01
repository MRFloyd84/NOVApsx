# SPDX-License-Identifier: GPL-3.0-only
"""Unprivileged, opt-in installation and diagnosis of NOVA Graphics.

No package-manager calls, game/save writes, system emulator replacement or
automatic repair of existing component directories.
"""
from __future__ import annotations

import fcntl
import json
import os
import platform
import shutil
import signal
import subprocess
import tempfile
import threading
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from . import graphics
from .graphics_build_sources import CORE_SCRIPT, FRONTEND_SCRIPT, VALIDATOR

TOOLS = ("bash", "git", "make", "cc", "c++", "python3", "pkg-config", "sha256sum",
         "flock", "timeout", "df", "tee", "nice")
MODULES = ("egl", "glesv2", "libdrm", "gbm", "alsa", "libudev", "vulkan", "freetype2")
PACKAGES = ("git", "build-essential", "pkg-config", "libdrm-dev", "libgbm-dev",
            "libegl-dev", "libgles-dev", "libvulkan-dev", "libudev-dev",
            "libasound2-dev", "libfreetype-dev")
MIN_FREE = 5 * 1024**3


class ManagerError(RuntimeError):
    pass


@dataclass(frozen=True)
class Snapshot:
    core: str
    frontend: str
    target: bool
    drm: bool
    vulkan_loader: bool
    free_gib: float | None
    missing: tuple[str, ...]
    detail: tuple[str, ...]

    @property
    def ready(self):
        return self.core == self.frontend == "verified"

    @property
    def can_build(self):
        return (not self.ready and "invalid" not in (self.core, self.frontend)
                and self.target and self.drm and self.vulkan_loader
                and self.free_gib is not None and self.free_gib >= 5
                and not self.missing and os.geteuid() != 0)


def target_pi() -> bool:
    try:
        model = Path("/proc/device-tree/model").read_bytes()
    except OSError:
        return False
    return platform.machine().lower() in {"aarch64", "arm64"} and b"Raspberry Pi 5" in model


def _safe_components(home: Path, path: Path) -> None:
    # home is the service user's own home; refuse links below it.
    current = home
    for part in path.relative_to(home).parts:
        current /= part
        if current.is_symlink():
            raise ManagerError("Symlink im Grafik-Installationspfad blockiert.")


def _component(home, directory, verifier):
    try:
        _safe_components(home, directory)
        if not directory.exists():
            return "missing", ""
        if not directory.is_dir():
            return "invalid", "Komponentenpfad ist kein Ordner."
        # Existing empty folders created by old Lab tools are not treated as
        # absent: decline replacement rather than guessing ownership.
        verifier(graphics.lab_root(home))
        return "verified", ""
    except (OSError, graphics.GraphicsError, ManagerError) as exc:
        return "invalid", str(exc)


def snapshot(home: Path) -> Snapshot:
    root = graphics.lab_root(home)
    core, cdetail = _component(home, root / "cores", graphics.verify_core)
    frontend, fdetail = _component(home, root / "frontends/retroarch-vulkan-fixed", graphics.verify_frontend)
    missing = tuple(tool for tool in TOOLS if not shutil.which(tool))
    if "pkg-config" not in missing:
        for module in MODULES:
            try:
                status = subprocess.run(["pkg-config", "--exists", module], timeout=3,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if status.returncode:
                    missing += (module,)
            except (OSError, subprocess.TimeoutExpired):
                missing += (module,)
    try:
        existing = root
        while not existing.exists() and existing != home:
            existing = existing.parent
        free = shutil.disk_usage(existing).free / 1024**3
    except OSError:
        free = None
    # Prerequisites only, not a proof of Vulkan presentation or GPU speed.
    drm = any(os.access(p, os.R_OK | os.W_OK) for p in Path("/dev/dri").glob("renderD*"))
    import ctypes.util
    try:
        loader = ctypes.util.find_library("vulkan") is not None
    except OSError:
        loader = False
    return Snapshot(core, frontend, target_pi(), drm, loader, free, missing,
                    tuple(x for x in (cdetail, fdetail) if x))


@contextmanager
def _lock(path: Path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ManagerError("Ein Grafik-Build läuft bereits.") from exc
        yield
    finally:
        os.close(fd)


def _stop(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
    # The group may contain child processes that ignored TERM even when the
    # shell exited. Kill the group before deleting the stage.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _run(script, env, log, cancel):
    if cancel.is_set():
        raise ManagerError("Grafik-Build abgebrochen.")
    with log.open("ab") as out:
        process = subprocess.Popen(["nice", "-n", "10", "bash", str(script)],
                                   env=env, stdout=out, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            while process.poll() is None:
                if cancel.wait(0.25):
                    raise ManagerError("Grafik-Build abgebrochen.")
            if process.returncode:
                raise ManagerError(f"Grafik-Build fehlgeschlagen (Code {process.returncode}).")
        finally:
            if process.poll() is None or cancel.is_set():
                _stop(process)


def build(home: Path, data_root: Path, cancel: threading.Event, progress=lambda _message: None) -> Snapshot:
    """Compile only missing components; verify both before moving either."""
    if os.geteuid() == 0:
        raise ManagerError("Grafik-Build nicht als root ausführen.")
    initial = snapshot(home)
    if initial.ready:
        return initial
    if not initial.can_build:
        raise ManagerError("Grafik-Build nicht bereit. Voraussetzungen oder vorhandene Komponenten prüfen.")
    root = graphics.lab_root(home)
    _safe_components(home, root)
    root.mkdir(parents=True, exist_ok=True)
    from .launcher import _launch_lock
    with ExitStack() as locks:
        locks.enter_context(_launch_lock(data_root))
        for name in ("manager-build.lock", "build.lock", "frontend-build.lock"):
            locks.enter_context(_lock(root / name))
        initial = snapshot(home)
        if initial.ready:
            return initial
        if not initial.can_build:
            raise ManagerError("Build-Voraussetzungen haben sich geändert.")
        log_dir = root / "manager-logs"
        _safe_components(home, log_dir)
        log_dir.mkdir(exist_ok=True)
        fd, raw = tempfile.mkstemp(prefix="build-", suffix=".log", dir=log_dir)
        os.close(fd)
        log = Path(raw)
        with tempfile.TemporaryDirectory(prefix=".manager-stage-", dir=root) as raw:
            stage = Path(raw)
            recipes = stage / "recipes"
            scripts = recipes / "scripts"
            scripts.mkdir(parents=True)
            (recipes / "nova_graphics.py").write_text(VALIDATOR)
            (scripts / "build-core.sh").write_text(CORE_SCRIPT)
            (scripts / "build-frontend.sh").write_text(FRONTEND_SCRIPT)
            build_root = stage / "runtime"
            env = dict(os.environ, HOME=str(home), NOVA_GRAPHICS_ROOT=str(build_root),
                       NOVA_BUILD_JOBS="2", PYTHONPATH=str(Path(__file__).resolve().parent.parent),
                       GIT_TERMINAL_PROMPT="0")
            if initial.core == "missing":
                progress("SwanStation wird gebaut")
                _run(scripts / "build-core.sh", env, log, cancel)
                built_core = graphics.verify_core(build_root)
                # Record the stable install path, not the temporary stage.
                (built_core.parent / "sha256.txt").write_text(
                    graphics.digest(built_core) + "  " + str(root / "cores" / built_core.name) + "\n")
            if initial.frontend == "missing":
                progress("Vulkan-Frontend wird gebaut")
                _run(scripts / "build-frontend.sh", env, log, cancel)
                built_frontend = graphics.verify_frontend(build_root)
                manifest_path = built_frontend.parent / "build.json"
                manifest = json.loads(manifest_path.read_text())
                manifest["build_log"] = str(log)
                manifest["source_dir"] = None  # temporary verified checkout removed
                manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
            if cancel.is_set():
                raise ManagerError("Grafik-Build abgebrochen.")
            progress("Grafik-Builds werden verifiziert")
            # Verify pre-existing components again before publication.
            if initial.core == "verified":
                graphics.verify_core(root)
            if initial.frontend == "verified":
                graphics.verify_frontend(root)
            destinations = []
            if initial.core == "missing":
                destinations.append(Path("cores"))
            if initial.frontend == "missing":
                destinations.append(Path("frontends/retroarch-vulkan-fixed"))
            for rel in destinations:
                target = root / rel
                _safe_components(home, target)
                if target.exists():
                    raise ManagerError("Komponente inzwischen vorhanden. Keine Überschreibung.")
            # Each directory is promoted atomically from the same filesystem.
            # An interruption between promotions leaves a verified partial
            # installation; a second run only builds the missing component.
            for rel in destinations:
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() or target.is_symlink():
                    raise ManagerError("Komponente inzwischen vorhanden. Keine Überschreibung.")
                (build_root / rel).rename(target)
        graphics.resolve_runtime(home)
        return snapshot(home)


def recent_graphics_sessions(sessions, limit=8):
    result = []
    for entry in reversed(sessions):
        if not isinstance(entry, dict) or entry.get("status") != "finished":
            continue
        perf = entry.get("performance") or {}
        if not isinstance(perf, dict):
            continue
        settings = perf.get("launch_settings") or {}
        if isinstance(settings, dict) and settings.get("nova_graphics_enabled") is True:
            result.append(entry)
            if len(result) >= limit:
                break
    return tuple(result)


def main():
    import argparse
    from .config import load_config
    from .launcher import novapsx_data_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "build"))
    args = parser.parse_args()
    home = Path.home()
    try:
        if args.action == "status":
            state = snapshot(home)
        else:
            config = load_config()
            state = build(home, novapsx_data_root(config["emulator"]), threading.Event(), print)
        print(json.dumps({**asdict(state), "ready": state.ready, "can_build": state.can_build}, ensure_ascii=False))
        return 0
    except (OSError, RuntimeError) as exc:
        print(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
