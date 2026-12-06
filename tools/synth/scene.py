#!/usr/bin/env python3
"""Render raw multi-microphone Echo recordings from a scene file (technolexa tools/synth, 2026-12-06).

  python3 -I scene.py render SCENE.toml [--variants N] [--seed S] [--out DIR] [--force] [--preview]
  python3 -I scene.py describe SCENE.toml [--seed S]     # what a render would place, no audio
  python3 -I scene.py check                              # self-tests of the acoustics

Output, per variant: <out>/<unit>/<scene>[-v<k>]/ (out: --out, $SYNTH_OUT or ~/.local/state/technolexa-synth; unit:
the scene's [device] unit, or the profile's name) with raw/rawdump-<t>.s24 + .json (TECHO5's raw dump format for the
device: S24_3LE, 16 kHz, its channels incl. REF), truth.jsonl (every sound placed: where, how loud, its words and the
wake word's end in the same clock as the chunks, the measured SNR at mic 0) and scene.json (the resolved scene). The
raw dumps go through any chain as a real dump would: ../replay/ (TECHO5's path, Amazon's front end, Pryon).

The scene file (TOML; JSON or YAML also read). Any value may instead be a random draw, made per variant and, for a
repeated source, per instance: {uniform = [a, b]}, {loguniform = [a, b]}, {normal = [mean, sd]}, {int = [a, b]},
{choice = [x, y, ...]} (choices may be tables), {by_variant = [x, y, ...]} (variant v takes item v mod n: a
level sweep). Lengths in metres, times in seconds, levels in dB.

  [scene]   name, seconds, chunk_seconds (60), seed, variants (1)
  [device]  profile ("cronos" | "biscuit", devices.toml), unit (a name for the output folder, e.g. the Echo whose
            calibration the replay will use), position [x, y, z], yaw_deg (the device's front, from the room's +x
            axis, counter-clockwise seen from above)
  [room]    size [x, y, z]; rt60 (s; wall absorption by Sabine) or absorption (0-1, one or six walls x0 x1 y0 y1 z0
            z1); order (image-source reflections, 6); tail (true: a late reverberant tail after the image sources,
            with the array's diffuse coherence); hf_damping (0-0.9: highs die faster); ir_seconds (0.9 * rt60)
  [[source]] one table per sound:
     id, kind (speech | wake | music | tv | noise | appliance | ...: a label), wake (true: a wake word to score),
     label/text (for the truth), probability (of being in a variant, 1)
     signal = one of
        {file = "x.wav"[, channels = 1|2, offset, duration]}   any format ffmpeg reads; a x.json beside it with
                                                               text/words/wake_end is used
        {pool = "dir/*.wav", pick = "cycle"|"random"}          one file per instance
        {index = "manifest.jsonl", root = "dir", where = {k = v | [v, ...]}, pick = "cycle"|"random"}
                                                               rows with file/text/words/wake_end (voicelib.py's
                                                               index)
        {generator = "noise"|"hum"|"engine"|"fan"|"kettle"|"music"|"tone"|"click"|"babble"|"silence", seconds, ...}
            noise: color (white|pink|brown|blue), band [lo, hi]      hum: f0 (50), harmonics, tilt
            engine: rpm (or [from, to]), cylinders, harmonics, noise  fan: rpm, blades, harmonics, noise
            kettle: boil_at (s), click (true)                         tone: freq   babble: pool/index, talkers
            music: bpm, key (Hz): pad chords, bass, melody, drums
            any generator: envelope = {rate (Hz), depth_db}: slow random level changes
        {raw = "glob of .s24", offset, duration}               real raw recordings of this device, mixed as they are
        {npy = "x.npy"}                                        a raw-level cut, (n, channels) in raw units
     field = "point" (default) | "diffuse" (a spherically isotropic field: the array's real inter-mic coherence) |
             "uncorrelated" (each mic its own: electrical hiss) | "raw" (signal already per channel)
     position = [x, y, z] | [[x,y,z], [x,y,z]] (one per channel of a stereo file) |
                {around = "device", distance, azimuth (deg, 0 = in front of the device, + to its left), height |
                 elevation}
     facing_deg (0 = facing the device, 180 = back to it), directivity a: (1-a) + a cos(angle) on the direct
             sound (0 omni; speech 0.3 = side -3 dB, back -8 dB); reflections get its average
     position: a random one is drawn again until it is inside the room, 0.25 m from the walls
     level = {dbfs = x}: active RMS at mic 0 of the whole sound, its room's reflections included (what a recording
             shows; field/raw: per mic), re full scale 2^23 |
             {at_1m_dbfs = x}: the source's own strength, its direct sound 1 m in front of it: farther, turned away
             or in a deader room is quieter at the mic (scene.py check prints the calibration) |
             {re = "other id", db = x}: x dB re that source's level | {gain_db = x}: raw/npy signals as recorded
     start, duration, loop, fade (0.02)
     repeat = {every, jitter, count, start, until}: many instances, each drawn anew (a pool's next file, a new spot)
  [playback] the Echo's own speaker: signal (as above), ref_dbfs (the REF channels' level: -26 = a Show 5 at 33 %
             volume), leak_db (mic 0 re REF, the profile's measured value by default), ref_delay_ms (how far the REF
             channels lead the echo; the profile's playback_ref_lead_ms by default), speaker_drive (0: a linear
             speaker; d > 0: a soft clipper tanh(d u)/d on what the speaker plays, u its REF level re full scale; the
             REF channels stay clean, as the loopback taps the amplifier's input. With the music generator: d 2 =
             -46/-34/-24 dB of distortion at REF -34/-28/-22, d 4 = -34/-24/-15; a guess, not measured), start, loop,
             room (true)

Levels measured on our recordings (devices.toml): a quiet living room -70 dBFS on mic 0; an "Alexa" at ~2 m -55 to
-58 (soft -71); a video game on the TV -50 (1 s frames -62 .. -44); TV -59; a Show 5 playing music at 33 %: REF -26,
mic 0 -43.

Physics kept simple and stated: shoebox rooms; frequency-independent wall absorption with a frequency-dependent tail;
a talker's directivity on the direct sound only (reflections get its average); no device body shadowing; static
sources; air absorption ignored. Inter-mic timing comes from the measured mic layouts (fractional delays, windowed
sinc). Measured impulse responses, where you have them, are the better path. Raw recordings of people mixed in as
beds are yours to keep private.
"""
import argparse
import glob
import itertools
import json
import math
import os
import shutil
import subprocess
import sys
import time
import tomllib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser('~')
OUT = os.environ.get('SYNTH_OUT', f'{HOME}/.local/state/technolexa-synth')
RATE = 16000
C = 343.0
FULL = float(1 << 23)
BASE_UNIX = 2_000_000_000          # synthetic chunks' clock, far from any real recording's
PAD = 32                           # samples of bulk delay in every impulse response (room for the sinc kernel)
K = 16                             # half length of the fractional-delay kernel
STFT_N, STFT_HOP = 1024, 512
SPEECH_DIRECTIVITY = 0.3           # (1-a) + a cos: side -3 dB, back -8 dB, about speech's broadband front-to-back



# ---- raw dumps ----

def read_s24(path, ch):
    b = np.fromfile(path, np.uint8)
    n = len(b) // (3 * ch)
    b = b[:n * 3 * ch].reshape(n, ch, 3).astype(np.int32)
    v = b[..., 0] | (b[..., 1] << 8) | (b[..., 2] << 16)
    return np.where(v >= 1 << 23, v - (1 << 24), v)


def write_s24(path, v):
    """(n, channels) raw units -> S24_3LE; returns the number of clipped samples."""
    clipped = int(((v > (1 << 23) - 1) | (v < -(1 << 23))).sum())
    u = (np.clip(np.rint(v), -(1 << 23), (1 << 23) - 1).astype(np.int64) & 0xFFFFFF).astype(np.uint32)
    out = np.stack([u & 0xFF, (u >> 8) & 0xFF, (u >> 16) & 0xFF], -1).astype(np.uint8)
    with open(path, 'wb') as f:
        f.write(out.tobytes())
    return clipped


def band_power(x):
    """Mean square per mic in 200-4000 Hz (the speech band)."""
    X = np.fft.rfft(x - x.mean(axis=0), axis=0)
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    m = (f >= 200) & (f <= 4000)
    return float((np.abs(X[m]) ** 2).sum() / len(x) ** 2 / x.shape[1])


def load_config(path):
    p = os.path.expanduser(path)
    with open(p, 'rb') as f:
        if p.endswith('.toml'):
            return tomllib.load(f)
        if p.endswith(('.yaml', '.yml')):
            import yaml
            return yaml.safe_load(f)
        return json.load(f)


def profiles():
    with open(os.path.join(HERE, 'devices.toml'), 'rb') as f:
        return tomllib.load(f)


# ---- random draws ----

DISTS = ('uniform', 'loguniform', 'normal', 'int', 'choice', 'by_variant')
_variant = [0]


def is_dist(v):
    return isinstance(v, dict) and len(v) == 1 and next(iter(v)) in DISTS


def draw(v, rng):
    if is_dist(v):
        k, a = next(iter(v.items()))
        if k == 'uniform':
            return float(rng.uniform(a[0], a[1]))
        if k == 'loguniform':
            return float(math.exp(rng.uniform(math.log(a[0]), math.log(a[1]))))
        if k == 'normal':
            return float(rng.normal(a[0], a[1]))
        if k == 'int':
            return int(rng.integers(a[0], a[1] + 1))
        if k == 'by_variant':
            return draw(a[_variant[0] % len(a)], rng)
        return draw(a[int(rng.integers(len(a)))], rng)
    if isinstance(v, dict):
        return {k: draw(x, rng) for k, x in v.items()}
    if isinstance(v, list):
        return [draw(x, rng) for x in v]
    return v


# ---- signals ----

_audio = {}


def load_audio(path, channels=1):
    path = os.path.expanduser(path)
    key = (path, channels)
    if key not in _audio:
        r = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', path, '-f', 'f32le', '-ac', str(channels),
                            '-ar', str(RATE), '-'], capture_output=True)
        if r.returncode:
            sys.exit(f'ffmpeg could not read {path}: {r.stderr.decode()[-300:]}')
        _audio[key] = np.frombuffer(r.stdout, '<f4').astype(np.float64).reshape(-1, channels)
    return _audio[key]


def smooth_band(f, lo=None, hi=None):
    g = np.ones_like(f)
    ff = np.maximum(f, 1e-3)
    if lo:
        g /= 1 + (lo / ff) ** 8
    if hi:
        g /= 1 + (ff / hi) ** 8
    return g


def color_filter(f, color='white', band=None):
    alpha = {'white': 0, 'pink': 1, 'brown': 2, 'red': 2, 'blue': -1, 'violet': -2}[color]
    h = np.maximum(f, 10.0) ** (-alpha / 2) if alpha else np.ones_like(f)
    if band:
        h = h * smooth_band(f, band[0], band[1])
    return h


def shaped_noise(n, rng, color='white', band=None):
    x = np.fft.rfft(rng.standard_normal(n))
    y = np.fft.irfft(x * color_filter(np.fft.rfftfreq(n, 1 / RATE), color, band), n)
    return y / (y.std() + 1e-12)


def slow_envelope(n, rng, rate=0.3, depth_db=6.0):
    """Slow random level changes: low-passed noise in dB, depth_db peak to peak about."""
    m = max(4, int(n / RATE * rate * 4) + 4)
    pts = rng.standard_normal(m)
    t = np.linspace(0, m - 1, n)
    env_db = np.interp(t, np.arange(m), pts)
    env_db = env_db / (np.abs(env_db).max() + 1e-12) * depth_db / 2
    return 10 ** (env_db / 20)


def gen_noise(n, rng, color='white', band=None, **_):
    return shaped_noise(n, rng, color, band)


def gen_hum(n, rng, f0=50.0, harmonics=8, tilt=0.6, **_):
    t = np.arange(n) / RATE
    y = sum(k ** -tilt * np.sin(2 * np.pi * k * f0 * t + rng.uniform(0, 2 * np.pi)) for k in range(1, harmonics + 1))
    return y / (y.std() + 1e-12)


def _drift(n, rng, base, jitter):
    walk = np.cumsum(rng.standard_normal(n // 160 + 2)) * jitter / 10
    return base * (1 + np.interp(np.arange(n) / 160, np.arange(len(walk)), walk))


def gen_engine(n, rng, rpm=2000.0, cylinders=4, harmonics=12, noise=0.4, jitter=0.01, **_):
    r0, r1 = (rpm, rpm) if not isinstance(rpm, list) else rpm
    rpm_t = _drift(n, rng, np.linspace(r0, r1, n), jitter)
    f = rpm_t / 60 * cylinders / 2                      # firing frequency, four-stroke
    ph = 2 * np.pi * np.cumsum(f) / RATE
    y = sum(k ** -0.8 * np.sin(k * ph / 2 + rng.uniform(0, 2 * np.pi)) for k in range(1, 2 * harmonics + 1))
    y = y / (y.std() + 1e-12) + noise * shaped_noise(n, rng, 'brown', [30, 2000])
    return y / (y.std() + 1e-12)


def gen_fan(n, rng, rpm=1500.0, blades=5, harmonics=6, noise=1.0, jitter=0.005, **_):
    f = _drift(n, rng, np.full(n, rpm / 60 * blades), jitter)
    ph = 2 * np.pi * np.cumsum(f) / RATE
    y = sum(k ** -1.0 * np.sin(k * ph + rng.uniform(0, 2 * np.pi)) for k in range(1, harmonics + 1))
    y = y / (y.std() + 1e-12) * 0.5 + noise * shaped_noise(n, rng, 'pink', [80, 6000])
    return y / (y.std() + 1e-12)


def gen_kettle(n, rng, boil_at=None, click=True, **_):
    """An electric kettle: a rumble and a hiss that swell, bubbles that grow denser, a steady boil, the click off."""
    secs = n / RATE
    b = boil_at if boil_at is not None else secs * 0.75
    t = np.arange(n) / RATE
    heat = np.clip(t / max(b, 1e-3), 0, 1) ** 2
    boil = (t >= b).astype(float)
    off = secs - 1.5 if click else secs + 1
    after = np.clip((t - off) / 1.2, 0, 1)
    level = (0.05 + 0.95 * heat) * (1 - after * 0.97)
    hiss = shaped_noise(n, rng, 'white', [700, 6500]) * (0.25 + 0.75 * heat + 0.4 * boil)
    rumble = shaped_noise(n, rng, 'brown', [40, 300]) * (0.3 + 0.7 * heat)
    y = (hiss + 0.6 * rumble) * level
    rate = 2 + 60 * heat + 80 * boil                     # bubbles per second
    count = rng.poisson(rate.mean() * secs)
    for at in rng.uniform(0, min(off, secs), count):
        i = int(at * RATE)
        if rng.uniform() > rate[i] / rate.max():
            continue
        f0 = rng.uniform(300, 1800)
        L = int(rng.uniform(0.004, 0.02) * RATE)
        tt = np.arange(L) / RATE
        y[i:i + L] += (rng.uniform(0.5, 2.0) * level[i] * np.sin(2 * np.pi * f0 * tt) * np.exp(-tt * rng.uniform(150, 600)))[:n - i]
    if click and off < secs:
        i = int(off * RATE)
        L = min(n - i, 300)
        y[i:i + L] += 8 * np.exp(-np.arange(L) / 30) * rng.standard_normal(L)
    return y / (y.std() + 1e-12)


def gen_tone(n, rng, freq=1000.0, **_):
    return np.sqrt(2) * np.sin(2 * np.pi * freq * np.arange(n) / RATE)


def gen_click(n, rng, **_):
    y = np.zeros(n)
    y[0] = 1.0
    return y


def gen_silence(n, rng, **_):
    return np.zeros(n)


def gen_babble(n, rng, talkers=4, **spec):
    y = np.zeros(n)
    for _ in range(int(talkers)):
        sig = pick_signal({k: v for k, v in spec.items() if k in ('pool', 'index', 'root', 'where')} | {'pick': 'random'},
                          rng, {})[0][:, 0]
        if len(sig) == 0:
            continue
        reps = int(np.ceil(n / len(sig))) + 1
        s = np.tile(sig, reps)
        o = int(rng.integers(0, len(sig)))
        seg = s[o:o + n]
        y += seg / (active_rms(seg) + 1e-12)
    return y / (y.std() + 1e-12)


def gen_music(n, rng, bpm=None, key=None, **_):
    """Synthetic pop-like music (2026-12-06): pad chords, plucked bass and melody, kick, snare and hi-hat. Not a
    recording: a broadband, rhythmic playback signal for echo-cancellation tests (the Echo's own speaker)."""
    bpm = float(bpm if bpm is not None else rng.uniform(85, 135))
    root = float(key if key is not None else 110 * 2 ** (rng.integers(0, 12) / 12))
    beat = 60 / bpm
    y_pad, y_bass, y_mel, y_drum = np.zeros(n), np.zeros(n), np.zeros(n), np.zeros(n)
    prog = [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]]     # I V vi IV
    penta = [0, 2, 4, 7, 9, 12, 14, 16]

    def note(buf, at, f, dur, harmonics, decay, attack=0.005, amp=1.0):
        i0 = int(at * RATE)
        L = min(int(dur * RATE), n - i0)
        if L <= 0:
            return
        t = np.arange(L) / RATE
        env = np.minimum(t / attack, 1) * np.exp(-t * decay)
        buf[i0:i0 + L] += amp * env * sum(k ** -1.2 * np.sin(2 * np.pi * k * f * t + rng.uniform(0, 6.3))
                                          for k in range(1, harmonics + 1) if k * f < RATE / 2.2)
    total, bar = n / RATE, 0
    while bar * 4 * beat < total:
        chord = prog[bar % 4]
        t0 = bar * 4 * beat
        for st in chord:
            note(y_pad, t0, root * 2 * 2 ** (st / 12), 4 * beat, 6, 0.4, attack=0.15, amp=0.5)
        for b in range(4):
            note(y_bass, t0 + b * beat, root / 2 * 2 ** (chord[0] / 12), beat * 0.9, 8, 4.0)
            for h in range(2):
                if rng.uniform() < 0.7:
                    note(y_mel, t0 + (b + h / 2) * beat, root * 4 * 2 ** ((chord[0] + penta[rng.integers(0, 8)]) / 12),
                         beat * 0.6, 5, 6.0, amp=rng.uniform(0.6, 1.0))
            at = t0 + b * beat
            i0 = int(at * RATE)
            L = min(int(0.25 * RATE), n - i0)
            if L > 0:
                t = np.arange(L) / RATE
                if b in (0, 2):
                    y_drum[i0:i0 + L] += 2.0 * np.sin(2 * np.pi * np.cumsum(40 + 80 * np.exp(-t * 30)) / RATE) * np.exp(-t * 18)
                else:
                    y_drum[i0:i0 + L] += 0.8 * shaped_noise(L, rng, 'white', [900, 6000]) * np.exp(-t * 25)
            for h in range(2):
                i0 = int((at + h * beat / 2) * RATE)
                L = min(int(0.05 * RATE), n - i0)
                if L > 0:
                    y_drum[i0:i0 + L] += 0.25 * shaped_noise(L, rng, 'white', [5000, 7800]) * np.exp(-np.arange(L) / RATE * 80)
        bar += 1
    norm = lambda v: v / (v.std() + 1e-12)
    y = norm(y_pad) * 0.5 + norm(y_bass) * 0.7 + norm(y_mel) * 0.5 + norm(y_drum) * 0.8
    return y / (y.std() + 1e-12)


GENERATORS = {'noise': gen_noise, 'hum': gen_hum, 'engine': gen_engine, 'fan': gen_fan, 'kettle': gen_kettle,
              'tone': gen_tone, 'click': gen_click, 'silence': gen_silence, 'babble': gen_babble, 'music': gen_music}


def active_rms(x):
    """RMS over the frames within 30 dB of the loud ones (an active speech level, close to plain RMS for noise)."""
    x = np.asarray(x, float)
    if x.ndim > 1:
        x = x.mean(axis=1)
    fr = x[:len(x) // 320 * 320].reshape(-1, 320)
    if len(fr) == 0:
        return float(np.sqrt((x ** 2).mean())) if len(x) else 0.0
    p = (fr ** 2).mean(1)
    top = np.percentile(p, 95)
    act = p[p > top / 1000] if top > 0 else p
    return float(np.sqrt(act.mean())) if len(act) else 0.0


_counters = {}


def sidecar(path):
    j = os.path.splitext(os.path.expanduser(path))[0] + '.json'
    return json.load(open(j)) if os.path.exists(j) else {}


def pick_signal(spec, rng, ctx, channels=1, key=None):
    """(audio (n, ch) float, meta) for a signal spec; meta: file, text, words [[s, e, w]], wake_end (s)."""
    pick = spec.get('pick', 'cycle')
    if 'file' in spec:
        a = load_audio(spec['file'], spec.get('channels', channels))
        meta = {'file': os.path.expanduser(spec['file']), **sidecar(spec['file'])}
    elif 'pool' in spec:
        files = sorted(glob.glob(os.path.expanduser(spec['pool'])))
        if not files:
            sys.exit(f'no files in pool {spec["pool"]}')
        i = _next(key, len(files), rng, pick)
        a = load_audio(files[i], spec.get('channels', channels))
        meta = {'file': files[i], **sidecar(files[i])}
    elif 'index' in spec:
        rows = index_rows(spec)
        i = _next(key, len(rows), rng, pick)
        row = rows[i]
        root = os.path.expanduser(spec.get('root', os.path.dirname(os.path.expanduser(spec['index']))))
        f = row['file'] if os.path.isabs(row['file']) else os.path.join(root, row['file'])
        a = load_audio(f, spec.get('channels', channels))
        meta = {**row, 'file': f}
    elif 'generator' in spec:
        g = spec['generator']
        if g not in GENERATORS:
            sys.exit(f'unknown generator {g} (have {", ".join(GENERATORS)})')
        n = int(round(spec.get('seconds', 30.0) * RATE))
        params = {k: v for k, v in spec.items() if k not in ('generator', 'seconds', 'envelope')}
        y = GENERATORS[g](n, rng, **params)
        if spec.get('envelope'):
            y = y * slow_envelope(n, rng, **spec['envelope'])
        a, meta = y[:, None], {'generator': g, **{k: v for k, v in params.items() if not isinstance(v, (list, dict))}}
    elif 'raw' in spec:
        files = sorted(glob.glob(os.path.expanduser(spec['raw'])))
        if not files:
            sys.exit(f'no raw files match {spec["raw"]}')
        a = np.concatenate([read_s24(f, ctx['n_ch']) for f in files]).astype(np.float64) / FULL
        meta = {'raw': files}
    elif 'npy' in spec:
        a = np.load(os.path.expanduser(spec['npy'])) / FULL
        meta = {'npy': os.path.expanduser(spec['npy'])}
    else:
        sys.exit(f'signal needs file, pool, index, generator, raw or npy: {spec}')
    o = int(round(spec.get('offset', 0) * RATE))
    d = spec.get('duration')
    a = a[o:o + int(round(d * RATE))] if d else a[o:]
    if o:
        meta['offset'] = spec['offset']
    return a, meta


def _next(key, n, rng, pick):
    if pick == 'random' or key is None:
        return int(rng.integers(n))
    i = _counters.get(key, 0)
    _counters[key] = i + 1
    return i % n


_index = {}


def index_rows(spec):
    path = os.path.expanduser(spec['index'])
    if path not in _index:
        _index[path] = [json.loads(l) for l in open(path) if l.strip()]
    where = spec.get('where', {})
    rows = [r for r in _index[path] if all((r.get(k) in v) if isinstance(v, list) else r.get(k) == v
                                           for k, v in where.items())]
    if not rows:
        sys.exit(f'no rows in {path} match {where}')
    return rows


# ---- geometry and acoustics ----

class Device:
    def __init__(self, prof, cfg):
        self.prof = prof
        self.pos = np.array(cfg['position'], float)
        yaw = math.radians(cfg.get('yaw_deg', 90.0))
        self.front = np.array([math.cos(yaw), math.sin(yaw), 0.0])
        self.right = np.array([math.sin(yaw), -math.cos(yaw), 0.0])
        self.up = np.array([0.0, 0.0, 1.0])
        self.yaw = yaw
        rel = np.array(prof['mics'], float)
        self.mics = self.pos + rel[:, :1] * self.right + rel[:, 1:2] * self.front + rel[:, 2:3] * self.up
        sp = np.array(prof.get('speaker', [0, 0, 0]), float)
        self.speaker = self.pos + sp[0] * self.right + sp[1] * self.front + sp[2] * self.up
        self.n_ch = len(prof['channels'])
        self.mic_ch = prof['mic_channels']
        self.ref_ch = prof['ref_channels']


def resolve_position(p, dev, room, margin=0.1):
    """(xyz inside the room, whether it had to be moved in): absolute or around the device."""
    if isinstance(p, dict):
        d = float(p.get('distance', 2.0))
        az = math.radians(float(p.get('azimuth', 0.0))) + dev.yaw
        if 'height' in p:
            z = float(p['height'])
            horiz = math.sqrt(max(d * d - (z - dev.pos[2]) ** 2, 0.0))
        else:
            el = math.radians(float(p.get('elevation', 0.0)))
            horiz, z = d * math.cos(el), dev.pos[2] + d * math.sin(el)
        xyz = np.array([dev.pos[0] + horiz * math.cos(az), dev.pos[1] + horiz * math.sin(az), z])
    else:
        xyz = np.array(p, float)
    lim = np.array(room['size'], float)
    clamped = np.clip(xyz, margin, lim - margin)
    return clamped, bool((np.abs(clamped - xyz) > 1e-9).any())


def place(spec, dev, room, rng, tries=50):
    """Draw a position spec until it falls inside the room (0.25 m from the walls, where a person can stand);
    a fixed or stereo spec is taken as given (moved in to 0.1 m if it is outside)."""
    for _ in range(tries if is_random(spec) else 1):
        p = draw(spec, rng)
        plist = p if (isinstance(p, list) and p and isinstance(p[0], list)) else [p]
        got = [resolve_position(q, dev, room, 0.25) for q in plist]
        if not any(c for _, c in got):
            break
    got = [resolve_position(q, dev, room) for q in plist]
    return [x for x, _ in got], [c for _, c in got]


def is_random(v):
    if is_dist(v):
        return True
    if isinstance(v, dict):
        return any(is_random(x) for x in v.values())
    if isinstance(v, list):
        return any(is_random(x) for x in v)
    return False


def room_betas(room):
    size = np.array(room['size'], float)
    V = float(np.prod(size))
    S = 2 * (size[0] * size[1] + size[0] * size[2] + size[1] * size[2])
    if 'absorption' in room:
        a = room['absorption']
        a = np.array(a if isinstance(a, list) else [a] * 6, float)
        rt60 = room.get('rt60', 0.161 * V / (S * a.mean()))
    else:
        rt60 = float(room.get('rt60', 0.5))
        a = np.full(6, min(0.99, max(0.01, 0.161 * V / (S * rt60))))
    return np.sqrt(1 - a), float(rt60), V, S


_kernel_taps = np.arange(-K, K + 1)


def add_delays(h, delays, amps):
    i0 = np.floor(delays).astype(int)
    frac = delays - i0
    idx = i0[:, None] + _kernel_taps[None, :]
    x = _kernel_taps[None, :] - frac[:, None]
    v = np.sinc(x) * (0.5 + 0.5 * np.cos(np.pi * x / (K + 1))) * amps[:, None]
    ok = (idx >= 0) & (idx < len(h))
    np.add.at(h, idx[ok], v[ok])


def coherence_mixer(mics, bins_hz, model='diffuse'):
    """A(f) with A A^H = the field's inter-mic coherence: sinc(2 f d / c) for a spherically isotropic field."""
    M = len(mics)
    if model == 'uncorrelated' or M == 1:
        return np.broadcast_to(np.eye(M), (len(bins_hz), M, M)).copy()
    d = np.linalg.norm(mics[:, None, :] - mics[None, :, :], axis=-1)
    G = np.sinc(2 * bins_hz[:, None, None] * d[None] / C)
    lam, V = np.linalg.eigh(G)
    return V * np.sqrt(np.maximum(lam, 0))[:, None, :]


def stft(x):
    w = np.sqrt(np.hanning(STFT_N + 1)[:-1])
    n = len(x)
    pad = np.concatenate([np.zeros(STFT_HOP), x, np.zeros(STFT_N + STFT_HOP)])
    frames = (len(pad) - STFT_N) // STFT_HOP + 1
    idx = np.arange(STFT_N)[None, :] + STFT_HOP * np.arange(frames)[:, None]
    return np.fft.rfft(pad[idx] * w, axis=1), n


def istft(X, n):
    w = np.sqrt(np.hanning(STFT_N + 1)[:-1])
    frames = X.shape[0]
    y = np.zeros(STFT_HOP * (frames - 1) + STFT_N)
    fr = np.fft.irfft(X, STFT_N, axis=1) * w
    for i in range(frames):
        y[i * STFT_HOP:i * STFT_HOP + STFT_N] += fr[i]
    return y[STFT_HOP:STFT_HOP + n]


def field_noise(mono, mics, model, rng):
    """Spread a mono signal over the mics as a diffuse (or uncorrelated) field: its short-time spectrum kept, the
    phases drawn anew for each mic, mixed to the field's inter-mic coherence."""
    S, n = stft(mono)
    f = np.fft.rfftfreq(STFT_N, 1 / RATE)
    A = coherence_mixer(mics, f, model)
    M = len(mics)
    Z = (rng.standard_normal((S.shape[0], S.shape[1], M)) + 1j * rng.standard_normal((S.shape[0], S.shape[1], M))) / np.sqrt(2)
    X = np.einsum('fij,tfj->tfi', A, Z) * np.abs(S)[:, :, None]
    # random phases spread each frame's energy evenly, so the sqrt-Hann overlap-add keeps half of it: x sqrt(2)
    return np.stack([istft(X[:, :, m], n) for m in range(M)], axis=1) * math.sqrt(2)


def impulse_responses(src, mics, room, facing=None, directivity=0.0, rng=None, free=False):
    """Room impulse responses from src to every mic: image sources (fractional delays, so the inter-mic timing is
    the real one) + an optional diffuse late tail. Returns (h (M, L), direct delay to mic 0 in samples, direct gain
    to mic 0)."""
    betas, rt60, V, S = room_betas(room)
    order = 0 if free else int(room.get('order', 6))
    L_max = int(round(room.get('ir_seconds', 0.9 * rt60) * RATE)) + PAD + K + 1
    size = np.array(room['size'], float)
    s = np.asarray(src, float)
    rngn = np.arange(-order, order + 1)
    grid = np.stack(np.meshgrid(rngn, rngn, rngn, indexing='ij'), -1).reshape(-1, 3)
    pos, amp, refl = [], [], []
    for q in itertools.product((0, 1), repeat=3):
        q = np.array(q)
        lo, hi = np.abs(grid - q), np.abs(grid)
        k = (lo + hi).sum(1)
        keep = k <= order
        g, lo, hi, k = grid[keep], lo[keep], hi[keep], k[keep]
        pos.append((1 - 2 * q) * s + 2 * g * size)
        amp.append(np.prod(betas[0::2][None, :] ** lo * betas[1::2][None, :] ** hi, axis=1))
        refl.append(k)
    pos, amp, refl = np.concatenate(pos), np.concatenate(amp), np.concatenate(refl)
    first = refl == 0
    pos, amp, refl = np.concatenate([pos[first], pos[~first]]), np.concatenate([amp[first], amp[~first]]), \
        np.concatenate([refl[first], refl[~first]])
    a = float(directivity)
    mean_dir = math.sqrt((1 - a) ** 2 + a * a / 3)
    M = len(mics)
    dists = np.linalg.norm(pos[None, :, :] - mics[:, None, :], axis=-1)       # (M, images)
    L = int(min(L_max, PAD + dists.max() / C * RATE + K + 2)) if free or not room.get('tail', True) else L_max
    h = np.zeros((M, L))
    for m in range(M):
        d = np.maximum(dists[m], 0.01)
        g = amp / d * mean_dir
        if facing is not None and a > 0:
            v = (mics[m] - s) / max(np.linalg.norm(mics[m] - s), 1e-6)
            g[0] = amp[0] / d[0] * max(0.05, (1 - a) + a * float(np.dot(facing, v)))
        elif a == 0:
            g[0] = amp[0] / d[0]
        delays = PAD + d / C * RATE
        keep = delays < L - K - 1
        add_delays(h[m], delays[keep], g[keep])
    d0 = float(np.linalg.norm(mics[0] - s))
    direct_gain = 1.0 / max(d0, 0.01)                                         # the direct sound at mic 0
    if facing is not None and a > 0:
        direct_gain *= max(0.05, (1 - a) + a * float(np.dot(facing, (mics[0] - s) / max(d0, 1e-6))))
    if not free and room.get('tail', True) and order > 0:
        mfp = 4 * V / S
        t_mix = int(PAD + max(order * mfp / C, d0 / C + 0.005) * RATE)
        if t_mix < L - 400:
            seg = h[:, max(PAD, t_mix - 320):t_mix]
            e = float((seg ** 2).mean()) if seg.size else 0.0
            n = L - t_mix
            tail = field_noise(rng.standard_normal(n), mics, 'diffuse', rng)
            f = np.fft.rfftfreq(n, 1 / RATE)
            hd = float(room.get('hf_damping', 0.4))
            t = np.arange(n) / RATE
            out = np.zeros_like(tail)
            edges = [0, 500, 1000, 2000, 4000, 8001]
            for lo, hi in zip(edges[:-1], edges[1:]):
                fc = (lo + hi) / 2
                rt = rt60 * max(0.1, 1 - hd * fc / 8000)
                mask = ((f >= lo) & (f < hi)).astype(float)
                band = np.fft.irfft(np.fft.rfft(tail, axis=0) * mask[:, None], n, axis=0)
                out += band * np.exp(-6.908 * t / rt)[:, None]
            out *= math.sqrt(e / max(float((out[:160] ** 2).mean()), 1e-30))
            ramp = np.minimum(1, np.arange(n) / 80)[:, None]
            h[:, t_mix:] += (out * ramp).T
    return h, PAD + d0 / C * RATE, direct_gain


def mic0_rms(a, irs, seconds=30):
    """Active RMS at mic 0 of a signal (n, ch) through its impulse responses (one per channel), the first 30 s."""
    n = min(len(a), seconds * RATE)
    y = sum(fftconv(a[:n, min(c, a.shape[1] - 1)], h[:1])[:, 0] for c, h in enumerate(irs))
    return active_rms(y)


def fftconv(x, h):
    """x (n,), h (M, L) -> (n + L - 1, M)."""
    n = len(x) + h.shape[1] - 1
    N = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, N)[None, :] * np.fft.rfft(h, N, axis=1), N, axis=1)[:, :n].T


# ---- a scene ----

class Instance:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def build(cfg, variant, seed, quiet=False):
    """Resolve the scene for one variant: every instance with its signal, place, gain and impulse responses."""
    rng = np.random.default_rng([seed, variant])
    _counters.clear()
    _variant[0] = variant
    scene = cfg.get('scene', {})
    total = float(draw(scene.get('seconds', 60), rng))
    cs = int(scene.get('chunk_seconds', 60))
    prof_name = cfg['device']['profile']
    prof = profiles()[prof_name]
    dcfg = draw(cfg['device'], rng)
    dev = Device(prof, dcfg)
    room = draw(cfg.get('room', {'size': [5, 4, 2.6], 'rt60': 0.5}), rng)
    ctx = {'n_ch': dev.n_ch}
    n_total = int(round(total * RATE))
    insts, levels = [], {}
    specs = list(cfg.get('source', []))
    # sources with an absolute level first, so the relative ones can refer to them
    specs.sort(key=lambda s: 1 if isinstance(s.get('level'), dict) and 're' in s['level'] else 0)
    for sp in specs:
        sid = sp.get('id', f'source{len(levels)}')
        if rng.uniform() > float(sp.get('probability', 1.0)):
            continue
        rep = sp.get('repeat')
        starts = []
        if rep:
            rep = draw(rep, rng)
            t = float(rep.get('start', 0.0))
            until = float(rep.get('until', total))
            count = int(rep.get('count', 10 ** 9))
            while t < until and len(starts) < count:
                starts.append(t + float(rng.uniform(-1, 1)) * float(rep.get('jitter', 0.0)))
                t += float(rep.get('every', 10.0))
        else:
            starts = [None]
        for k, st in enumerate(starts):
            r = draw({key: v for key, v in sp.items() if key not in ('repeat', 'signal')}, rng)
            sig_spec = draw(sp['signal'], rng)
            field = r.get('field', 'point')
            kind = r.get('kind', 'sound')
            wake = bool(r.get('wake', False))
            chans = 1
            positions = r.get('position')
            if field == 'point' and isinstance(positions, list) and positions and isinstance(positions[0], list):
                chans = len(positions)
            a, meta = pick_signal(sig_spec, rng, ctx, chans if field == 'point' else 1, key=f'{sid}')
            start = float(st if st is not None else r.get('start', 0.0))
            dur = r.get('duration')
            loop = bool(r.get('loop', False))
            if dur is None:
                dur = (total - start) if loop else len(a) / RATE
            dur = float(min(dur, total - start))
            if dur <= 0 or len(a) == 0:
                continue
            # words and the wake word's end, relative to the instance's start
            words = [list(w) for w in meta.get('words') or []]
            off = float(meta.get('offset', 0.0))
            if off:
                words = [[w[0] - off, w[1] - off, w[2]] for w in words if w[1] > off]
            ww = str(r.get('wake_word', 'alexa')).lower()
            wake_end = None
            if wake:
                hit = [w for w in words if str(w[2]).lower().strip('.,!?') == ww]
                wake_end = hit[0][1] if hit else meta.get('wake_end', r.get('wake_end'))
                if wake_end is None:
                    wake_end = min(0.8, dur)
                    meta['wake_end_guessed'] = True
            # a scored word must not straddle a chunk (chunks may be replayed one by one)
            if (wake or r.get('track')) and int(start // cs) != int(min(start + dur, total - 1e-6) // cs):
                start = (int(start // cs) + 1) * cs + 0.5
                if start + dur > total:
                    continue
            inst = Instance(id=sid, k=k, kind=kind, wake=wake, field=field, label=r.get('label', meta.get('text')),
                            text=meta.get('text'), words=words, wake_end=wake_end, meta=meta, audio=a, start=start,
                            dur=dur, loop=loop, fade=float(r.get('fade', 0.02)),
                            track=bool(wake or r.get('track') or kind in ('speech', 'wake', 'near')))
            # level
            lv = r.get('level', {'dbfs': -60.0})
            if 'dbfs' in lv:
                target = float(lv['dbfs'])
            elif 'at_1m_dbfs' in lv:
                if field != 'point':
                    sys.exit(f'{sid}: at_1m_dbfs is for point sources')
                target = None                                       # set below, from the place
            elif 're' in lv:
                if lv['re'] not in levels:
                    sys.exit(f'{sid}: level re "{lv["re"]}", which has no level of its own (or is not in this variant)')
                target = levels[lv['re']] + float(lv.get('db', 0.0))
            else:
                target = None
            if field == 'point':
                if positions is None:
                    sys.exit(f'{sid}: a point source needs a position')
                xyzs, moved = place(sp['position'], dev, room, rng)
                facing_deg = float(r.get('facing_deg', 0.0))
                directivity = float(r.get('directivity', SPEECH_DIRECTIVITY if kind in ('speech', 'wake', 'near') else 0.0))
                irs, delays, gains, places = [], [], [], []
                for xyz, clamped in zip(xyzs, moved):
                    to_dev = dev.pos - xyz
                    to_dev[2] = 0
                    base = math.atan2(to_dev[1], to_dev[0])
                    fy = base + math.radians(facing_deg)
                    facing = np.array([math.cos(fy), math.sin(fy), 0.0])
                    h, d0, g0 = impulse_responses(xyz, dev.mics, room, facing, directivity, rng,
                                                  free=bool(room.get('free', False)))
                    irs.append(h)
                    delays.append(d0)
                    gains.append(g0)
                    rel = xyz - dev.pos
                    az = (math.degrees(math.atan2(rel[1], rel[0]) - dev.yaw) + 180) % 360 - 180
                    places.append({'xyz': [round(float(v), 3) for v in xyz], 'distance_m': round(float(np.linalg.norm(rel)), 3),
                                   'azimuth_deg': round(az, 1), 'clamped': clamped})
                inst.irs, inst.delay0 = irs, float(np.mean(delays))
                inst.places = places
                inst.facing_deg, inst.directivity = facing_deg, directivity
                g_dir = float(np.mean(gains))
                at_mic = mic0_rms(a, irs)               # the whole sound at mic 0, its room included
                if 'at_1m_dbfs' in lv:                  # a fixed voice: distance, facing and room set the mic level
                    inst.gain = 10 ** (float(lv['at_1m_dbfs']) / 20) * FULL / max(active_rms(a), 1e-12)
                    target = 20 * math.log10(max(at_mic * inst.gain / FULL, 1e-12))
                else:
                    inst.gain = (10 ** (target / 20) * FULL / at_mic) if (target is not None and at_mic > 0) else 1.0
                inst.direct_dbfs = round(20 * math.log10(max(active_rms(a) * g_dir * inst.gain / FULL, 1e-12)), 1)
            else:
                inst.irs, inst.delay0, inst.places = None, 0.0, []
                if field == 'raw':
                    inst.gain = 10 ** (float(lv.get('gain_db', 0.0)) / 20) * FULL
                    if a.shape[1] != dev.n_ch:
                        sys.exit(f'{sid}: raw signal has {a.shape[1]} channels, {prof_name} has {dev.n_ch}')
                else:
                    ref = active_rms(a)
                    inst.gain = (10 ** (target / 20) * FULL / ref) if (target is not None and ref > 0) else FULL
            if target is not None and sid not in levels:
                levels[sid] = target
            inst.level_dbfs = target
            insts.append(inst)
    pb = None
    if cfg.get('playback'):
        p = draw(cfg['playback'], rng)
        a, meta = pick_signal(p['signal'], rng, ctx, 2)
        start = float(p.get('start', 0.0))
        loop = bool(p.get('loop', True))
        dur = float(min(p.get('duration', total - start if loop else len(a) / RATE), total - start))
        ref_db = float(p.get('ref_dbfs', -26.0))
        leak = float(p.get('leak_db', prof.get('playback_leak_db', -16.6)))
        h, d0, g0 = impulse_responses(dev.speaker, dev.mics, room, None, 0.0, rng, free=not p.get('room', True))
        leak_rms = mic0_rms(a.mean(axis=1, keepdims=True), [h])
        pb = Instance(id='playback', field='point', audio=a, start=start, dur=dur, loop=loop, fade=0.02, meta=meta,
                      drive=float(p.get('speaker_drive', prof.get('speaker_drive', 0.0))),
                      ref_gain=10 ** (ref_db / 20) * FULL / max(active_rms(a), 1e-12),
                      ref_delay=int(round(float(p.get('ref_delay_ms', prof.get('playback_ref_lead_ms', 0.0))) * RATE / 1000)),
                      irs=[h], gain=10 ** ((ref_db + leak) / 20) * FULL / max(leak_rms, 1e-12),
                      ref_dbfs=ref_db, leak_db=leak)
    return {'total': total, 'n_total': n_total, 'cs': cs, 'dev': dev, 'prof_name': prof_name, 'room': room,
            'insts': insts, 'playback': pb, 'rng': rng, 'unit': dcfg.get('unit'), 'name': scene.get('name', 'scene')}


def segment(inst, i0, i1, channels=None):
    """The instance's audio for its own samples [i0, i1) (looped, faded), shape (i1-i0, ch)."""
    a = inst.audio
    n = int(round(inst.dur * RATE))
    i0c, i1c = max(i0, 0), min(i1, n)
    out = np.zeros((i1 - i0, a.shape[1]))
    if i1c <= i0c:
        return out
    idx = np.arange(i0c, i1c)
    if inst.loop:
        idx = idx % len(a)
    else:
        ok = idx < len(a)
        idx = np.where(ok, idx, 0)
    seg = a[idx]
    if not inst.loop:
        seg = seg * (np.arange(i0c, i1c) < len(a))[:, None]
    fl = int(inst.fade * RATE)
    if fl > 0:
        pos = np.arange(i0c, i1c)
        w = np.minimum(1, np.minimum((pos + 0.5) / fl, (n - pos - 0.5) / fl))
        seg = seg * (0.5 - 0.5 * np.cos(np.pi * np.clip(w, 0, 1)))[:, None]
    out[i0c - i0:i1c - i0] = seg
    return out


def render_inst(inst, T0, T1, dev, rng_chunk):
    """Its contribution to the window [T0, T1) of the scene, shape (T1-T0, n_ch), or None."""
    s0 = int(round(inst.start * RATE))
    n = int(round(inst.dur * RATE))
    Lh = inst.irs[0].shape[1] if inst.irs else 0
    if s0 + n + Lh <= T0 or s0 >= T1:
        return None
    out = np.zeros((T1 - T0, dev.n_ch))
    if inst.field == 'point' or inst.id == 'playback':
        i0, i1 = T0 - s0 - Lh + 1, T1 - s0
        seg = segment(inst, i0, i1)
        if getattr(inst, 'drive', 0.0) > 0:            # the speaker's own distortion, which the REF channels lack
            d, rg = inst.drive, inst.ref_gain / FULL
            seg = np.tanh(d * seg * rg) / (d * rg)
        seg = seg * inst.gain
        for c, h in enumerate(inst.irs):
            x = seg.mean(axis=1) if len(inst.irs) == 1 else seg[:, min(c, seg.shape[1] - 1)]
            if not x.any():
                continue
            y = fftconv(x, h)                                   # covers [s0+i0, s0+i0+len)
            a = T0 - (s0 + i0)
            out[:, dev.mic_ch] += y[a:a + (T1 - T0)]
        return out
    seg = segment(inst, T0 - s0, T1 - s0)
    if inst.field == 'raw':
        out += seg * inst.gain
        return out
    mono = seg[:, 0] * inst.gain
    if not mono.any():
        return out
    out[:, dev.mic_ch] = field_noise(mono, dev.mics, 'uncorrelated' if inst.field == 'uncorrelated' else 'diffuse',
                                     rng_chunk)
    return out


def render_playback(pb, T0, T1, dev):
    out = render_inst(pb, T0, T1, dev, None)
    if out is None:
        return None
    s0 = int(round(pb.start * RATE)) - pb.ref_delay
    ref = segment(pb, T0 - s0, T1 - s0) * pb.ref_gain
    for i, ch in enumerate(dev.ref_ch):
        out[:, ch] += ref[:, min(i, ref.shape[1] - 1)]
    return out


def render(cfg_path, variants=None, seed=None, force=False, preview=False, out_root=OUT):
    cfg = load_config(cfg_path)
    sc = cfg.get('scene', {})
    seed = int(seed if seed is not None else sc.get('seed', 1))
    variants = int(variants or sc.get('variants', 1))
    for v in range(variants):
        S = build(cfg, v, seed)
        unit = S['unit'] or S['prof_name']
        name = S['name'] + (f'-v{v}' if variants > 1 else '')
        sd = os.path.join(out_root, unit, name)
        if os.path.exists(sd):
            if not force:
                sys.exit(f'{sd} exists (--force replaces it and everything scored from it)')
            if not os.path.realpath(sd).startswith(os.path.realpath(out_root) + os.sep):
                sys.exit(f'refusing to remove {sd}')
            shutil.rmtree(sd)
        os.makedirs(f'{sd}/raw')
        dev, cs = S['dev'], S['cs']
        base = BASE_UNIX + 100_000 * v
        n_chunks = int(math.ceil(S['n_total'] / (cs * RATE)))
        names, clipped = [], 0
        snr = {}
        prev = [] if preview else None
        for ci in range(n_chunks):
            T0, T1 = ci * cs * RATE, min(S['n_total'], (ci + 1) * cs * RATE)
            mix = np.zeros((T1 - T0, dev.n_ch))
            tracked = {}
            for j, inst in enumerate(S['insts']):
                y = render_inst(inst, T0, T1, dev, np.random.default_rng([seed, v, ci, j]))
                if y is None:
                    continue
                mix += y
                if inst.track:
                    tracked[j] = y[:, dev.mic_ch[0]].copy()
            if S['playback']:
                y = render_playback(S['playback'], T0, T1, dev)
                if y is not None:
                    mix += y
            for j, y0 in tracked.items():
                inst = S['insts'][j]
                a, b = event_window(inst)
                a, b = max(a, T0), min(b, T1)
                if b - a < 160:
                    continue
                ev = y0[a - T0:b - T0]
                rest = mix[a - T0:b - T0, dev.mic_ch[0]] - ev
                pe, pr = float((ev ** 2).mean()), float((rest ** 2).mean())
                be = band_power(ev[:, None])
                br = band_power(rest[:, None])
                snr[j] = (round(10 * math.log10(max(pe, 1e-30) / max(pr, 1e-30)), 1),
                          round(10 * math.log10(max(be, 1e-30) / max(br, 1e-30)), 1))
            start_unix = base + ci * cs
            nm = f'rawdump-{start_unix}'
            clipped += write_s24(f'{sd}/raw/{nm}.s24', mix)
            json.dump({'host': f'synthetic:{unit}', 'file': f'{nm}.s24', 'start_unix': start_unix,
                       'seconds': round((T1 - T0) / RATE, 3), 'channels': S['dev'].prof['channels'],
                       'format': 'S24_3LE', 'rate': RATE, 'source': 'technolexa tools/synth/scene.py',
                       'synthetic': {'scene': name, 'variant': v, 'seed': seed, 'chunk': ci}},
                      open(f'{sd}/raw/{nm}.json', 'w'), indent=1)
            names.append(nm)
            if prev is not None:
                prev.append(mix[:, dev.mic_ch[0]].copy())
        with open(f'{sd}/truth.jsonl', 'w') as f:
            for j, inst in enumerate(S['insts']):
                f.write(json.dumps(truth_row(inst, j, base, snr.get(j))) + '\n')
        json.dump({'device': unit, 'profile': S['prof_name'], 'scene': name, 'config': os.path.abspath(cfg_path),
                   'variant': v, 'seed': seed, 'base_unix': base, 'seconds': S['total'], 'chunk_seconds': cs,
                   'bed': names, 'room': S['room'], 'device_position': S['dev'].pos.tolist(),
                   'device_yaw_deg': round(math.degrees(S['dev'].yaw), 1),
                   'playback': None if not S['playback'] else {'ref_dbfs': S['playback'].ref_dbfs,
                                                               'leak_db': S['playback'].leak_db,
                                                               'speaker_drive': S['playback'].drive,
                                                               'meta': S['playback'].meta},
                   'clipped_samples': clipped, 'made': time.strftime('%Y-%m-%d %H:%M:%S')},
                  open(f'{sd}/scene.json', 'w'), indent=1, default=str)
        if prev is not None:
            write_preview(f'{sd}/preview-mic0.wav', np.concatenate(prev))
        n_wake = sum(i.wake for i in S['insts'])
        print(f'{sd}: {len(names)} chunks, {len(S["insts"])} sounds ({n_wake} wake words), {clipped} clipped samples')


def event_window(inst):
    """Samples where the event's SNR is measured: the wake word if known, else the whole sound."""
    s0 = inst.start * RATE + inst.delay0
    if inst.wake and inst.wake_end is not None:
        w = [x for x in inst.words if x[1] == inst.wake_end]
        a = (w[0][0] if w else max(0.0, inst.wake_end - 0.6))
        return int(s0 + a * RATE), int(s0 + inst.wake_end * RATE)
    return int(s0), int(s0 + inst.dur * RATE)


def truth_row(inst, j, base, snr):
    t0 = inst.start + inst.delay0 / RATE
    row = {'type': 'event', 'n': j, 'source': inst.id, 'instance': inst.k, 'kind': inst.kind, 'wake': inst.wake,
           'track': inst.track,
           'label': inst.label, 'text': inst.text, 'field': inst.field, 'start': round(t0, 3),
           'end': round(t0 + inst.dur, 3), 'level_dbfs': inst.level_dbfs,
           'direct_dbfs': getattr(inst, 'direct_dbfs', None),
           'snr_db': snr[0] if snr else None, 'snr_band_db': snr[1] if snr else None,
           'places': inst.places, 'facing_deg': getattr(inst, 'facing_deg', None),
           'words': [[round(t0 + w[0], 3), round(t0 + w[1], 3), w[2]] for w in inst.words],
           'meta': {k: v for k, v in inst.meta.items() if k not in ('words',) and not isinstance(v, (list, dict))}}
    if inst.wake:
        row['wake_end'] = round(t0 + inst.wake_end, 3)
        row['unix'] = base + row['wake_end']
        if inst.meta.get('wake_end_guessed'):
            row['wake_end_guessed'] = True
    else:
        row['unix'] = base + t0
    return row


def write_preview(path, x):
    peak = np.percentile(np.abs(x), 99.9) or 1.0
    y = np.clip(x / peak * 0.5 * 32767, -32767, 32767).astype('<i2')
    import wave
    with open(path, 'wb') as f, wave.open(f, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(y.tobytes())


def describe(cfg_path, seed=None, variant=0):
    cfg = load_config(cfg_path)
    seed = int(seed if seed is not None else cfg.get('scene', {}).get('seed', 1))
    S = build(cfg, variant, seed)
    dev = S['dev']
    print(f'{S["name"]} variant {variant} seed {seed}: {S["total"]:.0f} s, {S["prof_name"]} ({len(dev.mics)} mics) '
          f'at {dev.pos.tolist()} facing {math.degrees(dev.yaw):.0f}°, room {S["room"]}')
    for inst in S['insts']:
        pl = '; '.join(f'{p["distance_m"]} m at {p["azimuth_deg"]}°' + (' (clamped)' if p['clamped'] else '')
                       for p in inst.places) or inst.field
        lv = f'{inst.level_dbfs:.1f} dBFS' if inst.level_dbfs is not None else 'as recorded'
        what = inst.meta.get('text') or inst.meta.get('generator') or os.path.basename(str(inst.meta.get('file', '')))
        print(f'  {inst.start:7.2f}-{inst.start + inst.dur:7.2f} s  {inst.id}[{inst.k}] {inst.kind}'
              f'{" WAKE" if inst.wake else ""}: {what} | {pl} | {lv}')
    if S['playback']:
        print(f'  playback: REF {S["playback"].ref_dbfs} dBFS, mics {S["playback"].ref_dbfs + S["playback"].leak_db:.1f} dBFS')


# ---- self-tests ----

def gcc_lag(a, b, up=32):
    N = 4096
    X, Y = np.fft.rfft(a[:N * 16].reshape(-1, N), axis=1), np.fft.rfft(b[:N * 16].reshape(-1, N), axis=1)
    G = (X * np.conj(Y)).sum(0)
    G /= np.abs(G) + 1e-12
    cc = np.fft.irfft(G, N * up)
    cc = np.concatenate([cc[-up * 8:], cc[:up * 8 + 1]])
    return (np.argmax(cc) - up * 8) / up


def msc(a, b, freqs):
    S_ab = S_aa = S_bb = 0
    w = np.hanning(1024)
    for s in range(0, len(a) - 1024, 512):
        A, B = np.fft.rfft(a[s:s + 1024] * w), np.fft.rfft(b[s:s + 1024] * w)
        S_ab, S_aa, S_bb = S_ab + A * np.conj(B), S_aa + abs(A) ** 2, S_bb + abs(B) ** 2
    c = np.abs(S_ab) ** 2 / (S_aa * S_bb + 1e-30)
    f = np.fft.rfftfreq(1024, 1 / RATE)
    return [float(c[np.argmin(abs(f - x))]) for x in freqs]


def check():
    P = profiles()
    ok = True

    def say(name, good, detail):
        nonlocal ok
        ok &= good
        print(f'{"PASS" if good else "FAIL"}  {name}: {detail}')

    rng = np.random.default_rng(7)
    room_free = {'size': [8, 8, 4], 'rt60': 0.3, 'order': 0, 'tail': False, 'free': True}
    dev = Device(P['cronos'], {'position': [4, 4, 1.0], 'yaw_deg': 90})
    noise = rng.standard_normal(RATE * 5)
    spacing = float(np.linalg.norm(dev.mics[0] - dev.mics[1]))
    for az, want in ((90, -spacing / C * RATE), (0, 0.0), (-90, spacing / C * RATE), (45, -spacing / C * RATE * math.cos(math.radians(45)))):
        src, _ = resolve_position({'around': 'device', 'distance': 2.0, 'azimuth': az, 'height': 1.0}, dev, room_free)
        h, _, _ = impulse_responses(src, dev.mics, room_free, free=True)
        y = fftconv(noise, h)
        lag = gcc_lag(y[:, 0], y[:, 1])
        say(f'cronos inter-mic delay, source at {az:+d}°', abs(lag - want) < 0.08, f'{lag:+.3f} samples, geometry says {want:+.3f}')
    devb = Device(P['biscuit'], {'position': [4, 4, 1.0], 'yaw_deg': 90})
    src, _ = resolve_position({'around': 'device', 'distance': 2.0, 'azimuth': -90, 'height': 1.0}, devb, room_free)
    h, _, _ = impulse_responses(src, devb.mics, room_free, free=True)
    y = fftconv(noise, h)
    want = float((np.linalg.norm(devb.mics[0] - src) - np.linalg.norm(devb.mics[3] - src)) / C * RATE)
    lag = gcc_lag(y[:, 0], y[:, 3])
    say('biscuit MIC0-MIC3 delay, source at -90°', abs(lag - want) < 0.1, f'{lag:+.3f} samples, geometry says {want:+.3f}')
    room = {'size': [5.0, 4.0, 2.6], 'rt60': 0.5, 'order': 8, 'tail': True, 'hf_damping': 0.0, 'ir_seconds': 0.8}
    dev2 = Device(P['cronos'], {'position': [1.0, 2.0, 0.9], 'yaw_deg': 0})
    h, _, _ = impulse_responses([3.5, 2.6, 1.5], dev2.mics, room, None, 0.0, rng)
    e = h[0][PAD:] ** 2
    edc = 10 * np.log10(np.cumsum(e[::-1])[::-1] / e.sum() + 1e-30)
    i5, i25 = np.argmax(edc <= -5), np.argmax(edc <= -25)
    t20 = (i25 - i5) / RATE * 3
    say('reverberation time (T20 x 3), rt60 0.5 s', 0.38 <= t20 <= 0.65, f'{t20:.2f} s')
    cfg = {'scene': {'name': 'check', 'seconds': 10}, 'device': {'profile': 'cronos', 'position': [4, 4, 1.0], 'yaw_deg': 90},
           'room': room_free, 'source': [{'id': 'n', 'signal': {'generator': 'noise', 'seconds': 10}, 'position': [4, 6, 1.0],
                                         'level': {'dbfs': -50}}]}
    S = build(cfg, 0, 1)
    y = render_inst(S['insts'][0], 0, 10 * RATE, S['dev'], None)
    lvl = 10 * math.log10((y[:, 0] ** 2).mean() / FULL ** 2)
    say('level of a point source at mic 0, free field, asked -50 dBFS', abs(lvl + 50) < 0.5, f'{lvl:.2f} dBFS')
    lroom = {'size': [5.5, 4.2, 2.5], 'rt60': 0.5}
    cfg2 = {'scene': {'name': 'check', 'seconds': 10}, 'device': {'profile': 'cronos', 'position': [0.3, 2.1, 0.75], 'yaw_deg': 0},
            'room': lroom, 'source': [{'id': 'n', 'signal': {'generator': 'noise', 'color': 'pink', 'seconds': 10},
                                       'position': {'around': 'device', 'distance': 3.0, 'azimuth': 30, 'height': 1.4},
                                       'level': {'dbfs': -55}},
                                      {'id': 'd', 'field': 'diffuse', 'signal': {'generator': 'noise', 'seconds': 10},
                                       'level': {'dbfs': -60}}]}
    S2 = build(cfg2, 0, 1)
    for inst, want in zip(S2['insts'], (-55, -60)):
        y = render_inst(inst, 0, 10 * RATE, S2['dev'], np.random.default_rng(3))
        lvl = 10 * math.log10((y[:, 0] ** 2).mean() / FULL ** 2)
        say(f'level at mic 0, {inst.field} source in a room (rt60 0.5 s), asked {want} dBFS', abs(lvl - want) < 0.6,
            f'{lvl:.2f} dBFS' + (f' (direct sound {inst.direct_dbfs} dBFS)' if inst.field == 'point' else ''))
    # calibration of at_1m_dbfs: our Show 5's recordings of "Alexa" at about 2 m in a living room: -55 to -58 dBFS at mic 0
    voice = {'generator': 'noise', 'color': 'pink', 'band': [100, 6000], 'seconds': 8}
    rows = []
    for name, room_c in (('living room 5.5x4.2x2.5 m, rt60 0.5', lroom),
                         ('kitchen 4.0x3.5x2.6 m, rt60 0.45', {'size': [4.0, 3.5, 2.6], 'rt60': 0.45})):
        for d in (1.0, 2.0, 3.0):
            c3 = {'scene': {'name': 'cal', 'seconds': 8}, 'device': {'profile': 'cronos', 'position': [0.3, room_c['size'][1] / 2, 0.8], 'yaw_deg': 0},
                  'room': room_c, 'source': [{'id': 'v', 'kind': 'speech', 'signal': voice,
                                              'position': {'around': 'device', 'distance': d, 'azimuth': 0, 'height': 1.5},
                                              'level': {'at_1m_dbfs': 0.0}}]}
            i3 = build(c3, 0, 1)['insts'][0]
            rows.append(f'{name}, {d:.0f} m: total {i3.level_dbfs:+.1f} dB, direct {i3.direct_dbfs:+.1f} dB')
    print('INFO  at_1m_dbfs = 0 gives at mic 0 (facing the Echo):\n        ' + '\n        '.join(rows))
    d = field_noise(rng.standard_normal(RATE * 30), devb.mics, 'diffuse', rng)
    dist = float(np.linalg.norm(devb.mics[0] - devb.mics[3]))
    got = msc(d[:, 0], d[:, 3], [500, 1500, 3000])
    want = [float(np.sinc(2 * f * dist / C) ** 2) for f in (500, 1500, 3000)]
    say(f'diffuse field coherence, mics {dist * 100:.1f} cm apart (500/1500/3000 Hz)',
        all(abs(g - w) < 0.12 for g, w in zip(got, want)), f'{[round(g, 2) for g in got]} vs {[round(w, 2) for w in want]}')
    u = field_noise(rng.standard_normal(RATE * 30), devb.mics, 'uncorrelated', rng)
    got = msc(u[:, 0], u[:, 6], [300, 1000, 3000])
    say('uncorrelated field coherence', all(g < 0.05 for g in got), f'{[round(g, 3) for g in got]}')
    cfg['source'].append({'id': 'k', 'signal': {'generator': 'kettle', 'seconds': 8}, 'position': {'around': 'device', 'distance': {'uniform': [1, 3]}, 'azimuth': {'uniform': [-90, 90]}},
                          'level': {'re': 'n', 'db': 3}})
    a1 = render_inst(build(cfg, 0, 5)['insts'][1], 0, RATE * 10, S['dev'], None)
    a2 = render_inst(build(cfg, 0, 5)['insts'][1], 0, RATE * 10, S['dev'], None)
    say('same seed, same audio', bool(np.array_equal(a1, a2)), 'identical' if np.array_equal(a1, a2) else 'differs')
    print('all passed' if ok else 'SOME FAILED')
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('step', choices=['render', 'describe', 'check'])
    ap.add_argument('scene', nargs='?')
    ap.add_argument('--variants', type=int)
    ap.add_argument('--variant', type=int, default=0, help='describe: which variant')
    ap.add_argument('--seed', type=int)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--preview', action='store_true', help='also write preview-mic0.wav (normalised, to listen to)')
    ap.add_argument('--out', default=OUT, help='output root (default $SYNTH_OUT or ~/.local/state/technolexa-synth)')
    a = ap.parse_args()
    if a.step == 'check':
        sys.exit(0 if check() else 1)
    if not a.scene:
        ap.error('a scene file is needed')
    if a.step == 'describe':
        describe(a.scene, a.seed, a.variant)
    else:
        render(a.scene, a.variants, a.seed, a.force, a.preview, a.out)


if __name__ == '__main__':
    main()
