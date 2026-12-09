# Other Echos

The Echo Show 5 1st gen (`checkers`) and, since 2026-12-04, the 2nd gen (`cronos`) have run technolexa, both on Fire OS 6574.1 build 8149. Everything below is what we know or expect as of December 2026. **Nothing here is tested unless it says so.**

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

**Tested on one since 2026-12-04, coming from TECHO5 Linux.** echo-dot-assist installs it as the 1st gen (`scripts/setup.sh cronos`, Fire OS 6574.1 NS65741/8149, cronos's own image), and [install.md](install.md) then ran as written, with the fixes it now carries. The same APK as on the 1st gen.

What we saw:
- **Amazon's wake words:** the firmware offers `ALEXA`, `AMAZON`, `COMPUTER` and `ECHO` (en-US). "Alexa (Amazon)" loads on Amazon's engine, and the aligner reads hassmic's `alexa-en-US.wa` and adapts to the speaker as on the 1st gen.
- **Amazon's front end:** listening mode on and off around each request; end of speech after 2.3 s on a short question.
- **Timers and "Alexa, stop":** a 10 s timer rang on time, and "Alexa, stop" ended it. Over Sendspin music, "Alexa, stop" stopped the music at once.
- **Survives a reboot:** hassmic's satellite stays off, TECHO5 is Home, the wake word loads again.
- **Memory:** `system_server` at about 97 MB of the guardrail's 115 MB two minutes after boot. On ours `perfrecoveryd` (the guardrail) was stopped after the install.

Not checked yet:
- **Buttons.** The volume keys and the mute button (`gpio-privacy` driver on this model). The Panel passes no key events to TECHO5.
- **Speaker.** It is one of three amplifiers, depending on board revision. Under the Panel, Android's volume path drives it. Loudness at full volume is untested.

**Coming from TECHO5 Linux** (what we did):
1. `rebootto recovery` from TECHO5 Linux's shell puts it in TWRP (the amonet-cronos unlock is already done). There, a raw backup of every partition except `cache`, hashes checked ([rollback.md](rollback.md)). TECHO5 keeps its A/B store on `system`, which the install overwrites, so this backup is the way back.
2. In Home Assistant, **disable TECHO5 Linux's ESPHome entry** before the install. hassmic's satellite runs for a few minutes during it, under the same MAC address, and an enabled entry would try it with TECHO5's encryption key.
3. `scripts/setup.sh cronos` with the Echo already in TWRP: the unlock step finds TWRP and passes, the system step wipes `cache` and `data` and writes 8149's image, the root step flashes the boot image, and the rest installs hassmic. About 20 minutes with the release build.
4. Then [install.md](install.md) from step 2. While hassmic's satellite ran, other hassmic Echos' wake word arbitration tried to reach it through Home Assistant and logged errors; they stopped once step 5's hook kept the satellite off.

TECHO5 Linux's own data (its settings, `state.json`, a Tailscale node's state under `/data/misc/techo5/`) is in that `userdata` backup, readable with `debugfs` without mounting it.

**Firmware:** echo-dot-assist pins cronos 8149. FrankenASP's cronos helper (below) was validated on 8151: other files, so don't mix them.

**The other way, which ours ran until 2026-12-04:** TECHO5 Linux with [FrankenASP](https://github.com/dmit2k/frankenasp-v3)'s experimental cronos helper (pre-release `cronos/v3.6-test1`, validated with Fire OS 6574.1 build 8151's files). It brings Amazon's microphone processing:
- Our recordings: it did not cost TECHO5's microWakeWord wakes. The output is 25–30 dB quieter, but microWakeWord's features normalise level.
- One tester found far-field wakes worse.
- Amazon's wake word can run there too, with TECHO5 patches (`techo5/0009`, `0011`) or with Home Assistant in the middle: [comparison.md](comparison.md) weighs it against technolexa.

## Echo Input (`cupcake`), Echo Dot 3 (`donut`), Echo Show 8 (`crown`, `athena`)

Not tried. Check the requirements above against echo-dot-assist's supported list and the firmware's `/system/lib` and `/system/local/models`. Models without a screen have the same caveats as the Dot 2.

## Testing a new model

Have a USB cable and full partition backups ready. Follow [install.md](install.md) up to step 4 by hand, without the reboot hook. For the first days, compare wake words and false wakes against the same device on hassmic, in the same room, from the same positions. Write what you find here, with the date and the firmware build.
