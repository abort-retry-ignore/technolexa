# Install (Echo Show 5 1st gen `checkers`, 2nd gen `cronos`)

This is the order that worked on one device of each model in December 2026 (the 2nd gen came from TECHO5 Linux: [other-echos.md](other-echos.md)). Commands run as root on the Echo (`adb shell` under echo-dot-assist is root), unless they say "PC". Replace `<device>` with the entity prefix Home Assistant gives the Panel (for example `techo5_panel_1a2b3c`).

## 0. Before you start

- **Device:** the Echo on stock Fire OS with **echo-dot-assist (hassmic)** installed and working (tested with its build 2026.11.24.013218 on `checkers` and its release v2026.12.03.223434-beta on `cronos`; for newer ones see [updating.md](updating.md) "echo-dot-assist"): root, Alexa's apps disabled, lockdown on, its satellite answering in Home Assistant. Follow echo-dot-assist's own instructions for your model. On ours it wrote Fire OS 6574.1 build 8149 and a rooted boot image from TWRP on an already-unlocked Show, for both models (`scripts/setup.sh checkers` / `cronos`).
- **Backups:** a raw backup of every partition except `cache`, with hashes checked ([rollback.md](rollback.md)).
- **USB:** keep a USB cable to a PC with `adb` within reach for the first days. Network access can disappear while you change things.
- **PC:** Linux with Go (it fetches the pinned toolchain itself), JDK 17, `git`, Python 3. An Android SDK layout under `$SDK` (default `~/.cache/technolexa/sdk`) with `build-tools/34.0.0`, `platforms/android-34` and the NDK version in `upstream.json` (`ndk/28.2.13676358`).
- **Home Assistant** with the ESPHome integration, and an Assist pipeline for this Echo.

## 1. Build the APK (PC)

Make a signing key once, as upstream techo5-panel's `docs/building.md` describes. Keep it **outside every repository**, by default `~/.config/technolexa/panel.p12` plus `password` (mode 600). The same key must sign every later build.

```sh
./build.sh                                          # arm64-v8a + armeabi-v7a, as upstream
ABIS="arm64-v8a armeabi-v7a x86_64" ./build.sh      # adds the API-25 x86_64 emulator
```

The script:
1. Clones techo5 and techo5-panel into `$WORK` (default `~/.cache/technolexa`).
2. Checks each tag still points at the commit pinned in `upstream.json`; a moved tag stops the build.
3. Applies `patches/` with `git am`.
4. Fetches the wake word models by techo5's own pinned URLs and hashes.
5. Runs upstream's `tools/build-apk.sh` with the self-updater off.

Output goes to `$WORK/out/`: `techo5-panel-fireos-<version>.apk`, `.sha256`, `.source` (pins and patch hashes) and `build.log`.

**Optional emulator check:** an API-25 x86_64 AVD. Install the x86_64 build, make it Home, and watch `logcat -s techo5 techo5-panel`. You should see the first-run wizard, the clock, the swipe-down settings, and Home coming back after a reboot. Don't pair the emulator with your real Home Assistant.

## 2. Install (PC → Echo)

```sh
adb push techo5-panel-fireos-<version>.apk /data/local/tmp/panel.apk
adb shell pm install -r /data/local/tmp/panel.apk
adb shell pm grant app.techo5.panel android.permission.RECORD_AUDIO     # targetSdk is 34: a runtime permission
```

The same APK serves both models.

## 3. Hand the microphone over (first time: by hand)

```sh
stop hassmic                                                    # hassmic's satellite; hassmic_fw keeps running
cmd package set-home-activity --user 0 app.techo5.panel/.MainActivity
```

If another Home app binds TECHO5's screen socket (`@techo5.screen`), for example an earlier companion app, disable it: `pm disable-user --user 0 <package>`. Otherwise TECHO5's screen and touch fail with `dial unix @techo5.screen: connection refused`.

Check that TECHO5's daemon runs and hears: `logcat -s techo5` shows capture at about 50 frames/s, and Home Assistant's `binary_sensor.<device>_microphone_silenced` stays off (it trips after 20 s of silence).

**Time zone:** hassmic's satellite sets Android's time zone from Home Assistant. If it never connected to Home Assistant (a fresh install where you go straight to TECHO5), the Echo stays on UTC: set it as hassmic does, `service call alarm 3 s16 <Area/City>` (your zone, e.g. Europe/Berlin), then check `getprop persist.sys.timezone`.

**At this stage a reboot starts hassmic's satellite again**, which takes the microphone back. Step 5 makes the handover permanent.

## 4. Home Assistant

0. **If Home Assistant reaches the Echo over the LAN, do step 7 first.** hassmic's lockdown admits inbound TCP 6053 only for the app in `KIOSK_PACKAGE`; until the Panel is that app, adopting it fails with `connection_error`. (Over a tunnel on the Echo, such as a Tailscale node forwarding to loopback, it works without.)
1. TECHO5 announces itself over zeroconf. **Adopt it within 15 minutes of its first start** (TECHO5's adoption window). Otherwise restart the app to reopen the window.
2. Pick its Assist pipeline (`select.<device>_assistant`). Use one pipeline and one agent per Echo.
3. Set **`select.<device>_wake_word` = "Alexa (Amazon)"** while the device is online. A select set while it is offline does not stick. The device log then says `wake word loaded slot=1 phrase="Alexa (Amazon)" id=amazon_alexa engine=pryon`. **Read the select back afterwards:** it can catch the moment between the old word's unload and the new one's load and stay at "Alexa" (microWakeWord). Home Assistant would then send "Alexa" back at the next reconnect. Set "Alexa (Amazon)" again if so.

## 5. Make it survive a reboot

hassmic's init service `hassmic` runs `main.sh satellite` at boot, which sources `/data/local/hassmic/hassmic.conf`. The hook in `device/hassmic.conf.fragment` ends that run while a flag file exists, and starts `hostwatch.sh` in its place.

```sh
# PC
adb push device/hostwatch.sh device/hassmic.conf.fragment /data/local/tmp/
cp device/hostwatch.conf.example hostwatch.conf      # set HA_LAN to Home Assistant's LAN address:port
adb push hostwatch.conf /data/local/tmp/

# Echo, as root
mkdir -p /data/local/technolexa && chmod 755 /data/local/technolexa
cp /data/local/tmp/hostwatch.sh /data/local/tmp/hostwatch.conf /data/local/technolexa/
chown root:root /data/local/technolexa/*; chmod 755 /data/local/technolexa/hostwatch.sh; chmod 644 /data/local/technolexa/hostwatch.conf
chcon u:object_r:system_data_file:s0 /data/local/technolexa /data/local/technolexa/*
touch /data/local/technolexa/hassmic-satellite-off; chmod 644 /data/local/technolexa/hassmic-satellite-off
chcon u:object_r:system_data_file:s0 /data/local/technolexa/hassmic-satellite-off
cp /data/local/hassmic/hassmic.conf /data/local/hassmic/hassmic.conf.before-technolexa
cat /data/local/tmp/hassmic.conf.fragment >> /data/local/hassmic/hassmic.conf      # once
rm /data/local/tmp/hostwatch.sh /data/local/tmp/hostwatch.conf /data/local/tmp/hassmic.conf.fragment
reboot
```

After the reboot:
- `getprop init.svc.hassmic` reads `stopped`, and `hassmic_fw` reads `running`.
- `/data/local/technolexa/hostwatch.log` shows `== hostwatch start` and `clock: …`.
- TECHO5 is Home and hears.

If Home Assistant's host has a firewall, let the Echo in to HA's port for the clock check. hostwatch uses `GET /manifest.json`, not `/api/`.

Test a **power cut** too. The Show's clock doesn't survive one: ours came back at the same wrong date, days behind. hostwatch should log `clock: set from Home Assistant at … was N s behind` within a minute.

## 6. TECHO5 settings for Amazon's audio (Home Assistant)

| Setting | Value | Why |
|---|---|---|
| `switch.<device>_microphone_microphone_echo_cancellation` | **off** | Amazon's processing already cancels the device's own playback. TECHO5's canceller on top re-injected it, and the Show went deaf while a timer rang: no wake or stop word got through |
| `select.<device>_assistant_1_wake_word_tone` (and `_2`) | **None** | With its own canceller off, TECHO5 holds the microphones while the wake tone plays. Fire OS plays it about 0.93 s late, which clipped the first words of the request |
| `select.<device>_assistant_1_reply_delivery` (and `_2`) | **Streamed** if the Echo can't reach Home Assistant's own URL | HA hands out TTS URLs on its `internal_url`. If that resolves to an address the lockdown blocks, replies are silent. TECHO5 switches assistant 1 to Streamed by itself after a timeout |
| `number.<device>_microphone_end_of_speech_pause` | consider above 0.6 s | 0.6 s cut a slow "what time is it" after 0.4 s of speech once |

## 7. The Panel as hassmic's one app (Home Assistant on the LAN, internet)

hassmic opens the internet, and inbound TCP 6053 from the LAN, to one app: `KIOSK_PACKAGE` in its **`device.conf`** (`lockdown.sh` reads only that file). It is the `device.conf` next to the `main.sh` that runs: `/data/local/hassmic/ota/current/` once a push update is installed, else the factory copy in `/system/hassmic/` (a fresh install). With a push update installed:

```sh
sed -i 's/^KIOSK_PACKAGE=.*/KIOSK_PACKAGE=app.techo5.panel/' /data/local/hassmic/ota/current/device.conf
stop hassmic_fw; start hassmic_fw
iptables -S hassmic_out | grep "$(stat -c %u /data/data/app.techo5.panel)"      # the app's uid now has a rule
iptables -S INPUT | grep 6053                                                      # and 6053 is admitted from private ranges
```

On a fresh install with no push update yet, the same edit in `/system/hassmic/device.conf`: keep a copy of the original first, then `mount -o rw,remount /system`, the `sed` on that file, `mount -o ro,remount /system`, and restart `hassmic_fw` as above. A later push update brings its own `device.conf`: re-apply there.

Leave `hassmic.conf`'s own `KIOSK_PACKAGE=""` alone: that one switches on main.sh's kiosk helpers, which revoke the app's microphone unless `kiosk_mic=on`. **A hassmic update replaces `device.conf`**; re-apply then. hostwatch logs `!! TECHO5 Panel has no internet` at start when it is missing.

## 8. Music and the setup page (inbound ports)

hassmic's lockdown drops inbound LAN connections to TECHO5's Sendspin player (8928) and setup page (8181). ESPHome (6053) gets through via the kiosk slot. Ways to reach the other two:

- **What we did:** a userspace Tailscale node on the Echo that forwards those ports from the tailnet to loopback. Music Assistant's Sendspin provider then dials the Echo's tailnet address ("manual discovery" address list). Not included here.
- **Untested:** `adb forward tcp:8181 tcp:8181` over USB to open the setup page from the PC.
- **Untested:** TECHO5 dials Music Assistant itself when an MA URL and token are set on its setup page.

Don't weaken hassmic's firewall with a separate script that re-adds rules behind its watcher's back.

The same block stops **TECHO5's own house announcements, calls and Drop In** from other TECHO5 devices: they arrive on 8181. A tailnet forward doesn't help: other TECHO5 devices find this one by mDNS and send to its LAN address. Home Assistant's announcements work, since they come over 6053 ([gotchas.md](gotchas.md)).

## 9. Checks after install

- Say "Alexa, what time is it?". The device log shows `Amazon's engine: accept …`, then `wake word aligned …`, then `turn: the request starts where the word ended …`, `Amazon's front end: listening mode on=true` and, when the turn ends, `on=false`. STT gets the request without "-xa".
- Checks that need nobody at the Echo: [testing.md](testing.md) "On the Echo, without anyone there".
- Set a 10-second timer and say "stop" while it rings.
- From another Echo, say "Alexa, broadcast dinner is ready". Home Assistant's built-in broadcast announces it on every other satellite that supports announcements, this one included. It needs a pipeline that tries local intents first or an agent with the Assist API.
- Play music and wake it over the music.
- Run `top` or sample `/proc/<pid>/stat` for CPU ([architecture.md](architecture.md) has our numbers).
