# Testing

How the patches were checked before they went on an Echo (December 2026), and how to check them yourself. Nothing here needs anyone at the Echo, so all of it works for a device you can only reach over the network.

## 1. Upstream's own tests (PC)

In the patched techo5 tree (the worktree from [updating.md](updating.md)), from `echod/`:

```sh
go test -tags panel ./...                                 # what techo5's CI runs for the Panel
go test -tags panel ./internal/feature/detect/... ./internal/feature/voice/... \
    ./internal/lib/wake/... ./internal/lib/wakealign/... ./internal/lib/asplisten/...   # the packages the patches touch
```

Cross-compile check for the Echo: `GOOS=android GOARCH=arm GOARM=7 CGO_ENABLED=1 CC=<NDK>/toolchains/llvm/prebuilt/linux-x86_64/bin/armv7a-linux-androideabi25-clang go vet ./internal/feature/detect ./internal/feature/voice ./internal/lib/asplisten`.

## 2. The Amazon engine's tests, off the Echo

The tests named `TestPryon*` (`internal/feature/detect/*_android_test.go`) load the real `libpryon.so`, so they need an Echo's firmware. They run on the Echo itself, or on a Linux PC in a sandbox that holds the firmware's `/system`:

1. **Your own firmware's `/system`**, from the Echo or from its OTA file, unpacked as echo-dot-assist's model page describes. Never share these files.
2. **A sandbox:** bubblewrap with that `/system` as the root, `/proc`, `/sys`, `/dev`, a tmpfs `/data`, and a static `qemu-arm` inside. Environment `LD_LIBRARY_PATH=/system/lib ANDROID_ROOT=/system ANDROID_DATA=/data`. Use a PID namespace: bionic's mutexes deadlock with PIDs above 65535 (echo-dot-assist `tools/qrun.sh`).
3. **The test binary:** `GOOS=android GOARCH=arm GOARM=7 CGO_ENABLED=1 CC=<…>/armv7a-linux-androideabi25-clang go test -c -o detect.test ./internal/feature/detect`, then run `/qemu-arm /detect.test -test.run TestPryon -test.v` inside the sandbox.
4. **Recordings**, 16 kHz mono 16-bit WAV, given through environment variables (each test skips without its own):

| Test | Needs | What it shows |
|---|---|---|
| `TestPryonDecoderRestart` (0004) | `TECHO5_PRYON_MANIFEST`, `TECHO5_PRYON_WAV`: "Alexa" every 2–3 s for a minute or more | The engine ends its decoder after a burst (30 accepts on the Show 5's set) and the backend makes it again: accepts go on to the end |
| `TestPryonClientProperties` (0005) | `TECHO5_PRYON_MANIFEST` | The library takes "what plays" at a load, at each change, and again after a restart |
| `TestPryonStopIsNoWake` (0007, 0010) | `TECHO5_PRYON_STOP_WAV` ("Alexa … stop." said `TECHO5_PRYON_STOP_TIMES` times) | One wake per "Alexa, stop", and with music playing one stop each: the set's `STOP` is not a wake, it stops what sounds |
| `TestPryonAlignedReplay` (0002, 0011) | `TECHO5_PRYON_ALIGN_WAV` (Amazon's processed stream with the word in it, a few minutes), `TECHO5_PRYON_ALIGN_DIR` (echo-dot-assist's `wakealign/`) | Logs where each wake's request starts on Fire OS's backend; run `tools/pryon_stream -a` on the same file in the same sandbox and compare its `AL` lines: they should match wake for wake |
| `TestPryonHelperStopReal` (0009, 0010; TECHO5 Linux, `go test` on the PC with `TECHO5_PRYON_ROOT` and `TECHO5_PRYON_HELPER` running `tools/pryon_stream` in the sandbox) | the same recording | The same through the helper |

A synthetic voice works for the last one: Piper's `en_US-hfc_male-medium` and `en_US-lessac-high` saying "Alexa... stop." were enough for the engine to report `ALEXA` then `STOP`. Feed recordings at real time: the engine decodes on threads of its own and drops audio when fed faster (the tests pace themselves).

Results from December 2026 (Show 5 firmware set under qemu): restart 39–40 accepts across the guard; properties taken; "Alexa, stop" twice, two wakes and (0010, music playing) two stops, in process and through the helper.

## 3. What a client property does: `tools/pryon_stream.c`

`pryon_stream -v -p AlarmState=1 < audio.raw` runs the engine on a stream with a client property set. With `-v` the library logs each accept's `{KWS}` line with the threshold in use. The same quiet "Alexa" on the Show 5's en-US set: `active_threshold=0.92` with nothing set, `0.84` with `AudioPlayerState=1`, `0.65` with `AlarmState=1`. A near miss's line shows the notify threshold (0.25), not the accept one.

## Comparing whole chains on recordings: `tools/replay/`

To compare wake word chains on the same recordings, use [`tools/replay/`](../tools/replay/README.md). It replays a
TECHO5 raw dump through TECHO5's built-in path and microWakeWord, and through the Echo's factory front end (directly
or through a FrankenASP helper) and Amazon's engine, all on a PC with the owner's own firmware.

## 4. On the Echo, without anyone there

After `pm install -r` (see [updating.md](updating.md)), watch `logcat -s techo5`:

| Check | How, remotely | Expect in the log |
|---|---|---|
| microWakeWord's front end (0008) | — | `wake words on microWakeWord front_end=exact` |
| The engine is up | — | `wake word on Amazon's engine id=amazon_alexa`, then the wake word select still "Alexa (Amazon)" in Home Assistant |
| Listening mode (0006) | Start a turn from Home Assistant: `assist_satellite.start_conversation` on the device's satellite with `preannounce: false` (with its volume at 0 it stays silent; an empty `start_message` makes HA's text-to-speech answer 500, which is harmless) | `Amazon's front end: listening mode on=true` when the turn opens, `on=false` when it ends |
| What plays (0005) | Play something on the device's media player at volume 0 (`media_player.play_media` with `media-source://tts/<tts entity>?message=…`), or set a one-off alarm two minutes ahead with the ring volume at 0 (`esphome.<node>_alarm_set`), stop it with the device's "Stop alarm or timer" button and delete it (`esphome.<node>_alarm_delete`) | `Amazon's engine: told what plays music=true …`, `alarm=true` while it rings, back to `false` |
| The service is reachable | `service call audiosignalprocessor 3 i32 146 i32 4 i32 0 i32 4` as root | `Result: Parcel(00000000 00000000 …)` |
| Replies from Home Assistant's url (0012) | A reply or announcement: the `start_conversation` above, or `assist_satellite.announce` at volume 0 | Once: `Home Assistant's media fetched through this device's own address to it given=<HA's internal url> fetched_from=<the address set up in TECHO5>`; never `the reply could not be fetched from Home Assistant`. A reply's `reply played … bytes= seconds=` gives about 96,000 bytes a second at 48 kHz (32,000 on the old 16 kHz stream) |

Only a person can check that wakes are actually heard better. Do that the next time someone is at the Echo: a long request said quietly from across the room, a wake over the Echo's own music, and "Alexa, stop" over a ringing timer.
