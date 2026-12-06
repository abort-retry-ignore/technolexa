#!/usr/bin/env python3
"""A library of synthetic "Alexa" clips (and near misses, chat and sound effects) for scene.py (technolexa tools/synth).

  python3 -I voicelib.py piper  [--voices a,b] [--speakers 0-49] [--sets wake,command,joined,stop,near,chat]
  python3 -I voicelib.py kokoro [--voices af_heart,bm_george] [--sets ...]
  python3 -I voicelib.py elevenlabs --voices ID,ID [--model eleven_multilingual_v2] [--sets ...] [--yes]
  python3 -I voicelib.py elevenlabs-voices [--search x]       # the account's voices (needs the key)
  python3 -I voicelib.py sfx "an electric kettle boiling, then the click" --seconds 20 [--n 3] [--yes]
  python3 -I voicelib.py check                                 # speech-to-text check of every new clip
  python3 -I voicelib.py list                                  # what the library holds

Piper and Kokoro run locally as Wyoming text-to-speech servers (--piper / --kokoro HOST:PORT, default
127.0.0.1:10200 and 127.0.0.1:10210; Piper's en_US-libritts_r-medium alone has 904 speakers). `check` sends each clip
to a Wyoming speech-to-text server (--stt, default 127.0.0.1:10300). ElevenLabs is an outside service: only text goes
to it; its key comes from $ELEVENLABS_API_KEY or --key-file (mode 600, never printed), and nothing is sent without
--yes (without it the command prints what it would send and the characters it would use). Don't clone anyone's voice
without their consent.

Library: --lib (default $VOICELIB or ~/.local/share/technolexa-voicelib)/<engine>/<voice>/<id>.wav (16 kHz mono
16-bit) + index.jsonl, one row per clip: id, file (relative to the library), engine, voice, speaker, text, kind (wake |
command | joined | stop | near: sounds like it, not it | chat: everyday talk, for other voices in the room),
wake (true if it holds the wake word), words [[start, end, word-or-phrase]], wake_end (s), wake_end_method
(alignment: ElevenLabs' character times | pause: the pause after "Alexa," in one synthesis | joined: "Alexa" and
the rest synthesised apart and joined, exact), seconds, rms_dbfs; after `check`: heard (the whole clip),
heard_wake / heard_rest (the clip cut at wake_end) and checked: true when the wake part is heard as "Alexa" and the
rest holds no "Alexa" (near misses and chat: no "Alexa" anywhere). Some voices say "Alexa" badly (Piper's
en_US-kristin: "Lexer"). scene.py reads it with signal = {index = "<lib>/index.jsonl", where = {kind = ["command",
"wake"], checked = true}}. Sound effects: <lib>/../technolexa-sounds/elevenlabs/<slug>-<n>.wav (+ .json with the
prompt), or --sounds.
"""
import argparse
import base64
import fcntl
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave

import numpy as np

HOME = os.path.expanduser('~')
LIB = os.environ.get('VOICELIB', f'{HOME}/.local/share/technolexa-voicelib')
SOUNDS = f'{HOME}/.local/share/technolexa-sounds'
KEYFILE = None                       # --key-file; else $ELEVENLABS_API_KEY
HOSTS = {'piper': ('127.0.0.1', 10200), 'kokoro': ('127.0.0.1', 10210), 'stt': ('127.0.0.1', 10300)}
RATE = 16000
WAKE = 'Alexa'

COMMANDS = ['what time is it', 'turn on the lights', "what's the weather like today", 'set a timer for ten minutes',
            'play some music', 'turn it down', 'add milk to the shopping list', 'how cold is it outside',
            'what day is it', 'turn off the kitchen light', 'tell me a joke', 'cancel the timer']
STOPS = ['stop', 'stop the timer', 'pause']
NEAR = ['Alexis.', 'A Lexus.', 'Alex.', 'Alaska.', 'Alexander.', 'Election.', 'Electra.', 'Relax, okay.',
        "I'll text her.", 'Alexis, what time is it?', 'A lexicon.', 'Alessa.']
JOIN_PAUSES = [0.35, 0.7, 1.2]
CHAT = ['Can you pass me the salt please?', "I think it's going to rain later.", 'Where did you put the car keys?',
        "Dinner's ready in five minutes.", 'Have you finished your homework yet?', 'Shall we watch a movie tonight?',
        "I'll be home a bit late tomorrow.", "That's the third time this week.", 'Turn that down, I can barely hear.',
        'Did you see the game last night?', 'We need to buy more bread.', "Let's go for a walk after lunch.",
        'Who left the door open?', 'Can you call your grandmother back?', "It's freezing in here."]


# ---- audio helpers ----

def to16k(pcm, rate, width=2, channels=1):
    """Raw PCM -> float mono 16 kHz (ffmpeg's resampler)."""
    fmt = {2: 's16le', 4: 's32le'}[width]
    r = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', fmt, '-ar', str(rate), '-ac', str(channels), '-i',
                        '-', '-f', 'f32le', '-ac', '1', '-ar', str(RATE), '-'], input=pcm, capture_output=True,
                       check=True)
    return np.frombuffer(r.stdout, '<f4').astype(np.float64)


def decode16k(data):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', '-', '-f', 'f32le', '-ac', '1', '-ar', str(RATE), '-'],
                       input=data, capture_output=True, check=True)
    return np.frombuffer(r.stdout, '<f4').astype(np.float64)


def speech_bounds(x, floor_db=-40.0):
    """First and last 10 ms frame within floor_db of the loudest frame: (start s, end s)."""
    fr = x[:len(x) // 160 * 160].reshape(-1, 160)
    e = 10 * np.log10((fr ** 2).mean(1) + 1e-12)
    on = np.nonzero(e > e.max() + floor_db)[0]
    if len(on) == 0:
        return 0.0, len(x) / RATE
    return on[0] * 0.01, (on[-1] + 1) * 0.01


def first_pause(x, after, min_gap=0.06, floor_db=-30.0):
    """Start of the first pause (>= min_gap s, frames floor_db under the loudest) after `after` s, or None."""
    fr = x[:len(x) // 160 * 160].reshape(-1, 160)
    e = 10 * np.log10((fr ** 2).mean(1) + 1e-12)
    quiet = e < e.max() + floor_db
    run, start = 0, None
    for i in range(int(after / 0.01), len(quiet)):
        if quiet[i]:
            if run == 0:
                start = i
            run += 1
            if run * 0.01 >= min_gap:
                return start * 0.01
        else:
            run = 0
    return None


def trim(x, pre=0.15, post=0.25):
    s, e = speech_bounds(x)
    a, b = max(0, int((s - pre) * RATE)), min(len(x), int((e + post) * RATE))
    return x[a:b], s - a / RATE


def save_wav(path, x):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    peak = float(np.abs(x).max()) or 1.0
    y = x / peak * 0.7 if peak > 0.98 else x
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as f, wave.open(f, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.clip(y * 32767, -32767, 32767).astype('<i2').tobytes())
    return y


def rms_dbfs(x):
    return round(20 * math.log10(math.sqrt(float((x ** 2).mean())) + 1e-12), 1)


# ---- engines ----

def wyoming_tts(server, text, voice, speaker=None):
    """Synthesize over the Wyoming protocol; float mono 16 kHz."""
    v = {'name': voice}
    if speaker is not None:
        v['speaker'] = str(speaker)
    s = socket.create_connection(HOSTS[server], timeout=120)
    s.sendall((json.dumps({'type': 'synthesize', 'data': {'text': text, 'voice': v}}) + '\n').encode())
    f = s.makefile('rb')
    fmt, pcm = None, bytearray()
    while True:
        line = f.readline()
        if not line:
            raise RuntimeError(f'{voice}: connection closed before audio-stop')
        hdr = json.loads(line)
        data = hdr.get('data') or {}
        if hdr.get('data_length'):
            data.update(json.loads(f.read(hdr['data_length'])))
        payload = f.read(hdr['payload_length']) if hdr.get('payload_length') else b''
        t = hdr['type']
        if t == 'audio-start':
            fmt = data
        elif t == 'audio-chunk':
            fmt = fmt or data
            pcm += payload
        elif t == 'audio-stop':
            break
        elif t == 'error':
            raise RuntimeError(f'{voice}: {data.get("text")}')
    s.close()
    return to16k(bytes(pcm), fmt['rate'], fmt.get('width', 2), fmt.get('channels', 1))


def eleven_key():
    if not KEYFILE:
        k = os.environ.get('ELEVENLABS_API_KEY', '').strip()
        if not k:
            sys.exit('no ElevenLabs key: set ELEVENLABS_API_KEY or pass --key-file (a file holding only the key, mode 600)')
        return k
    if not os.path.exists(KEYFILE):
        sys.exit(f'no key file {KEYFILE}')
    if os.stat(KEYFILE).st_mode & 0o077:
        sys.exit(f'{KEYFILE} is readable by others: chmod 600 it')
    return open(KEYFILE).read().strip()


def eleven(method, path, body=None, accept='application/json'):
    req = urllib.request.Request('https://api.elevenlabs.io' + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'xi-api-key': eleven_key(), 'Content-Type': 'application/json',
                                          'Accept': accept, 'User-Agent': 'technolexa-voicelib'})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f'ElevenLabs {path.split("?")[0]}: HTTP {e.code}: {e.read()[:400].decode(errors="replace")}')


def eleven_tts(text, voice, model, seed, settings):
    """(float mono 16 kHz, word times [[s, e, word]]) from text-to-speech with timestamps."""
    body = {'text': text, 'model_id': model, 'seed': seed}
    if settings:
        body['voice_settings'] = settings
    r = json.loads(eleven('POST', f'/v1/text-to-speech/{voice}/with-timestamps?output_format=pcm_16000', body))
    x = np.frombuffer(base64.b64decode(r['audio_base64']), '<i2').astype(np.float64) / 32768
    al = r.get('alignment') or r.get('normalized_alignment') or {}
    words, cur = [], None
    for ch, s, e in zip(al.get('characters', []), al.get('character_start_times_seconds', []),
                        al.get('character_end_times_seconds', [])):
        if ch.isalnum() or ch in "'-":
            cur = [s, e, ch] if cur is None else [cur[0], e, cur[2] + ch]
        elif cur is not None:
            words.append(cur)
            cur = None
    if cur is not None:
        words.append(cur)
    return x, [[round(a, 3), round(b, 3), w] for a, b, w in words]


# ---- the library ----

def items(sets):
    out = []
    if 'wake' in sets:
        out += [('wake', f'{WAKE}{p}', None, None) for p in ('.', '?', '!')]
    if 'command' in sets:
        out += [('command', f'{WAKE}, {c}.', c, None) for c in COMMANDS]
    if 'joined' in sets:
        out += [('joined', f'{WAKE}. … {c}.', c, p) for c, p in zip(COMMANDS[:6], JOIN_PAUSES * 2)]
    if 'stop' in sets:
        out += [('stop', f'{WAKE}, {c}.', c, None) for c in STOPS]
    if 'near' in sets:
        out += [('near', t, None, None) for t in NEAR]
    if 'chat' in sets:
        out += [('chat', t, None, None) for t in CHAT]
    return out


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:40]


def library_ids():
    p = f'{LIB}/index.jsonl'
    return {json.loads(l)['id'] for l in open(p)} if os.path.exists(p) else set()


def append_rows(rows):
    os.makedirs(LIB, mode=0o700, exist_ok=True)
    fd = os.open(f'{LIB}/index.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        for r in rows:
            f.write(json.dumps(r) + '\n')


def make_local(engine, voices, speakers, sets):
    have = library_ids()
    rows, n_fb = [], 0
    for voice in voices:
        for spk in speakers:
            tag = voice + (f'-s{spk}' if spk is not None else '')
            say = lambda t: wyoming_tts(engine, t, voice, spk)
            try:
                alone, _ = trim(say(f'{WAKE}.'), 0, 0)
            except Exception as e:
                print(f'{tag}: {e}', file=sys.stderr)
                continue
            for i, (kind, text, rest, pause) in enumerate(items(sets)):
                cid = f'{engine}/{tag}/{kind}-{i:02d}-{slug(rest or text)}'
                if cid in have:
                    continue
                method, words = None, []
                if kind == 'joined':
                    tail, _ = trim(say(rest[0].upper() + rest[1:] + '.'), 0, 0.25)
                    x = np.concatenate([np.zeros(int(0.15 * RATE)), alone, np.zeros(int(pause * RATE)), tail])
                    we = 0.15 + len(alone) / RATE
                    words = [[0.15, round(we, 3), 'alexa'], [round(we + pause, 3), round(len(x) / RATE - 0.25, 3), rest]]
                    method = 'joined'
                else:
                    x, lead = trim(say(text))
                    s, e = speech_bounds(x)
                    if kind in ('near', 'chat'):
                        words = [[round(s, 3), round(e, 3), text.strip('.?!').lower()]]
                    elif kind == 'wake':
                        words = [[round(s, 3), round(e, 3), 'alexa']]
                        method = 'alone'
                    else:
                        we = first_pause(x, s + 0.6 * len(alone) / RATE)
                        ok = we is not None and abs((we - s) - len(alone) / RATE) <= 0.4 * len(alone) / RATE
                        if ok:
                            nxt = speech_bounds(x[int((we + 0.05) * RATE):])[0] + we + 0.05
                            words = [[round(s, 3), round(we, 3), 'alexa'], [round(nxt, 3), round(e, 3), rest]]
                            method = 'pause'
                        else:                                      # no clear pause: join two syntheses instead
                            n_fb += 1
                            tail, _ = trim(say(rest[0].upper() + rest[1:] + '.'), 0, 0.25)
                            gap = 0.12
                            x = np.concatenate([np.zeros(int(0.15 * RATE)), alone, np.zeros(int(gap * RATE)), tail])
                            we = 0.15 + len(alone) / RATE
                            words = [[0.15, round(we, 3), 'alexa'], [round(we + gap, 3), round(len(x) / RATE - 0.25, 3), rest]]
                            method = 'joined'
                y = save_wav(f'{LIB}/{cid}.wav', x)
                row = {'id': cid, 'file': f'{cid}.wav', 'engine': engine, 'voice': voice, 'speaker': spk,
                       'text': text if kind != 'joined' else f'{WAKE}. {rest}', 'kind': kind,
                       'wake': kind not in ('near', 'chat'), 'words': words, 'seconds': round(len(y) / RATE, 3),
                       'rms_dbfs': rms_dbfs(y)}
                if row['wake']:
                    row['wake_end'] = words[0][1]
                    row['wake_end_method'] = method
                rows.append(row)
            append_rows(rows)
            print(f'{tag}: {len(rows)} clips so far', flush=True)
            rows = []
    print(f'{engine}: done; "Alexa, ..." without a clear pause, joined instead: {n_fb}')


def make_eleven(voices, model, sets, yes, settings):
    todo = [(v, it) for v in voices for it in items(sets)]
    texts = []
    for v, (kind, text, rest, pause) in todo:
        texts += [f'{WAKE}.', rest[0].upper() + rest[1:] + '.'] if kind == 'joined' else [text]
    chars = sum(len(t) for t in texts)
    if not yes:
        print(f'Would send {len(texts)} requests, {chars} characters of text (no audio), to ElevenLabs '
              f'text-to-speech-with-timestamps ({model}) for {len(voices)} voice(s). Add --yes to send.')
        return
    have = library_ids()
    for v in voices:
        rows = []
        for i, (kind, text, rest, pause) in enumerate(items(sets)):
            cid = f'elevenlabs/{v}/{kind}-{i:02d}-{slug(rest or text)}'
            if cid in have:
                continue
            seed = 1000 + i
            if kind == 'joined':
                a, wa = eleven_tts(f'{WAKE}.', v, model, seed, settings)
                b, wb = eleven_tts(rest[0].upper() + rest[1:] + '.', v, model, seed, settings)
                a, la = trim(a, 0.15, 0)                    # la: where the trimmed clip's speech starts
                b, lb = trim(b, 0, 0.25)
                x = np.concatenate([a, np.zeros(int(pause * RATE)), b])
                off = len(a) / RATE + pause                 # the second clip's start in x
                b0 = wb[0][0] if wb else 0.0                # its first word's time in its own (untrimmed) audio
                words = [[round(la, 3), round(len(a) / RATE, 3), 'alexa']] + \
                        [[round(off + lb + w[0] - b0, 3), round(off + lb + w[1] - b0, 3), w[2].lower()] for w in wb]
                method = 'joined'
            else:
                x, words = eleven_tts(text, v, model, seed, settings)
                x, _ = trim(x)
                s0 = speech_bounds(x)[0]
                first = words[0][0] if words else 0.0
                words = [[round(w[0] - first + s0, 3), round(w[1] - first + s0, 3), w[2].lower()] for w in words]
                method = 'alignment'
            y = save_wav(f'{LIB}/{cid}.wav', x)
            hit = [w for w in words if w[2].strip(".,!?'") == WAKE.lower()]
            row = {'id': cid, 'file': f'{cid}.wav', 'engine': 'elevenlabs', 'voice': v, 'model': model, 'seed': seed,
                   'voice_settings': settings, 'text': text if kind != 'joined' else f'{WAKE}. {rest}', 'kind': kind,
                   'wake': kind not in ('near', 'chat'), 'words': words, 'seconds': round(len(y) / RATE, 3), 'rms_dbfs': rms_dbfs(y)}
            if row['wake'] and hit:
                row['wake_end'] = hit[0][1]
                row['wake_end_method'] = method
            rows.append(row)
        append_rows(rows)
        print(f'elevenlabs {v}: {len(rows)} clips', flush=True)


def stt(x):
    """Transcript of float mono 16 kHz audio from a Wyoming speech-to-text server (--stt)."""
    pcm = (np.clip(x, -1, 1) * 32767).astype('<i2').tobytes()
    s = socket.create_connection(HOSTS['stt'], timeout=60)

    def send(t, data=None, payload=b''):
        h = {'type': t, 'data': data or {}}
        if payload:
            h['payload_length'] = len(payload)
        s.sendall((json.dumps(h) + '\n').encode() + payload)
    fmt = {'rate': RATE, 'width': 2, 'channels': 1}
    send('transcribe', {'language': 'en'})
    send('audio-start', fmt)
    for i in range(0, len(pcm), 3200):
        send('audio-chunk', fmt, pcm[i:i + 3200])
    send('audio-stop')
    f = s.makefile('rb')
    while True:
        line = f.readline()
        if not line:
            raise RuntimeError('speech-to-text closed the connection')
        h = json.loads(line)
        d = h.get('data') or {}
        if h.get('data_length'):
            d.update(json.loads(f.read(h['data_length'])))
        if h.get('payload_length'):
            f.read(h['payload_length'])
        if h['type'] == 'transcript':
            s.close()
            return d.get('text', '')


def has_wake(t):
    return WAKE.lower() in re.sub(r'[^a-z ]', '', t.lower()).split()


def check_lib():
    p = f'{LIB}/index.jsonl'
    rows = [json.loads(l) for l in open(p)]
    n = bad = 0
    for r in rows:
        if 'checked' in r:
            continue
        with wave.open(f'{LIB}/{r["file"]}') as w:
            x = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(np.float64) / 32768
        r['heard'] = stt(x)
        if r.get('wake') and r.get('wake_end'):
            we = int(r['wake_end'] * RATE)
            r['heard_wake'] = stt(np.concatenate([x[:we + 400], np.zeros(8000)]))
            r['heard_rest'] = stt(np.concatenate([np.zeros(4000), x[we:]])) if len(x) - we > 4000 else ''
            r['checked'] = has_wake(r['heard_wake']) and not has_wake(r['heard_rest'])
        else:
            r['checked'] = not has_wake(r['heard'])
        n += 1
        bad += not r['checked']
    tmp = p + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        for r in rows:
            f.write(json.dumps(r) + '\n')
    os.replace(tmp, p)
    print(f'checked {n} clips: {n - bad} pass, {bad} fail')
    from collections import Counter
    fails = Counter(r['voice'] for r in rows if r.get('checked') is False)
    if fails:
        print('  failures by voice:', dict(fails.most_common()))


def sfx(prompt, seconds, n, yes, influence, model):
    if not yes:
        print(f'Would send {n} sound-effect request(s) to ElevenLabs ({model}, {seconds} s, prompt {len(prompt)} '
              f'characters): "{prompt}". Add --yes to send.')
        return
    base = f'{SOUNDS}/elevenlabs/{slug(prompt)}'
    for i in range(n):
        body = {'text': prompt, 'duration_seconds': seconds, 'prompt_influence': influence, 'model_id': model}
        x = decode16k(eleven('POST', '/v1/sound-generation', body, accept='audio/mpeg'))
        save_wav(f'{base}-{i}.wav', x)
        json.dump({'prompt': prompt, 'seconds': seconds, 'prompt_influence': influence, 'model': model,
                   'made': time.strftime('%Y-%m-%d %H:%M:%S')}, open(f'{base}-{i}.json', 'w'), indent=1)
        print(f'{base}-{i}.wav')


def list_lib():
    p = f'{LIB}/index.jsonl'
    if not os.path.exists(p):
        print('the library is empty')
        return
    rows = [json.loads(l) for l in open(p)]
    from collections import Counter
    print(f'{len(rows)} clips in {LIB}')
    for k, v in sorted(Counter((r['engine'], r['kind']) for r in rows).items()):
        print(f'  {k[0]:11s} {k[1]:8s} {v}')
    print('  voices:', len({(r['engine'], r['voice'], r.get('speaker')) for r in rows}))
    m = Counter(r.get('wake_end_method') for r in rows if r.get('wake'))
    print('  wake end from:', dict(m))


def parse_speakers(s):
    if not s:
        return [None]
    out = []
    for part in s.split(','):
        a, _, b = part.partition('-')
        out += list(range(int(a), int(b) + 1)) if b else [int(a)]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('step', choices=['piper', 'kokoro', 'elevenlabs', 'elevenlabs-voices', 'sfx', 'check', 'list'])
    ap.add_argument('prompt', nargs='?')
    ap.add_argument('--voices')
    ap.add_argument('--speakers', help='multi-speaker Piper models: e.g. 0-49')
    ap.add_argument('--sets', default='wake,command,joined,stop,near,chat')
    ap.add_argument('--model', default=None)
    ap.add_argument('--stability', type=float)
    ap.add_argument('--style', type=float)
    ap.add_argument('--speed', type=float)
    ap.add_argument('--search')
    ap.add_argument('--seconds', type=float, default=20.0)
    ap.add_argument('--n', type=int, default=1)
    ap.add_argument('--influence', type=float, default=0.3)
    ap.add_argument('--yes', action='store_true', help='ElevenLabs: really send (it uses credits)')
    ap.add_argument('--lib', help='the library folder (default $VOICELIB or ~/.local/share/technolexa-voicelib)')
    ap.add_argument('--sounds', help='where sfx writes (default ~/.local/share/technolexa-sounds)')
    ap.add_argument('--key-file', help='ElevenLabs: a file holding only the key (default: $ELEVENLABS_API_KEY)')
    for k in HOSTS:
        ap.add_argument(f'--{k}', metavar='HOST:PORT', help=f'Wyoming server (default {HOSTS[k][0]}:{HOSTS[k][1]})')
    a = ap.parse_args()
    global LIB, SOUNDS, KEYFILE
    LIB, SOUNDS, KEYFILE = a.lib or LIB, a.sounds or SOUNDS, a.key_file
    for k in HOSTS:
        if getattr(a, k):
            h, _, p = getattr(a, k).rpartition(':')
            HOSTS[k] = (h or '127.0.0.1', int(p))
    sets = set(a.sets.split(','))
    if a.step == 'piper':
        voices = (a.voices or 'en_US-lessac-medium,en_US-amy-medium,en_GB-alba-medium,en_US-ryan-high,'
                  'en_GB-northern_english_male-medium,en_US-kristin-medium').split(',')
        make_local('piper', voices, parse_speakers(a.speakers), sets)
    elif a.step == 'kokoro':
        voices = (a.voices or 'af_heart,af_bella,am_michael,bf_emma,bm_george,am_puck').split(',')
        make_local('kokoro', voices, [None], sets)
    elif a.step == 'elevenlabs':
        if not a.voices:
            ap.error('--voices: ElevenLabs voice ids (elevenlabs-voices lists them)')
        settings = {k: v for k, v in (('stability', a.stability), ('style', a.style), ('speed', a.speed)) if v is not None}
        make_eleven(a.voices.split(','), a.model or 'eleven_multilingual_v2', sets, a.yes, settings or None)
    elif a.step == 'elevenlabs-voices':
        q = '?page_size=100' + (f'&search={urllib.request.quote(a.search)}' if a.search else '')
        for v in json.loads(eleven('GET', f'/v2/voices{q}')).get('voices', []):
            lab = v.get('labels') or {}
            print(v['voice_id'], v.get('name'), '|', ', '.join(f'{k} {x}' for k, x in lab.items()))
    elif a.step == 'sfx':
        if not a.prompt:
            ap.error('sfx needs a prompt')
        sfx(a.prompt, a.seconds, a.n, a.yes, a.influence, a.model or 'eleven_text_to_sound_v2')
    elif a.step == 'check':
        check_lib()
    else:
        list_lib()


if __name__ == '__main__':
    main()
