# Other Echos

Only the Echo Show 5 1st gen (`checkers`, Fire OS 6574.1 build 8149) has run technolexa. Everything below is what we know or expect as of December 2026. **Nothing here is tested unless it says so.**

## What a model needs

1. **echo-dot-assist (hassmic) support** for the model and firmware: root, lockdown, Alexa off.
2. **Amazon's processed microphone stream on `VOICE_RECOGNITION`**, recordable by an app once hassmic's satellite stops.
3. **`/system/lib/libpryon.so` and wake word models** in the firmware (`/system/local/models/keyword/…`).
4. **Android 7.1 (API 25) or newer**, 32- or 64-bit ARM. The patched Panel targets API 25; older Fire OS 5 (Android 5.1) would need more patches.
5. For the aligner: hassmic's `/system/hassmic/alexa-en-US.wa` and `english_mfa.was`. Without them, the backend falls back to 100 ms before Amazon's reported end.

## Echo Dot 2nd gen (`biscuit`)

**Likely close, not tried.** echo-dot-assist supports it (Fire OS 6574.1 build 8146). hassmic already runs the firmware's own `libpryon.so` on Fire OS's processed stream there, so requirements 1, 2, 3 and 5 hold. Differences:

- **No screen.** TECHO5 Panel is a Home-screen app. Whether its service and daemon run without a display, and what the first-run wizard does, is unknown. Expect to finish setup through Home Assistant and the setup page.
- **Light ring and buttons.** hassmic drives them; TECHO5 Panel on Android knows nothing about them, so the ring would stay dark unless that's added.
- **Speaker and volume paths** differ from the Show's. Check playback, Sendspin and the timer sound.

**Don't expect better wake words on a Dot.** A Dot on hassmic already has both of Amazon's pieces (microphone processing on its 7 microphones and Pryon). In our home, the Dots almost never wake by mistake. technolexa would swap hassmic's satellite for TECHO5's daemon. The reason to try it is TECHO5's features (its player, timers, alarms, announcements, settings), not wake performance. Measure before and after.

## Echo Show 5 2nd gen (`cronos`)

**Not tried on Fire OS.** It runs the same Fire OS 6574.1 family as `checkers` and the same SoC (MT8163). If echo-dot-assist supports it, technolexa should be close.

Ours runs TECHO5 Linux instead. There, the option is [FrankenASP](https://github.com/dmit2k/frankenasp-v3)'s experimental cronos build (pre-release `cronos/v3.6-test1`, November 2026). It brings Amazon's microphone processing but not Amazon's wake word:
- Firmware: validated only with Fire OS 6574.1 build 8151 (`13222532996`), extracted from the owner's own OTA.
- One tester: stable, and fine close up with music playing, but its output reached Home Assistant about 20–25 dB quieter than TECHO5's own processing, and wakes from across the room got worse. The open Show 8 1st gen pull request fixed the same problem with +28 dB and a limiter.

## Echo Input (`cupcake`), Echo Dot 3 (`donut`), Echo Show 8 (`crown`, `athena`)

Not tried. Check the requirements above against echo-dot-assist's supported list and the firmware's `/system/lib` and `/system/local/models`. Models without a screen have the same caveats as the Dot 2.

## Testing a new model

Have a USB cable and full partition backups ready. Follow [install.md](install.md) up to step 4 by hand, without the reboot hook. For the first days, compare wake words and false wakes against the same device on hassmic, in the same room, from the same positions. Write what you find here, with the date and the firmware build.
