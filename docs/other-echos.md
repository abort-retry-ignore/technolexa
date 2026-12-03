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

**echo-dot-assist supports it; technolexa hasn't been tried on it yet (December 2026).** echo-dot-assist's `devices/cronos` page has it installed on one. It describes the model as the 1st gen with another mute-button driver and other speaker amplifiers:
- the same platform (MT8163) and Fire OS build number (6574.1 NS65741/8149, but cronos's own image);
- the same install, `scripts/setup.sh cronos`.

So requirements 1–5 should hold. Check these under the Panel:
- **Buttons.** The volume keys, and the mute button (`gpio-privacy` driver on this model). The Panel passes no key events to TECHO5, so see what Android does with them.
- **Speaker.** It is one of three amplifiers, depending on board revision. hassmic sets their gain; under the Panel, Android's volume path drives the speaker. Check loudness, the timer sound and Sendspin.
- **Coming from TECHO5 Linux,** as ours would: the unlock (amonet-cronos) is already done, but TECHO5's installer reformatted `userdata` and wrote `boot`. echo-dot-assist's step 3 writes 8149's system image and wipes data from TWRP, which ends TECHO5 Linux on the device. **Take a raw backup of every partition except `cache` first** ([rollback.md](rollback.md)), and keep TECHO5's own backup folder.
- **Firmware:** echo-dot-assist pins cronos 8149. FrankenASP's cronos helper (below) was validated on 8151: other files, so don't mix them.

**The other way, which ours runs today:** TECHO5 Linux with [FrankenASP](https://github.com/dmit2k/frankenasp-v3)'s experimental cronos helper (pre-release `cronos/v3.6-test1`, validated with Fire OS 6574.1 build 8151's files). It brings Amazon's microphone processing:
- Our recordings: it did not cost TECHO5's microWakeWord wakes. The output is 25–30 dB quieter, but microWakeWord's features normalise level.
- One tester found far-field wakes worse.
- Amazon's wake word can run there too, with a TECHO5 patch or with Home Assistant in the middle: [comparison.md](comparison.md) weighs it against technolexa.

## Echo Input (`cupcake`), Echo Dot 3 (`donut`), Echo Show 8 (`crown`, `athena`)

Not tried. Check the requirements above against echo-dot-assist's supported list and the firmware's `/system/lib` and `/system/local/models`. Models without a screen have the same caveats as the Dot 2.

## Testing a new model

Have a USB cable and full partition backups ready. Follow [install.md](install.md) up to step 4 by hand, without the reboot hook. For the first days, compare wake words and false wakes against the same device on hassmic, in the same room, from the same positions. Write what you find here, with the date and the firmware build.
