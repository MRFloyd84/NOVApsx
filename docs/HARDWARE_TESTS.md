# Raspberry Pi 5 test checklist

Do not infer gameplay latency or frame times from unit tests. Record OS, emulator/core build, game region, controller mode, output mode and power supply.

Prior user reports on 0.21.13 or earlier confirmed repeated game starts, working SN30 Pro through the receiver, return to menu, MGS disc changes and English language persistence. A backup was extracted and all 93 files matched the live originals. These are user-reported observations, not new developer-run hardware tests of 0.21.14.

## Short reproducible run

1. Use a stable Pi 5 power supply. Before gameplay run:

```bash
vcgencmd get_throttled
vcgencmd measure_temp
free -h
```

2. Start a PAL game, play five minutes, save to Memory Card, exit using Select + Start, start again and load the save. Confirm menu focus, controller input and music resume.
3. Repeat with NTSC-U and NTSC-J games and appropriate BIOS. Confirm normal speed and audio; record actual display mode separately from configured refresh values.
4. Unplug/reconnect the controller in menu and in game; verify no duplicate player assignment.
5. Start MGS using Disc 2, confirm new game asks for Disc 1, switch discs. Separately load a real Disc-2-section Memory Card save when available; that case remains unverified.
6. After gameplay repeat the three commands and inspect kernel messages:

```bash
sudo journalctl -k -b --no-pager | grep -Ei 'under.?voltage|voltage|thrott'
sudo journalctl -u novapsx -n 100 --no-pager
```

7. Test the new BIOS page with your PAL/NTSC-U/NTSC-J dumps and missing BIOS; confirm regional warnings and layout in both languages.

Optional instrumented sessions can be started with `python3 -m novapsx --performance-test` in an appropriate stopped-service console session. Do not launch a second NovaPSX instance alongside the service. Missing emulator FPS/frame-time/audio-error measurements remain unavailable, not zero. Compare the same scene, settings and duration before and after a change.

Remaining separate tests: DuckStation on a supported platform; two/four players and Multitap; Rumble; power interruption and full/read-only storage on disposable test data. Never deliberately corrupt the only copy of a real save.

## v0.21.19 quick saves

Use the five-step [quick-save test](QUICK_SAVES.md), including normal exit/resume,
independent manual states, reboot and multi-disc state restoration. These checks
have not been performed on real Raspberry Pi hardware for this release.

## v0.21.21 game-start video

See the five-step [intro test](GAME_START_INTRO.md): playback/audio, release-and-press
Cross to skip, normal game controls/exit, resume, disable/enable and menu recovery.
No Pi DRM/audio/controller test for the new playback path was performed here.
