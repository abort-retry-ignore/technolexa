#!/usr/bin/env python3
"""Replay a TECHO5 raw dump through an Echo's own front end (the firmware's libasp.so, ASR pipeline) on a PC.

  python3 -I asp-replay.py IN.s24 OUT.wav --rootfs DIR [--idme DIR] [--channels N] [--qemu PATH]
                           [--harness PATH] [--shim PATH | --no-shim]

Runs asp_replay (asp_replay.c, built for bionic ARM32) in the sandbox (sandbox.py). Works for any Echo whose libasp
has the same interface (checked: Echo Show 5 2nd gen `cronos`, Echo Dot 2 `biscuit`). It registers no echo
reference: for recordings with the speaker silent; asp-child.py runs a FrankenASP helper with one.

IN.s24: interleaved S24_3LE at 16 kHz as TECHO5 dumps it: the microphones, then the two loopback channels
(cronos: --channels 4; biscuit: --channels 9). OUT.wav: mono s16 16 kHz, the factory output unchanged (Amazon's
metadata in the low bits). --idme: the unit's own miccal.N copies, served at /proc/idme as on the Echo; without
them the front end runs uncalibrated. The no-binder preload (nobinder_shim.c) is needed on biscuit, harmless
elsewhere. Each run starts the front end afresh: replay a whole session as one file (cat the dumps), not chunk by
chunk.
"""
import argparse
import os
import subprocess
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sandbox  # noqa: E402

BUILD = os.path.join(HERE, 'build')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('inp')
    ap.add_argument('out')
    ap.add_argument('--rootfs', required=True)
    ap.add_argument('--idme')
    ap.add_argument('--channels', type=int, default=4)
    ap.add_argument('--type', type=int, default=0, help='pipeline type (0 ASR)')
    ap.add_argument('--qemu', help='static qemu-arm, if the root has none')
    ap.add_argument('--harness', default=os.path.join(BUILD, 'asp_replay'))
    ap.add_argument('--shim', default=os.path.join(BUILD, 'nobinder_shim.so'))
    ap.add_argument('--no-shim', action='store_true')
    a = ap.parse_args()
    binds, env = [(a.harness, '/asp_replay')], []
    if not a.no_shim:
        binds.append((a.shim, '/nobinder_shim.so'))
        env.append(('LD_PRELOAD', '/nobinder_shim.so'))
    cmd = sandbox.command(a.rootfs, ['/asp_replay', '-n', str(a.channels), '-t', str(a.type)], idme=a.idme,
                          qemu=a.qemu, binds=binds, env=env)
    with open(a.inp, 'rb') as f:
        r = subprocess.run(cmd, stdin=f, capture_output=True)
    err = sandbox.quiet(r.stderr.decode(errors='replace'))
    if r.returncode != 0 or not r.stdout:
        sys.exit(f'asp_replay failed ({r.returncode}): {err}')
    with wave.open(a.out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(r.stdout)
    print(err.strip().splitlines()[-1] if err.strip() else f'{len(r.stdout) // 2} samples', '->', a.out)


if __name__ == '__main__':
    main()
