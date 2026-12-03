# Architecture

These facts were checked on an Echo Show 5 1st gen (`checkers`), Fire OS 6574.1 build 8149, in December 2026.

## The idea

TECHO5 Panel is upstream TECHO5's whole daemon (`echod`, Go, build tag `panel`) inside an Android APK. The app only relays the microphone, speaker, screen and controls to the daemon over same-UID abstract sockets (`@techo5.mic`, `.spk`, `.screen`, `.ctl`); upstream's `docs/panel.md` describes it. So on Fire OS:

- **The microphone the Panel records is already Amazon's.** The Panel records the `VOICE_RECOGNITION` source by default. On this firmware, that source is Amazon's ASR pipeline: `libasp` runs inside `audioserver`, beamforming the microphones and cancelling the device's own playback, which is its echo reference. It is the same stream hassmic's satellite uses.
- **Amazon's wake word engine is a library on the system partition** (`/system/lib/libpryon.so`, with stock models). Patch `techo5/0001` adds a TECHO5 wake word backend that loads it with `dlopen` inside `echod` (cgo, android/arm builds only). Home Assistant then offers "Alexa (Amazon)", "Echo (Amazon)", "Computer (Amazon)" and "Amazon (Amazon)" beside TECHO5's microWakeWord models.
- Everything else is upstream TECHO5, unchanged.

## Layers

| Layer | Owns | Notes |
|---|---|---|
| Fire OS 6574.1 (Android 7.1.2, API 25) | Processed microphone audio, the speaker path, `libpryon` and its models | Stock system image as echo-dot-assist installs it: rooted boot image, Alexa's apps disabled |
| echo-dot-assist (hassmic) | Root; `hassmic_fw`, the egress lock (`lockdown.sh`) and its watcher | Its voice satellite (`hassmic` service) stays off: see "One recorder" below |
| TECHO5 Panel (`app.techo5.panel`) | Screens, gestures, settings, setup page (8181), ESPHome API (6053), Assist turns, timers, alarms, Sendspin player (8928), announcements | Android Home app. `echod` runs as an ordinary app (`untrusted_app`) |
| `hostwatch.sh` (root) | Clock from Home Assistant, Wi-Fi watch, Amazon's late daemons stopped, firewall double check | Started by a hook in `hassmic.conf` in place of the satellite |

### One recorder

Fire OS gives Amazon's processed stream to a single recorder. On a Show 8, an app's `VOICE_RECOGNITION` recorder got nothing while hassmic was capturing (echo-dot-assist `docs/kiosk-satellite.md`). On the Show 5, TECHO5 heard nothing until `stop hassmic`. The firmware lets root record, and any uid that has a package (`recordingAllowed`, echo-dot-assist `docs/re-checkers.md`). An app with `RECORD_AUDIO` qualifies.

### Network under hassmic's lockdown

- **Outbound:** every uid may reach private addresses (10/8, 172.16/12, 192.168/16). The internet is open only to root, gid 3990 and **one app**, `KIOSK_PACKAGE` in hassmic's `device.conf`. TECHO5 needs the internet only for online extras such as the weather radar.
- **Inbound from the LAN** (`INPUT` policy DROP): only TCP/UDP 16384–32767, mDNS 5353, ICMP, and the kiosk slot's ports 2324 and 6053. So Home Assistant reaches TECHO5's ESPHome API on 6053. **Sendspin (8928) and the setup page (8181) are dropped**, so Music Assistant cannot dial in. Loopback is always allowed.
- **Our way around it:** a small userspace Tailscale node on the Echo (Go, `tailscale.com/tsnet`, no Android VPN). It forwards a fixed list of tailnet ports to loopback: 6053, 8181, 8928 and a root SSH server. It also gives TECHO5 one outbound path to Home Assistant over WireGuard. It isn't included here (the code is tied to our network), and other ways are listed in [install.md](install.md).

## Patches

| Patch | What | Why |
|---|---|---|
| `techo5-panel/0001` | `API=25` in `build-apk.sh` and the manifest; `ABIS` from the environment (adds x86_64 for the emulator) | Fire OS 6 is API 25 |
| `techo5-panel/0002` | `Compat.java`: foreground-service start, notification channel and `Files.readAllBytes` only on API 26+. `MainActivity` is direct-boot aware and waits for `ACTION_USER_UNLOCKED` before touching app storage | These were the only unguarded API-26 calls (found by compiling against API 25's `android.jar`). Fire OS 6 needs a direct-boot-aware Home to finish booting |
| `techo5/0001` | `KindPryon`. `lib/wake/firmware.go` lists the firmware's en-US Alexa/Echo/Computer/Amazon sets as `amazon_*` "(Amazon)". `feature/detect/pryon_android.go` loads `/system/lib/libpryon.so` in `echod`: one model set and keyword decoder per word, accept = score 1.0, near miss = 0.5 | Amazon's wake word, the point of the project |
| `techo5/0002` | `lib/wakealign`: echo-dot-assist's aligner (`wakealign.c/.h` unchanged, MIT) with hassmic's models from `/system/hassmic`. The Pryon backend holds an accept until 0.5 s past Amazon's reported end, aligns the word off the audio path, and reports where the request starts. Speaker adaptation is kept in TECHO5's state folder | Amazon's reported end is early by 100–300 ms for some voices, so "-xa" leaked into speech-to-text ("So what time is it?"). echo-dot-assist measured 74 % right with alignment against 42 % for Amazon's end alone. The wake is reported about 0.4 s later, and nothing of the request is lost |
| `techo5/0003` | Amazon's natural turn taking, **logged only**, off unless switched on by a file ([turn-taking.md](turn-taking.md)). A `_WAKEWORDFREE_` result is never a wake | Research |
| `techo5/0004` | A decoder that refuses audio is made again at once on its loaded model set (fresh id, turn-taking mode given again; while none can be made, nothing is pushed and it is tried once a second) | libpryon ends a decoder after a burst of detections ("Defensively restarting Pryon decoder …") and refuses every push after; restarting is the caller's job. 0001 took the word out instead, and TECHO5 leaves a word out for good if it fails twice within 10 minutes, so two bursts left the Echo deaf to its wake word. Same fix as echo-dot-assist #243 |
| `techo5/0005` | The engine is told what the Echo plays: client properties `AudioPlayerState` (music the room hears), `audio_playback` (that, or a reply or announcement) and `AlarmState` (an alarm or timer ringing), checked every 0.25 s of audio and pushed when they change and whenever a decoder is made | The firmware's en-US Alexa set accepts at 0.92 in a quiet room, 0.84 while audio plays and 0.65 while an alarm rings. Stock and echo-dot-assist push these; without them every wake was judged as in a quiet room, including over the Echo's own music and "Alexa, stop" over a ring. TECHO5's own allowance for playing never reaches this engine (it reports decisions, and it is gated by TECHO5's echo canceller, which is off). Checked with the firmware's library: the same "Alexa" accepted against 0.92, 0.84 and 0.65 |
| `techo5/0006` | `lib/asplisten`: Amazon's front end is told when a request is being heard. Its listening mode is on for as long as a turn's microphone stream runs and off after, set from a goroutine of its own (latest wish wins, cleared once at start). On Android it runs the firmware's service tool: `service call audiosignalprocessor 3 i32 146 i32 4 i32 <0/1> i32 4`, only where `service check audiosignalprocessor` finds the service | While listening mode is on, Amazon's echo and interference cancellers stop adapting and the beam merger holds its beam. Without it they adapt to the talker and treat the voice as interference after about 1.5 s; on an Echo Dot 3 (the same front end) a quiet sentence sank to 0–3 dB over the noise floor, against within 1 dB of the raw microphones with it (echo-dot-assist's measurements). Stock and echo-dot-assist set it around every request. The Panel's own app user may call the service (checked on the Show 5) |
| `techo5/0007` | Only the decoder's own keyword wakes: the model set's folder name (`…/en-US/ALEXA/` → `ALEXA`). Other keywords are logged and dropped | The ALEXA set spots `STOP` for a moment after its word and reports it as an accept, so "Alexa, stop" came as two wakes. Checked with the firmware's library: "Alexa… stop." gives `ALEXA` then `STOP`; with the patch, one wake |
| `techo5/0008` | `front_panel.go`: the Panel build's microWakeWord words use the exact feature front end by default, as the Dot 5's do; `TECHO5_WAKE_FRONTEND=approx` still goes back. A log line says which front end runs | Only the stop and command words run on microWakeWord here. The exact front end costs no more CPU than the approximate one (TECHO5's maintainer, #795) and scored the word better on Echo audio. The Panel app passes the daemon no environment of its own, so a default is the way to set it |
| `techo5/0009` | TECHO5 **Linux** only (`linux && !android`): the firmware's words are listed when a folder holding the Echo's own firmware `/system` exists (`TECHO5_PRYON_ROOT`, default `/data/amzn-test`), and each runs `tools/pryon_stream` chrooted there, fed the audio and read back line by line; own-keyword check and what-plays hints as 0007/0005; no aligner | TECHO5 Linux is built without cgo and cannot load a bionic library. With FrankenASP as External ASP this gives a TECHO5 Linux Echo Amazon's whole chain without Fire OS or Home Assistant in the wake path. Research: run on one Echo Show 5 2nd gen; not part of the Panel build |
| `techo5/0010` | Both backends: the ALEXA set's STOP within 2 s of the word, while something sounds (what the engine is told plays), cancels the turn the word opened and ends the ring, the announcement, the video or the music (`voice.StopAfterWake`); during a call, a talk through a camera or takes, the stop word's own route. With nothing sounding it stays a request ("Alexa, stop the timer") | Left to the turn, "Alexa, stop" over loud music waited for an end of speech that did not come and speech-to-text heard the lyrics (one Echo Show 5, its own music): the agent asked what was wanted. A stock Echo stops at once |

Without cgo, or on other platforms, the patched TECHO5 builds and behaves as upstream. Each patch is meant to be small enough to rebase for each release or to offer upstream.

## Measurements (December 2026)

- **CPU, quiet room, sampled over 10 s:** the whole Show used about 1.5 of 4 cores at 1.3 GHz. `audioserver` (Amazon's processing) took 46 % of a core. TECHO5's daemon took 41 % of a core, including Pryon, the aligner and turn taking in conversation mode (that mode costs about 4 percentage points). The rest was Android. For comparison, a TECHO5 Linux Show 5 2nd gen used about 0.34 of a core, mostly at 600 MHz. Doing the same job as technolexa (Amazon's processing through FrankenASP and Amazon's engine on the device), a TECHO5 Linux Show 5 2nd gen used about 0.8–0.9 of a core against technolexa's 1.25, with ~160 MB more memory free, sampled together for 3 minutes ([comparison.md](comparison.md)).
- **Power management:** MT8163, governor `interactive` (600 MHz–1.3 GHz), MediaTek core hot-plug (at least 2 cores), and only the screen-on idle state is ever entered. No efficiency mode is going unused. The governor is right to stay at 1.3 GHz for this load.
- **Load average means nothing** on these kernels: 5–8 MediaTek driver threads sit in D state. Use CPU time.
- **Output latency:** TECHO5 measured Fire OS's echo reference delay at about 930 ms. That's why its own echo canceller and wake tone have to be off ([install.md](install.md) step 6).
- **Memory:** about 620 MB of 1 GB still available, swap unused.

## Upstream path (ideas, nothing proposed yet)

TECHO5 already accepted this pattern for microphone processing: **External ASP**, an opt-in interface, with FrankenASP as an independent helper that runs Amazon's library from the owner's firmware. The same could work for wake words: an opt-in "external wake engine" interface upstream, with no Amazon code, plus a separate helper that loads the owner's `libpryon.so`. The aligner (MIT) could go upstream as is.

Checked in December 2026: TECHO5 Linux has no such hook yet. External ASP returns audio only, and the add-on API's `voice.events` is status only. TECHO5 Linux is also built without cgo, so a Pryon backend there has to run the engine as a helper process ([comparison.md](comparison.md)). One "external wake engine" interface would serve both: technolexa could drop patches 0001, 0004, 0005 and 0007, and TECHO5 Linux could use Amazon's wake word unpatched.

For echo-dot-assist: a way to name extra inbound ports for the kiosk app (TECHO5's 8181 and 8928) would let TECHO5's house announcements and calls reach a technolexa Echo, and Music Assistant reach its player without a tailnet workaround ([gotchas.md](gotchas.md)).
