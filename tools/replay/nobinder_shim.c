/*
 * nobinder_shim: LD_PRELOAD for running Echo firmware libraries in a sandbox without Android's binder (2026-12-02).
 *
 * Some Fire OS libraries start binder while they load (biscuit's libshm.so, pulled in by libasp.so through
 * liblipc / libace_osal, calls ProcessState::self() from a constructor), and bionic's libbinder aborts when
 * /dev/binder cannot be opened. This shim hands such a library /dev/zero in its place, answers the version
 * handshake and refuses every transaction, so the process loads and the audio code runs; any IPC simply fails.
 *
 * Usage: LD_PRELOAD=/nobinder_shim.so (asp-replay.py and asp-child.py bind it in). BINDER_SHIM_VERSION overrides
 * the protocol version reported (default 7, the 32-bit ABI biscuit 8146 expects; 8 is the 64-bit one, which aborts there).
 *
 * Build (NDK r28c): armv7a-linux-androideabi21-clang -O2 -fPIC -shared -o nobinder_shim.so nobinder_shim.c -ldl
 */
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

static int binder_fd = -1;

static int is_binder(const char *path) {
    return path && (!strcmp(path, "/dev/binder") || !strcmp(path, "/dev/vndbinder") || !strcmp(path, "/dev/hwbinder"));
}

int open(const char *path, int flags, ...) {
    static int (*real)(const char *, int, ...);
    int mode = 0;
    if (flags & O_CREAT) { va_list a; va_start(a, flags); mode = va_arg(a, int); va_end(a); }
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "open");
    if (is_binder(path)) {
        int fd = real("/dev/zero", O_RDWR | O_CLOEXEC);
        if (fd >= 0) binder_fd = fd;
        return fd;
    }
    return real(path, flags, mode);
}

int openat(int dirfd, const char *path, int flags, ...) {
    static int (*real)(int, const char *, int, ...);
    int mode = 0;
    if (flags & O_CREAT) { va_list a; va_start(a, flags); mode = va_arg(a, int); va_end(a); }
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "openat");
    if (is_binder(path)) return open(path, flags & ~O_CREAT);
    return real(dirfd, path, flags, mode);
}

int ioctl(int fd, int request, ...) {
    static int (*real)(int, int, ...);
    va_list a; va_start(a, request); void *arg = va_arg(a, void *); va_end(a);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "ioctl");
    if (fd >= 0 && fd == binder_fd && ((request >> 8) & 0xff) == 'b') {
        int nr = request & 0xff;
        if (nr == 9 && arg) {  /* BINDER_VERSION */
            const char *v = getenv("BINDER_SHIM_VERSION");
            *(long *)arg = v ? atol(v) : 7;
            return 0;
        }
        if (nr == 1) { errno = EINVAL; return -1; }  /* BINDER_WRITE_READ: no transactions */
        return 0;  /* SET_MAX_THREADS, SET_CONTEXT_MGR, THREAD_EXIT, ... */
    }
    return real(fd, request, arg);
}
