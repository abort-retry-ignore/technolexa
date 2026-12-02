# Gotchas

Each of these happened once. Don't repeat them.

## Audio and voice

- **Double echo cancellation made the Echo deaf during its own sounds.** Amazon's processing had already removed a timer ring (played at −13…−20 dBFS, heard at −47…−59). TECHO5's canceller on top made things worse, and no wake or stop word scored during the ring. Fix: TECHO5's echo cancellation off.
- **The wake tone clipped the request.** With its own canceller off, TECHO5 holds the microphones while the wake tone plays, and Fire OS plays it about 0.93 s late. STT got "10 seconds" for "set a timer for 10 seconds". Fix: wake word tone None.
- **"-xa" leaked into speech-to-text** ("So what time is it?", "Lex, I'll set a timer"). Amazon's reported word end comes 100–300 ms early for some voices. A loudness-only "pause after the word" patch did nothing measurable: when it has to decide, only about 150 ms of audio after the reported end exists. The aligner (patch 0002) fixed it by holding the accept 0.5 s.
- **Amazon's engine ends its own decoder after a burst of wake words.** libpryon refuses every push after "Defensively restarting Pryon decoder due to too many detection events in a short period of time"; the caller must make the decoder again (patch 0004). With the Show 5's en-US Alexa set it fired after 30 accepts in about 78 s (one "Alexa" every 2.6 s, replayed at real time); echo-dot-assist saw 12 on a Dot 3's set.
- **Silent replies.** HA's TTS URL pointed at an address outside the lockdown's private ranges, and the fetch timed out after 30 s. Fix: Streamed reply delivery, or a URL the Echo can reach.
- **"1:09" spoken as "one to nine"** by Piper `en_US-hfc_male-medium`. That's the voice, not the Echo: minutes with a leading zero are misread.

## Android and Fire OS

- **The Panel needed API 26.** Only five calls were unguarded (four `startForegroundService`, one notification channel), plus `Files.readAllBytes`. `USAGE_ASSISTANT` falls back to "unknown" usage on API 25, so replies play on the music stream (harmless). The self-updater must be off (`PANEL_UPDATE_URL=none`): it would fetch the official API-26 APK, signed by someone else.
- **Fire OS 6 needs a direct-boot-aware Home** to finish booting, which patch `techo5-panel/0002` provides. Before removing the Panel, set another direct-boot-aware Home first.
- **A second Home app stole the screen.** During `pm install -r`, Android briefly started another Home app that binds `@techo5.screen`, and TECHO5's screen and touch failed. Fix: disable other Home apps.
- **Gestures:** swiping down from mid-screen is TECHO5's volume-down; settings open with a swipe from the very top edge.
- **toybox `date -u -D … -d` ignores `-u` while parsing.** It read a GMT header in local time, 12 h off. Parse with `TZ=UTC` and check the result formats back to the same string.
- **`pkill -f hostwatch` (or `-f` on any name) over SSH/adb kills your own shell.** Use the pid file or `pkill -x`.
- **The Show 5's clock doesn't survive a power cut.** It came back at the same date days in the past every time, and `hwclock -w` didn't help. Anything checking TLS certificates then fails, a Tailscale node included. hostwatch's LAN fallback exists for this.
- **hassmic updates reset `device.conf`**, including `KIOSK_PACKAGE`.
- **HA keys an ESPHome satellite's selects by MAC**, and case matters. Switching the same Echo between firmwares that report the MAC in different case created a new satellite without selects. Reloading the config entry fixed it.

## Network

- **hassmic's lockdown drops inbound LAN connections except a few ports.** Sendspin (8928) and the setup page (8181) are among the blocked. An earlier note claiming "every LAN port is admitted" was wrong.
- **Probing HA's `/api/` without a token** logs "Login attempt failed" and can trigger a ban. Use `/manifest.json`.

## Process

- **A background `build.sh` reset the work clone** under a patch that was committed only to a detached HEAD. It was recovered from the reflog. Edit patches only in the worktree ([updating.md](updating.md)).
- **`git format-patch -o patches/…` run with `git -C <clone>`** writes relative to the clone, not to this repository. Use absolute output paths.
