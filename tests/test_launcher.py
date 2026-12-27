# SPDX-License-Identifier: GPL-3.0-only
import subprocess
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from bios_fixture import with_synthetic_bios, PAYLOAD

from novapsx.launcher import (
    EmulatorSpec,
    _open_emulator_pidfd,
    _wait_for_emulator,
    _read_process_sample,
    LaunchError,
    build_command,
    build_launch_command,
    configure_duckstation_hotkeys,
    configure_duckstation_profile,
    detect_emulator,
    launch_game,
    prepare_duckstation_runtime,
    prepare_runtime_config,
    ps1_emulator_warnings,
    retroarch_playstation_bindings,
    retroarch_autoconfig_profile,
    retroarch_udev_layout,
)


class LauncherTests(unittest.TestCase):
    def test_8bitdo_receiver_uses_observed_udev_buttons_and_analog_triggers(self):
        layout = {
            "enabled": True,
            "device_name": "8BitDo Ultimate Wireless / Pro 2 Wired Controller",
            "player_index": 2,
            "cross_button": 2,
            "circle_button": 3,
            "square_button": 0,
            "triangle_button": 1,
            "l1_button": 4,
            "r1_button": 5,
            "l2_button": 6,
            "r2_button": 7,
            "select_button": 8,
            "start_button": 9,
            "dpad_hat": 0,
            "right_x_axis": 2,
            "right_y_axis": 3,
        }
        original = dict(layout)
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            cfg = prepare_runtime_config(
                {"playstation_layout": layout,
                 "exit_hotkey": {"enable_button": 8, "exit_button": 9}},
                home=home,
            ).read_text(encoding="utf-8")
            device = (home / ".config" / "retroarch" / "autoconfig" / "udev"
                      / "8BitDo Ultimate Wireless _ Pro 2 Wired Controller.cfg").read_text(
                          encoding="utf-8"
                      )
        self.assertEqual(layout, original)
        for key, value in (
            ("input_player1_joypad_index", "2"),
            ("input_player1_b_btn", "0"),
            ("input_player1_a_btn", "1"),
            ("input_player1_y_btn", "2"),
            ("input_player1_x_btn", "3"),
            ("input_player1_l_btn", "4"),
            ("input_player1_r_btn", "5"),
            ("input_player1_select_btn", "6"),
            ("input_player1_start_btn", "7"),
            ("input_player1_l2_axis", "+2"),
            ("input_player1_r2_axis", "+5"),
            ("input_player1_l3_btn", "9"),
            ("input_player1_r3_btn", "10"),
            ("input_player1_l_x_plus_axis", "+0"),
            ("input_player1_l_y_plus_axis", "+1"),
            ("input_player1_r_x_plus_axis", "+3"),
            ("input_player1_r_y_plus_axis", "+4"),
            ("input_enable_hotkey_btn", "6"),
            ("input_exit_emulator_btn", "7"),
        ):
            self.assertIn(f'{key} = "{value}"', cfg)
        self.assertNotIn('input_player1_l2_btn = "6"', cfg)
        self.assertNotIn('input_player1_r2_btn = "7"', cfg)
        self.assertIn('input_select_btn = "6"', device)
        self.assertIn('input_start_btn = "7"', device)
        self.assertIn('input_b_btn = "0"', device)
        self.assertIn('input_y_btn = "2"', device)
        self.assertIn('input_l2_axis = "+2"', device)
        self.assertIn('input_r2_axis = "+5"', device)
        self.assertIn('input_right_btn = "h0right"', device)
        self.assertIn('input_up_btn = "h0up"', device)
        self.assertNotIn('input_right_axis = "+6"', device)
        self.assertIn('input_enable_hotkey_btn = "6"', device)

    def test_8bitdo_translation_does_not_change_other_controllers_or_drivers(self):
        base = {
            "device_name": "8BitDo Ultimate Wireless / Pro 2 Wired Controller",
            "l2_button": 6, "r2_button": 7,
            "select_button": 8, "start_button": 9,
        }
        self.assertEqual(retroarch_udev_layout(base, "sdl2"), base)
        self.assertEqual(retroarch_udev_layout({**base, "device_name": "Twin USB Joystick"}, "udev"),
                         {**base, "device_name": "Twin USB Joystick"})

    def test_8bitdo_mapping_applies_after_wizard_captures_analog_triggers(self):
        layout = {
            "enabled": True,
            "device_name": "8BitDo Ultimate Wireless / Pro 2 Wired Controller",
            "cross_button": 2, "square_button": 0,
            "select_button": 8, "start_button": 9,
            "l2_axis": "-4", "r2_axis": "-5",
            "dpad_x_axis": 6, "dpad_y_axis": 7,
        }
        original = dict(layout)
        with tempfile.TemporaryDirectory() as raw:
            content = prepare_runtime_config({
                "playstation_layout": layout,
                "exit_hotkey": {"enable_button": 8, "exit_button": 9},
            }, home=Path(raw)).read_text(encoding="utf-8")
        self.assertEqual(layout, original)
        self.assertIn('input_player1_b_btn = "0"', content)
        self.assertIn('input_player1_y_btn = "2"', content)
        self.assertIn('input_player1_l2_axis = "+2"', content)
        self.assertIn('input_player1_r2_axis = "+5"', content)
        self.assertIn('input_enable_hotkey_btn = "6"', content)
        self.assertIn('input_exit_emulator_btn = "7"', content)
        self.assertNotIn('input_player1_right_axis = "+6"', content)

    def test_adapter_analog_triggers_map_to_retroarch_and_autoconfig(self):
        layout = {"enabled": True, "device_name": "8BitDo Adapter", "player_index": 0,
                  "l2_axis": "+4", "r2_axis": "+5", "dpad_x_axis": 6, "dpad_y_axis": 7}
        game = retroarch_playstation_bindings(layout)
        device = retroarch_autoconfig_profile(layout, "udev", {})
        self.assertIn('input_player1_l2_axis = "+4"', game)
        self.assertIn('input_player1_r2_axis = "+5"', game)
        self.assertIn('input_l2_axis = "+4"', device)
        self.assertIn('input_r2_axis = "+5"', device)
        self.assertIn('input_left_axis = "-6"', device)
        self.assertFalse(any("input_l2_btn" in line for line in game + device))

    def test_pcsx_memory_card_limits_are_reported(self):
        warnings = ps1_emulator_warnings(
            {"memory_card_1": "shared", "memory_card_2": "per_game"},
            "retroarch",
        )
        self.assertEqual(len(warnings), 2)
        self.assertIn("Memory Card 1", warnings[0])
        self.assertIn("Memory Card 2", warnings[1])

    def test_game_placeholder_is_replaced_without_shell_parsing(self):
        game = Path("/media/PS1 GAMES/Tekken 2.chd")
        command = build_command(["emulator", "--disc", "{game}"], game)
        self.assertEqual(command, ["emulator", "--disc", str(game)])

    def test_empty_emulator_command_stays_disabled(self):
        with self.assertRaises(LaunchError):
            build_command([], Path("game.chd"))

    def test_missing_placeholder_is_rejected(self):
        with self.assertRaises(LaunchError):
            build_command(["emulator", "game.chd"], Path("other.chd"))

    def test_detects_arch_beetle_core(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            core_dir = home / ".config" / "retroarch" / "cores"
            core_dir.mkdir(parents=True)
            core = core_dir / "mednafen_psx_libretro.so"
            core.touch()
            emulator = detect_emulator(
                {"frontend": "auto", "core": "auto"},
                which=lambda name: "/usr/bin/retroarch" if name == "retroarch" else None,
                home=home,
                machine="x86_64",
            )
        self.assertEqual(emulator.core_path, core)
        self.assertEqual(emulator.description, "Beetle PSX")

    def test_desktop_prefers_duckstation_appimage(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            appimage = home / ".local" / "bin" / "DuckStation-x64.AppImage"
            appimage.parent.mkdir(parents=True)
            appimage.touch(mode=0o755)
            appimage.chmod(0o755)
            emulator = detect_emulator(
                {"backend": "auto", "frontend": "auto", "core": "auto"},
                which=lambda _name: None,
                home=home,
                machine="x86_64",
            )
        self.assertEqual(emulator.name, "duckstation")
        self.assertEqual(emulator.frontend, str(appimage))
        self.assertEqual(emulator.description, "DuckStation")

    def test_explicit_retroarch_ignores_duckstation(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            appimage = home / ".local" / "bin" / "DuckStation-x64.AppImage"
            appimage.parent.mkdir(parents=True)
            appimage.touch(mode=0o755)
            appimage.chmod(0o755)
            core_dir = home / ".config" / "retroarch" / "cores"
            core_dir.mkdir(parents=True)
            core = core_dir / "mednafen_psx_libretro.so"
            core.touch()
            emulator = detect_emulator(
                {"backend": "retroarch", "frontend": "auto", "core": "auto"},
                which=lambda name: "/usr/bin/retroarch" if name == "retroarch" else None,
                home=home,
                machine="x86_64",
            )
        self.assertEqual(emulator.name, "retroarch")
        self.assertEqual(emulator.core_path, core)

    def test_arm_prefers_pcsx_rearmed(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            core_dir = home / ".config" / "retroarch" / "cores"
            core_dir.mkdir(parents=True)
            pcsx = core_dir / "pcsx_rearmed_libretro.so"
            beetle = core_dir / "mednafen_psx_libretro.so"
            pcsx.touch()
            beetle.touch()
            emulator = detect_emulator(
                {"frontend": "retroarch", "core": "auto"},
                which=lambda name: "/usr/bin/retroarch",
                home=home,
                machine="aarch64",
            )
        self.assertEqual(emulator.core_path, pcsx)

    def test_retroarch_command_is_an_argument_list(self):
        emulator = EmulatorSpec("retroarch", "/usr/bin/retroarch", Path("/core/psx.so"))
        game = Path("/games/Metal Gear Solid.chd")
        command = build_launch_command(emulator, game, Path("/config/novapsx.cfg"))
        self.assertEqual(command[-1], str(game))
        self.assertEqual(command[1:5], ["--config", "/config/novapsx.cfg", "-L", "/core/psx.so"])
        self.assertNotIn("--verbose", command)

    def test_retroarch_diagnostic_log_explicitly_enables_verbose_output(self):
        emulator = EmulatorSpec("retroarch", "/usr/bin/retroarch", Path("/core/psx.so"))
        command = build_launch_command(
            emulator,
            Path("/games/Tekken 2.chd"),
            Path("/config/novapsx.cfg"),
            log_path=Path("/tmp/novapsx-test.log"),
        )

        self.assertIn("--verbose", command)
        self.assertIn("--log-file", command)

    def test_duckstation_command_uses_fastboot_and_end_of_options(self):
        emulator = EmulatorSpec("duckstation", "/opt/DuckStation-x64.AppImage", None)
        game = Path("/games/Hugo (Germany).chd")
        command = build_launch_command(emulator, game)
        self.assertEqual(
            command,
            [
                "/opt/DuckStation-x64.AppImage",
                "-batch",
                "-nogui",
                "-fullscreen",
                "-fastboot",
                "--",
                str(game),
            ],
        )

    def test_duckstation_boot_animation_can_be_restored(self):
        emulator = EmulatorSpec("duckstation", "/opt/DuckStation-x64.AppImage", None)
        command = build_launch_command(
            emulator,
            Path("/games/Tekken 2.chd"),
            skip_emulator_boot=False,
        )
        self.assertNotIn("-fastboot", command)

    def test_duckstation_hotkeys_replace_only_novapsx_bindings(self):
        with tempfile.TemporaryDirectory() as raw:
            settings = Path(raw) / "settings.ini"
            settings.write_text(
                "[Main]\nLanguage = de\n\n[Hotkeys]\n"
                "OpenPauseMenu = Keyboard/Escape\n"
                "PowerOff = Keyboard/Q\n"
                "Screenshot = Keyboard/F10\n\n[Display]\nVSync = true\n",
                encoding="utf-8",
            )
            configure_duckstation_hotkeys(settings)
            content = settings.read_text(encoding="utf-8")

        self.assertIn("OpenPauseMenu =\n", content)
        self.assertIn("PowerOff = Keyboard/Escape\n", content)
        self.assertIn("Screenshot = Keyboard/F10\n", content)
        self.assertIn("[Display]\nVSync = true\n", content)
        self.assertNotIn("PowerOff = Keyboard/Q", content)

    def test_duckstation_hotkeys_add_missing_section(self):
        with tempfile.TemporaryDirectory() as raw:
            settings = Path(raw) / "settings.ini"
            settings.write_text("[Main]\nLanguage = de\n", encoding="utf-8")
            configure_duckstation_hotkeys(settings)
            content = settings.read_text(encoding="utf-8")

        self.assertIn("[Main]\nLanguage = de\n", content)
        self.assertIn("[Hotkeys]\nOpenPauseMenu =\nPowerOff = Keyboard/Escape\n", content)

    @with_synthetic_bios
    def test_runtime_config_creates_private_save_and_bios_paths(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            target = prepare_runtime_config({}, home=home)
            content = target.read_text(encoding="utf-8")
            self.assertIn(str(home / ".local" / "share" / "novapsx" / "bios"), content)
            core_options = home / ".config" / "novapsx" / "core-options-generated.cfg"
            self.assertIn(str(core_options), content)
            core_content = core_options.read_text(encoding="utf-8")
            self.assertIn('pcsx_rearmed_show_bios_bootlogo = "disabled"', core_content)
            self.assertIn('pcsx_rearmed_frameskip_type = "disabled"', core_content)
            self.assertIn('audio_driver = "alsa"', content)
            self.assertIn('audio_device = "plughw:0,0"', content)
            self.assertIn('input_driver = "udev"', content)
            self.assertIn('input_joypad_driver = "udev"', content)
            self.assertIn('input_autodetect_enable = "true"', content)
            self.assertTrue((home / ".local" / "share" / "novapsx" / "saves").is_dir())
            self.assertEqual((home / ".local" / "share" / "novapsx" / "bios" / "scph1001.bin").read_bytes(), PAYLOAD)

    def test_runtime_config_applies_video_and_latency_options(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {
                    "video_smooth": True,
                    "video_vsync": False,
                    "video_scale_integer": True,
                    "low_latency": True,
                },
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn('video_smooth = "true"', content)
        self.assertIn('video_vsync = "false"', content)
        self.assertIn('video_scale_integer = "true"', content)
        self.assertIn('input_poll_type_behavior = "2"', content)

    def test_runtime_config_applies_per_game_performance_profile(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {
                    "runahead_frames": 1,
                    "frameskip": 2,
                    "widescreen": True,
                    "internal_resolution": "2x",
                    "game_volume": 50,
                },
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")
            options = (Path(raw) / ".config" / "novapsx" / "core-options-generated.cfg").read_text()

        self.assertIn('run_ahead_enabled = "true"', content)
        self.assertIn('run_ahead_frames = "1"', content)
        self.assertIn('audio_volume = "-6.02"', content)
        self.assertIn('pcsx_rearmed_frameskip_interval = "2"', options)
        self.assertIn('pcsx_rearmed_widescreen_hack = "enabled"', options)
        self.assertIn('pcsx_rearmed_neon_enhancement_enable = "enabled"', options)

    def test_ps1_runtime_protects_memory_cards_and_configures_analog_rumble(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {
                    "controller_type": "analog",
                    "vibration": True,
                    "memory_card_2": True,
                    "multitap": "port 1 only",
                    "ps1_region": "pal",
                    "audio_latency_ms": 48,
                },
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")
            options = (Path(raw) / ".config" / "novapsx" / "core-options-generated.cfg").read_text()

        self.assertIn('input_libretro_device_p1 = "5"', content)
        self.assertIn('input_rumble_gain = "100"', content)
        self.assertIn('audio_latency = "48"', content)
        self.assertIn('block_sram_overwrite = "true"', content)
        self.assertIn('autosave_interval = "10"', content)
        self.assertIn('pcsx_rearmed_region = "PAL"', options)
        self.assertIn('pcsx_rearmed_memcard2 = "enabled"', options)
        self.assertIn('pcsx_rearmed_multitap = "port 1 only"', options)
        self.assertIn('pcsx_rearmed_vibration = "enabled"', options)

    def test_retroarch_uses_ps1_controller_type_per_player(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {
                    "controller_type_p1": "digital",
                    "controller_type_p2": "dual_analog",
                    "controller_type_p3": "dualshock",
                    "controller_type_p4": "digital",
                    "vibration": True,
                },
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")
            options = (Path(raw) / ".config" / "novapsx" / "core-options-generated.cfg").read_text()

        self.assertIn('input_libretro_device_p1 = "1"', content)
        self.assertIn('input_libretro_device_p2 = "5"', content)
        self.assertIn('input_libretro_device_p3 = "5"', content)
        self.assertIn('input_libretro_device_p4 = "1"', content)
        self.assertIn('input_rumble_gain = "100"', content)
        self.assertIn('pcsx_rearmed_vibration = "enabled"', options)

    def test_dual_analog_never_enables_dualshock_rumble(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {"controller_type_p1": "dual_analog", "vibration": True},
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")
            options = (Path(raw) / ".config" / "novapsx" / "core-options-generated.cfg").read_text()

        self.assertIn('input_libretro_device_p1 = "5"', content)
        self.assertIn('input_rumble_gain = "0"', content)
        self.assertIn('pcsx_rearmed_vibration = "disabled"', options)

    def test_live_performance_and_disc_overlay_bindings_are_generated(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {
                    "live_performance": True,
                    "playstation_layout": {
                        "enabled": True,
                        "select_button": 8,
                        "triangle_button": 0,
                        "l1_button": 4,
                        "r1_button": 5,
                    },
                },
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn('fps_show = "true"', content)
        self.assertIn('notification_show_disk_control = "true"', content)
        self.assertIn('input_disk_prev_btn = "4"', content)
        self.assertIn('input_disk_next_btn = "5"', content)
        self.assertIn('input_disk_eject_toggle_btn = "0"', content)

    def test_runtime_config_forces_selected_game_output_mode(self):
        with tempfile.TemporaryDirectory() as raw:
            target = prepare_runtime_config(
                {
                    "output_width": 1920,
                    "output_height": 1080,
                    "output_refresh_hz": 60,
                },
                home=Path(raw),
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn('video_fullscreen_x = "1920"', content)
        self.assertIn('video_fullscreen_y = "1080"', content)
        self.assertIn('video_refresh_rate = "60.000"', content)

    def test_duckstation_profile_preserves_unrelated_settings(self):
        with tempfile.TemporaryDirectory() as raw:
            target = Path(raw) / "settings.ini"
            target.write_text("[Main]\nLanguage = de\n\n[GPU]\nResolutionScale = 1\n", encoding="utf-8")
            configure_duckstation_profile(
                target,
                {
                    "internal_resolution": "3x",
                    "widescreen": True,
                    "video_smooth": True,
                    "video_scale_integer": True,
                    "video_vsync": False,
                    "low_latency": True,
                    "runahead_frames": 1,
                    "audio_latency_ms": 48,
                    "duckstation_pgxp": True,
                    "duckstation_renderer": "Vulkan",
                    "game_volume": 70,
                },
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn("Language = de", content)
        self.assertIn("ResolutionScale = 3", content)
        self.assertIn("WidescreenHack = true", content)
        self.assertIn("TextureFilter = Bilinear", content)
        self.assertIn("PGXPEnable = true", content)
        self.assertIn("Renderer = Vulkan", content)
        self.assertIn("VSync = false", content)
        self.assertIn("Scaling = BilinearInteger", content)
        self.assertIn("OptimalFramePacing = true", content)
        self.assertIn("PreFrameSleep = true", content)
        self.assertIn("PreFrameSleepBuffer = 2.0", content)
        self.assertIn("RunaheadFrameCount = 1", content)
        self.assertIn("BufferMS = 48", content)
        self.assertIn("OutputVolume = 70", content)

    def test_duckstation_profile_uses_safe_defaults_when_low_latency_is_off(self):
        with tempfile.TemporaryDirectory() as raw:
            target = Path(raw) / "settings.ini"
            configure_duckstation_profile(
                target,
                {
                    "video_smooth": False,
                    "video_scale_integer": False,
                    "low_latency": False,
                    "runahead_frames": 0,
                    "audio_latency_ms": 64,
                },
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn("Scaling = Nearest", content)
        self.assertIn("OptimalFramePacing = false", content)
        self.assertIn("PreFrameSleep = false", content)
        self.assertIn("RunaheadFrameCount = 0", content)
        self.assertIn("BufferMS = 64", content)

    def test_duckstation_profile_maps_ps1_hardware_terms(self):
        with tempfile.TemporaryDirectory() as raw:
            target = Path(raw) / "settings.ini"
            configure_duckstation_profile(
                target,
                {
                    "ps1_region": "ntsc-j",
                    "players": 4,
                    "multitap": "port 1 only",
                    "controller_type_p1": "digital",
                    "controller_type_p2": "dual_analog",
                    "controller_type_p3": "dualshock",
                    "controller_type_p4": "digital",
                    "memory_card_1": "per_game",
                    "memory_card_2": "shared",
                },
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn("[Console]\nRegion = NTSC-J", content)
        self.assertIn("[ControllerPorts]\nMultitapMode = Port1Only", content)
        self.assertIn("[Pad1]\nType = DigitalController", content)
        self.assertIn("[Pad3]\nType = AnalogJoystick", content)
        self.assertIn("[Pad4]\nType = AnalogController", content)
        self.assertIn("[Pad5]\nType = DigitalController", content)
        self.assertIn("Card1Type = PerGameTitle", content)
        self.assertIn("Card2Type = Shared", content)
        self.assertIn("PauseOnControllerDisconnection = false", content)
        self.assertIn("CreateSaveStateBackups = true", content)

    def test_player_four_layout_uses_fourth_retroarch_port(self):
        lines = retroarch_playstation_bindings({"enabled": True, "player_index": 3, "cross_button": 2}, player=4)
        self.assertIn('input_player4_joypad_index = "3"', lines)
        self.assertIn('input_player4_b_btn = "2"', lines)

    def test_playstation_layout_maps_to_retropad_and_twin_usb_axes(self):
        layout = {
            "enabled": True,
            "player_index": 0,
            "cross_button": 2,
            "circle_button": 1,
            "square_button": 3,
            "triangle_button": 0,
            "select_button": 10,
            "start_button": 11,
            "dpad_x_axis": 6,
            "dpad_y_axis": 7,
            "left_x_axis": 0,
            "left_y_axis": 1,
            "right_x_axis": 2,
            "right_y_axis": 3,
        }
        lines = retroarch_playstation_bindings(layout)
        self.assertIn('input_player1_b_btn = "2"', lines)
        self.assertIn('input_player1_a_btn = "1"', lines)
        self.assertIn('input_player1_y_btn = "3"', lines)
        self.assertIn('input_player1_x_btn = "0"', lines)
        self.assertIn('input_player1_left_axis = "-6"', lines)
        self.assertIn('input_player1_up_axis = "-7"', lines)
        self.assertIn('input_player1_r_y_plus_axis = "+3"', lines)

    def test_player_two_layout_uses_second_retroarch_port(self):
        layout = {
            "enabled": True,
            "player_index": 1,
            "cross_button": 2,
            "start_button": 9,
        }
        lines = retroarch_playstation_bindings(layout, player=2)
        self.assertIn('input_player2_joypad_index = "1"', lines)
        self.assertIn('input_player2_b_btn = "2"', lines)
        self.assertIn('input_player2_start_btn = "9"', lines)

    def test_active_playstation_layout_keeps_autoconfiguration_enabled(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            target = prepare_runtime_config(
                {"playstation_layout": {"enabled": True, "cross_button": 2}},
                home=home,
            )
            content = target.read_text(encoding="utf-8")

        self.assertIn('input_autodetect_enable = "true"', content)
        self.assertIn('input_player1_b_btn = "2"', content)

    def test_runtime_creates_named_udev_profile_with_hat_dpad(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            settings = {
                "joypad_driver": "udev",
                "playstation_layout": {
                    "enabled": True,
                    "device_name": "Twin USB Joystick",
                    "player_index": 0,
                    "cross_button": 2,
                    "circle_button": 1,
                    "select_button": 8,
                    "start_button": 9,
                    "dpad_hat": 0,
                    "left_x_axis": 0,
                    "left_y_axis": 1,
                },
            }
            generated = prepare_runtime_config(settings, home=home).read_text(encoding="utf-8")
            autoconfig = home / ".config" / "retroarch" / "autoconfig"
            self.assertIn(f'joypad_autoconfig_dir = "{autoconfig}"', generated)
            profile = (autoconfig / "udev" / "Twin USB Joystick.cfg").read_text(encoding="utf-8")
            self.assertIn('input_device = "Twin USB Joystick"', profile)
            self.assertIn('input_b_btn = "2"', profile)
            self.assertIn('input_left_btn = "h0left"', profile)
            self.assertIn('input_up_btn = "h0up"', profile)
            self.assertIn('input_enable_hotkey_btn = "8"', profile)

    def test_runtime_enables_both_ps1_controller_ports(self):
        with tempfile.TemporaryDirectory() as raw:
            generated = prepare_runtime_config({}, home=Path(raw)).read_text(encoding="utf-8")

        self.assertIn('input_libretro_device_p1 = "1"', generated)
        self.assertIn('input_libretro_device_p2 = "1"', generated)
    @with_synthetic_bios
    def test_existing_unexpected_bios_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            bios = home / ".local" / "share" / "novapsx" / "bios" / "scph1001.bin"
            bios.parent.mkdir(parents=True)
            bios.write_bytes(b"not-a-real-bios")
            with self.assertRaises(LaunchError):
                prepare_runtime_config({}, home=home)
            self.assertEqual(bios.read_bytes(), b"not-a-real-bios")

    @with_synthetic_bios
    def test_duckstation_runtime_receives_verified_bios(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            data_root = prepare_duckstation_runtime({}, home=home)
            self.assertEqual(data_root, home / ".local" / "share" / "duckstation")
            self.assertEqual((data_root / "bios" / "scph1001.bin").read_bytes(), PAYLOAD)
            self.assertTrue((data_root / "memcards").is_dir())
            self.assertIn(
                "PowerOff = Keyboard/Escape",
                (data_root / "settings.ini").read_text(encoding="utf-8"),
            )

    def test_custom_emulator_can_launch_path_with_spaces_without_shell(self):
        with tempfile.TemporaryDirectory() as raw:
            game = Path(raw) / "Test Game.chd"
            game.write_bytes(b"MComprHD")
            emulator = EmulatorSpec("custom", None, None, ("/bin/true", "{game}"))
            telemetry = {}
            self.assertEqual(launch_game(emulator, {}, game, telemetry=telemetry), 0)

        self.assertEqual(telemetry["emulator_exit_code"], 0)
        self.assertGreaterEqual(telemetry["runtime_seconds"], 0)

    def test_pidfd_wait_uses_real_child_and_times_out_without_reaping(self):
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.3)"]) as child:
            fd = _open_emulator_pidfd(child.pid)
            if fd is None:
                self.skipTest("pidfd unavailable")
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    _wait_for_emulator(child, 0.01, fd)
                self.assertIsNone(child.returncode)
                self.assertEqual(_wait_for_emulator(child, 3.0, fd), 0)
            finally:
                os.close(fd)

    def test_wait_fallback_uses_timed_wait(self):
        child = Mock()
        child.wait.return_value = 7
        self.assertEqual(_wait_for_emulator(child, 2.0, None), 7)
        child.wait.assert_called_once_with(timeout=2.0)

    def test_process_stat_handles_spaces_and_parentheses(self):
        fields = ["S"] + ["0"] * 10 + ["250", "50"]
        with patch("novapsx.launcher.Path.read_text", return_value="42 (name with ) spaces) " + " ".join(fields)), patch(
            "novapsx.launcher.os.sysconf", return_value=100
        ):
            self.assertEqual(_read_process_sample(42)["cpu_seconds"], 3.0)

    def test_hardware_trace_is_buffered_and_written_after_exit(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            game = root / "Test.chd"
            game.write_bytes(b"MComprHD")
            trace = root / "trace.jsonl"
            process = Mock(pid=4567)
            process.wait.side_effect = [
                subprocess.TimeoutExpired("emulator", 2),
                0,
            ]
            emulator = EmulatorSpec("custom", None, None, ("/bin/true", "{game}"))
            telemetry = {}
            with patch("novapsx.launcher.subprocess.Popen", return_value=process), patch(
                "novapsx.launcher._open_emulator_pidfd", return_value=None
            ), patch(
                "novapsx.launcher._read_process_sample",
                return_value={
                    "cpu_seconds": 1.0,
                    "rss_mb": 42.0,
                    "system_memory_percent": 18.0,
                    "temperature_c": 51.5,
                },
            ):
                code = launch_game(
                    emulator,
                    {
                        "data_root": str(root / "data"),
                        "telemetry_interval_seconds": 2,
                        "telemetry_trace": True,
                    },
                    game,
                    telemetry=telemetry,
                    telemetry_path=trace,
                )
            trace_content = trace.read_text(encoding="utf-8")

        self.assertEqual(code, 0)
        self.assertEqual(telemetry["sample_count"], 1)
        self.assertEqual(telemetry["peak_system_memory_percent"], 18.0)
        self.assertEqual(telemetry["peak_temperature_c"], 51.5)
        self.assertIn('"rss_mb": 42.0', trace_content)

    def test_interrupt_terminates_emulator_process_group(self):
        with tempfile.TemporaryDirectory() as raw:
            game = Path(raw) / "Test.chd"
            game.write_bytes(b"MComprHD")
            process = Mock(pid=4321)
            process.wait.side_effect = [KeyboardInterrupt(), -15]
            process.poll.return_value = None
            emulator = EmulatorSpec("custom", None, None, ("/bin/true", "{game}"))
            with patch("novapsx.launcher.subprocess.Popen", return_value=process) as popen, patch(
                "novapsx.launcher.os.killpg"
            ) as killpg:
                with self.assertRaises(KeyboardInterrupt):
                    launch_game(emulator, {}, game)

        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        killpg.assert_called_once()

    def test_monitoring_error_also_terminates_emulator_process_group(self):
        with tempfile.TemporaryDirectory() as raw:
            game = Path(raw) / "Test.chd"
            game.write_bytes(b"MComprHD")
            process = Mock(pid=4322)
            process.wait.side_effect = [OSError("wait failed"), -15]
            process.poll.return_value = None
            emulator = EmulatorSpec("custom", None, None, ("/bin/true", "{game}"))
            with patch("novapsx.launcher.subprocess.Popen", return_value=process), patch(
                "novapsx.launcher.os.killpg"
            ) as killpg:
                with self.assertRaisesRegex(LaunchError, "Emulator konnte nicht gestartet"):
                    launch_game(emulator, {}, game)

        killpg.assert_called_once()


if __name__ == "__main__":
    unittest.main()
