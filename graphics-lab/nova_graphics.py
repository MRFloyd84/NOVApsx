#!/usr/bin/env python3
"""NOVA Graphics Lab: isolated hardware-rendered PS1 sessions using SwanStation."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import struct
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

VERSION = "0.3.0"
FRONTEND_FIX_COMMIT = "1f0e70884690d4f92e28249d290ea6e51e65e4a7"
FRONTEND_FIX_DIR = "retroarch-vulkan-fixed"
UPSTREAM_COMMIT = "b3ba8349cb284da25ee05404818bfc533711fa47"
HOME = Path.home()
DEFAULT_ROOT = HOME / ".local/share/nova-graphics-lab"
PROFILES = {
    # scale, pgxp, true-colour, texture filter, multisampling
    "remastered": (2, True, True, "BilinearBinAlpha", 1),
    "reference": (1, False, False, "Nearest", 1),
    "enhanced": (2, False, False, "Nearest", 1),
    "hd": (3, False, False, "Nearest", 1),
    "hd-plus": (4, False, False, "Nearest", 1),
    "full-hd": (5, False, False, "Nearest", 1),
    "experimental": (6, False, False, "Nearest", 1),
    "geometry": (3, True, False, "Nearest", 1),
    "color": (3, True, True, "Nearest", 1),
    "filtered": (3, True, True, "BilinearBinAlpha", 1),
    "smooth": (3, True, True, "BilinearBinAlpha", 2),
}
SCALE_ORDER = ("reference", "enhanced", "hd", "hd-plus", "full-hd", "experimental")
QUALITY_ORDER = ("geometry", "color", "filtered", "smooth")
RENDERERS = {"vulkan": ("vulkan", "Vulkan"), "gl": ("gl", "OpenGL"), "software": ("gl", "Software")}
EXTENSIONS = {".chd", ".cue", ".iso", ".img", ".bin", ".pbp", ".m3u", ".mds", ".ecm"}
SAFE_BASE_KEYS = {
    "audio_driver", "audio_device", "audio_latency", "audio_volume", "audio_sync",
    "input_driver", "input_joypad_driver", "input_autodetect_enable",
    "input_enable_hotkey", "input_enable_hotkey_btn", "input_enable_hotkey_axis",
    "input_exit_emulator", "input_exit_emulator_btn", "input_exit_emulator_axis",
    "joypad_autoconfig_dir", "input_remapping_directory", "input_rumble_gain",
}
SAFE_PLAYER_KEY = re.compile(r"input_(?:player[1-4]_[a-z0-9_]+|libretro_device_p[1-4])$")
KEY_VALUE = re.compile(r'^([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$')
CORE_FILE = "swanstation_libretro.so"


class LabError(Exception):
    pass


def default_core(root: Path) -> Path:
    return root / "cores" / CORE_FILE


def quote(value: object) -> str:
    s = str(value)
    if any(c in s for c in ('\n', '\r', '\0', '"', '\\')):
        raise LabError("Nicht unterstützte Zeichen in RetroArch-Konfigurationswert.")
    return '"' + s + '"'


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink()


def write_json(path: Path, value: object) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def write_cfg(path: Path, items: dict[str, object]) -> None:
    atomic_write(path, "".join(f"{key} = {quote(value)}\n" for key, value in items.items()))


def read_base(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    if not path.is_file():
        raise LabError(f"Basisprofil nicht gefunden: {path}")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = KEY_VALUE.fullmatch(line.strip())
        if not m:
            continue
        key, value = m.groups()
        if key not in SAFE_BASE_KEYS and not SAFE_PLAYER_KEY.fullmatch(key):
            continue
        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        quote(value)
        values[key] = value
    return values


def options(profile: str, renderer: str, *, scale: int | None = None,
            pgxp: bool | None = None, color: bool | None = None,
            texture: str | None = None, msaa: int | None = None,
            widescreen: bool = False) -> dict[str, str]:
    s, p, c, t, m = PROFILES[profile]
    s = s if scale is None else scale
    p = p if pgxp is None else pgxp
    c = c if color is None else color
    t = t if texture is None else texture
    m = m if msaa is None else msaa
    if not 1 <= s <= 16 or m not in (1, 2, 4):
        raise LabError("Auflösung oder MSAA außerhalb des erlaubten Bereichs.")
    if renderer == "software" and (s != 1 or p or c or t != "Nearest" or m != 1 or widescreen):
        raise LabError("Software-Renderer: nur nativer Referenzmodus ohne Grafik-Hacks.")
    flag = lambda v: "true" if v else "false"
    return {
        "swanstation_GPU_Renderer": RENDERERS[renderer][1],
        "swanstation_GPU_ResolutionScale": str(s),
        "swanstation_GPU_MSAA": str(m),
        "swanstation_GPU_TrueColor": flag(c),
        "swanstation_GPU_ScaledDithering": flag(s != 1),
        "swanstation_GPU_TextureFilter": t,
        "swanstation_GPU_PGXPEnable": flag(p),
        "swanstation_GPU_PGXPTextureCorrection": flag(p),
        "swanstation_GPU_PGXPCulling": "false",
        "swanstation_GPU_PGXPColorCorrection": "false",
        "swanstation_GPU_PGXPDepthBuffer": "false",
        "swanstation_GPU_PGXPVertexCache": "false",
        "swanstation_GPU_PGXPCPU": "false",
        "swanstation_GPU_DownsampleMode": "Disabled",
        "swanstation_GPU_WidescreenHack": flag(widescreen),
        "swanstation_Display_AspectRatio": "16:9" if widescreen else "4:3",
        "swanstation_GPU_ForceNTSCTimings": "false",
        "swanstation_GPU_DisableInterlacing": "false",
        "swanstation_Main_ApplyGameSettings": "true",
    }


def validate_game(game: Path) -> Path:
    game = game.expanduser().resolve()
    if not game.is_file() or game.suffix.lower() not in EXTENSIONS:
        raise LabError("Lokale PS1-Spieldatei nicht gefunden oder Dateityp nicht unterstützt.")
    if game.suffix.lower() == ".bin":
        companion = game.with_suffix(".cue")
        if companion.is_file():
            raise LabError(f"Für diese BIN die CUE-Datei wählen: {companion}")
    return game


def elf_arch(path: Path) -> int:
    try:
        with path.open("rb") as f:
            header = f.read(20)
    except OSError as exc:
        raise LabError(f"Core nicht lesbar: {path}") from exc
    if len(header) < 20 or header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        raise LabError(f"Kein gültiger ELF-Linux-Core: {path}")
    if header[4] != (2 if struct.calcsize("P") == 8 else 1):
        raise LabError("Core und Python/Linux haben unterschiedliche Bitbreiten.")
    endian = "<" if header[5] == 1 else ">"
    if struct.unpack(endian + "H", header[16:18])[0] != 3:
        raise LabError("Core ist keine ELF Shared Library.")
    return struct.unpack(endian + "H", header[18:20])[0]


def validate_core(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path.name != CORE_FILE:
        raise LabError(f"Explizit eine {CORE_FILE} angeben; keine unbekannten Cores.")
    machine = platform.machine().lower()
    expected = {"aarch64": 183, "arm64": 183, "x86_64": 62,
                "amd64": 62, "armv7l": 40, "i686": 3}.get(machine)
    actual = elf_arch(path)
    if expected is not None and actual != expected:
        raise LabError(f"Falsche Core-Architektur (ELF {actual}, Host {expected}).")
    return path


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def retroarch_path(name: str) -> str:
    found = shutil.which(name)
    if not found or not os.access(found, os.X_OK):
        raise LabError(f"RetroArch nicht ausführbar: {name}")
    return str(Path(found).resolve())


def patched_frontend(root: Path) -> tuple[str, dict]:
    directory = root.expanduser().resolve() / "frontends" / FRONTEND_FIX_DIR
    binary = directory / "retroarch"
    manifest_file = directory / "build.json"
    if not binary.is_file() or not manifest_file.is_file():
        raise LabError("Korrigiertes Vulkan-Frontend fehlt. scripts/build-frontend.sh ausführen.")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if manifest.get("upstream_commit") != FRONTEND_FIX_COMMIT:
        raise LabError("Vulkan-Frontend hat nicht den vorgesehenen Upstream-Commit.")
    if manifest.get("binary_sha256") != file_hash(binary):
        raise LabError("Prüfsumme des korrigierten Frontends stimmt nicht.")
    required = {"VULKAN", "VULKAN_DISPLAY", "KMS", "EGL", "UDEV", "ALSA"}
    if not required.issubset(set(manifest.get("configure_features", []))):
        raise LabError("Dem korrigierten Frontend fehlen vorgesehene Gerätefunktionen.")
    if not os.access(binary, os.X_OK):
        raise LabError("Korrigiertes Frontend ist nicht ausführbar.")
    return str(binary.resolve()), manifest


def select_frontend(args, renderer: str, *, fallback: bool = False) -> tuple[str, dict]:
    # OpenGL fallback and baseline keep the installed, known-good frontend.
    requested = args.frontend
    if fallback:
        requested = "system"
    if args.retroarch and requested == "patched":
        raise LabError("--retroarch und --frontend patched sind nicht kombinierbar.")
    if args.retroarch and not fallback:
        path = retroarch_path(args.retroarch)
        return path, {"selection": "custom", "path": path, "sha256": file_hash(Path(path))}
    use_patched = requested == "patched" or (requested == "auto" and renderer == "vulkan")
    if use_patched:
        path, manifest = patched_frontend(args.root)
        return path, {"selection": "patched", "path": path,
                      "sha256": manifest["binary_sha256"],
                      "upstream_commit": manifest["upstream_commit"],
                      "configure_features": manifest["configure_features"]}
    path = retroarch_path("retroarch")
    return path, {"selection": "system", "path": path, "sha256": file_hash(Path(path))}


def discover_core(root: Path, requested: Path | None) -> Path:
    if requested:
        return validate_core(requested)
    for p in (default_core(root), HOME / ".config/retroarch/cores" / CORE_FILE,
              Path("/usr/lib/libretro") / CORE_FILE,
              Path("/usr/lib/aarch64-linux-gnu/libretro") / CORE_FILE,
              Path("/usr/lib/x86_64-linux-gnu/libretro") / CORE_FILE,
              Path("/usr/local/lib/libretro") / CORE_FILE):
        if p.is_file():
            return validate_core(p)
    raise LabError("SwanStation fehlt. scripts/build-core.sh ausführen oder --core angeben.")


def game_identity(game: Path) -> str:
    # Not a disc hash: identical names on different paths are kept separate.
    return hashlib.sha256(str(game).encode()).hexdigest()[:16]


def temperature() -> float | None:
    for p in (Path("/sys/class/thermal/thermal_zone0/temp"),):
        try:
            v = float(p.read_text().strip()) / 1000
            if -20 < v < 150:
                return round(v, 2)
        except (OSError, ValueError):
            pass
    return None


def read_int(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def clocks() -> dict:
    cpu = {p.parent.name: v for p in Path("/sys/devices/system/cpu/cpufreq").glob("policy*/scaling_cur_freq")
           if (v := read_int(p)) is not None}
    # Only use a GPU load measurement when the driver actually exposes one.
    gpu = {str(p): v for p in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent")
           if (v := read_int(p)) is not None and 0 <= v <= 100}
    return {"cpu_frequency_khz": cpu, "gpu_busy_percent_by_source": gpu}


def performance_snapshot() -> dict:
    result = {"temperature_c": temperature(), **clocks(), "governors": {},
              "v3d_clock_hz": None, "throttled_hex": None, "vcgencmd_errors": []}
    for path in Path("/sys/devices/system/cpu/cpufreq").glob("policy*/scaling_governor"):
        try:
            result["governors"][path.parent.name] = path.read_text().strip()
        except OSError:
            pass
    if shutil.which("vcgencmd"):
        for args, key, pattern in [(["measure_clock", "v3d"], "v3d_clock_hz", r"frequency\(.*?\)=(\d+)"),
                                   (["get_throttled"], "throttled_hex", r"throttled=(0x[0-9a-fA-F]+)")]:
            r = probe(["vcgencmd", *args], timeout=2)
            match = re.search(pattern, r.get("output", ""))
            if r.get("exit_code") == 0 and match:
                result[key] = int(match[1]) if key.endswith("_hz") else match[1]
            else:
                result["vcgencmd_errors"].append({"command": args, **r})
    return result


def sample(pid: int) -> dict:
    result = {"elapsed_unix": time.time(), "temperature_c": temperature(),
              "cpu_seconds": None, "rss_mib": None, **clocks()}
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        result["cpu_seconds"] = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        result["rss_mib"] = int(fields[21]) * os.sysconf("SC_PAGE_SIZE") / 1048576
    except (OSError, ValueError, IndexError):
        pass
    return result


def summarize_samples(samples: list[dict]) -> dict:
    def peak(k):
        vals = [r[k] for r in samples if r[k] is not None]
        return round(max(vals), 2) if vals else None
    cpu = [s for s in samples if s["cpu_seconds"] is not None]
    avg = None
    if len(cpu) >= 2:
        elapsed = cpu[-1]["elapsed_unix"] - cpu[0]["elapsed_unix"]
        if elapsed > 0:
            avg = round(100 * (cpu[-1]["cpu_seconds"] - cpu[0]["cpu_seconds"]) / elapsed, 2)
    cpu_freq = [v for r in samples for v in r.get("cpu_frequency_khz", {}).values()]
    gpu_busy = {}
    for r in samples:
        for source, value in r.get("gpu_busy_percent_by_source", {}).items():
            gpu_busy.setdefault(source, []).append(value)
    return {"cpu_frequency_khz_observed_range": [min(cpu_freq), max(cpu_freq)] if cpu_freq else None,
            "gpu_busy_percent_by_source": {k: {"mean": round(sum(v)/len(v), 2), "peak": max(v), "samples": len(v)}
                                           for k, v in gpu_busy.items()},
            "peak_temperature_c": peak("temperature_c"), "peak_rss_mib": peak("rss_mib"),
            "average_process_cpu_percent": avg, "sample_count": len(samples)}


def log_evidence(log: Path) -> list[str]:
    # Only preserve actual relevant log lines, never turn a requested value into a measurement.
    if not log.is_file():
        return []
    out = []
    with log.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if re.search(r"vulkan|opengl|renderer|resolution scale|fps|hardware render|software render|v3d|v3dv|lavapipe|llvmpipe|swapchain|geometry|KMS|DRM|shader|slang|msaa|multisampl|audio.*(?:error|underrun)", line, re.I):
                out.append(line.strip()[:500])
                if len(out) >= 100:
                    break
    return out


def video_diagnostics(log: Path, shader_requested: str = "none") -> dict:
    """Summarize actual driver evidence, not the requested settings or nominal FPS."""
    info = {"hardware_renderer_confirmed": None, "vulkan_retry_without_sampling": False,
            "swapchain_created": False, "gpu_log_lines": [], "swapchain_errors": [],
            "nominal_fps_from_core": None, "core_geometries": [],
            "output_resolution_reported": None, "swapchain_image_count": None,
            "msaa_fallback": None, "shader_status": "not_requested" if shader_requested == "none" else "unconfirmed",
            "shader_log_lines": [], "shader_preset_seen": False}
    if not log.is_file():
        return info
    selected_hw = False
    shader_failed = False
    shader_loaded = False
    selected_sw = False
    gl_hardware = False
    vk_failed = False
    with log.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            lower = line.lower()
            if "retrying without sampled images" in lower:
                info["vulkan_retry_without_sampling"] = True
            swapchain = re.search(r"got\s+(\d+)\s+swapchain images", lower)
            if swapchain:
                info["swapchain_image_count"] = int(swapchain[1])
                info["swapchain_created"] = True
                vk_failed = False
            if re.search(r"failed to (?:create swapchain|create khr_display surface|set video mode)", lower):
                vk_failed = True
                if len(info["swapchain_errors"]) < 20:
                    info["swapchain_errors"].append(line[:500])
            selected = (re.search(r"using gpu(?:\s+(?:#|index\s*)?\d+)?\s*:", lower) or "renderer:" in lower) and ("v3d" in lower or "llvmpipe" in lower or "lavapipe" in lower)
            if selected:
                if len(info["gpu_log_lines"]) < 20 and line not in info["gpu_log_lines"]:
                    info["gpu_log_lines"].append(line[:500])
                selected_hw |= "v3d" in lower
                selected_sw |= "llvmpipe" in lower or "lavapipe" in lower
                gl_hardware |= ("renderer:" in lower and "v3d" in lower)
            resolution = re.search(r"\[Vulkan\].*?Using resolution (\d+x\d+)", line, re.I)
            if resolution:
                info["output_resolution_reported"] = resolution[1]
            msaa = re.search(r"(\d+)x MSAA is not supported, using (\d+)x instead", line, re.I)
            if msaa:
                info["msaa_fallback"] = {"requested": int(msaa[1]), "actual": int(msaa[2])}
            if re.search(r"shader|slangp|glslp", lower):
                if len(info["shader_log_lines"]) < 40:
                    info["shader_log_lines"].append(line[:500])
                if shader_requested != "none":
                    # Seeing a path in a request is not the same as loading it.
                    preset_seen = Path(shader_requested).name.lower() in lower
                    info["shader_preset_seen"] |= preset_seen
                    if re.search(r"\[error\]|failed|could not|unable to|compilation error", lower):
                        shader_failed = True
                    if preset_seen and re.search(r"successfully (?:loaded|applied)|(?:loaded|applied) successfully", lower):
                        shader_loaded = True
            geometry = re.search(r"(?:Geometry:|SET_SYSTEM_AV_INFO:)\s*(\d+x\d+).*?FPS:\s*(\d+(?:\.\d+)?)", line, re.I)
            if geometry:
                size, fps = geometry.groups()
                if len(info["core_geometries"]) < 20 and size not in info["core_geometries"]:
                    info["core_geometries"].append(size)
                info["nominal_fps_from_core"] = float(fps)
    if selected_sw and not selected_hw:
        info["hardware_renderer_confirmed"] = False
    elif selected_hw and not selected_sw and (gl_hardware or (info["swapchain_created"] and not vk_failed)):
        info["hardware_renderer_confirmed"] = True
    if shader_requested != "none":
        info["shader_status"] = ("failed" if shader_failed else
                                 "confirmed" if shader_loaded else
                                 "preset_seen_unconfirmed" if info["shader_preset_seen"] else "unconfirmed")
    # A mere selection of a physical GPU before a failing swapchain is not confirmation.
    return info


def isolated_bios(root: Path, source: Path | None) -> tuple[Path, dict]:
    """Copy only local PS1 BIOS-sized files; never share the original shader cache."""
    if source is None:
        bios = root / "bios"
        bios.mkdir(parents=True, exist_ok=True)
        return bios, {"source": None, "directory": str(bios), "copied_or_reused": []}
    source = source.expanduser().resolve()
    if not source.is_dir():
        raise LabError(f"BIOS-Verzeichnis nicht gefunden: {source}")
    bios = root / "bios-sources" / hashlib.sha256(str(source).encode()).hexdigest()[:16]
    bios.mkdir(parents=True, exist_ok=True)
    names = []
    for src in sorted(source.iterdir()):
        # PS1 BIOS is 512 KiB; accept known raw BIOS formats only, never descend into cache dirs.
        if src.suffix.lower() not in {".bin", ".rom", ".bios", ".dat"} or not src.is_file():
            continue
        if not stat.S_ISREG(src.stat().st_mode) or src.stat().st_size != 512 * 1024:
            continue
        dst = bios / src.name
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            raise LabError(f"Unsicheres BIOS-Ziel: {dst}")
        if dst.exists():
            if file_hash(dst) != file_hash(src):
                raise LabError(f"Abweichende lokale BIOS-Datei: {dst}. Nicht überschrieben.")
        else:
            tmp = dst.with_name(dst.name + "." + uuid.uuid4().hex + ".tmp")
            try:
                shutil.copyfile(src, tmp)
                os.chmod(tmp, 0o600)
                tmp.replace(dst)
            finally:
                tmp.unlink(missing_ok=True)
        names.append(src.name)
    return bios, {"source": str(source), "directory": str(bios), "copied_or_reused": names,
                  "warning": None if names else "Keine passende lokale 512-KiB-BIOS-Datei gefunden."}


def resolve_output(args, profile: str) -> str:
    return args.output or ("720p" if profile == "remastered" else "native")


def configure_run(args, game: Path, core: Path, ra: str, profile: str, renderer: str,
                  fallback: bool = False, frontend_info: dict | None = None) -> tuple[Path, list[str], dict]:
    root = args.root.expanduser().resolve()
    gid = game_identity(game)
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    session = root / "runs" / (timestamp + "-" + uuid.uuid4().hex[:8])
    session.mkdir(parents=True, mode=0o700)
    persistent = root / "games" / gid
    for p in (persistent / "saves", persistent / "states", session / "screenshots", session / "overrides", session / "remaps"):
        p.mkdir(parents=True, exist_ok=True)
    bios, bios_info = isolated_bios(root, args.bios_dir)
    output = resolve_output(args, args.profile if fallback else profile)
    opts = options(profile, renderer, **({} if fallback else {
        "scale": args.scale, "pgxp": args.pgxp, "color": args.true_color,
        "texture": args.texture, "msaa": args.msaa, "widescreen": args.widescreen}))
    opts_path = session / "core-options.cfg"
    write_cfg(opts_path, opts)
    base = read_base(args.base_config)
    cfg = {
        "audio_driver": "alsa", "audio_sync": "true",
        "input_driver": "udev", "input_joypad_driver": "udev", "input_autodetect_enable": "true",
        "input_exit_emulator": "escape", **base,
        "config_save_on_exit": "false", "auto_overrides_enable": "false",
        "auto_remaps_enable": "false", "game_specific_options": "false",
        "video_driver": RENDERERS[renderer][0], "video_fullscreen": "true",
        "video_windowed_fullscreen": "false", "video_vsync": "true",
        "video_smooth": "false", "video_scale_integer": "false",
        "video_force_aspect": "true", "aspect_ratio_index": "0",
        "video_threaded": "false", "fps_show": "true", "fps_update_interval": "60",
        "run_ahead_enabled": "false", "rewind_enable": "false",
        "savestate_auto_save": "false", "savestate_auto_load": "false",
        "sort_savefiles_enable": "false", "sort_savestates_enable": "false",
        "savefiles_in_content_dir": "false", "savestates_in_content_dir": "false",
        "savefile_directory": persistent / "saves", "savestate_directory": persistent / "states",
        "screenshot_directory": session / "screenshots", "rgui_config_directory": session / "overrides",
        "input_remapping_directory": session / "remaps",
        "system_directory": bios, "core_options_path": opts_path,
        "video_shader_enable": "false", "pause_nonactive": "false",
    }
    # Force explicit aspect ratio rather than depend on the RetroArch enum index.
    cfg["aspect_ratio_index"] = "0" if opts["swanstation_Display_AspectRatio"] == "4:3" else "1"

    if not fallback:
        if args.audio_latency is not None:
            cfg["audio_latency"] = str(args.audio_latency)
        if args.threaded_video is not None:
            cfg["video_threaded"] = "true" if args.threaded_video else "false"
        if args.swapchain_images is not None:
            if renderer != "vulkan":
                raise LabError("--swapchain-images gilt nur für Vulkan.")
            cfg["video_max_swapchain_images"] = str(args.swapchain_images)
    if output != "native":
        width, height = {"720p": (1280, 720), "1080p": (1920, 1080)}[output]
        cfg.update(video_fullscreen_x=str(width), video_fullscreen_y=str(height))
    if (args.shader or args.sharpen) and not fallback:
        shader = (args.shader.expanduser().resolve() if args.shader else
                  Path(__file__).resolve().parent / "shaders" /
                  ("nova-sharp.slangp" if renderer == "vulkan" else "nova-sharp.glslp"))

        expected = ".slangp" if renderer == "vulkan" else ".glslp"
        if not shader.is_file() or shader.suffix.lower() != expected:
            raise LabError(f"Dieser Renderer erwartet eine vorhandene {expected}-Shader-Preset-Datei.")
        cfg.update(video_shader_enable="true", video_shader=str(shader))
    cfg_path = session / "retroarch.cfg"
    write_cfg(cfg_path, cfg)
    log = session / "retroarch.log"
    command = [ra, "--config", str(cfg_path), "--verbose", "-L", str(core), str(game)]
    # Force the shader through the CLI as well as the isolated config.
    if "video_shader" in cfg:
        command.insert(1, "--set-shader=" + str(cfg["video_shader"]))
    result = {"schema": 1, "lab_version": VERSION, "profile": profile, "renderer_requested": renderer,
              "game": game.name, "game_id": gid, "core": str(core), "core_sha256": file_hash(core),
              "frontend": frontend_info or {"selection": "direct", "path": ra},
              "requested_core_options": opts, "output_mode_requested": output,
              "bios": bios_info,
              "frontend_settings_requested": {k: cfg.get(k) for k in ("video_threaded", "audio_latency", "video_max_swapchain_images", "video_vsync")},
              "shader_requested": str(cfg.get("video_shader", "none")),
              "session": session.name, "status": "prepared",
              "fallback": fallback, "started_utc": timestamp, "exit_code": None,
              "fps_measured": None, "audio_underruns_measured": None, "observation": None,
              "hardware_renderer_confirmed": None, "runtime_seconds": None,
              "config": str(cfg_path), "core_options": str(opts_path), "log": str(log)}
    write_json(session / "result.json", result)
    return session, command, result


def run_once(args, game, core, ra, profile, renderer, fallback=False, frontend_info=None):
    session, command, result = configure_run(args, game, core, ra, profile, renderer, fallback, frontend_info)
    print(f"Sitzung: {session}", flush=True)
    if args.dry_run:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0, result
    print(f"Start: {profile} / {renderer}; Ende über konfigurierten Hotkey oder Escape.", flush=True)
    result["performance_before"] = performance_snapshot()
    started = time.monotonic()
    samples = []
    process = None
    interrupted = False
    try:
        with (session / "retroarch.log").open("w", encoding="utf-8") as log, (session / "metrics.jsonl").open("w") as mf:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            while process.poll() is None:
                s = sample(process.pid)
                samples.append(s)
                mf.write(json.dumps(s) + "\n")
                mf.flush()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
            result["exit_code"] = process.returncode
    except (KeyboardInterrupt, InterruptedError):
        interrupted = True
    except OSError as exc:
        result["error"] = str(exc)
    finally:
        if process and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=8)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            result["exit_code"] = process.returncode
        result.update(summarize_samples(samples))
        result["runtime_seconds"] = round(time.monotonic() - started, 2)
        result["renderer_log_evidence"] = log_evidence(session / "retroarch.log")
        result["performance_after"] = performance_snapshot()
        result["video_diagnostics"] = video_diagnostics(session / "retroarch.log", result["shader_requested"])
        result["hardware_renderer_confirmed"] = result["video_diagnostics"]["hardware_renderer_confirmed"]
        result["status"] = "interrupted" if interrupted else ("finished" if result["exit_code"] == 0 else "failed")
        write_json(session / "result.json", result)
    print(f"Ergebnis: {session / 'result.json'}", flush=True)
    return (0 if result["status"] == "finished" else 1), result


def probe(command: list[str], timeout: int = 8) -> dict:
    try:
        p = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return {"exit_code": p.returncode, "output": (p.stdout + p.stderr)[:12000]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc)}


def doctor(args) -> int:
    report = {"version": VERSION, "platform": platform.platform(),
              "machine": platform.machine(), "bits": struct.calcsize("P") * 8,
              "temperature_c": temperature(), "drm_devices": sorted(str(p) for p in Path("/dev/dri").glob("*")),
              "vulkaninfo": probe(["vulkaninfo", "--summary"]) if shutil.which("vulkaninfo") else {"error": "nicht installiert"},
              "core": None, "retroarch": None, "patched_frontend": None}
    try:
        core = discover_core(args.root.expanduser(), args.core)
        report["core"] = {"path": str(core), "sha256": file_hash(core), "elf_machine": elf_arch(core)}
    except LabError as e:
        report["core_error"] = str(e)
    try:
        report["retroarch"] = probe([retroarch_path(args.retroarch or "retroarch"), "--version"])
    except LabError as e:
        report["retroarch_error"] = str(e)
    try:
        path, manifest = patched_frontend(args.root)
        report["patched_frontend"] = {"path": path, "manifest": manifest,
                                      "version": probe([path, "--version"]),
                                      "features": probe([path, "--features"])}
    except (LabError, OSError, ValueError) as e:
        report["patched_frontend_error"] = str(e)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["core"] and report["patched_frontend"] and report["patched_frontend"]["version"].get("exit_code") == 0 else 1


def recommendation(result: dict, observation: str) -> str:
    if observation == "good" and result.get("profile") == "remastered":
        return "720p/2x als Ausgangspunkt behalten; Shader und Performance-Optionen einzeln vergleichen."
    if observation == "good" and result.get("status") == "finished" and (result.get("runtime_seconds") or 0) >= 60:
        p = result.get("profile")
        if p in SCALE_ORDER:
            idx = SCALE_ORDER.index(p)
            if idx + 1 < len(SCALE_ORDER):
                return f"Nächster Vergleich: {SCALE_ORDER[idx + 1]} (nur Auflösung ändern); danach Einzeltests mit geometry/color/filtered."
        if p in QUALITY_ORDER:
            idx = QUALITY_ORDER.index(p)
            if idx + 1 < len(QUALITY_ORDER):
                return f"Nächster einzelner Qualitätsschritt: {QUALITY_ORDER[idx + 1]}."
        return "Aktuelles Profil als Kandidat behalten; erneut in mehreren Szenen prüfen."
    if observation == "artifacts":
        return "Letzte Änderung einzeln zurücknehmen. 4:3, PGXP aus, Nearest und MSAA aus prüfen."
    if observation == "no-display":
        return "Vulkan-Verhandlung/DRM im Log prüfen; mit reference und anderem Hardware-Renderer testen."
    if observation == "slow":
        return "Auflösung um eine Stufe reduzieren; PGXP und MSAA getrennt testen. Nicht Frameskip erzwingen."
    return "Erst einen vollständigen, stabilen Referenzlauf durchführen; keine Freigabe aus fehlenden Messdaten."


def latest_report(root: Path) -> int:
    paths = sorted((root / "runs").glob("*/result.json"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths:
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("status") in ("finished", "failed", "interrupted"):
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
    raise LabError("Noch keine abgeschlossene Lab-Sitzung gefunden.")


def record_review(args) -> int:
    path = args.result.resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or data.get("lab_version") not in ("0.1.0", "0.2.0", VERSION) or "requested_core_options" not in data:
        raise LabError("Keine kompatible Lab-Session.")
    if (args.fps_min is None) != (args.fps_max is None) or (args.fps_min is not None and
            not 0 <= args.fps_min <= args.fps_max <= 1000):
        raise LabError("FPS-Minimum und -Maximum gemeinsam und aufsteigend angeben.")
    data["observation"] = {"fps_range_reported": [args.fps_min, args.fps_max] if args.fps_min is not None else None,
                           "audio_reported": args.audio, "rating": args.observed, "notes": args.notes, "source": "manual",
                           "reported_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    data["recommendation"] = recommendation(data, args.observed)
    write_json(path, data)
    print(data["recommendation"])
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("profiles")
    sub.add_parser("report", help="Letzte tatsächliche abgeschlossene Lab-Sitzung anzeigen.")
    d = sub.add_parser("doctor")
    d.add_argument("--core", type=Path)
    d.add_argument("--retroarch")
    r = sub.add_parser("run")
    r.add_argument("game", type=Path)
    r.add_argument("--profile", choices=PROFILES, default="reference")
    r.add_argument("--renderer", choices=RENDERERS, default="vulkan")
    r.add_argument("--scale", type=int, choices=range(1, 17))
    r.add_argument("--pgxp", action=argparse.BooleanOptionalAction, default=None)
    r.add_argument("--true-color", action=argparse.BooleanOptionalAction, default=None)
    r.add_argument("--texture", choices=("Nearest", "Bilinear", "BilinearBinAlpha", "JINC2", "xBR"))
    r.add_argument("--msaa", type=int, choices=(1, 2, 4))
    r.add_argument("--widescreen", action="store_true")
    r.add_argument("--core", type=Path)
    r.add_argument("--retroarch", help="Expliziter Frontend-Pfad für Lab-CLI (nicht Pi-TV-Skript).")
    r.add_argument("--frontend", choices=("auto", "system", "patched"), default="auto",
                   help="Auto: korrigiertes Vulkan-Frontend für Vulkan, vorhandenes RetroArch für GL.")
    r.add_argument("--base-config", type=Path)
    r.add_argument("--bios-dir", type=Path)
    shader_group = r.add_mutually_exclusive_group()
    shader_group.add_argument("--shader", type=Path)
    shader_group.add_argument("--sharpen", action="store_true", help="Experimenteller originaler Lab-Schärfefilter.")
    r.add_argument("--output", choices=("native", "720p", "1080p"), default=None)
    r.add_argument("--audio-latency", type=int, choices=range(16, 257), metavar="16..256")
    r.add_argument("--threaded-video", action=argparse.BooleanOptionalAction, default=None)
    r.add_argument("--swapchain-images", type=int, choices=(2, 3))
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--fallback", action="store_true", help="Bei frühem Startfehler einmal GL/Referenz versuchen.")
    v = sub.add_parser("review")
    v.add_argument("result", type=Path)
    v.add_argument("--observed", choices=("good", "slow", "artifacts", "no-display"), required=True)
    v.add_argument("--notes", default="")
    v.add_argument("--fps-min", type=float)
    v.add_argument("--fps-max", type=float)
    v.add_argument("--audio", choices=("clean", "dropouts", "unknown"), default="unknown")
    sub.add_parser("performance", help="Lesbare System-, Takt- und Throttling-Daten.")
    compare = sub.add_parser("compare", help="Kompakte Übersicht vergangener tatsächlicher Läufe.")
    compare.add_argument("--limit", type=int, default=10, choices=range(1, 101), metavar="1..100")
    register = sub.add_parser("register", help="Lokalen Spielpfad unter einem Kurznamen merken.")
    register.add_argument("alias")
    register.add_argument("game", type=Path)
    resolve = sub.add_parser("resolve", help="Gespeicherten lokalen Spielpfad ausgeben.")
    resolve.add_argument("alias")
    return parser.parse_args(argv)


def alias_file(root: Path, alias: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", alias):
        raise LabError("Kurzname: 1–48 Buchstaben/Ziffern, Bindestrich oder Unterstrich.")
    return root / "aliases" / (alias.lower() + ".json")


def compare_runs(root: Path, limit: int) -> list[dict]:
    rows = []
    for path in sorted((root / "runs").glob("*/result.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("status") not in ("finished", "failed", "interrupted"):
                continue
            opts = data.get("requested_core_options", {})
            diag = data.get("video_diagnostics", {})
            obs = data.get("observation") or {}
            rows.append({"session": data.get("session"), "game": data.get("game"),
                         "profile": data.get("profile"), "renderer": data.get("renderer_requested"),
                         "scale_requested": opts.get("swanstation_GPU_ResolutionScale"),
                         "output_requested": data.get("output_mode_requested"),
                         "output_reported": diag.get("output_resolution_reported"),
                         "hardware_confirmed": diag.get("hardware_renderer_confirmed"),
                         "shader": diag.get("shader_status"), "msaa_fallback": diag.get("msaa_fallback"),
                         "fps_reported_by_user": obs.get("fps_range_reported"),
                         "audio_reported_by_user": obs.get("audio_reported"),
                         "status": data.get("status"), "cpu_percent": data.get("average_process_cpu_percent"),
                         "peak_temperature_c": data.get("peak_temperature_c"),
                         "runtime_seconds": data.get("runtime_seconds")})
        except (OSError, ValueError, TypeError):
            continue
        if len(rows) >= limit:
            break
    return rows


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        if args.action == "profiles":
            print(json.dumps({p: options(p, "vulkan") for p in PROFILES}, indent=2))
            return 0
        if args.action == "report":
            return latest_report(args.root.expanduser())
        if args.action == "doctor":
            return doctor(args)
        if args.action == "performance":
            print(json.dumps(performance_snapshot(), ensure_ascii=False, indent=2))
            return 0
        if args.action == "compare":
            print(json.dumps(compare_runs(args.root.expanduser(), args.limit), ensure_ascii=False, indent=2))
            return 0
        if args.action == "register":
            path = alias_file(args.root.expanduser(), args.alias)
            game = validate_game(args.game)
            if path.exists() and json.loads(path.read_text())["game"] != str(game):
                raise LabError("Kurzname ist bereits einem anderen Spiel zugeordnet.")
            write_json(path, {"game": str(game)})
            print(f"Gespeichert: {args.alias} → {game}")
            return 0
        if args.action == "resolve":
            path = alias_file(args.root.expanduser(), args.alias)
            if not path.is_file():
                raise LabError("Kurzname fehlt. Zuerst register ausführen.")
            print(str(validate_game(Path(json.loads(path.read_text())["game"]))))
            return 0
        if args.action == "review":
            return record_review(args)
        game = validate_game(args.game)
        core = discover_core(args.root.expanduser(), args.core)
        ra, frontend_info = select_frontend(args, args.renderer)
        code, result = run_once(args, game, core, ra, args.profile, args.renderer, frontend_info=frontend_info)
        if (code and args.fallback and not args.dry_run and result["status"] == "failed"
                and result["runtime_seconds"] < 90 and args.renderer == "vulkan"):
            print("Früher Startfehler; explizit erlaubter GL-Referenzversuch.", flush=True)
            ra_gl, gl_info = select_frontend(args, "gl", fallback=True)
            code, _ = run_once(args, game, core, ra_gl, "reference", "gl", True, gl_info)
        return code
    except (LabError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"NOVA Graphics Lab: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # A service stop must also terminate the detached RetroArch process group.
    def _stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _stop)
    raise SystemExit(main())
