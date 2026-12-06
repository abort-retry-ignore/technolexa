#!/usr/bin/env python3
"""Amazon's wake word networks run natively on a PC, no ARM emulator: a fast screen before Pryon (technolexa
tools/replay, 2026-12-06).

  pip install onnx onnxruntime kaldi-native-fbank numpy
  python3 -I pryon-native.py convert --set SET_DIR --out CONVERTED_DIR
  python3 -I pryon-native.py score --set SET_DIR --converted CONVERTED_DIR [--threshold 0.9] [--npz OUT] WAV...
  python3 -I pryon-native.py inspect MODEL.onnx...

SET_DIR is a wake word model set from the Echo's own firmware, e.g. <root>/system/local/models/keyword/en-US/ALEXA
(see README.md for the firmware root). Nothing of Amazon's is in this file. **The converted models are Amazon's
weights in another format: keep them as private as the firmware, never publish them.**

The model sets are ONNX files. The Show 5 sets (Fire OS 8149/8151) have a shared streaming CNN encoder (64 log-mel
bands -> 100 numbers every 80 ms) and small heads on it; the ALEXA head is two LSTMs giving word scores and start/end.
The Echo Dot 2's set (8146) is one CNN + LSTM model on the features (every 60 ms). Their layers are Amazon's own
int8 "hybrid" operators (HybridGemm, HybridLSTM, HybridConv: int8 weights with a scale and a zero point per output
row, w = scale * (q - zero_point)), which standard tools can't run. `convert` rewrites them as ordinary float
MatMul / LSTM / Conv layers and fixes a few exporter quirks, so onnxruntime runs them on an x86 CPU at ~60-80x real
time per thread (Pryon under qemu: ~1.9x).

Pryon's own decision logic (its keyword search, the classifier, thresholds, the watermark veto, second opinions) is
compiled into libpryon.so and is not reproduced: this gives Amazon's network scores. Use it to screen many
recordings, and Pryon (pryon-replay.py) to judge the ones near the line.

How it compared with Pryon at real time (our scenes, 2026-12-06): the head keeps 16 slots (the Dot 2 set: 25) and the
runtime restarts slot k when step % slots == k, so each slot sees at most 1.28 s (inferred: without the staggered
restarts the agreement drops sharply). The keyword score's peak over the slots, ~0.5 s after Pryon's word end,
follows Pryon's classifier score (Pearson 0.83, ~0.04 higher) and separates Pryon's accepts from its rejections with
AUC 1.000 on Amazon's front end output (every accept >= 0.92), 0.999 on TECHO5's, 0.990 with the Dot 2 set. A
threshold of 0.9 kept every Pryon accept on Amazon's front end with either set and on TECHO5's with the Dot 2 set;
with the Show 5 set TECHO5's output needed 0.65 (one far word Pryon accepted at a native 0.666). What it can't see:
Pryon's watermark veto (one real human "Alexa" of ours that Pryon rejects as a watermark match scores like any other).

score prints one JSON line per peak of the ALEXA score over 0.3: {"file", "time" (s into the file), "peak",
"over" (peak >= --threshold)}. Input: 16 kHz mono 16-bit, what Pryon is fed (the front end's output).
"""
import argparse
import glob
import json
import os
import sys
import wave

import numpy as np

RATE = 16000


# ---- conversion ----

def dequant(init, w, s, zp):
    q = init[w].astype(np.float32)
    sc = init[s].astype(np.float32)
    z = init[zp].astype(np.float32)
    shp = sc.shape + (1,) * (q.ndim - sc.ndim)
    return sc.reshape(shp) * (q - z.reshape(shp))


def convert_model(src, dst, keep_hybrid=False):
    """keep_hybrid: leave Amazon's Hybrid* nodes as they are (only the other fixes), for exact.py-style runs in
    onnx's reference evaluator with numpy versions of those operators."""
    import onnx
    from onnx import helper, numpy_helper
    m = onnx.load(src)
    g = m.graph
    # some sets store the streaming buffers as empty initializers (shape only, "recurrent_state_initialization":
    # false): give them their zeros
    for k, t in enumerate(list(g.initializer)):
        if np.prod(t.dims) > 0 and not (t.raw_data or t.float_data or t.int32_data or t.int64_data or t.double_data):
            z = np.zeros(list(t.dims), helper.tensor_dtype_to_np_dtype(t.data_type))
            g.initializer[k].CopyFrom(numpy_helper.from_array(z, t.name))
    init = {t.name: numpy_helper.to_array(t) for t in g.initializer}
    new_nodes, new_inits, used = [], [], set()
    for n in g.node:
        at = {a.name: helper.get_attribute_value(a) for a in n.attribute}
        if keep_hybrid and n.op_type.startswith('Hybrid'):
            new_nodes.append(n)
        elif n.op_type == 'HybridGemm':
            w = dequant(init, n.input[1], n.input[2], n.input[3])           # [out, in]
            wt = f'{n.name}/W_float'
            new_inits.append(numpy_helper.from_array(np.ascontiguousarray(w.T), wt))
            mm = n.output[0] if len(n.input) < 6 or not n.input[5] else f'{n.name}/mm'
            new_nodes.append(helper.make_node('MatMul', [n.input[0], wt], [mm], name=f'{n.name}/MatMul'))
            if mm != n.output[0]:
                new_nodes.append(helper.make_node('Add', [mm, n.input[5]], [n.output[0]], name=f'{n.name}/Add'))
            used.update(n.input[1:5])
        elif n.op_type == 'HybridLSTM':
            W = dequant(init, n.input[1], n.input[2], n.input[3])
            R = dequant(init, n.input[5], n.input[6], n.input[7])
            new_inits += [numpy_helper.from_array(W, f'{n.name}/W'), numpy_helper.from_array(R, f'{n.name}/R')]
            ins = [n.input[0], f'{n.name}/W', f'{n.name}/R'] + list(n.input[9:])
            new_nodes.append(helper.make_node('LSTM', ins, list(n.output), name=n.name,
                                              hidden_size=at['hidden_size']))
            used.update(list(n.input[1:9]))
        elif n.op_type == 'HybridConv':
            w = dequant(init, n.input[1], n.input[2], n.input[3])
            kh, kw = at['kernel_shape']
            if w.ndim == 2:          # [out, in*kh*kw]: assume ONNX order (in, kh, kw)
                w = w.reshape(w.shape[0], -1, kh, kw)
            new_inits.append(numpy_helper.from_array(w, f'{n.name}/W'))
            ins = [n.input[0], f'{n.name}/W'] + ([n.input[5]] if len(n.input) > 5 and n.input[5] else [])
            keep = {k: v for k, v in at.items() if k in ('kernel_shape', 'strides', 'dilations', 'group', 'pads',
                                                          'auto_pad')}
            new_nodes.append(helper.make_node('Conv', ins, list(n.output), name=n.name, **keep))
            used.update(n.input[1:5])
        else:
            new_nodes.append(n)
    # Amazon's exporters bend a few ONNX rules that its runtime tolerates and onnxruntime doesn't:
    opset = max((o.version for o in m.opset_import if o.domain in ('', 'ai.onnx')), default=11)
    for n in new_nodes:
        axes_moved = ((n.op_type == 'ReduceSum' and opset >= 13) or
                      (n.op_type in ('ReduceMax', 'ReduceMin', 'ReduceMean', 'ReduceProd', 'ReduceL2') and opset >= 18))
        if axes_moved:                                    # axes as an attribute where the opset wants an input
            ax = [a for a in n.attribute if a.name == 'axes']
            if ax:
                name = f'{n.name}/axes'
                new_inits.append(numpy_helper.from_array(np.array(list(ax[0].ints), np.int64), name))
                n.attribute.remove(ax[0])
                while len(n.input) < 1:
                    n.input.append('')
                n.input.insert(1, name) if len(n.input) == 1 else n.input.__setitem__(1, name)
    # biscuit's set: the Tile that feeds the LSTMs their slots was exported with repeats [1, 1, 1] (folded at batch 1)
    # while the LSTM state has one row per slot (25); nemort fans the input out to every slot, as the Show's head's
    # Tile does explicitly (16): set the first repeat to the slot count
    slots = {d.dim_value for i in g.input if i.name.startswith('input_h_')
             for d in i.type.tensor_type.shape.dim[:1] if d.dim_value > 1}
    for n in new_nodes:
        if n.op_type == 'Tile' and len(slots) == 1 and n.input[1] in init and np.all(init[n.input[1]] == 1):
            r = init[n.input[1]].copy()
            r[0] = slots.pop()
            for k, t in enumerate(g.initializer):
                if t.name == n.input[1]:
                    g.initializer[k].CopyFrom(numpy_helper.from_array(r, t.name))
    shaped = []                                           # shapes as int32 where ONNX wants int64 (biscuit's set)
    for n in new_nodes:
        if n.op_type == 'Shape':                          # tf2onnx's 'dtype' on Shape: Shape, then Cast to it
            dt = [a for a in n.attribute if a.name == 'dtype']
            for a in dt:
                n.attribute.remove(a)
            if dt and dt[0].i != 7:
                out = n.output[0]
                n.output[0] = f'{out}/i64'
                shaped += [n, helper.make_node('Cast', [n.output[0]], [out], name=f'{n.name}/cast', to=dt[0].i)]
                continue
        if n.op_type in ('Reshape', 'Tile', 'Expand') and len(n.input) > 1 and n.input[1]:
            c = f'{n.name}/shape_i64'
            shaped.append(helper.make_node('Cast', [n.input[1]], [c], name=f'{n.name}/cast_i64', to=7))
            n.input[1] = c
        shaped.append(n)
    new_nodes = shaped
    still = {x for nd in new_nodes for x in nd.input}
    keep_inits = [t for t in g.initializer if t.name not in used or t.name in still]
    del g.node[:]
    g.node.extend(new_nodes)
    del g.initializer[:]
    g.initializer.extend(keep_inits + new_inits)
    # graph inputs that are really constants (some exporters list initializers as inputs): drop the dead ones
    names = {t.name for t in g.initializer}
    live, seen = [], set()
    for i in g.input:                                     # once each (the stop model lists some twice); weights are
        if i.name in names and 'conv_buffer_input' not in i.name:      # constants, not inputs
            continue
        if (i.name not in used or i.name in still) and i.name not in seen:
            live.append(i)
            seen.add(i.name)
    # the streaming state (conv buffers) is stored as initializers; make each a graph input too so it can be fed
    for t in g.initializer:
        if 'conv_buffer_input' in t.name and t.name not in seen:
            live.append(helper.make_tensor_value_info(t.name, t.data_type, list(t.dims)))
            seen.add(t.name)
    del g.input[:]
    g.input.extend(live)
    if not keep_hybrid:
        onnx.checker.check_model(m)
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(m.SerializeToString())
    ops = sorted({n.op_type for n in m.graph.node})
    return ops, len(names)


def convert(set_dir, out):
    os.makedirs(out, mode=0o700, exist_ok=True)
    for f in sorted(glob.glob(f'{set_dir}/**/*.onnx', recursive=True)):
        rel = os.path.relpath(f, set_dir).replace('/', '__')
        try:
            ops, n = convert_model(f, f'{out}/{rel}')
            print(f'{rel}: ok ({", ".join(ops)})')
        except Exception as e:
            print(f'{rel}: FAILED {type(e).__name__}: {str(e)[:300]}')


# ---- features: LFBE as the set's audiofrontendconfig says ----

def lfbe(x):
    """64 log-mel bands, 80-7200 Hz, 25 ms povey window every 10 ms, pre-emphasis 0.96875, DC removed, no dither,
    no normalisation (the encoder normalises). x: int16-scale floats."""
    import kaldi_native_fbank as knf
    o = knf.FbankOptions()
    o.frame_opts.samp_freq = RATE
    o.frame_opts.frame_length_ms = 25
    o.frame_opts.frame_shift_ms = 10
    o.frame_opts.dither = 0.0
    o.frame_opts.preemph_coeff = 0.96875
    o.frame_opts.remove_dc_offset = True
    o.frame_opts.window_type = 'povey'
    o.frame_opts.round_to_power_of_two = True
    o.frame_opts.snip_edges = True
    o.mel_opts.num_bins = 64
    o.mel_opts.low_freq = 80
    o.mel_opts.high_freq = 7200
    o.use_energy = False
    o.raw_energy = True
    o.use_log_fbank = True
    o.use_power = True
    fb = knf.OnlineFbank(o)
    fb.accept_waveform(RATE, x.astype(np.float32).tolist())
    fb.input_finished()
    return np.array([fb.get_frame(i) for i in range(fb.num_frames_ready)], dtype=np.float32)


# ---- running ----

class Streamer:
    """An ONNX streaming model: state outputs fed back as inputs (names from Amazon's nemort scorer config)."""

    def __init__(self, path, state_pairs, threads=1):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self.s = ort.InferenceSession(path, so, providers=['CPUExecutionProvider'])
        self.ins = {i.name: i for i in self.s.get_inputs()}
        self.pairs = state_pairs                     # [(input name, output name)]
        # the encoder's conv buffers are stored in the file with a starting value ("primed"): begin from it
        import onnx
        from onnx import numpy_helper
        stored = {t.name: numpy_helper.to_array(t) for t in onnx.load(path).graph.initializer}
        self.initial = {}
        for i, _ in self.pairs:
            if i in stored:
                self.initial[i] = stored[i].astype(np.float32)
            else:
                shp = [d if isinstance(d, int) else 1 for d in self.ins[i].shape]
                self.initial[i] = np.zeros(shp, np.float32)
        self.state = {k: v.copy() for k, v in self.initial.items()}
        self.data_in = [n for n in self.ins if n not in self.state]
        self.outs = [o.name for o in self.s.get_outputs()]

    def step(self, x, **override):
        feed = {self.data_in[0]: x, **self.state, **override}
        r = dict(zip(self.outs, self.s.run(None, feed)))
        for i, o in self.pairs:
            self.state[i] = r[o]
        return r


def set_spec(src, d):
    """How a set is laid out (src: the original set, d: its converted copy). Two kinds:
    encoder: the Show 5 sets (8149/8151): a shared encoder (8 frames -> one embedding, 80 ms) and the ALEXA head on
             it, 16 slots; outputs ww_scores / start_end.
    single:  the Echo Dot 2 set (8146): one CNN + LSTM model on the features, 6 frames per output (60 ms), 25 slots;
             outputs softmax_output_ww (classes: background, ALEXA, STOP) / fc_output_se."""
    if os.path.exists(f'{src}/encoder/nemort_scorer_config_encoder.json'):
        enc_cfg = json.load(open(f'{src}/encoder/nemort_scorer_config_encoder.json'))
        ww_cfg = json.load(open(f'{src}/alexa-wakeworddecoder/nemort_scorer_config_decoder_alexa.json'))
        lstm = [(c['input_component'], c['output_component']) for c in ww_cfg['lstm_components']]
        return {'kind': 'encoder', 'step': 8, 'slots': 16,
                'encoder': f'{d}/encoder__primed_encoder.int8-streaming.onnx',
                'encoder_pairs': list(zip(enc_cfg['recurrent_components_input'],
                                          enc_cfg['recurrent_components_output'])),
                'head': f'{d}/alexa-wakeworddecoder__alexa.streaming.fixed.int8.onnx',
                'pairs': lstm, 'lstm_pairs': lstm, 'scores': 'ww_scores', 'start_end': 'start_end'}
    cfg = json.load(open(f'{src}/nemort_scorer_config.json'))
    lstm = [(c['input_component'], c['output_component']) for c in cfg['lstm_components']]
    conv = list(zip(cfg['recurrent_components_input'], cfg['recurrent_components_output']))
    return {'kind': 'single', 'step': 6, 'slots': 25, 'head': f'{d}/{cfg["model_filepath"]}',
            'pairs': lstm + conv, 'lstm_pairs': lstm, 'scores': 'softmax_output_ww', 'start_end': 'fc_output_se'}


def read_wav(path):
    with wave.open(path) as w:
        if w.getframerate() != RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            sys.exit(f'{path}: need 16 kHz mono 16-bit')
        return np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(np.float32)


def run_stream(x, spec, reset_every=None):
    """The set's network over a whole stream. Slot k of the head starts afresh when step % reset_every == k (default
    the slot count), so each slot has seen at most reset_every steps. Returns per step (spec['step'] frames of 10 ms
    each): scores [steps, slots, 3] (class 1 = ALEXA), start_end [steps, slots, 2]."""
    n, step = spec['slots'], spec['step']
    reset_every = n if reset_every is None else reset_every
    enc = Streamer(spec['encoder'], spec['encoder_pairs']) if spec['kind'] == 'encoder' else None
    head = Streamer(spec['head'], spec['pairs'])
    feats = lfbe(x)
    steps = len(feats) // step
    scores = np.zeros((steps, n, 3), np.float32)
    se = np.zeros((steps, n, 2), np.float32)
    for t in range(steps):
        f = feats[None, t * step:(t + 1) * step]
        inp = enc.step(f)['encoder_embeddings'] if enc else f[..., None]
        if reset_every:
            k = t % reset_every
            for i, _ in spec['lstm_pairs']:
                head.state[i][k] = 0.0
        r = head.step(inp)
        scores[t] = r[spec['scores']][:, 0, :]
        se[t] = r[spec['start_end']][:, 0, :]
    return scores, se


def peaks(p, t, lo=0.3, lock=1.32):
    """Local peaks of a score track p (per step, times t in s): the highest point of each stretch over lo; peaks
    closer than Pryon's lock period (132 frames) keep the higher."""
    out, i, n = [], 0, len(p)
    while i < n:
        if p[i] < lo:
            i += 1
            continue
        j = i
        while j < n and p[j] >= lo:
            j += 1
        k = i + int(np.argmax(p[i:j]))
        out.append((float(t[k]), float(p[k])))
        i = j
    merged = []
    for tt, v in out:
        if merged and tt - merged[-1][0] < lock:
            if v > merged[-1][1]:
                merged[-1] = (tt, v)
        else:
            merged.append((tt, v))
    return merged


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('step', choices=['convert', 'score', 'inspect'])
    ap.add_argument('files', nargs='*')
    ap.add_argument('--set', help="the firmware's model set folder (e.g. .../keyword/en-US/ALEXA)")
    ap.add_argument('--out', help='convert: where the converted models go (keep it private)')
    ap.add_argument('--converted', help='score: the folder convert wrote')
    ap.add_argument('--threshold', type=float, default=0.9)
    ap.add_argument('--npz', help='score: also save every step\'s scores (one file: give one WAV)')
    ap.add_argument('--reset-every', type=int, help='score: restart slot k every N steps (default: the slot count)')
    a = ap.parse_args()
    if a.step == 'convert':
        if not (a.set and a.out):
            ap.error('convert needs --set and --out')
        convert(a.set, a.out)
    elif a.step == 'inspect':
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        for f in a.files:
            s = ort.InferenceSession(f, providers=['CPUExecutionProvider'])
            print(f, [(i.name, i.shape) for i in s.get_inputs()], [(o.name, o.shape) for o in s.get_outputs()])
    else:
        if not (a.set and a.converted):
            ap.error('score needs --set and --converted')
        spec = set_spec(a.set, a.converted)
        for f in a.files:
            sc, se = run_stream(read_wav(f), spec, a.reset_every)
            if a.npz:
                np.savez_compressed(a.npz, scores=sc, start_end=se)
            p = sc[:, :, 1].max(axis=1)
            t = (np.arange(len(p)) + 1) * spec['step'] / 100.0
            for tt, v in peaks(p, t):
                print(json.dumps({'file': f, 'time': round(tt, 2), 'peak': round(v, 4), 'over': v >= a.threshold}))


if __name__ == '__main__':
    main()
