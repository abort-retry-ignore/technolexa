# Synthetic raw audio: scenes rendered onto an Echo's microphones

Renders the raw multichannel capture an Echo would have recorded in a described scene, in TECHO5's raw dump format.
The scenes can hold:

- people saying "Alexa" from anywhere in the room, facing the Echo or not;
- other talkers, near misses, appliances, an engine outside, a TV;
- the Echo's own music, with its echo and a distorting speaker.

The output goes through the same chains as a real dump ([`../replay/`](../replay/README.md)), with ground truth for
every sound. It covers conditions you never recorded, every one repeatable from its seed.

| File | What it does |
| --- | --- |
| `scene.py` | The renderer. Room acoustics: image-source reflections with fractional delays, so the timing between mics is the real one, plus a diffuse tail with the array's coherence. A talker's directivity. Levels set at the mic or as the source's own strength. The Echo's own playback on its loopback channels and through its speaker, optionally distorting. Generated noises (fan, kettle, engine, hum, babble, music). Random draws per variant. `scene.py check` runs the acoustics' self-tests |
| `devices.toml` | The arrays: the Show 5 2nd gen (`cronos`, two mics 2.0 cm apart) and the Echo Dot 2 (`biscuit`, a 3.4 cm hexagon with a mic in the centre). Measured from raw recordings (arrival-time differences), with each Echo's speaker-to-mic leak and noise floor |
| `voicelib.py` | A library of "Alexa" clips and near misses from local text-to-speech (Piper, Kokoro over Wyoming) or ElevenLabs. Each clip comes with word times and the wake word's end, and `voicelib.py check` checks it with local speech-to-text |
| `scenes/*.toml` | Examples: a kitchen (fan, kettle, chat, near misses); the Echo's own music and a car outside; three echo-cancellation tests on the Dot 2 (`own-music`, `-distorted`, `-hard`) |

## Running

```sh
python3 -I tools/synth/voicelib.py piper                    # a voice library from a local Piper (Wyoming, :10200)
python3 -I tools/synth/voicelib.py check                    # speech-to-text check (Wyoming, :10300)
python3 -I tools/synth/scene.py check                       # acoustics self-tests
python3 -I tools/synth/scene.py describe tools/synth/scenes/own-music-hard.toml
python3 -I tools/synth/scene.py render tools/synth/scenes/own-music-hard.toml --preview
```

Output: `~/.local/state/technolexa-synth/<unit>/<scene>-v<k>/`, or `--out`:

- `raw/rawdump-<t>.s24` + `.json`, in 60 s chunks;
- `truth.jsonl`: every sound with its kind, words, the wake word's end, its level and SNR at mic 0, and where it was;
- `scene.json`;
- `preview-mic0.wav` with `--preview`.

Then replay the chunks through the chains with `../replay/`: concatenated into one stream for the factory front end.
Match each wake to `truth.jsonl` by the wake word's end. The chunks' clock starts at 2,000,000,000 (Unix seconds),
far from any real recording's.

Needs Python 3.11+, numpy and ffmpeg (for audio files), plus PyYAML only for YAML scenes.

## What it is good for, and what it isn't

- **How far it is checked.** The approach was first tried as a remix: real "Alexa"s, cut from quiet recordings and
  mixed into real noisy recordings of the same room. Those were caught at rates inside the real noisy words' range,
  for every chain. The room simulation itself is checked for timing, levels, reverberation time and coherence
  (`scene.py check`) and against measured levels, not against recordings of real rooms.
- **Rooms are shoeboxes and the physics is simple.** `scene.py`'s docstring lists the simplifications. Measured
  impulse responses would be better where you have them.
- **The speaker distortion is a model.** A soft clipper, not measured on any Echo.
- **The music generator is a broadband rhythmic test signal**, not a recording.
- **Raw recordings of people** can be mixed in as beds (`signal = {raw = ...}`). Keep those, and scenes built on them,
  private.

How we used it: [the Echo Dot 2 results](https://github.com/dmit2k/frankenasp-v3/pull/5) (Amazon's front end against
TECHO5's on game noise and on the Dot's own loud music).
