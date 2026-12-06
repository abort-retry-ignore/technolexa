# Replay tools: an Echo's audio chains on a PC

Offline harnesses for comparing wake word chains on the same recordings, with no device in the loop (synthetic
recordings to feed them: [`../synth/`](../synth/README.md)):

- TECHO5's built-in microphone path;
- microWakeWord with either feature front end;
- the Echo's own factory front end (Amazon's `libasp.so`), directly or through a FrankenASP External ASP helper;
- Amazon's wake word engine (`libpryon.so`).

Input is the raw capture TECHO5 dumps (`echo N > /run/techo5/rawdump`): every channel as read, S24_3LE at 16 kHz,
the microphones first, then the two loopback channels.

**Nothing of Amazon's is here.** The firmware code runs from the owner's own OTA, unpacked on the PC. Never publish
that root, the unit's calibration (`/proc/idme/miccal.*`) or recordings of people.

| File | What it does |
| --- | --- |
| `sandbox.py` | The shared sandbox: bubblewrap + qemu-arm with the firmware's `/system` and `/vendor` as `/`, an optional `/proc/idme` (calibration) and `/proc/cpuinfo` |
| `asp_replay.c` + `asp-replay.py` | The factory front end's ASR pipeline over a raw dump (`asp_parameterized_init`, `asp_create_pipeline` type 0, `asp_process` on 128-frame quanta). No echo reference. Checked on the Echo Show 5 2nd gen (`cronos`) and the Echo Dot 2 (`biscuit`) |
| `nobinder_shim.c` | LD_PRELOAD for libraries that start binder while they load (biscuit's `libshm.so` aborts without it): hands them `/dev/zero`, answers the version and refuses every transaction |
| `asp-child.py` | A FrankenASP helper (`asp1-child`) fed TECHO5's External ASP protocol: the ASP1 descriptor, READY, then 320-frame blocks in and 320 samples out. This is what runs the helpers' echo reference (Speaker pipeline) |
| `pryon-replay.py` | Amazon's wake word engine over WAVs at real time with the firmware's model set, through `../ntt_probe.c`. One JSON line per keyword event |
| `pryon-native.py` | Amazon's wake word networks without the emulator: converts a model set's int8 layers to float ONNX and scores WAVs in onnxruntime, ~60–80× real time per thread. A screen in front of Pryon, not Pryon: none of its decision logic, watermark veto included. Needs `pip install onnx onnxruntime kaldi-native-fbank numpy`. **The converted models are Amazon's weights: keep them private** |
| `techo5-harness/` | TECHO5's own code as test binaries for the PC: the built-in microphone path with its echo canceller and leveler (`t5-mic-*.test`), and the microWakeWord detector (`t5-detect.test`) |

## Setting up

1. **The firmware root.** Take the Echo's full OTA (the build the unit runs) and unpack its system image; block
   OTAs need `system.new.dat` converted first. Put `system/` and `vendor/` (if separate) in one folder: that folder
   is the root. FrankenASP's `asp-extractor extract` gives the front end's files alone. Pryon needs the whole
   `/system` (`libpryon.so` and `/system/local/models/keyword/...`).
2. **qemu and bubblewrap.** Install `qemu-user-static` and `bubblewrap` (unprivileged user namespaces). Copy
   `qemu-arm-static` into the root as `qemu-arm`, or pass `--qemu` each time.
3. **ARM binaries** (Android NDK r28c, into `tools/replay/build/`):
   ```sh
   CC=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/armv7a-linux-androideabi21-clang
   $CC -O2 -fPIE -pie -o build/asp_replay asp_replay.c -ldl
   $CC -O2 -fPIC -shared -o build/nobinder_shim.so nobinder_shim.c -ldl
   $CC -O2 -fPIE -pie -o build/ntt_probe ../ntt_probe.c -ldl
   ```
   FrankenASP's helpers build with its own scripts (`platforms/<board>/build_bionic.sh`).
4. **From your own Echo** (keep both private):
   - `/proc/idme/miccal.0` … `.N` and `board_id`, copied into a folder for `--idme`. Without them the front end
     runs uncalibrated.
   - `/proc/cpuinfo`, for `--cpuinfo`.
5. **TECHO5's harness:** `techo5-harness/build.sh` (Go; checks out the TECHO5 tag `upstream.json` pins).

## Running

```sh
# Amazon's front end (Echo Dot 2: 9 channels), then Amazon's wake word on its output
python3 -I asp-replay.py session.s24 session.asp.wav --rootfs ROOT --channels 9 --idme MICCAL
python3 -I pryon-replay.py --rootfs ROOT --cpuinfo CPUINFO --probe build/ntt_probe session.asp.wav > events.jsonl

# The same through FrankenASP's helper, with the loopback as the echo reference
python3 -I asp-child.py session.s24 session.helper.wav --child asp1-child --shim nobinder.so \
    --cfg asp.cfg.transformed --rootfs ROOT --idme MICCAL --channels 9 --mics 7

# TECHO5's built-in path ("in.s24 out.wav" lines, processed in order as one stream), then microWakeWord on WAVs
T5_LIST=list.txt build/t5-mic-dot.test -test.run TestT5ReplayToWAV -test.v
T5_WAVS=wavs.txt T5_MODELS=<TECHO5's installed wake models> TECHO5_WAKE_FRONTEND=exact \
    build/t5-detect.test -test.run TestT5ScoreWAVs
```

`t5-mic-cronos.test` is for the 2-microphone Shows. `TECHO5_WAKE_FRONTEND=approx` is TECHO5's default feature
front end on most boards. The detector prints, for each file, the stretches where its sliding average scored 0.3
or more; a wake is a stretch whose peak reaches TECHO5's default threshold (0.85, `config/wake.go`).

## Pitfalls we hit

- **Replay a session as one stream.** The factory front end adapts as it goes. Starting it afresh for every 60 s
  chunk cost the Echo Dot 2's front end many words: 108 of 230 against 129 as one stream. On the Show 5 it made no
  difference. Concatenate the dumps (`cat rawdump-*.s24`) and cut the output afterwards.
- **Screen with `pryon-native.py`, judge with Pryon.** Its score separated Pryon's accepts from the rest almost
  perfectly on our scenes, but a word near the line (or one Pryon vetoes) needs Pryon itself.
- **Feed Pryon at real time, and only a few streams at once.** Under qemu one stream takes about half a core. Once
  it falls ~7 s behind it drops audio ("Audio backlog size reset" in the log), and even before that, candidates
  vanish. `pryon-replay.py` warns and exits 3 when it sees a reset.
- **Amazon's metadata.** The factory output carries Amazon's records in each sample's lowest bit (it includes a
  clock, so two runs differ there). Pryon's wake word decisions did not depend on it: with the bit cleared or
  randomised, all 96 accepts we tried were kept at the same moments. Turn taking (`../ntt_probe.c -M`) was not
  tested that way. Compare front-end outputs on the top 15 bits.
- **The echo reference needs a helper.** `asp_replay` registers none. On the Echo Dot 2, FrankenASP's helper's
  Speaker pipeline worked only with `Pipelines.Speaker.Passthrough` set in `asp.cfg`, as on its Echo Show 8 (1st gen)
  platform.
- **The PID namespace is not optional.** bionic keeps a 16-bit owner thread id in its mutexes, so under qemu a pid
  above 65535 deadlocks. `sandbox.py` always gives the sandbox a fresh PID namespace.
