/*
 * asp_replay: run an Echo's own audio front end (the firmware's libasp.so, its ASR pipeline) over raw multichannel
 * microphone audio, outside Fire OS (2026-12-02). Research tool (technolexa tools/replay, README.md there): replays
 * TECHO5's raw dumps (`/run/techo5/rawdump`) through the factory processing in a sandbox on a PC (bubblewrap +
 * qemu-arm, the firmware's own /system and /vendor as /; asp-replay.py), or on the Echo itself. Nothing of Amazon's is in this file: the library
 * and its configuration are loaded from the root it runs in.
 *
 * The interface is the one the firmware's audio HAL / mixer uses and FrankenASP's cronos child drives
 * (github.com/dmit2k/frankenasp-v3, platforms/cronos/src/factory_adapter.c): asp_parameterized_init with the
 * configuration path, asp_create_pipeline(type 0 = "ASR", in format 6 = PCM_24_BIT_PACKED, channels, 16000,
 * out format 1 = PCM_16_BIT, 1 channel, 16000), then asp_process on 128-frame quanta. Type 0 is what the HAL gives
 * VOICE_RECOGNITION and HOTWORD, stock's wake word source.
 *
 * No echo reference is registered (FrankenASP's helpers feed the loopback channels through a Speaker pipeline, see
 * asp-child.py). Replays of a silent speaker lose nothing by it. Each run starts the front end afresh: replay a
 * session as one stream, not in chunks, or its adaptation starts over at every chunk.
 *
 * Usage: asp_replay [-c config] [-n channels] [-t type] < in.s24 > out.s16
 *   in: interleaved S24_3LE at 16 kHz with `channels` channels in the pipeline's order (asp.cfg "ASR" "Input"):
 *   the microphones, then the two reference channels. out: mono s16le at 16 kHz, the factory output unchanged
 *   (Amazon's metadata rides in the low bits). A partial last quantum is dropped.
 *   -L on_s:off_s: switch the front end's listening mode (asp_command 146) on and off at those times.
 *
 * Build (NDK r28c): armv7a-linux-androideabi21-clang -O2 -fPIE -pie -o asp_replay asp_replay.c -ldl
 */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define Q 128

typedef struct { uint32_t reserved; int32_t mode; char config[128]; } asp_init32;

static int (*p_init)(const asp_init32 *);
static void *(*p_create)(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t);
static int (*p_process)(void *, const void *, uint32_t *, void *, uint32_t *, uint32_t, uint32_t, uint32_t);
static int (*p_destroy)(void *);
static void (*p_deinit)(void);
/* asp_command(NULL, code, in_size, in, out_size_ptr, out): the front end's command entry, as the firmware's own audio
 * HAL calls it (cronos 8151 audio.primary: (0, 11, 4, &value, 0, 0) and (0, 105, 0, 0, &size, buf)): no handle, the
 * input's size before it, the output's size by pointer. SET_LISTENING_MODE is 146 with one int32. */
static int (*p_cmd)(void *, int, uint32_t, const void *, uint32_t *, void *);

static int full_read(int fd, uint8_t *buf, size_t n) {
    size_t got = 0;
    while (got < n) {
        ssize_t r = read(fd, buf + got, n - got);
        if (r <= 0) return got == 0 ? 0 : -1;
        got += (size_t)r;
    }
    return 1;
}

static int full_write(int fd, const void *buf, size_t n) {
    const uint8_t *p = buf;
    while (n) {
        ssize_t w = write(fd, p, n);
        if (w <= 0) return -1;
        p += w; n -= (size_t)w;
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *config = "/vendor/etc/audio-algorithms//asp.cfg";
    int channels = 4, type = 0, opt;
    double lon = -1, loff = -1;     /* -L start:end: SET_LISTENING_MODE (146) on and off at those seconds */
    while ((opt = getopt(argc, argv, "c:n:t:L:")) != -1) {
        if (opt == 'c') config = optarg;
        else if (opt == 'n') channels = atoi(optarg);
        else if (opt == 't') type = atoi(optarg);
        else if (opt == 'L') { lon = atof(optarg); const char *c = strchr(optarg, ':'); loff = c ? atof(c + 1) : -1; }
        else { fprintf(stderr, "usage: %s [-c config] [-n channels] [-t type] [-L on_s:off_s] < in.s24 > out.s16\n", argv[0]); return 2; }
    }
    if (channels < 1 || channels > 16 || strlen(config) >= sizeof(((asp_init32 *)0)->config)) return 2;
    void *lib = dlopen("/system/lib/libasp.so", RTLD_NOW);
    if (!lib) { fprintf(stderr, "asp_replay: dlopen: %s\n", dlerror()); return 1; }
    *(void **)&p_init = dlsym(lib, "asp_parameterized_init");
    *(void **)&p_create = dlsym(lib, "asp_create_pipeline");
    *(void **)&p_process = dlsym(lib, "asp_process");
    *(void **)&p_destroy = dlsym(lib, "asp_destroy_pipeline");
    *(void **)&p_deinit = dlsym(lib, "asp_deinit");
    *(void **)&p_cmd = dlsym(lib, "asp_command");
    if (!p_init || !p_create || !p_process || !p_destroy || !p_deinit) { fprintf(stderr, "asp_replay: missing symbols\n"); return 1; }
    asp_init32 params;
    memset(&params, 0, sizeof(params));
    strcpy(params.config, config);
    if (p_init(&params) != 0) { fprintf(stderr, "asp_replay: init failed\n"); return 1; }
    void *pipe = p_create((uint32_t)type, 6, (uint32_t)channels, 16000, 1, 1, 16000);
    if (!pipe) { fprintf(stderr, "asp_replay: create_pipeline failed\n"); p_deinit(); return 1; }
    size_t inbytes = (size_t)Q * (size_t)channels * 3;
    uint8_t *in = malloc(inbytes);
    static int16_t out[16384];  /* generous: the factory writes 128 samples */
    uint32_t sec = 0, nsec = 0;
    long quanta = 0;
    int rc = 0, r;
    while ((r = full_read(0, in, inbytes)) == 1) {
        double t = quanta * Q / 16000.0;
        int32_t v = -1;
        if (lon >= 0 && t >= lon) { v = 1; lon = -1; }
        else if (lon < 0 && loff >= 0 && t >= loff) { v = 0; loff = -1; }
        if (v >= 0 && p_cmd) {
            int c = p_cmd(NULL, 146, sizeof v, &v, NULL, NULL);
            fprintf(stderr, "asp_replay: listening mode %d at %.2f s: asp_command %d\n", v, t, c);
        }
        uint32_t consumed = Q, produced = Q;
        memset(out, 0, Q * sizeof(int16_t));
        int e = p_process(pipe, in, &consumed, out, &produced, 0, sec, nsec);
        if (e != 0 || consumed != Q || produced != Q) {
            fprintf(stderr, "asp_replay: process error %d consumed %u produced %u at quantum %ld\n", e, consumed, produced, quanta);
            rc = 1; break;
        }
        if (full_write(1, out, Q * sizeof(int16_t))) { rc = 1; break; }
        nsec += 8000000u;  /* 128 frames at 16 kHz */
        if (nsec >= 1000000000u) { sec++; nsec -= 1000000000u; }
        quanta++;
    }
    p_destroy(pipe);
    p_deinit();
    fprintf(stderr, "asp_replay: %ld quanta (%.2f s)\n", quanta, quanta * Q / 16000.0);
    return rc;
}
