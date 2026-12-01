# Amazon's natural turn taking (research)

Amazon's wake word library has a second detector, **natural turn taking (NTT)**. It decides whether speech without the wake word is meant for the device, for example a follow-up question. It runs inside the keyword decoder of a model set that has `nttfusionconfig/`; the firmware's en-US ALEXA set has one. Patch `techo5/0003` runs it beside the Alexa wake word and **only logs it**: nothing acts on it.

## The interface (32-bit ARM, read off Fire OS 6574.1 build 8149)

- `PryonDecoder_SetNttConfiguration(decoder, mode)`: call it after the decoder exists and again after a model switch. Modes are 0 off, 1 conversation, 2 prompt, 3 visual attention (needs camera events; nothing happens on audio alone) and 4 listening. 5 is refused.
- `PryonApi_SetNttResultCallback`, `PryonApi_SetNttEndOfSpeechCallback`: `cb(decoderId, struct *)`, set once.
- Result struct:

  | Offset | Field |
  |---|---|
  | @0 | u64 begin sample |
  | @8 | u64 end sample |
  | @16 | i32 type (0 reject, 1 accept) |
  | @20 | u32 metadata size |
  | @24 | metadata pointer |
  | @28 | u32, meaning unverified |
  | @32 | u64 detection sample |
  | @40 | i32 active mode |

- **Metadata** is `JSON_GZ\0<decimal length>\0` followed by gzip JSON. The size field can be smaller than the header's length, so copy by the header. The JSON holds: `kwName` `_WAKEWORDFREE_`, sample indices, `nttMode`, `fusion_equation` (each rule accepted or rejected: `DVAD_SOS`, `DVAD_PB`, `UED_BRANCH1/2`, `WAIT_FOR_SID`, `SCD`, …), a speaker score against Alexa's own voice, and device metrics.
- The library reads Amazon's front-end metadata from the samples' low bits, so keep the audio unmodified.
- `tools/ntt_probe.c` runs all of this on WAV files on the device: `ntt_probe -M <mode> file.wav…`.

## Switching it on (patch 0003)

As root on the Echo. The file must stay owned by the app:

```sh
F=/data/data/app.techo5.panel/files/pryon-ntt
U=$(stat -c %u /data/data/app.techo5.panel)
echo 1 > $F; chown $U:$U $F; chmod 600 $F; restorecon $F     # 0, or rm the file: off
logcat -v time -s techo5 | grep 'turn taking'
```

The mode is re-read every 2 s of audio, so it changes live. Each result is logged (`Amazon's engine: turn taking …` with mode, rules, spans rejected since the last accept, Alexa-voice score, whether audio was playing) and kept whole in `files/ntt/` (newest 300). In conversation mode it costs about 4 % of a core.

## Findings (December 2026, TV on in the room, nobody talking to the device)

| Mode | Accepted as meant for the device | Rejected | End-of-speech results |
|---|---|---|---|
| Conversation | 5 of 25 spans (≈1.4 a minute) | 20 | none |
| Listening | ≈11 a minute | 0 | yes (the only mode that sends them) |
| Prompt | ≈14 a minute | 0 | none |

- **In conversation mode,** every accept had the speaker change detector rejecting (`SCD-`). Alexa-voice scores were 0.39–0.52.
- **Amazon's wake word** woke 0 times on the same TV audio.
- **Take-away:** on TV speech alone, conversation mode would take about 1 span in 7 inside a 6-second follow-up window. Listening and prompt mode accept nearly everything, so they need more context than audio.
- **Not yet measured:** behaviour inside a real conversation (the same speaker following up with the TV on).
