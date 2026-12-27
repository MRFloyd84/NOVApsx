# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import subprocess
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .config import PROJECT_ROOT
from .public_branding import media_with_fallback


AUDIO_OUTPUTS = (
    ("HDMI 0", "plughw:0,0"),
    ("HDMI 1", "plughw:1,0"),
    ("AUTOMATISCH", "default"),
)
POWER_ACTIONS = {"reboot": "reboot", "poweroff": "poweroff"}
BLUETOOTH_HELPER = Path("/usr/local/sbin/novapsx-bluetooth")
BLUETOOTH_ADDRESS = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


class BluetoothError(RuntimeError):
    pass


@dataclass(frozen=True)
class BluetoothDevice:
    address: str
    name: str
    paired: bool = False
    trusted: bool = False
    connected: bool = False
    battery: int | None = None
    rssi: int | None = None


def parse_bluetooth_devices(output: str) -> list[BluetoothDevice]:
    """Parse the deliberately small tab-separated helper protocol."""
    devices: list[BluetoothDevice] = []
    for raw_line in output.splitlines():
        parts = raw_line.split("\t")
        if len(parts) not in {5, 7} or not BLUETOOTH_ADDRESS.fullmatch(parts[0]):
            continue
        if len(parts) == 5:
            address, paired, trusted, connected, name = parts
            battery = rssi = None
        else:
            address, paired, trusted, connected, battery_raw, rssi_raw, name = parts
            battery = int(battery_raw) if battery_raw.isdigit() else None
            try:
                rssi = int(rssi_raw)
            except ValueError:
                rssi = None
        devices.append(
            BluetoothDevice(
                address=address.upper(),
                name=name.strip() or "Unbekanntes Bluetooth-Gerät",
                paired=paired == "1",
                trusted=trusted == "1",
                connected=connected == "1",
                battery=battery,
                rssi=rssi,
            )
        )
    return sorted(
        devices,
        key=lambda item: (not item.connected, not item.paired, item.name.casefold(), item.address),
    )


class BluetoothManager:
    """Small client for NovaPSX's root-owned, argument-validating BlueZ helper."""

    def __init__(
        self,
        helper: Path = BLUETOOTH_HELPER,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ):
        self.helper = helper
        self.runner = runner

    def _run(self, action: str, *arguments: str, timeout: int = 20) -> str:
        if not self.helper.is_file():
            raise BluetoothError("Bluetooth-Komponente fehlt. NovaPSX bitte erneut installieren.")
        command: Sequence[str] = ["sudo", "-n", str(self.helper), action, *arguments]
        try:
            result = self.runner(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise BluetoothError("Bluetooth-Werkzeuge sind nicht installiert.") from exc
        except subprocess.TimeoutExpired as exc:
            raise BluetoothError("Bluetooth-Aktion hat zu lange gedauert.") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or "Bluetooth-Aktion fehlgeschlagen").strip()
            raise BluetoothError(detail.splitlines()[-1]) from exc
        return result.stdout

    @staticmethod
    def _checked_address(address: str) -> str:
        if not BLUETOOTH_ADDRESS.fullmatch(address):
            raise BluetoothError("Ungültige Bluetooth-Adresse.")
        return address.upper()

    def status(self) -> str:
        return self._run("status", timeout=8).strip()

    def devices(self) -> list[BluetoothDevice]:
        return parse_bluetooth_devices(self._run("list", timeout=12))

    def scan(self) -> list[BluetoothDevice]:
        return parse_bluetooth_devices(self._run("scan", timeout=30))

    def pair(self, address: str) -> list[BluetoothDevice]:
        self._run("pair", self._checked_address(address), timeout=100)
        return self.devices()

    def connect(self, address: str) -> list[BluetoothDevice]:
        self._run("connect", self._checked_address(address), timeout=25)
        return self.devices()


class MenuMusic:
    """Own a quiet mpv audio process and release ALSA before emulation starts."""

    def __init__(self, settings: Mapping[str, object], audio_device: str):
        self.settings = settings
        self.audio_device = audio_device
        self.process: subprocess.Popen[bytes] | None = None

    def _music_path(self) -> Path:
        raw = str(self.settings.get("path") or "media/menu_music.mp3")
        return media_with_fallback(raw, PROJECT_ROOT, "menu_music.mp3")

    def start(self) -> bool:
        if not bool(self.settings.get("enabled", True)) or self.is_running():
            return False
        path = self._music_path()
        if not path.is_file():
            return False
        volume = max(0, min(100, int(self.settings.get("volume", 65))))
        command = [
            "mpv",
            "--no-config",
            "--no-video",
            "--really-quiet",
            "--no-terminal",
            "--loop-file=inf",
            f"--volume={volume}",
        ]
        if self.audio_device:
            command.append(f"--audio-device=alsa/{self.audio_device}")
        command.append(str(path))
        try:
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.process = None
            return False
        return True

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                return

    def switch_device(self, audio_device: str) -> None:
        self.stop()
        self.audio_device = audio_device
        self.start()

    def refresh(self) -> None:
        """Apply enabled/volume changes without leaving the menu."""
        self.stop()
        self.start()


def request_power_action(action: str) -> None:
    command = POWER_ACTIONS.get(action)
    if command is None:
        raise RuntimeError("Unbekannte Systemaktion.")
    try:
        subprocess.run(
            ["sudo", "-n", "/usr/bin/systemctl", command],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("sudo ist nicht installiert; Systemaktion nicht verfügbar.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Die Systemaktion hat zu lange gedauert.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise RuntimeError(f"Systemaktion wurde verweigert: {detail}") from exc
