# Gotchas

Each of these happened once. Don't repeat them.

## Audio and voice

- **Double echo cancellation made the Echo deaf during its own sounds.** Amazon's processing had already removed a timer ring (played at −13…−20 dBFS, heard at −47…−59). TECHO5's canceller on top made things worse, and no wake or stop word scored during the ring. Fix: TECHO5's echo cancellation off.
- **The wake tone clipped the request.** With its own canceller off, TECHO5 holds the microphones while the wake tone plays, and Fire OS plays it about 0.93 s late. STT got "10 seconds" for "set a timer for 10 seconds". Fix: wake word tone None. Even the Chirp tone, which nobody in the room heard, held the microphones: the whole request fell into the hold and STT got nothing.
- **"-xa" leaked into speech-to-text** ("So what time is it?", "Lex, I'll set a timer"). Amazon's reported word end comes 100–300 ms early for some voices. A loudness-only "pause after the word" patch did nothing measurable: when it has to decide, only about 150 ms of audio after the reported end exists. The aligner (patch 0002) fixed it by holding the accept 0.5 s.
- **Amazon's engine ends its own decoder after a burst of wake words.** libpryon refuses every push after "Defensively restarting Pryon decoder due to too many detection events in a short period of time"; the caller must make the decoder again (patch 0004). With the Show 5's en-US Alexa set it fired after 30 accepts in about 78 s (one "Alexa" every 2.6 s, replayed at real time); echo-dot-assist saw 12 on a Dot 3's set.
- **A hum from what the Echo stands on.** A Show placed on a PC case picked up the case's vibration as a steady ~120 Hz tone, about 10 dB louder at the microphones than on a shelf. It was in every recording, silence included, and TECHO5's on-device end of speech (a loudness rule) never fired. Don't stand it on anything that vibrates.
- **Replays faster than real time are worthless.** Amazon's engine decodes on threads of its own behind the pushes; fed a recording as fast as possible, it drops audio and accepts almost nothing. Feed replays at the pace audio comes on the Echo.
- **TECHO5's leveling removes Amazon's metadata.** The request audio TECHO5 sends Home Assistant is leveled (about +20 dB), so recordings of it lose the front end's records in the samples' low bits. They're fine for speech-to-text work, but not for replaying through Amazon's engine or turn taking (the gain changes the audio, and turn taking reads those bits; the wake word decisions alone did not depend on them). Record before TECHO5's gain for that.
- **Amazon's engine has to be told what plays.** Its models lower their bar while a client property says audio is playing or an alarm rings (en-US Alexa: 0.92, 0.84, 0.65). Without it, wakes over the Echo's own music and "Alexa, stop" over a ring were judged as in a quiet room. Patch 0005 tells it, as stock and echo-dot-assist do. Check with the library's log: an accept's `{KWS}` line names `active_threshold`.
- **Amazon's front end has to be told when someone is talking to it.** Its listening mode stops its cancellers adapting; without it they treat a long request's voice as interference after about 1.5 s and fade it. The Panel never set it until patch 0006. An app may call the front end's service through `/system/bin/service`; root is not needed.
- **"Alexa, stop" came as two wakes.** The ALEXA model set also reports `STOP` as an accept for a moment after its word. Patch 0007 takes only the word's own keyword.
- **Amazon's memory guardrail.** `perfrecoveryd` SIGTERMs `system_server` once its PSS passes the soft limit in `/system/etc/perfrecoveryd/perfrecoveryd_memory_guardrail.json` and the Echo has been idle 15 minutes, which without Alexa it always is. Android restarts it, but the Panel, the screen and Wi-Fi go with it. On echo-dot-assist's Echo Inputs it fired every ~32 min (the limit was below normal use); on our Show 5 with the Panel, system_server sat at about 100 MB against 115 MB and was never killed. `hostwatch.sh` logs its PSS hourly so you can see the margin before deciding to stop the guardrail.
- **Silent replies.** HA's TTS URL pointed at an address outside the lockdown's private ranges, and the fetch timed out after 30 s. Fix: Streamed reply delivery, or a URL the Echo can reach.
- **"1:09" spoken as "one to nine"** by Piper `en_US-hfc_male-medium`. That's the voice, not the Echo: minutes with a leading zero are misread.

## Android and Fire OS

- **The Panel needed API 26** (fixed upstream since techo5-panel v0.1.486136, from our patches). Only five calls were unguarded (four `startForegroundService`, one notification channel), plus `Files.readAllBytes`. `USAGE_ASSISTANT` falls back to "unknown" usage on API 25, so replies play on the music stream (harmless). The self-updater must be off (`PANEL_UPDATE_URL=none`): it would fetch the official API-26 APK, signed by someone else.
- **Fire OS 6 needs a direct-boot-aware Home** to finish booting, which the Panel is since v0.1.486136 (it was our patch `techo5-panel/0002`). Before removing the Panel, set another direct-boot-aware Home first.
- **A second Home app stole the screen.** During `pm install -r`, Android briefly started another Home app that binds `@techo5.screen`, and TECHO5's screen and touch failed. Fix: disable other Home apps.
- **Replies need Home Assistant's url (TECHO5 v1.6.64 and later).** Every reply is fetched from the url Home Assistant gives for it, built on its internal url. If the Echo cannot reach that host (a tailnet-only Home Assistant, a certificate the Echo refuses), TECHO5 loses the first reply after each start and then asks for the 16 kHz stream until it restarts (log: `the reply could not be fetched from Home Assistant`). Patch `techo5/0012` fetches it through the address set up in TECHO5 instead (log: `Home Assistant's media fetched through this device's own address to it`).
- **Gestures:** swiping down from mid-screen is TECHO5's volume-down; settings open with a swipe from the very top edge.
- **toybox `date -u -D … -d` ignores `-u` while parsing.** It read a GMT header in local time, 12 h off. Parse with `TZ=UTC` and check the result formats back to the same string.
- **`pkill -f hostwatch` (or `-f` on any name) over SSH/adb kills your own shell.** Use the pid file or `pkill -x`.
- **The Show 5's clock doesn't survive a power cut.** It came back at the same date days in the past every time, and `hwclock -w` didn't help. Anything checking TLS certificates then fails, a Tailscale node included. hostwatch's LAN fallback exists for this.
- **hassmic updates reset `device.conf`**, including `KIOSK_PACKAGE`.
- **HA keys an ESPHome satellite's selects by MAC**, and case matters. Switching the same Echo between firmwares that report the MAC in different case created a new satellite without selects. Reloading the config entry fixed it.

## Network

- **hassmic's lockdown drops inbound LAN connections except a few ports.** Sendspin (8928) and the setup page (8181) are among the blocked. An earlier note claiming "every LAN port is admitted" was wrong.
- **TECHO5's own house announcements, calls and Drop In don't reach a technolexa Echo.** TECHO5 sends them device to device on its web port, 8181, and hassmic's lockdown drops 8181 (and Sendspin's 8928) from the LAN: checked from another Echo, only 6053 answered. The Panel can still send them (outbound to private addresses is allowed). Home Assistant's own announcements (`assist_satellite.announce`, and the built-in "broadcast …" sentence) go over the ESPHome API on 6053 and do work. hassmic opens extra inbound ports only for its kiosk app's ESPHome and admin ports and a DLNA range; a setting for extra ports would have to come from echo-dot-assist.
- **Home Assistant drops a second wake only when the phrase matches.** HA ignores a wake that arrives within 2 s of another with the same wake word phrase, whichever satellite sent it (`WAKE_WORD_COOLDOWN`). The Panel reports "Alexa (Amazon)". Two technolexa Echos therefore guard each other, but an Echo reporting another phrase for the same word (TECHO5's microWakeWord reports "Alexa") answers too.
- **Probing HA's `/api/` without a token** logs "Login attempt failed" and can trigger a ban. Use `/manifest.json`.

## Process

- **A background `build.sh` reset the work clone** under a patch that was committed only to a detached HEAD. It was recovered from the reflog. Edit patches only in the worktree ([updating.md](updating.md)).
- **`git format-patch -o patches/…` run with `git -C <clone>`** writes relative to the clone, not to this repository. Use absolute output paths.
