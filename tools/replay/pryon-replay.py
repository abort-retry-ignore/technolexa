#!/usr/bin/env python3
"""Amazon's wake word engine (the firmware's libpryon.so) over WAV files on a PC, at real time.

  python3 -I pryon-replay.py --rootfs DIR --cpuinfo FILE --probe PATH [--manifest PATH] [--log FILE]
                             [--qemu PATH] WAV...

Runs ntt_probe (tools/ntt_probe.c, built for bionic ARM32) in the sandbox (sandbox.py) with the firmware's own
model set, over the WAVs (16 kHz mono s16, e.g. the front end's output from asp-replay.py or asp-child.py; they
must share one folder) played one after another as one stream, with 3 s of silence between them. Prints one JSON
line per keyword event, placed back in its file: {"file", "keyword", "type", "begin", "end"} (seconds into the file;
type 2 an accept, 0 a candidate the classifier rejected). ntt_probe's whole log goes to --log.

--cpuinfo: a copy of the Echo's own /proc/cpuinfo (Pryon refuses its models without an ARM CPU it knows).
--manifest: the model set inside the root (default the en-US ALEXA set of recent Show firmware).

Pryon decodes on worker threads behind the pushes and drops audio once it falls ~7 s behind ("Audio backlog size
reset" in the log): this always feeds at real time, and warns when the log shows a reset. Under qemu one stream
needs roughly half a core; run only a few at once.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sandbox  # noqa: E402

FILE_RE = re.compile(r'FILE /in/(\S+): ([\d.]+) s, from ([\d.]+) s')
KW_RE = re.compile(r'KEYWORD (\S+) on \S+: type (\d+), ([\d.]+)-([\d.]+) s')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('wavs', nargs='+')
    ap.add_argument('--rootfs', required=True)
    ap.add_argument('--cpuinfo', required=True)
    ap.add_argument('--probe', required=True, help='ntt_probe built for the Echo (bionic ARM32)')
    ap.add_argument('--manifest', default='/system/local/models/keyword/en-US/ALEXA/pryon.manifest')
    ap.add_argument('--log')
    ap.add_argument('--qemu', help='static qemu-arm, if the root has none')
    a = ap.parse_args()
    folders = {os.path.dirname(os.path.abspath(w)) for w in a.wavs}
    if len(folders) != 1:
        sys.exit('the WAVs must share one folder')
    folder = folders.pop()
    prog = ['/ntt_probe', '-m', a.manifest, '-x', '1'] + [f'/in/{os.path.basename(w)}' for w in a.wavs]
    cmd = sandbox.command(a.rootfs, prog, cpuinfo=a.cpuinfo, qemu=a.qemu, sys_bind=True,
                          binds=[(a.probe, '/ntt_probe'), (folder, '/in')])
    with tempfile.TemporaryFile('w+') as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
        log.seek(0)
        text = log.read()
    if a.log:
        with open(a.log, 'w') as f:
            f.write(text)
    files = []
    for line in text.splitlines():
        m = FILE_RE.search(line)
        if m:
            files.append((float(m[3]), m[1]))
            continue
        m = KW_RE.search(line)
        if m:
            b, e = float(m[3]), float(m[4])
            f = next((x for x in reversed(files) if x[0] <= b), None)
            if f:
                print(json.dumps({'file': f[1], 'keyword': m[1], 'type': int(m[2]),
                                  'begin': round(b - f[0], 3), 'end': round(e - f[0], 3)}))
    skipped = sum(int(x) - int(y) for x, y in re.findall(r'reset from (\d+) msec to (\d+) msec', text))
    if skipped:
        print(f'pryon-replay: Pryon fell behind and dropped {skipped / 1000:.1f} s of audio: run fewer at once',
              file=sys.stderr)
        sys.exit(3)


if __name__ == '__main__':
    main()
