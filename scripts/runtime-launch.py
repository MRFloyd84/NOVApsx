#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Stable launcher outside OTA payloads. Normal service uses no root privileges."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
root = Path(__file__).resolve().parent.parent
base = root / ".updates"
statefile = base / "state.json"
version_pattern = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", re.ASCII)

def load():
    if not statefile.exists():
        return {"active": None, "pending": None}
    state = json.loads(statefile.read_text())
    if not isinstance(state, dict):
        raise ValueError("Invalid runtime state")
    for name in ("active", "pending"):
        if state.get(name) is not None and not version_pattern.fullmatch(state[name]):
            raise ValueError("Invalid runtime version")
    return state

def save(state):
    base.mkdir(exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=base, prefix=".state-")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(state, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(filename, statefile)
        descriptor = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if os.path.exists(filename):
            os.unlink(filename)

def runtime(version):
    return root if version is None else base / "releases" / version

def command():
    return [sys.executable, "-m", "novapsx", *sys.argv[1:]]

def main():
    env = dict(os.environ, NOVAPSX_INSTALL_ROOT=str(root))
    try:
        state = load()
    except (OSError, ValueError, TypeError):
        print("NovaPSX: invalid update state; starting original installation", flush=True)
        state = {"active": None, "pending": None}
    active, pending = state.get("active"), state.get("pending")
    if pending and not sys.argv[1:]:
        token = uuid.uuid4().hex
        ready = base / ("ready-" + token)
        process = None
        try:
            # Clear pending before boot: interruption/power loss falls back.
            save({"active": active, "pending": None})
            process = subprocess.Popen(command(), cwd=runtime(pending),
                env=dict(env, NOVAPSX_BOOT_TOKEN=token))
            deadline = time.monotonic() + 30
            while process.poll() is None and time.monotonic() < deadline:
                if ready.is_file():
                    save({"active": pending, "pending": None})
                    ready.unlink(missing_ok=True)
                    print("NovaPSX update confirmed after first menu frames", flush=True)
                    return process.wait()
                time.sleep(0.1)
            print("NovaPSX update failed startup; previous version retained", flush=True)
        except (OSError, ValueError) as exc:
            print("NovaPSX update startup error:", exc, flush=True)
        finally:
            ready.unlink(missing_ok=True)
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        return 1  # systemd restarts, then old active is selected
    chosen = runtime(active)
    if not (chosen / "novapsx" / "__main__.py").is_file():
        chosen = root
    os.chdir(chosen)
    os.execve(sys.executable, command(), env)

if __name__ == "__main__":
    raise SystemExit(main())
