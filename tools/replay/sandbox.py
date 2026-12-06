"""The sandbox the replay tools share: an Echo's firmware code on a PC, under bubblewrap + qemu-arm.

The root is the firmware's own /system and /vendor (from the owner's OTA; see README.md), run as / so the
libraries are mapped from the paths they expect. Nothing of Amazon's is in this file.

- A fresh PID namespace: bionic's mutexes keep a 16-bit owner thread id and deadlock under qemu once a pid is
  above 65535.
- /proc: plain, or, to serve the unit's microphone calibration at /proc/idme (asp.cfg's calibration path; procfs
  can't hold it), a tmpfs /proc with the real one at /proc/.real and links to the entries bionic, qemu and Pryon use.
- /proc/cpuinfo: Pryon refuses its models unless it looks like the Echo's ARM CPU; pass a copy of the Echo's own.
- qemu-arm: static (qemu-user-static), inside the root as /qemu-arm or bound in with --qemu.
"""
import os
import shutil

PROC_ENTRIES = ('self', 'thread-self', 'cpuinfo', 'meminfo', 'stat', 'mounts', 'filesystems', 'uptime', 'loadavg',
                'version', 'sys')


def proc_args(idme=None, cpuinfo=None):
    """bwrap arguments for /proc; idme: a folder holding the unit's miccal.N (and board_id) as read from its
    /proc/idme."""
    if not idme:
        return ['--proc', '/proc'] + (['--ro-bind', cpuinfo, '/proc/cpuinfo'] if cpuinfo else [])
    args = ['--tmpfs', '/proc', '--proc', '/proc/.real']
    for e in PROC_ENTRIES:
        if e == 'cpuinfo' and cpuinfo:
            args += ['--ro-bind', cpuinfo, '/proc/cpuinfo']
        else:
            args += ['--symlink', f'.real/{e}', f'/proc/{e}']
    args += ['--dir', '/proc/idme']
    for name in sorted(os.listdir(idme)):
        if name.startswith('miccal.') or name == 'board_id':
            args += ['--ro-bind', os.path.join(idme, name), f'/proc/idme/{name}']
    return args


def command(rootfs, prog, idme=None, cpuinfo=None, qemu=None, binds=(), env=(), sys_bind=False):
    """The bwrap command line that runs `prog` (a list: path inside the root, then its arguments) under qemu-arm.
    binds: (host path, path inside) read-only; env: (name, value) besides the Android basics."""
    bwrap = shutil.which('bwrap') or '/usr/bin/bwrap'
    cmd = [bwrap, '--unshare-pid', '--unshare-net', '--die-with-parent', '--bind', rootfs, '/']
    cmd += proc_args(idme, cpuinfo)
    if sys_bind:
        cmd += ['--ro-bind', '/sys', '/sys']
    cmd += ['--dev', '/dev', '--tmpfs', '/data', '--tmpfs', '/tmp']
    own = os.path.join(rootfs, 'qemu-arm')
    if not (os.path.isfile(own) and os.path.getsize(own) > 0):   # a bind leaves an empty mount point behind
        if not qemu:
            raise SystemExit(f'no qemu-arm in {rootfs}: copy a static qemu-arm there or pass --qemu')
        cmd += ['--ro-bind', os.path.realpath(qemu), '/qemu-arm']
    for host, inside in binds:
        cmd += ['--ro-bind', os.path.realpath(host), inside]
    cmd += ['--clearenv']
    for k, v in [('LANG', 'C'), ('LC_ALL', 'C'), ('PATH', '/system/bin'), ('LD_LIBRARY_PATH', '/system/lib:/vendor/lib'),
                 ('ANDROID_ROOT', '/system'), ('ANDROID_DATA', '/data')] + list(env):
        cmd += ['--setenv', k, v]
    return cmd + ['/qemu-arm'] + list(prog)


def quiet(stderr):
    """qemu's and bionic's harmless start-up chatter left out."""
    return '\n'.join(l for l in stderr.splitlines() if 'DT_FLAGS' not in l and 'tzdata' not in l)
