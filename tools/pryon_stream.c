/*
 * pryon_stream: the Echo's own wake word engine (libpryon.so + a model set from the owner's firmware) on a live
 * stream: 16 kHz mono s16le on stdin, one line per result on stdout (2026-12-03). Research tool for technolexa.
 *
 *   pryon_stream [-m manifest] [-M ntt-mode] [-p name=value]... [-c fd] [-a aligner.wa [-s adapt] [-k KEYWORD]] [-v]
 *
 *   KW <keyword> <type> <begin> <end>   a result: type 2 accept, 0 a candidate the classifier rejected (TECHO5
 *                                       Panel's "near miss"); begin/end in samples from the stream's start
 *   RESTART <n> <ok|failed>             the engine ended its decoder (its guard against a burst of detections) and
 *                                       it was made again (at most once a second while that fails)
 *   READY / END <samples>               the decoder is ready; stdin ended
 *   AL <end> <start|-1> <adapted> <ms>  with -a: where the request after the word ending at <end> starts, aligned
 *                                       (-1: nothing near Amazon's end, or an alignment was still running)
 *   ADAPT <requests>                    with -a and -s: the household's speaker adaptation is in use from now on
 *
 * -c reads client properties from fd while it runs, one "name=value" line each (non-blocking, between blocks): a
 *    new value is pushed to the decoder at once and kept for any decoder made later (TECHO5's Linux backend).
 * -a aligns each accept of the word's own keyword (-k; by default the manifest's folder, ALEXA) with echo-dot-assist's
 *    wake word aligner, as TECHO5 Panel does on Fire OS (the copy in techo5 patch 0002's echod/internal/lib/wakealign,
 *    MIT; models from
 *    echo-dot-assist's wakealign/, <word>-<locale>.wa and the .was it names beside it): once half a second past
 *    Amazon's end is in, the 2 s around it on a thread of its own, the household's adaptation first where it has a
 *    transform, learnt as it goes; -s keeps that adaptation in a file (saved every 10 min, and when it first has one).
 * -v writes all of the library's log to stderr (a near miss's line names the accept threshold in use).
 * -p sets a client property on every decoder made (as stock and echo-dot-assist do; repeatable, up to 8): the model's
 * accept threshold drops while one it names equals 1 (en-US ALEXA: AudioPlayerState, audio_playback, AlarmState).
 *
 * Run where the firmware's /system is: on an Echo, or in a bionic sandbox (bubblewrap + qemu-arm on a PC).
 * After Amazon's front end the samples' low bits carry its metadata, which the library reads; its wake word
 * decisions did not change with them cleared or randomised (2026-12-06, tools/replay/README.md). Nothing of Amazon's is in this file. Build (NDK r28c):
 *   armv7a-linux-androideabi21-clang -O2 -fPIE -pie -o pryon_stream pryon_stream.c -ldl
 * with the aligner (-a), from a TECHO5 tree with this kit's patches (W=<techo5>/echod/internal/lib/wakealign):
 *   armv7a-linux-androideabi21-clang -O2 -fPIE -pie -DWAKEALIGN -I$W -o pryon_stream pryon_stream.c \
 *       $W/wakealign.c $W/statefile.c -ldl -lm
 */
#include <ctype.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef WAKEALIGN
#include "wakealign.h"
#endif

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

/* one line to stdout at a time: results come from the library's threads, alignments from their own */
static pthread_mutex_t out = PTHREAD_MUTEX_INITIALIZER;
static void say(const char *fmt, ...) {
    va_list a; va_start(a, fmt);
    pthread_mutex_lock(&out); vprintf(fmt, a); fflush(stdout); pthread_mutex_unlock(&out);
    va_end(a);
}
static long long now_ms(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

#ifdef WAKEALIGN
/* The aligner (as TECHO5's pryon_android.go advance/align, and echo-dot-assist's main.c word_tail_end): the last 3 s
 * of the stream, the own word's accept waiting for its window, one alignment at a time. */
#define RING (3 * 16000)
#define EARLIEST (4 * 16000 / 10) /* an aligned end may be up to 0.4 s before Amazon's */
static int16_t ring[RING];
static struct wakealign *wa;
static struct wakealign_adapt *ad;
static const char *adpath;
static long long adsaved;
static char own[32];
static pthread_mutex_t pm = PTHREAD_MUTEX_INITIALIZER;
static uint64_t pend; /* the own accept's end, on the stream's count, while its window fills; 0 none */
static int aligning;
typedef struct { uint64_t from, end; size_t n; int16_t pcm[]; } Job;

static void *align_thread(void *p) {
    Job *j = p; long long t0 = now_ms();
#define NEAR(x) ((x) >= 0 && (long long)(j->from + (x)) >= (long long)j->end - EARLIEST && \
                 (long long)(j->from + (x)) <= (long long)j->end + WAKEALIGN_AFTER)
    long x = -1; int adapted = 0;
    if (ad && ad->have) { x = wakealign_end_adapt(wa, j->pcm, j->n, ad, NULL); adapted = NEAR(x); }
    if (!adapted) x = wakealign_end(wa, j->pcm, j->n);
    long long at = NEAR(x) ? (long long)(j->from + x) : -1;
    say("AL %llu %lld %d %lld\n", (unsigned long long)j->end, at, adapted, now_ms() - t0);
    if (ad && at >= 0) { /* what it settled on is learnt from */
        wakealign_end_adapt(wa, j->pcm, j->n, adapted ? ad : NULL, ad);
        int had = ad->have;
        wakealign_estimate(ad);
        if (ad->have && !had) say("ADAPT %d\n", ad->requests);
        if (adpath && (now_ms() - adsaved > 600000 || ad->requests == WAKEALIGN_ADAPT_MIN)) {
            if (wakealign_adapt_save(ad, adpath)) fprintf(stderr, "speaker adaptation not saved: %s\n", adpath);
            adsaved = now_ms();
        }
    }
    free(j);
    __atomic_store_n(&aligning, 0, __ATOMIC_RELEASE);
    return NULL;
}

/* after each block: an accept whose window is in goes to a thread of its own */
static void align_check(uint64_t total) {
    pthread_mutex_lock(&pm);
    uint64_t e = pend;
    if (!e || total < e + WAKEALIGN_AFTER) { pthread_mutex_unlock(&pm); return; }
    pend = 0;
    pthread_mutex_unlock(&pm);
    if (__atomic_load_n(&aligning, __ATOMIC_ACQUIRE)) { say("AL %llu -1 0 0\n", (unsigned long long)e); return; }
    uint64_t first = total > RING ? total - RING : 0, to = e + WAKEALIGN_AFTER;
    uint64_t from = e > WAKEALIGN_BEFORE ? e - WAKEALIGN_BEFORE : 0;
    if (from < first) from = first;
    Job *j = malloc(sizeof *j + (to - from) * sizeof(int16_t));
    if (!j) { say("AL %llu -1 0 0\n", (unsigned long long)e); return; }
    j->from = from; j->end = e; j->n = to - from;
    for (uint64_t i = from; i < to; i++) j->pcm[i - from] = ring[i % RING];
    __atomic_store_n(&aligning, 1, __ATOMIC_RELEASE);
    pthread_t t; pthread_attr_t at; pthread_attr_init(&at); pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    if (pthread_create(&t, &at, align_thread, j)) { __atomic_store_n(&aligning, 0, __ATOMIC_RELEASE); free(j); say("AL %llu -1 0 0\n", (unsigned long long)e); }
    pthread_attr_destroy(&at);
}
#endif

static void on_log(int level, const char *tag, const char *msg) {
    if (level <= 2 || verbose) fprintf(stderr, "pryon %s: %s\n", tag ? tag : "", msg ? msg : "");
}
static void on_enum(const char *dec, EnumRes *r) {
    (void)dec;
    if (r->keyword && !strcmp(r->keyword, "_WAKEWORDFREE_")) return; /* turn taking's own word */
    say("KW %s %d %llu %llu\n", r->keyword ? r->keyword : "?", r->type,
        (unsigned long long)(base + r->begin), (unsigned long long)(base + r->end));
#ifdef WAKEALIGN
    if (wa && r->type == 2 && r->keyword && !strcasecmp(r->keyword, own)) {
        pthread_mutex_lock(&pm);
        if (!pend) pend = base + r->end;
        pthread_mutex_unlock(&pm);
    }
#endif
}
static void *sym(void *h, const char *n) {
    void *s = dlsym(h, n);
    if (!s) { fprintf(stderr, "libpryon.so lacks %s\n", n); exit(2); }
    return s;
}
int main(int argc, char **argv) {
    const char *manifest = "/system/local/models/keyword/en-US/ALEXA/pryon.manifest", *ms = "stream-ms";
    char dec[32]; int mode = 0, opt, serial = 0, dead = 0, restarts = 0; long long next = 0;
    const char *align = NULL, *keyword = NULL, *adapt = NULL;
    while ((opt = getopt(argc, argv, "m:M:p:c:a:k:s:v")) != -1) {
        if (opt == 'm') manifest = optarg;
        else if (opt == 'M') mode = atoi(optarg);
        else if (opt == 'v') verbose = 1;
        else if (opt == 'p' && strchr(optarg, '=')) set_prop(optarg);
        else if (opt == 'c') ctl = atoi(optarg);
        else if (opt == 'a') align = optarg;
        else if (opt == 'k') keyword = optarg;
        else if (opt == 's') adapt = optarg;
        else { fprintf(stderr, "usage: %s [-m manifest] [-M ntt-mode] [-p name=value]... [-c fd] [-a aligner.wa [-s adapt] [-k KEYWORD]] [-v] < s16le-16k-mono\n", argv[0]); return 1; }
    }
    if (align) {
#ifdef WAKEALIGN
        if (!(wa = wakealign_load(align))) return 4;
        if (keyword) snprintf(own, sizeof own, "%s", keyword);
        else { /* the manifest's folder: .../en-US/ALEXA/pryon.manifest */
            const char *e = strrchr(manifest, '/'), *b = e;
            while (b && b > manifest && b[-1] != '/') b--;
            snprintf(own, sizeof own, "%.*s", e && b ? (int)(e - b) : 0, b ? b : "");
        }
        for (char *c = own; *c; c++) *c = toupper((unsigned char)*c);
        /* learnt in memory as it goes, as on Fire OS; -s also keeps it */
        if (!(ad = calloc(1, sizeof *ad))) return 4;
        ad->space = wakealign_space(wa);
        if (adapt) {
            adpath = adapt;
            if (wakealign_adapt_load(ad, adapt) == 0) fprintf(stderr, "speaker adaptation read: %d requests%s\n", ad->requests, ad->have ? ", in use" : "");
        }
        adsaved = now_ms();
#else
        (void)keyword; (void)adapt;
        fprintf(stderr, "built without the aligner (-DWAKEALIGN)\n"); return 4;
#endif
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
    say("READY\n");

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
#ifdef WAKEALIGN
        if (wa) for (uint32_t i = 0; i < n; i++) ring[(total + i) % RING] = buf[i];
#endif
        total += n;
        read_ctl(dec, dead);
#ifdef WAKEALIGN
        if (wa) align_check(total);
#endif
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
        say("RESTART %d %s\n", ++restarts, dead ? "failed" : "ok");
    }
    say("END %llu\n", (unsigned long long)total);
    sleep(1); /* the last results */
    return 0;
}
