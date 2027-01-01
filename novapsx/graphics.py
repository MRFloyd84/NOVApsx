# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in per-game NOVA Graphics Lab runtime; ordinary launch stays untouched."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import struct
from pathlib import Path
from typing import Mapping

from .storage import atomic_write

FRONTEND_COMMIT = "1f0e70884690d4f92e28249d290ea6e51e65e4a7"
CORE_COMMIT = "b3ba8349cb284da25ee05404818bfc533711fa47"
REQUIRED_FEATURES = {"VULKAN", "VULKAN_DISPLAY", "KMS", "EGL", "UDEV", "ALSA", "SLANG"}

# Master switch defaults to off for every existing/new game. The remaining
# defaults match the tested 1080p configuration, and are stored independently.
FIELDS = (
    ("nova_graphics_enabled", "NOVA GRAPHICS", (False, True), False),
    ("nova_graphics_output", "NOVA HDMI-AUSGABE", ("720p", "1080p"), "1080p"),
    ("nova_graphics_scale", "NOVA INTERNE AUFLÖSUNG", ("1x", "2x"), "2x"),
    ("nova_graphics_pgxp", "NOVA PGXP-GEOMETRIE", (False, True), True),
    ("nova_graphics_true_color", "NOVA TRUE COLOR", (False, True), True),
    ("nova_graphics_filter", "NOVA TEXTURFILTER", ("Nearest", "BilinearBinAlpha"), "BilinearBinAlpha"),
    ("nova_graphics_sharpen", "NOVA SCHÄRFEFILTER", (False, True), True),
)
DEFAULTS = {key: default for key, _label, _choices, default in FIELDS}
KEYS = tuple(DEFAULTS)
OUTPUTS = {"720p": (1280, 720), "1080p": (1920, 1080)}


class GraphicsError(RuntimeError):
    pass


def enabled(settings: Mapping[str, object]) -> bool:
    return settings.get("nova_graphics_enabled", False) is True


def values(settings: Mapping[str, object]) -> dict[str, object]:
    result = {}
    for key, _label, choices, default in FIELDS:
        value = settings.get(key, default)
        # bool is an int in Python; require an exact type to avoid confusing it
        # with old or corrupt numeric preferences.
        result[key] = value if any(type(value) is type(c) and value == c for c in choices) else default
    return result


def launch_settings(settings: Mapping[str, object]) -> dict[str, object]:
    result = dict(settings)
    if not enabled(settings):
        return result
    result.update(values(settings))
    width, height = OUTPUTS[result["nova_graphics_output"]]
    result.update(backend="retroarch", core="swanstation_libretro.so",
                  output_width=width, output_height=height,
                  internal_resolution=result["nova_graphics_scale"],
                  widescreen=False, video_smooth=False, video_vsync=True,
                  video_scale_integer=False, low_latency=False, runahead_frames=0,
                  frameskip=0, shader="nova-sharp" if result["nova_graphics_sharpen"] else "none",
                  quick_save_enabled=False)
    return result


def lab_root(home: Path) -> Path:
    return home / ".local/share/nova-graphics-lab"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _elf_core(path: Path) -> bool:
    with path.open("rb") as stream:
        header = stream.read(20)
    if len(header) != 20 or header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        return False
    if header[4] != (2 if struct.calcsize("P") == 8 else 1):
        return False
    fmt = "<HH" if header[5] == 1 else ">HH"
    kind, machine = struct.unpack(fmt, header[16:20])
    expected = {"aarch64": 183, "arm64": 183, "armv7l": 40, "armv8l": 40,
                "x86_64": 62, "amd64": 62, "i686": 3}.get(platform.machine().lower())
    return kind == 3 and expected is not None and machine == expected


def verify_core(root: Path) -> Path:
    cores = root / "cores"
    core = cores / "swanstation_libretro.so"
    try:
        if not core.is_file():
            raise GraphicsError("NOVA Graphics: SwanStation fehlt. Grafik-Manager öffnen.")
        if (cores / "upstream-commit.txt").read_text().strip() != CORE_COMMIT:
            raise GraphicsError("NOVA Graphics: SwanStation-Build hat einen anderen Source-Commit.")
        core_hash = (cores / "sha256.txt").read_text().split()[0]
        if not re.fullmatch(r"[a-f0-9]{64}", core_hash) or core_hash != digest(core) or not _elf_core(core):
            raise GraphicsError("NOVA Graphics: SwanStation-Prüfung fehlgeschlagen.")
    except (OSError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise GraphicsError("NOVA Graphics: SwanStation-Prüfdaten fehlen/ungültig.") from exc
    return core


def verify_frontend(root: Path) -> Path:
    frontend_dir = root / "frontends/retroarch-vulkan-fixed"
    frontend = frontend_dir / "retroarch"
    try:
        if not frontend.is_file() or not os.access(frontend, os.X_OK):
            raise GraphicsError("NOVA Graphics: Vulkan-Frontend fehlt. Grafik-Manager öffnen.")
        manifest = json.loads((frontend_dir / "build.json").read_text())
        if (manifest.get("schema") != 1 or manifest.get("upstream_commit") != FRONTEND_COMMIT
                or not REQUIRED_FEATURES <= set(manifest.get("configure_features", []))
                or manifest.get("binary_sha256") != digest(frontend)):
            raise GraphicsError("NOVA Graphics: korrigiertes Vulkan-Frontend konnte nicht verifiziert werden.")
    except (OSError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise GraphicsError("NOVA Graphics: Frontend-Prüfdaten fehlen/ungültig.") from exc
    return frontend


def resolve_runtime(home: Path) -> tuple[Path, Path]:
    """Reuse the actual Lab install; never select the stock Vulkan frontend."""
    root = lab_root(home)
    return verify_frontend(root), verify_core(root)


def core_options(settings: Mapping[str, object]) -> dict[str, str]:
    v = values(settings)
    boolean = lambda flag: "true" if flag else "false"
    scale = "2" if v["nova_graphics_scale"] == "2x" else "1"
    pgxp = boolean(v["nova_graphics_pgxp"])
    return {
        "swanstation_GPU_Renderer": "Vulkan",
        "swanstation_GPU_ResolutionScale": scale,
        "swanstation_GPU_MSAA": "1",
        "swanstation_GPU_TrueColor": boolean(v["nova_graphics_true_color"]),
        "swanstation_GPU_ScaledDithering": boolean(scale != "1"),
        "swanstation_GPU_TextureFilter": str(v["nova_graphics_filter"]),
        "swanstation_GPU_PGXPEnable": pgxp,
        "swanstation_GPU_PGXPTextureCorrection": pgxp,
        "swanstation_GPU_PGXPCulling": "false",
        "swanstation_GPU_PGXPColorCorrection": "false",
        "swanstation_GPU_PGXPDepthBuffer": "false",
        "swanstation_GPU_PGXPVertexCache": "false",
        "swanstation_GPU_PGXPCPU": "false",
        "swanstation_GPU_DownsampleMode": "Disabled",
        "swanstation_GPU_WidescreenHack": "false",
        "swanstation_Display_AspectRatio": "4:3",
        "swanstation_GPU_ForceNTSCTimings": "false",
        "swanstation_GPU_DisableInterlacing": "false",
        "swanstation_Main_ApplyGameSettings": "true",
        # Verified options of the pinned SwanStation core. Libretro SRAM is
        # kept per-game in the Nova Graphics save directory; no shared cards.
        "swanstation_MemoryCards_Card1Type": "Libretro",
        "swanstation_MemoryCards_Card2Type": "None",
        "swanstation_MemoryCards_UsePlaylistTitle": "true",
        "swanstation_ControllerPorts_MultitapMode": {
            "port 1 only": "Port1Only", "port 2 only": "Port2Only",
            "both": "BothPorts",
        }.get(str(settings.get("multitap", "disabled")), "Disabled"),
    }


# These original Lab sources are embedded to keep the OTA archive source-only
# while avoiding any dependency on the old /opt Lab code installation.
SHARP_SOURCE = '#version 450\n// NOVA Graphics Lab. Bounded five-tap detail filter; optional post-process.\n#pragma name NovaSharp\n#pragma format R8G8B8A8_UNORM\nlayout(set = 0, binding = 0, std140) uniform UBO {\n    mat4 MVP;\n    vec4 SourceSize;\n};\n#pragma stage vertex\nlayout(location = 0) in vec4 Position;\nlayout(location = 1) in vec2 TexCoord;\nlayout(location = 0) out vec2 uv;\nvoid main() {\n    gl_Position = MVP * Position;\n    uv = TexCoord;\n}\n#pragma stage fragment\nlayout(location = 0) in vec2 uv;\nlayout(location = 0) out vec4 FragColor;\nlayout(set = 0, binding = 1) uniform sampler2D Source;\nvoid main() {\n    vec2 d = SourceSize.zw;\n    vec4 center = texture(Source, uv);\n    vec3 n = texture(Source, uv + vec2(0.0, d.y)).rgb;\n    vec3 s = texture(Source, uv - vec2(0.0, d.y)).rgb;\n    vec3 e = texture(Source, uv + vec2(d.x, 0.0)).rgb;\n    vec3 w = texture(Source, uv - vec2(d.x, 0.0)).rgb;\n    vec3 lo = min(center.rgb, min(min(n, s), min(e, w)));\n    vec3 hi = max(center.rgb, max(max(n, s), max(e, w)));\n    vec3 detail = center.rgb - (n+s+e+w)*0.25;\n    // Avoid overshooting the local sample range and attenuate hard edges.\n    float range = max(max(hi.r-lo.r, hi.g-lo.g), hi.b-lo.b);\n    float gain = 0.32 * (1.0 - smoothstep(0.18, 0.65, range));\n    vec3 sharpened = clamp(center.rgb + gain * detail, lo, hi);\n    FragColor = vec4(sharpened, center.a);\n}\n'
SHARP_PRESET = 'shaders = "1"\nshader0 = "nova-sharp.slang"\nfilter_linear0 = "false"\nwrap_mode0 = "clamp_to_edge"\nscale_type0 = "source"\nscale0 = "1.0"\n'


def stage_shader(home: Path) -> Path:
    target = home / ".config/novapsx/nova-graphics-shaders"
    target.mkdir(parents=True, exist_ok=True)
    for name, content in (("nova-sharp.slang", SHARP_SOURCE), ("nova-sharp.slangp", SHARP_PRESET)):
        path = target / name
        payload = content.encode()
        if path.is_file() and not path.is_symlink() and path.read_bytes() == payload:
            continue
        atomic_write(path, payload)
    return target / "nova-sharp.slangp"


def isolated_bios(home: Path, source: Path) -> Path:
    """Reuse the Lab's cache namespace; never write to the source directory."""
    source = source.resolve()
    target = lab_root(home) / "bios-sources" / hashlib.sha256(str(source).encode()).hexdigest()[:16]
    target.mkdir(parents=True, exist_ok=True)
    found = False
    try:
        for path in sorted(source.iterdir()):
            if path.suffix.casefold() not in {".bin", ".rom", ".bios", ".dat"} or not path.is_file() or path.stat().st_size != 512 * 1024:
                continue
            copied = target / path.name
            if copied.is_symlink() or (copied.exists() and (not copied.is_file() or digest(copied) != digest(path))):
                raise GraphicsError("NOVA Graphics: abweichende BIOS-Kopie; nicht überschrieben.")
            if not copied.exists():
                atomic_write(copied, path.read_bytes())
            found = True
    except OSError as exc:
        raise GraphicsError("NOVA Graphics: lokales BIOS konnte nicht gelesen/kopiert werden.") from exc
    if not found:
        raise GraphicsError("NOVA Graphics benötigt ein lokales PS1-BIOS. Originale BIOS-Datei hinzufügen oder Grafikmodus ausschalten.")
    return target


def save_identity(game_path: Path) -> str:
    # Separate from normal PCSX-ReARMed saves, and from other games with the
    # same filename on a different physical path.
    return hashlib.sha256(str(game_path.resolve()).encode()).hexdigest()[:16]


def runtime_overrides(settings: Mapping[str, object], data_root: Path, home: Path) -> dict[str, str]:
    """Every setting here is launch-only; preserve all existing save/config files."""
    identity = settings.get("_nova_graphics_game_id")
    if not isinstance(identity, str) or not re.fullmatch(r"[a-f0-9]{16}", identity):
        raise GraphicsError("NOVA Graphics: Spielidentität fehlt.")
    cfg = {
        "video_driver": "vulkan", "video_windowed_fullscreen": "false", "video_fullscreen": "true",
        "video_vsync": "true", "video_smooth": "false", "video_threaded": "false",
        "video_scale_integer": "false", "video_force_aspect": "true", "aspect_ratio_index": "0",
        "auto_overrides_enable": "false", "auto_remaps_enable": "false",
        "game_specific_options": "false", "run_ahead_enabled": "false", "rewind_enable": "false",
        "savestate_auto_save": "false", "savestate_auto_load": "false",
        "sort_savefiles_enable": "false", "sort_savestates_enable": "false",
        "sort_savefiles_by_content_enable": "false", "sort_savestates_by_content_enable": "false",
        "savefiles_in_content_dir": "false", "savestates_in_content_dir": "false",
    }
    # Keep save locations discoverable by the regular NovaPSX memory/backup UI.
    for key, folder in (("savefile_directory", "saves"), ("savestate_directory", "states")):
        path = data_root / folder / "NOVA-Graphics" / identity
        path.mkdir(parents=True, exist_ok=True)
        cfg[key] = str(path)
    cfg["system_directory"] = str(isolated_bios(home, data_root / "bios"))
    if values(settings)["nova_graphics_sharpen"]:
        cfg["video_shader"] = str(stage_shader(home))
        cfg["video_shader_enable"] = "true"
    else:
        cfg["video_shader_enable"] = "false"
    return cfg


def log_diagnostics(path: Path) -> dict[str, object]:
    """Distinguish shader compilation and GPU selection from measured FPS."""
    result = {"nova_graphics_v3d": None, "nova_graphics_output_reported": None,
              "nova_graphics_shader_compiled": None}
    try:
        # Logs can grow large during longer sessions; inspect startup evidence.
        with path.open(encoding="utf-8", errors="replace") as stream:
            for i, line in enumerate(stream):
                if i >= 20000:
                    break
                if re.search(r'Using GPU(?:\s+(?:#|index\s*)?\d+)?\s*:', line, re.I):
                    result["nova_graphics_v3d"] = "v3d" in line.casefold()
                match = re.search(r'\[Vulkan\].*?Using resolution (\d+x\d+)', line, re.I)
                if match:
                    result["nova_graphics_output_reported"] = match[1]
                if re.search(r'\[Slang\].*Compiled .*nova-sharp\.slang', line, re.I):
                    result["nova_graphics_shader_compiled"] = True
                elif "nova-sharp" in line.casefold() and re.search(r"\[ERROR\]|failed", line, re.I):
                    result["nova_graphics_shader_compiled"] = False
    except OSError:
        pass
    return result
