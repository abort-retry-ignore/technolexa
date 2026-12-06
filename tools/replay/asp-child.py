#!/usr/bin/env python3
"""Run a FrankenASP External ASP helper (an "ASP1 child") on a PC, speaking TECHO5's protocol.

  python3 -I asp-child.py IN.s24 OUT.wav --child PATH --rootfs DIR [--idme DIR] [--channels 9 --mics 7]
                          [--env NAME=VALUE ...] [--cfg FILE] [--shim PATH | --no-shim] [--zero-ref] [--qemu PATH]

The helper (github.com/dmit2k/frankenasp-v3, platforms/<board>/, built for bionic ARM32) runs in the sandbox
(sandbox.py) and gets what TECHO5's External ASP gives it (echod/internal/asp): an ASP1 descriptor on stdin (one
buffer, interleaved S24_3LE at 16 kHz, `mics` MIC channels then the REF channels, 320 frames a block), then it
answers one READY byte and 320 mono s16 samples for every block. OUT.wav is that output unchanged (Amazon's
metadata in the low bits; the helper's own latency, e.g. 64 samples, included).

  cronos (Echo Show 5 2nd gen): --channels 4 --mics 2 --no-shim
  biscuit (Echo Dot 2):         --channels 9 --mics 7 --shim <the platform's nobinder.so>

  --env      passed to the helper (e.g. BISCUIT_ASP_NO_SPEAKER_REF=1)
  --cfg      a changed asp.cfg bound over /vendor/etc/audio-algorithms/asp.cfg (e.g. the Speaker passthrough
             transform the platform deploys; a pinned helper refuses anything but the config it expects)
  --zero-ref zero the REF channels before the helper sees them
  --shim     LD_PRELOAD for libraries that open /dev/binder while loading (biscuit); FrankenASP's launcher sets it
             on the device

Replay a session as one stream (cat the dumps into one file): the factory front end adapts as it goes, and starting
it afresh for every chunk understates it.
"""
import argparse
import os
import struct
import subprocess
import sys
import threading
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sandbox  # noqa: E402

CFG = '/vendor/etc/audio-algorithms/asp.cfg'
FRAMES = 320


def descriptor(mics, refs, rate=16000):
    """TECHO5's ASP1 v1 descriptor (echod/internal/asp/descriptor.go Encode) for one interleaved S24_3LE buffer."""
    n = mics + refs
    stride = n * 3
    length = FRAMES * stride
    buf = struct.pack('<5I4BHH', 0, length, rate, FRAMES, stride, 2, 24, 0, n, 0, 0)
    chans = b''.join(struct.pack('<BBHI', 0, 1 if i < mics else 2, i if i < mics else i - mics, i * 3)
                     for i in range(n))
    total = 16 + len(buf) + len(chans)
    return b'ASP1' + struct.pack('<HBBII', 1, 1, n, total, length) + buf + chans, length


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('inp')
    ap.add_argument('out')
    ap.add_argument('--child', required=True)
    ap.add_argument('--rootfs', required=True)
    ap.add_argument('--idme')
    ap.add_argument('--channels', type=int, default=9)
    ap.add_argument('--mics', type=int, default=7)
    ap.add_argument('--env', action='append', default=[])
    ap.add_argument('--cfg')
    ap.add_argument('--shim', default=os.path.join(HERE, 'build', 'nobinder_shim.so'))
    ap.add_argument('--no-shim', action='store_true')
    ap.add_argument('--zero-ref', action='store_true')
    ap.add_argument('--qemu', help='static qemu-arm, if the root has none')
    a = ap.parse_args()
    desc, block = descriptor(a.mics, a.channels - a.mics)
    binds, env = [(a.child, '/asp1-child')], [tuple(e.split('=', 1)) for e in a.env]
    if a.cfg:
        binds.append((a.cfg, CFG))
    if not a.no_shim:
        binds.append((a.shim, '/nobinder_shim.so'))
        env.append(('LD_PRELOAD', '/nobinder_shim.so'))
    cmd = sandbox.command(a.rootfs, ['/asp1-child'], idme=a.idme, qemu=a.qemu, binds=binds, env=env)
    data = open(a.inp, 'rb').read()
    nblocks = len(data) // block
    if a.zero_ref:
        ba = bytearray(data[:nblocks * block])
        stride, refs = a.channels * 3, (a.channels - a.mics) * 3
        for f in range(len(ba) // stride):
            o = f * stride + a.mics * 3
            ba[o:o + refs] = bytes(refs)
        data = bytes(ba)
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err = []
    threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()

    def feed():
        try:
            p.stdin.write(desc)
            p.stdin.flush()
            for i in range(nblocks):
                p.stdin.write(data[i * block:(i + 1) * block])
            p.stdin.close()
        except BrokenPipeError:
            pass
    threading.Thread(target=feed, daemon=True).start()
    ready = p.stdout.read(1)
    out = p.stdout.read() if ready == b'\xa5' else b''
    rc = p.wait()
    msg = sandbox.quiet(b''.join(err).decode(errors='replace'))
    if ready != b'\xa5' or rc != 0 or len(out) != nblocks * FRAMES * 2:
        sys.exit(f'helper failed (ready {ready!r}, rc {rc}, {len(out)} bytes for {nblocks} blocks): {msg}')
    with wave.open(a.out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(out)
    print(f'{nblocks} blocks ({nblocks * FRAMES / 16000:.1f} s) -> {a.out}')


if __name__ == '__main__':
    main()
