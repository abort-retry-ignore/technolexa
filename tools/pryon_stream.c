/*
 * pryon_stream: the Echo's own wake word engine (libpryon.so + a model set from the owner's firmware) on a live
 * stream: 16 kHz mono s16le on stdin, one line per result on stdout (2026-12-03). Research tool for technolexa.
 *
 *   pryon_stream [-m manifest] [-M ntt-mode] [-p name=value]... [-c fd] [-v]
 *
 *   KW <keyword> <type> <begin> <end>   a result: type 2 accept, 0 a candidate the classifier rejected (TECHO5
 *                                       Panel's "near miss"); begin/end in samples from the stream's start
 *   RESTART <n> <ok|failed>             the engine ended its decoder (its guard against a burst of detections) and
 *                                       it was made again (at most once a second while that fails)
 *   READY / END <samples>               the decoder is ready; stdin ended
 *
 * -c reads client properties from fd while it runs, one "name=value" line each (non-blocking, between blocks): a
 *    new value is pushed to the decoder at once and kept for any decoder made later (TECHO5's Linux backend).
 * -v writes all of the library's log to stderr (a near miss's line names the accept threshold in use).
 * -p sets a client property on every decoder made (as stock and echo-dot-assist do; repeatable, up to 8): the model's
 * accept threshold drops while one it names equals 1 (en-US ALEXA: AudioPlayerState, audio_playback, AlarmState).
 *
 * Run where the firmware's /system is: on an Echo, or in a bionic sandbox (bubblewrap + qemu-arm on a PC).
 * Keep the samples' low bits: after Amazon's front end they carry its
 * metadata, which the library reads. Nothing of Amazon's is in this file. Build (NDK r28c):
 *   armv7a-linux-androideabi21-clang -O2 -fPIE -pie -o pryon_stream pryon_stream.c -ldl
 */
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAXCH 32
typedef struct { int32_t encoding, sampleRate, bitsPerSample, numChannels, channelTypes[MAXCH]; } Fmt;
typedef struct {
    uint8_t _u00[0x08]; uint64_t begin; uint8_t _u10[0x0c]; const char *keyword; uint8_t _u20[4];
    int32_t type; uint32_t msize; const void *meta; uint8_t _u30[0x10]; uint64_t end;
} EnumRes;

static int (*SetLog)(void (*)(int, const char *, const char *));
static int (*SetEnum)(void (*)(const char *, EnumRes *));
static int (*MsNew)(const char *, const char *, const char *);
static void (*FmtDefault)(Fmt *);
static int (*DecNew)(const char *, const char *, const char *, Fmt, const char *);
static int (*SetNtt)(const char *, int);
static int (*Push)(const char *, uint64_t, const int16_t *, uint32_t);
static int (*DecDel)(const char *);
typedef struct { const char *name; uint32_t pad; int64_t value; } Prop;      /* value at +8 (echo-dot-assist) */
typedef struct { uint32_t one; const Prop *property; } PropEvent;            /* one must be 1 */
static int (*PushProps)(const char *, const PropEvent *, uint32_t);
static Prop props[8]; static unsigned nprops;
static char propnames[8][32];
static void push_props(const char *dec) {
    PropEvent ev[8];
    for (unsigned i = 0; i < nprops; i++) { ev[i].one = 1; ev[i].property = &props[i]; }
    if (nprops && PushProps(dec, ev, nprops)) fprintf(stderr, "client properties refused\n");
}
/* "name=value": that property set (replaced by name), kept for every decoder made later; 1 if it was new or changed */
static int set_prop(const char *kv) {
    const char *eq = strchr(kv, '=');
    size_t n = eq ? (size_t)(eq - kv) : 0;
    if (!eq || !n || n >= sizeof propnames[0]) return 0;
    long long v = strtoll(eq + 1, NULL, 10);
    unsigned i;
    for (i = 0; i < nprops && (strlen(propnames[i]) != n || strncmp(propnames[i], kv, n)); i++) ;
    if (i == nprops) {
        if (nprops == 8) return 0;
        memcpy(propnames[i], kv, n); propnames[i][n] = 0; props[i].name = propnames[i]; nprops++;
    } else if (props[i].value == v) return 0;
    props[i].value = v;
    return 1;
}
/* whatever whole lines the control fd has now: set, and pushed to the live decoder when any changed */
static int ctl = -1; static char cbuf[256]; static size_t clen;
static void read_ctl(const char *dec, int dead) {
    ssize_t r; int changed = 0;
    while (ctl >= 0 && clen < sizeof cbuf - 1 && (r = read(ctl, cbuf + clen, sizeof cbuf - 1 - clen)) > 0) {
        clen += r; cbuf[clen] = 0;
        char *nl;
        while ((nl = memchr(cbuf, '\n', clen))) {
            *nl = 0; changed |= set_prop(cbuf);
            clen -= (size_t)(nl + 1 - cbuf); memmove(cbuf, nl + 1, clen);
        }
    }
    if (clen == sizeof cbuf - 1) clen = 0;                   /* a line too long for any property: dropped */
    if (changed && !dead) push_props(dec);
}

static uint64_t base; /* the stream's sample at which the current decoder started */
static int verbose;   /* -v: every line of the library's log to stderr */

static void on_log(int level, const char *tag, const char *msg) {
    if (level <= 2 || verbose) fprintf(stderr, "pryon %s: %s\n", tag ? tag : "", msg ? msg : "");
}
static void on_enum(const char *dec, EnumRes *r) {
    (void)dec;
    if (r->keyword && !strcmp(r->keyword, "_WAKEWORDFREE_")) return; /* turn taking's own word */
    printf("KW %s %d %llu %llu\n", r->keyword ? r->keyword : "?", r->type,
           (unsigned long long)(base + r->begin), (unsigned long long)(base + r->end));
    fflush(stdout);
}
static void *sym(void *h, const char *n) {
    void *s = dlsym(h, n);
    if (!s) { fprintf(stderr, "libpryon.so lacks %s\n", n); exit(2); }
    return s;
}
static long long now_ms(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

int main(int argc, char **argv) {
    const char *manifest = "/system/local/models/keyword/en-US/ALEXA/pryon.manifest", *ms = "stream-ms";
    char dec[32]; int mode = 0, opt, serial = 0, dead = 0, restarts = 0; long long next = 0;
    while ((opt = getopt(argc, argv, "m:M:p:c:v")) != -1) {
        if (opt == 'm') manifest = optarg;
        else if (opt == 'M') mode = atoi(optarg);
        else if (opt == 'v') verbose = 1;
        else if (opt == 'p' && strchr(optarg, '=')) set_prop(optarg);
        else if (opt == 'c') ctl = atoi(optarg);
        else { fprintf(stderr, "usage: %s [-m manifest] [-M ntt-mode] [-p name=value]... [-c fd] [-v] < s16le-16k-mono\n", argv[0]); return 1; }
    }
    if (ctl >= 0) fcntl(ctl, F_SETFL, fcntl(ctl, F_GETFL) | O_NONBLOCK);
    void *h = dlopen("/system/lib/libpryon.so", RTLD_NOW);
    if (!h) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 2; }
    SetLog = sym(h, "PryonApi_SetLoggingCallback"); SetEnum = sym(h, "PryonApi_SetEnumeratedResultCallback");
    MsNew = sym(h, "PryonModelSet_New"); FmtDefault = sym(h, "PryonDecoder_NewPryonMultichannelAudioFormat_Default");
    DecNew = sym(h, "PryonDecoder_NewSpotterAudioDecoder"); SetNtt = sym(h, "PryonDecoder_SetNttConfiguration");
    Push = sym(h, "PryonDecoder_PushAudioEventSamples"); DecDel = sym(h, "PryonDecoder_Delete");
    PushProps = sym(h, "PryonDecoder_PushClientEvents");
    SetLog(on_log); SetEnum(on_enum);
    if (MsNew(ms, manifest, "")) { fprintf(stderr, "model set refused: %s\n", manifest); return 3; }
    Fmt fmt; FmtDefault(&fmt);
    snprintf(dec, sizeof dec, "stream-dec-%d", ++serial);
    if (DecNew(dec, ms, "pryon", fmt, "{}")) { fprintf(stderr, "decoder refused\n"); return 3; }
    if (mode) SetNtt(dec, mode);
    push_props(dec);
    printf("READY\n"); fflush(stdout);

    int16_t buf[160]; uint64_t total = 0, at = 0;
    for (;;) {
        size_t got = 0;
        while (got < sizeof buf) {
            ssize_t r = read(0, (char *)buf + got, sizeof buf - got);
            if (r <= 0) break;
            got += r;
        }
        uint32_t n = got / 2;
        if (!n) break;
        total += n;
        read_ctl(dec, dead);
        if (!dead && !Push(dec, at, buf, n)) { at += n; continue; }
        /* refused (the guard ended the decoder) or none since: made again, on the loaded model set, from the next
         * block on; at most once a second */
        long long t = now_ms();
        if (t < next) continue;
        next = t + 1000;
        if (!dead) DecDel(dec);
        snprintf(dec, sizeof dec, "stream-dec-%d", ++serial);
        base = total; at = 0;
        dead = DecNew(dec, ms, "pryon", fmt, "{}") != 0;
        if (!dead && mode) SetNtt(dec, mode);
        if (!dead) push_props(dec);
        printf("RESTART %d %s\n", ++restarts, dead ? "failed" : "ok"); fflush(stdout);
    }
    printf("END %llu\n", (unsigned long long)total); fflush(stdout);
    sleep(1); /* the last results */
    return 0;
}
