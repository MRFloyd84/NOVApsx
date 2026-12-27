# SPDX-License-Identifier: GPL-3.0-only
"""Bounded, optional game-start video with isolated SDL controller skipping.

Called only after menu display/audio ownership has been released. No work from
this module survives into emulation. The independent boot intro is untouched.
"""
from __future__ import annotations

import logging
import math
import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from .config import PROJECT_ROOT
from .public_branding import media_with_fallback
from .controller_devices import sdl_joystick_path


class IntroCleanupError(RuntimeError):
    pass


def video_path(settings):
    raw = str(settings.get('path') or 'media/game_intro.mp4')
    return media_with_fallback(raw, PROJECT_ROOT, "game_intro.mp4")


def controller_identity(joysticks, game_settings):
    """Keep SDL identity and its raw button namespace, never a udev pad index."""
    layout = game_settings.get('playstation_layout') or {}
    if not isinstance(layout, dict):
        return None
    index = game_settings.get('_launch_p1_sdl_index')
    if not isinstance(index, int):
        if len(joysticks) != 1:
            return None
        index = 0
    if not 0 <= index < len(joysticks):
        return None
    button = layout.get('cross_button', 0)
    if not isinstance(button, int) or button < 0:
        return None
    joystick = joysticks[index]
    try:
        return {'guid': joystick.get_guid(), 'name': joystick.get_name(),
                'path': sdl_joystick_path(joystick), 'button': button}
    except Exception:
        return None


class SkipButton:
    def __init__(self, pg, joystick, button):
        self.pg, self.joystick, self.button = pg, joystick, button
        self.armed = False  # Launch-confirm held down must not skip the video.

    def __call__(self):
        if self.joystick is None:
            return False
        try:
            self.pg.event.pump()
            pressed = bool(self.joystick.get_button(self.button))
            if not pressed:
                self.armed = True
            return pressed and self.armed
        except Exception:
            # Disconnect during a four-second intro must not abort the launch.
            self.joystick = None
            return False


@contextmanager
def skip_input(pg, identity):
    """A dummy SDL display pumps joysticks without holding the TV/DRM device."""
    if not identity:
        yield lambda: False
        return
    env_keys = ('SDL_VIDEODRIVER', 'SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS')
    previous = {key: os.environ.get(key) for key in env_keys}
    opened = []
    reader = lambda: False
    try:
        # The menu has already called display.quit and joystick.quit.
        os.environ['SDL_VIDEODRIVER'] = 'dummy'
        os.environ['SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS'] = '1'
        pg.display.init()
        pg.display.set_mode((1, 1))
        pg.joystick.init()
        matches = []
        for index in range(pg.joystick.get_count()):
            joystick = pg.joystick.Joystick(index)
            joystick.init(); opened.append(joystick)
            if joystick.get_guid() != identity['guid'] or joystick.get_name() != identity['name']:
                continue
            if identity.get('path') and sdl_joystick_path(joystick) != identity['path']:
                continue
            matches.append(joystick)
        if len(matches) == 1 and identity['button'] < matches[0].get_numbuttons():
            reader = SkipButton(pg, matches[0], identity['button'])
    except Exception:
        logging.getLogger(__name__).warning('Intro-Überspringen nicht verfügbar', exc_info=True)
    try:
        yield reader
    finally:
        try:
            for joystick in opened:
                try:
                    joystick.quit()
                except Exception:
                    pass
            try:
                pg.joystick.quit()
            finally:
                pg.display.quit()
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def stop_player(process):
    if process.poll() is not None:
        return
    try:
        process.terminate()
    except ProcessLookupError:
        return
    except OSError as exc:
        raise IntroCleanupError("Intro-Prozess konnte nicht beendet werden.") from exc
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except ProcessLookupError:
            return
        except OSError as exc:
            raise IntroCleanupError("Intro-Prozess konnte nicht beendet werden.") from exc
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired as exc:
            raise IntroCleanupError('Intro-Prozess konnte nicht beendet werden.') from exc


def play_game_intro(settings, game_settings, pg, identity=None):
    if not settings.get('enabled', True):
        return {'game_intro': 'disabled'}
    path = video_path(settings)
    if not path.is_file():
        return {'game_intro': 'missing'}
    mpv = shutil.which('mpv')
    if not mpv:
        return {'game_intro': 'unavailable'}
    try:
        volume = max(0, min(100, int(settings.get('volume', 70))))
        volume *= max(0, min(100, int(game_settings.get('game_volume', 100)))) / 100
    except (ValueError, TypeError, OverflowError):
        volume = 70
    command = [mpv, '--no-config', '--profile=fast', '--fs', '--really-quiet',
               '--no-terminal', '--keep-open=no', '--audio-display=no',
               '--hwdec=auto-safe', '--load-scripts=no', '--ytdl=no',
               '--input-default-bindings=no', '--osc=no', '--osd-level=0',
               f'--volume={volume:g}']
    if str(game_settings.get('audio_driver') or 'alsa') == 'alsa':
        device = str(game_settings.get('audio_device') or 'plughw:0,0')
        command.append('--audio-device=alsa/' + device)
    # Match the configured game timing instead of mpv's preferred EDID mode
    # (a 4K TV may otherwise resynchronise while the short intro is playing).
    try:
        width = int(game_settings.get('output_width', 0))
        height = int(game_settings.get('output_height', 0))
        refresh = float(game_settings.get('output_refresh_hz', 60))
        if width >= 640 and height >= 480 and math.isfinite(refresh) and 30 <= refresh <= 240:
            command.append(f'--drm-mode={width}x{height}@{refresh:g}')
    except (ValueError, TypeError, OverflowError):
        pass
    log_path = None
    if settings.get('diagnostic_log', True):
        try:
            root = Path(str(game_settings.get('data_root') or Path.home()/'.local/share/novapsx')).expanduser()
            log_path = root/'logs/game-intro.log'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            command.extend(['--log-file=' + str(log_path), '--msg-level=all=info'])
        except OSError:
            log_path = None  # A diagnostic failure must not prevent playback.
    command += ['--', str(path)]
    # Preserve the real environment for mpv before the private SDL dummy context.
    playback_env = dict(os.environ)
    process = None
    status = 'failed'
    exit_code = None
    try:
        with skip_input(pg, identity) as skip:
            try:
                process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env=playback_env)
                deadline = time.monotonic() + 10.0
                while process.poll() is None:
                    if skip():
                        status = 'skipped'
                        break
                    if time.monotonic() >= deadline:
                        status = 'timeout'
                        break
                    try:
                        process.wait(timeout=0.02)
                    except subprocess.TimeoutExpired:
                        pass
                else:
                    exit_code = process.returncode
                    status = 'played' if exit_code == 0 else 'failed'
            except OSError:
                logging.getLogger(__name__).warning('Spielstart-Intro nicht abspielbar', exc_info=True)
            finally:
                if process is not None:
                    stop_player(process)
    except IntroCleanupError:
        raise  # Restore Nova instead of starting an emulator over a live player.
    except Exception:
        logging.getLogger(__name__).warning('Spielstart-Intro übersprungen', exc_info=True)
        status = 'failed'
    result = {'game_intro': status, 'game_intro_exit_code': exit_code}
    if log_path is not None:
        result['game_intro_log'] = str(log_path)
    return result
