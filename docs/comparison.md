# technolexa or TECHO5 Linux with Amazon's pieces?

Both ways can give an Echo Show 5 Amazon's microphone processing and Amazon's wake word, with TECHO5 doing the rest. This page compares them as they would run day to day, not as research setups. It was written in December 2026 from one Echo Show 5 1st gen (`checkers`) on technolexa and one Echo Show 5 2nd gen (`cronos`) on TECHO5 Linux with [FrankenASP](https://github.com/dmit2k/frankenasp-v3), in the same room. The samples are small: one adult speaker, one room, a few hours of TV and household noise.

## The two setups

- **technolexa** (this repository): stock Fire OS under echo-dot-assist (hassmic). Amazon's processing runs in Fire OS's audio system, and TECHO5 Panel records it. Amazon's wake word engine runs inside TECHO5 (patches `techo5/0001`, `0002`, `0004`, `0005`).
- **TECHO5 Linux + FrankenASP + Amazon's wake word:** TECHO5's own Linux, no Fire OS. Amazon's processing runs through TECHO5's **External ASP** interface with FrankenASP's helper. Amazon's wake word needs one of two things:
  - **A TECHO5 patch.** TECHO5 Linux has no way to take a wake from an outside engine: neither External ASP nor the add-on API carries one. It is also built without cgo, so it cannot load Amazon's Android library itself. Patches `techo5/0009` and `0011` add it: a Pryon backend that runs the engine and the aligner in a helper process (`tools/pryon_stream.c`), in a chroot holding the firmware's `/system` ([architecture.md](architecture.md)). Research grade: run on one Echo Show 5 2nd gen, with no installer, so you build TECHO5 and the helper yourself.
  - **Or Home Assistant in the middle:** "Wake word on Home Assistant" streams the microphones to HA all the time, and HA asks a Wyoming wake word service that runs Amazon's engine (on the Echo or elsewhere). This works without patches, but every wake then depends on HA and the network.

## What is the same

The wake word decisions are the same by construction. Both setups use the same files from the owner's firmware: the engine (`libpryon.so` is byte-identical across Echo models), the model set, the front-end mode, the converter gains and the unit's own microphone calibration (`/proc/idme/miccal*`).

We checked that this holds:
- Amazon's processing run outside Fire OS gives bit-identical output on the device and in a PC sandbox.
- The engine, run outside Fire OS on a Fire OS Echo's own processed stream, reported the same results that Echo logged live.
- An Echo Dot 2's raw microphones were replayed through the Dot 2's own processing and engine outside Fire OS. The result matched a Fire OS Dot 2 in the same place on 8 of 8 decisions.

What differs between our two Shows' wake counts is the unit and where it stands, not the system.

## Side by side (production setups)

| | technolexa | TECHO5 Linux + Amazon's pieces (with the TECHO5 patches) |
|---|---|---|
| Operating system | Fire OS (Android 7.1) underneath: Amazon's apps disabled, hassmic's firewall | TECHO5's own Linux, no Fire OS |
| Microphone processing | Amazon's, in Fire OS's audio system as stock | Amazon's, through External ASP + FrankenASP. If the helper fails, TECHO5 falls back to its own processing within 80 ms |
| Wake word | Amazon's engine and model, on the device | The same |
| Request start, wake delay | echo-dot-assist's word aligner, ~0.4 s after the word | The same aligner, in the helper (`0011`) |
| Microphone audio leaves the Echo | Only after a wake | Only after a wake (with HA in the middle: all the time) |
| Echo cancellation while it plays | Amazon's canceller. Its reference is Fire OS's own speaker path, as stock | Amazon's canceller. Its reference is TECHO5's software copy of what the speaker was sent: on these Shows the hardware loopback folds everything above 8 kHz down and can't be cancelled against. Measured once, at a third of full volume: 12 of 12 "Alexa"s caught. Louder not measured |
| Speaker sound | Amazon's speaker processing | TECHO5's own. Not compared |
| Amazon's turn taking | Works (logged only, [turn-taking.md](turn-taking.md)) | Accepts nothing, probably because Fire OS's listening-mode commands to the front end aren't sent |
| TECHO5 features | The Panel's set: no button events, no Bluetooth audio from TECHO5, no video player, no AirPlay or Spotify Connect, no firewall of its own (upstream `docs/panel.md`) | All of TECHO5's |
| TECHO5's own house announcements and calls | Sent, but not received: hassmic's firewall drops port 8181 from the LAN ([gotchas.md](gotchas.md)). Home Assistant's announcements work | Both ways |
| CPU for the same job | ~1.25 cores of 4 | ~0.8 cores of 2 online (measured 0.93 with the HA round trip, ~0.12 of it the round trip) |
| Memory available | ~620 MB of 1 GB, swap in use | ~780 MB |
| Updates | We rebuild with 10 patches per release (Panel's self-updater off) | We rebuild with the wake word patches each release (auto-install off), until upstream takes an outside-wake interface ([asked for](https://github.com/HuskerMinion/techo5/issues/866#issuecomment-7536622783)). Then none |
| Other glue | hassmic's firewall, `hostwatch.sh` (clock, Wi-Fi), hassmic's one-app internet slot, a way in for Sendspin and the setup page | A boot hook for the helper and the patched build, Amazon's libraries copied to `/data` (~37 MB) |
| Rollback | hassmic's own satellite in minutes; Fire OS stays installed | TECHO5's A/B slots; External ASP off gives TECHO5's own processing |
| Models | Any Echo echo-dot-assist supports (see [other-echos.md](other-echos.md)) | Only where FrankenASP has a helper: Show 8 2nd gen and Spot; a Show 5 2nd gen pre-release |

## Pros and cons

**technolexa**
- Pros: Amazon's audio stack exactly as Amazon runs it, echo cancellation and turn taking included; the wake happens on the device with nothing else in the way; proven for days and across reboots; works on any Echo echo-dot-assist supports, including models FrankenASP doesn't.
- Cons: Fire OS stays (an Android 7.1 nobody updates, with Amazon's services kept off by hassmic); the Panel lacks some TECHO5 features; about 50 % more CPU and less free memory; patches to carry for every release; dependence on hassmic's firewall and our glue.

**TECHO5 Linux + Amazon's pieces**
- Pros: no Fire OS; all of TECHO5; less CPU and more memory; possibly no patches later; TECHO5's own processing as a fallback.
- Cons: the wake word needs TECHO5 patches, or Home Assistant in the middle with the microphones streaming all the time; Amazon's libraries have to be copied onto the device; echo cancellation over its own playback is barely tested; no turn taking; only models FrankenASP supports.

## Evidence: wake words on the same recordings

24 spoken "Alexa"s from one adult: quiet room, about 2–4 m, facing away, a soft voice, and a loud video game. They were recorded raw (all microphones) on a Show 5 2nd gen and an Echo Dot 2, both on TECHO5 Linux, then replayed through each chain at real time:

| Chain | Wakes | False wakes (TV, quiet hour, game) |
|---|---|---|
| TECHO5 as shipped: its own processing + microWakeWord (default "approximate" feature front end, threshold 0.85) | 5/24 | 1 |
| TECHO5's processing + microWakeWord, "exact" feature front end (`TECHO5_WAKE_FRONTEND=exact`) | 11/24 | 1 |
| Amazon's processing + microWakeWord | 7–14/24 | 0–1 |
| TECHO5's processing + Amazon's engine | 19/24 | 0 |
| Amazon's processing + Amazon's engine | **20/24** | **0** |

The engine is the big lever: microWakeWord lost nearly every wake with the game on. Amazon's processing mattered for Amazon's engine on the Dot 2's 7 microphones (8/9 against 6/9), but not on the Show 5's 2.

## Still to show

- Echo cancellation and wakes over the Show's own music on TECHO5 Linux with FrankenASP, louder than a third of full volume.
- The TECHO5 Linux patches running for days, through reboots and updates.
- Both systems side by side in one spot, live.
