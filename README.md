# technolexa

The real [TECHO5](https://github.com/HuskerMinion/techo5) Panel running on an Echo's own Fire OS. It uses **Amazon's microphone processing and Amazon's wake word engine**, both from the device's own firmware. TECHO5 does everything else: screens, the Home Assistant voice satellite (ESPHome API), timers, alarms, announcements and Sendspin music.

**Status (2026-12-05):** in daily use on two Echo Show 5s, both Fire OS 6574.1 build 8149 under [echo-dot-assist](https://github.com/Gamer92000/echo-dot-assist) (hassmic): a **1st gen (`checkers`)** with its build 2026.11.24.013218 (beta), and since 2026-12-04 a **2nd gen (`cronos`)** with its release v2026.12.03.223434-beta. The same APK runs on both: techo5 v1.6.64 and techo5-panel v0.1.486563 with the patches here. No other model has been tried ([docs/other-echos.md](docs/other-echos.md)).

> Not affiliated with Amazon, TECHO5 or echo-dot-assist. Alexa and Echo are trademarks of Amazon. This repository contains **no Amazon code, firmware, models or calibration data**: the patched TECHO5 loads Amazon's libraries and models at run time from the device's own `/system`.

**AI agents: read [AGENTS.md](AGENTS.md) first.**

## Why

| Approach | Microphone processing | Wake word |
|---|---|---|
| Stock Echo | Amazon's (`libasp`: beamforming, echo cancellation) | Amazon's (`libpryon`), then cloud verification |
| TECHO5 on Linux | TECHO5's own | microWakeWord |
| [FrankenASP](https://github.com/dmit2k/frankenasp-v3) on TECHO5 Linux | Amazon's, run from the owner's firmware | microWakeWord; Amazon's only with TECHO5 patches (`0009` and `0011` here) or through Home Assistant ([comparison](docs/comparison.md)) |
| echo-dot-assist (hassmic) on Fire OS | Amazon's | Amazon's, on the device |
| **technolexa** | **Amazon's** (Fire OS's `VOICE_RECOGNITION` source) | **Amazon's**, on the device, inside TECHO5 |

Evidence so far, all small samples (one adult speaker, one room):
- **Wake word, same recordings:** 24 spoken "Alexa"s were replayed through each chain at real time, including quiet speech, speech from about 4 m, facing away, and a loud video game. TECHO5 as shipped (its own processing + microWakeWord) caught 5. Amazon's processing + Amazon's engine caught 20, with no false wakes on TV or in a quiet hour. Amazon's engine on TECHO5's processing caught 19. The engine is the big lever ([docs/comparison.md](docs/comparison.md)).
- **Same decisions off Fire OS:** Amazon's processing and engine, run outside Fire OS on an Echo Dot 2's raw microphones, decided like a Fire OS Dot 2 in the same place on 8 of 8 wakes.
- **Microphone processing, music playing:** FrankenASP's Show 8 test moved microWakeWord from 22/60 to 54/60 wakes with Amazon's processing.
- **The Dots:** our Echo Dots on hassmic have both Amazon pieces and almost never wake by mistake.

Which to choose, technolexa or TECHO5 Linux with Amazon's pieces: [docs/comparison.md](docs/comparison.md).

## How it fits together

| Layer | Owns |
|---|---|
| Fire OS (stock system image) | Microphones → Amazon's processing in the audio HAL → the `VOICE_RECOGNITION` capture source; the speaker path (which is the echo canceller's reference); `/system/lib/libpryon.so` and the wake word models in `/system/local/models/keyword/` |
| echo-dot-assist (hassmic) | Root, Alexa's apps disabled, the firewall (egress lock) and its watcher. Its own voice satellite is **off**: Fire OS gives the processed audio to one recorder only |
| TECHO5 Panel (`app.techo5.panel`) | Upstream TECHO5 daemon (`echod`) inside upstream techo5-panel's APK, built for Android 7.1 with the patches here. Everything a TECHO5 device does, plus a Pryon wake word backend |
| `device/hostwatch.sh` | The root duties hassmic's satellite did besides voice: clock from Home Assistant, Wi-Fi watch, Amazon's late daemons, firewall double check |

Details: [docs/architecture.md](docs/architecture.md).

## Repository

| Path | What |
|---|---|
| `build.sh`, `upstream.json`, `fetch-models.py` | Reproducible APK build: upstream techo5 + techo5-panel at pinned tag/commit pairs, `patches/` applied with `git am`, upstream's own `tools/build-apk.sh` |
| `patches/techo5-panel/` | `ABIS` from the environment, for an x86_64 emulator build. Upstream took our Android 7.1 (API 25) support (techo5-panel #14, techo5 #865, in the Panel since v0.1.486136) |
| `patches/techo5/` | 0001: Amazon's wake word engine (Pryon) as a TECHO5 wake backend. 0002: echo-dot-assist's word aligner, so the request starts where "Alexa" ends. 0003: Amazon's natural turn taking, **logged only** (research). 0004: the engine's decoder made again when it ends itself after a burst of detections. 0005: the engine told what the Echo plays (music, a reply, a ringing alarm), so it uses Amazon's lower thresholds then, as stock does. 0006: Amazon's front end told when a request is being heard (its listening mode), so its cancellers do not fade the talker out. 0007: only the word's own keyword wakes, so "Alexa, stop" is one wake. 0008: the stop and command words (still microWakeWord) on its exact feature front end. 0010: "Alexa, stop" stops what sounds at once, as on a stock Echo (the set's STOP right after the word, while music, a reply or a ring sounds). 0011 (TECHO5 Linux): the same wake word aligner as on Fire OS, run inside the helper, so requests start where the word ends. 0012: Home Assistant's own media (replies, announcements, converted streams) fetched through the address the Echo reaches Home Assistant at, so the full-rate replies of TECHO5 v1.6.64 work where Home Assistant's internal url is not reachable from the Echo (a tailnet-only Home Assistant). 0009 (TECHO5 Linux only, research): Amazon's engine through a helper process in a chroot holding the firmware's /system, so a TECHO5 Linux Echo can wake on it too |
| `device/` | `hostwatch.sh`, its config example and the hassmic hook that starts it |
| `tools/ntt_probe.c` | Research tool: Amazon's natural turn taking outside Alexa |
| `tools/pryon_stream.c` | Amazon's wake word engine on a live stream (stdin in, one line per result out), with the decoder made again after a burst; `-p name=value` sets client properties, `-c fd` changes them while it runs, `-a model.wa [-s adapt]` aligns each accept of its own word as the Fire OS backend does (build with `-DWAKEALIGN`, see its header), `-v` shows the threshold in use. Also the helper patches 0009 and 0011 run on TECHO5 Linux |
| `tools/replay/` | Offline harnesses for comparing wake word chains on the same raw recordings, on a PC: TECHO5's built-in microphone path and microWakeWord (both feature front ends) as test binaries, the Echo's factory front end directly or through a FrankenASP helper, and Amazon's engine, under bubblewrap + qemu-arm with the owner's own firmware, plus Amazon's wake word networks natively as a fast screen ([README](tools/replay/README.md)) |
| `tools/synth/` | Synthetic raw recordings: scenes (talkers, noises, the Echo's own music) rendered onto the measured microphone layouts of the Show 5 2nd gen and the Echo Dot 2, with ground truth, in TECHO5's raw dump format; a voice library of "Alexa" clips ([README](tools/synth/README.md)) |
| `docs/` | [install](docs/install.md), [architecture](docs/architecture.md), [gotchas](docs/gotchas.md), [updating](docs/updating.md), [rollback](docs/rollback.md), [turn taking](docs/turn-taking.md), [other Echos](docs/other-echos.md), [technolexa or TECHO5 Linux](docs/comparison.md), [testing](docs/testing.md) |

## Quick start

1. An Echo Show 5 1st gen on stock Fire OS with echo-dot-assist installed, following its own instructions.
2. `./build.sh` on a Linux PC → `~/.cache/technolexa/out/techo5-panel-fireos-<version>.apk`.
3. Follow [docs/install.md](docs/install.md).

## Credits

- **TECHO5 and techo5-panel** by HuskerMinion (MIT): everything you see and hear.
- **echo-dot-assist (hassmic)** by Gamer92000 (MIT): rooted Fire OS, the lockdown, the Pryon research, and the wake word aligner in patch 0002.
- **FrankenASP-v3** by dmit2k (MIT): Amazon's microphone processing on TECHO5 Linux.

## License

MIT ([LICENSE](LICENSE)). The patches change MIT-licensed upstream projects. Patch 0002 carries echo-dot-assist's `wakealign.c/.h` unchanged, with that project's licence inside the patch.
