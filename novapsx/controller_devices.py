# SPDX-License-Identifier: GPL-3.0-only
"""Resolve menu controllers into RetroArch's Linux udev enumeration.

Indices are backend-local. Never persist a udev index in an SDL profile.
RetroArch enumerates ID_INPUT_JOYSTICK devices through libudev, accepting
nodes it can open read/write and query with EVIOCGBIT (udev_joypad.c).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import fcntl
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

class ControllerDeviceError(RuntimeError):
    pass


@dataclass(frozen=True)
class UdevPad:
    path: str
    name: str
    vendor: int
    product: int


def _openable_pad(path: str) -> bool:
    try:
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        # Match the capability queries in RetroArch's udev_open_joystick.
        buffers = []
        for event_type, size in ((0, 8), (1, 96), (3, 8)):
            bits = bytearray(size)
            request = (2 << 30) | (size << 16) | (ord('E') << 8) | (0x20 + event_type)
            fcntl.ioctl(fd, request, bits, True)
            buffers.append(bits)
        return bool(buffers[0][0] & (1 << 1))  # EV_KEY
    except OSError:
        return False
    finally:
        os.close(fd)


def enumerate_udev_pads() -> tuple[UdevPad, ...]:
    """Use libudev's actual ordered list, not /dev/input/js numbering."""
    try:
        lib = ctypes.CDLL(ctypes.util.find_library('udev') or 'libudev.so.1')
    except OSError as exc:
        raise ControllerDeviceError('Controller-Erkennung: libudev fehlt.') from exc
    ptr = ctypes.c_void_p
    signatures = {
        'udev_new': (ptr, []), 'udev_unref': (ptr, [ptr]),
        'udev_enumerate_new': (ptr, [ptr]), 'udev_enumerate_unref': (ptr, [ptr]),
        'udev_enumerate_add_match_property': (ctypes.c_int, [ptr, ctypes.c_char_p, ctypes.c_char_p]),
        'udev_enumerate_add_match_subsystem': (ctypes.c_int, [ptr, ctypes.c_char_p]),
        'udev_enumerate_scan_devices': (ctypes.c_int, [ptr]),
        'udev_enumerate_get_list_entry': (ptr, [ptr]),
        'udev_list_entry_get_next': (ptr, [ptr]),
        'udev_list_entry_get_name': (ctypes.c_char_p, [ptr]),
        'udev_device_new_from_syspath': (ptr, [ptr, ctypes.c_char_p]),
        'udev_device_get_devnode': (ctypes.c_char_p, [ptr]),
        'udev_device_unref': (ptr, [ptr]),
    }
    for name, (restype, argtypes) in signatures.items():
        function = getattr(lib, name)
        function.restype, function.argtypes = restype, argtypes
    context = lib.udev_new()
    if not context:
        raise ControllerDeviceError('Controller-Erkennung: udev konnte nicht gestartet werden.')
    enumeration = None
    pads = []
    seen = set()
    try:
        enumeration = lib.udev_enumerate_new(context)
        if not enumeration:
            raise ControllerDeviceError('Controller-Erkennung: Geräteliste nicht verfügbar.')
        calls = (
            lib.udev_enumerate_add_match_property(enumeration, b'ID_INPUT_JOYSTICK', b'1'),
            lib.udev_enumerate_add_match_subsystem(enumeration, b'input'),
            lib.udev_enumerate_scan_devices(enumeration),
        )
        if any(code < 0 for code in calls):
            raise ControllerDeviceError('Controller-Erkennung: Geräteliste konnte nicht gelesen werden.')
        entry = lib.udev_enumerate_get_list_entry(enumeration)
        while entry:
            syspath = lib.udev_list_entry_get_name(entry)
            device = lib.udev_device_new_from_syspath(context, syspath)
            if device:
                try:
                    node = lib.udev_device_get_devnode(device)
                    path = os.fsdecode(node) if node else ''
                    if path and path not in seen and _openable_pad(path):
                        root = Path(os.fsdecode(syspath)).parent
                        name = (root / 'name').read_text().strip()
                        vendor = int((root / 'id/vendor').read_text().strip(), 16)
                        product = int((root / 'id/product').read_text().strip(), 16)
                        pads.append(UdevPad(path, name, vendor, product))
                        seen.add(path)
                except (OSError, ValueError) as exc:
                    # Skipping an accepted node would shift every later index.
                    raise ControllerDeviceError('Controller-Erkennung: Gerät hat sich während der Erkennung geändert.') from exc
                finally:
                    lib.udev_device_unref(device)
            entry = lib.udev_list_entry_get_next(entry)
    finally:
        if enumeration:
            lib.udev_enumerate_unref(enumeration)
        lib.udev_unref(context)
    return tuple(pads)


def sdl_joystick_path(joystick: Any) -> str | None:
    """Ask the already loaded SDL library for this instance's device path."""
    try:
        paths = {line.split()[-1] for line in Path('/proc/self/maps').read_text().splitlines()
                 if '/' in line and ('libSDL2-2' in line or 'libSDL2.so' in line)}
        for path in sorted(paths):
            lib = ctypes.CDLL(path)
            try:
                lookup, get_path = lib.SDL_JoystickFromInstanceID, lib.SDL_JoystickPath
            except AttributeError:
                continue  # SDL before 2.24; use an unambiguous identity below.
            lookup.argtypes, lookup.restype = [ctypes.c_int], ctypes.c_void_p
            get_path.argtypes, get_path.restype = [ctypes.c_void_p], ctypes.c_char_p
            handle = lookup(int(joystick.get_instance_id()))
            if handle:
                value = get_path(handle)
                if value:
                    return os.fsdecode(value)
    except (OSError, AttributeError, ValueError):
        pass
    return None


def resolve_udev_index(joystick: Any, pads: tuple[UdevPad, ...], *, device_path: str | None = None) -> int:
    if device_path is None:
        device_path = sdl_joystick_path(joystick)
    if device_path:
        # SDL may expose jsN; its sysfs parent is shared with the evdev node.
        target = Path('/sys/class/input') / Path(device_path).name / 'device'
        for index, pad in enumerate(pads):
            candidate = Path('/sys/class/input') / Path(pad.path).name / 'device'
            if pad.path == device_path or (target.exists() and candidate.exists()
                                           and target.resolve() == candidate.resolve()):
                return index
        raise ControllerDeviceError('Der gewählte Controller ist für RetroArch nicht verfügbar.')
    name = str(joystick.get_name())
    candidates = [(index, pad) for index, pad in enumerate(pads) if pad.name == name]
    try:
        guid = str(joystick.get_guid())
        vendor = int.from_bytes(bytes.fromhex(guid[8:12]), 'little')
        product = int.from_bytes(bytes.fromhex(guid[16:20]), 'little')
        if vendor or product:
            candidates = [(index, pad) for index, pad in candidates
                          if (pad.vendor, pad.product) == (vendor, product)]
    except (ValueError, AttributeError):
        pass
    if len(candidates) != 1:
        raise ControllerDeviceError(
            'Controller-Zuordnung nicht eindeutig. Bitte andere Controller vorübergehend trennen.'
        )
    return candidates[0][0]
