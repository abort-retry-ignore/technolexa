/*
 * ntt_probe: Amazon's natural turn taking (NTT) in the Echo's own libpryon.so, outside Alexa (2026-12-01).
 *
 * Research tool for technolexa (docs/turn-taking.md); runs on the Echo Show (Fire OS 8149, checkers) as root or any
 * uid, beside TECHO5 Panel (its own process, its own libpryon singleton). Nothing of Amazon's is in this file: the
 * library and model set are loaded from the device's own /system.
 *
 * What is known (static reading of /system/lib/libwakewordserver_jni.so, Amazon's wake word service):
 *   - NTT runs inside the keyword decoder of a model set that has nttfusionconfig/ (en-US ALEXA does);
 *   - PryonDecoder_SetNttConfiguration(decoderId, mode), called after the decoder exists and again after a model
 *     switch (Java's 0..3 + 1). Modes measured 2026-12-01 from the result metadata's "nttMode": 0 off,
 *     1 CONVERSATION, 2 PROMPT, 3 VISUAL_ATTENTION (needs camera events: nothing on audio alone), 4 LISTENING,
 *     5 refused ("nttModeEnumToString() given invalid mode");
 *   - PryonApi_SetNttResultCallback / PryonApi_SetNttEndOfSpeechCallback(cb(decoderId, struct *)), set once;
 *   - PryonNttResult (32-bit ARM): u64 beginSampleIndex @0, u64 endSampleIndex @8, i32 type @16 (0, 1; Java 1, 2),
 *     u32 metadata size @20 and its pointer @24 (seen: 928 bytes), u32 @28 (seen 259, 323: UNVERIFIED),
 *     u64 detectionSampleIndex @32, i32 active mode @40 (read off a run, 2026-12-01);
 *   - PryonDecoder_PushNttEvent is only used for camera ("CV") JSON events (VISUAL_ATTENTION).
 * An accept's metadata (@24/@20) is "JSON_GZ\0<len>\0" + gzip JSON: kwName "_WAKEWORDFREE_", kwSample*Index, nttMode,
 * fusion_equation (each rule accepted/rejected), speaker id against Alexa's TTS voice ("stephanie"), deviceMetrics.
 * The library reads Amazon's front-end metadata from the samples' low bits (AfeMetadataCollector): keep them intact
 * for turn taking (wake word decisions did not depend on them, 2026-12-06; turn taking was not tested so).
 * The end-of-speech callback never fired on 4 s clips + silence. The rest of both structs is printed raw.
 *
 * Usage: ntt_probe [-m manifest] [-M mode] [-x speed] [-s ms] [-p name=value]... file.{wav,raw}...
 *   16 kHz mono s16le (a WAV's fmt is checked). Files are pushed one after another with -s ms of silence between
 *   (and after the last), at -x times real time (default 4; the decoder drops audio past ~7 s of backlog).
 */
#include <dlfcn.h>
#include <inttypes.h>
#include <stdarg.h>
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
typedef struct { const char *name; uint32_t pad; int64_t value; } Prop;
typedef struct { uint32_t one; const Prop *prop; } Ev;

static int (*SetLog)(void (*)(int, const char *, const char *));
static int (*SetEnum)(void (*)(const char *, EnumRes *));
static int (*SetNttRes)(void (*)(const char *, void *));
static int (*SetNttEos)(void (*)(const char *, void *));
static int (*MsNew)(const char *, const char *, const char *);
static void (*FmtDefault)(Fmt *);
static int (*DecNew)(const char *, const char *, const char *, Fmt, const char *);
static int (*SetNtt)(const char *, int);
static int (*Push)(const char *, uint64_t, const int16_t *, uint32_t);
static int (*PushProps)(const char *, const Ev *, uint32_t);
static int (*SessionEnd)(const char *);
static int (*DecDel)(const char *);
static int (*MsDel)(const char *);
static const char *(*Attrs)(void);

static struct timespec t0;
static int quiet_log;
static double now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return (t.tv_sec - t0.tv_sec) + (t.tv_nsec - t0.tv_nsec) / 1e9;
}
static void out(const char *f, ...) {
    va_list a; va_start(a, f);
    printf("[%7.3f] ", now()); vprintf(f, a); putchar('\n'); fflush(stdout);
    va_end(a);
}
static void hex(const char *what, const void *p, size_t n) {
    const uint8_t *b = p; char line[3 * 64 + 1]; size_t i, o = 0;
    for (i = 0; i < n && i < 64; i++) o += snprintf(line + o, sizeof line - o, "%02x%s", b[i], (i % 4 == 3) ? " " : "");
    out("  %s raw: %s", what, line);
}
static double sec(uint64_t s) { return s / 16000.0; }

static void on_log(int level, const char *tag, const char *msg) {
    if (quiet_log && level > 3) return;
    out("log %d %s: %s", level, tag ? tag : "", msg ? msg : "");
}
static void on_enum(const char *dec, EnumRes *r) {
    out("KEYWORD %s on %s: type %d, %.3f-%.3f s", r->keyword ? r->keyword : "?", dec, r->type, sec(r->begin), sec(r->end));
}
static void on_ntt(const char *dec, void *p) {
    const uint8_t *b = p; uint64_t beg, end, det; int32_t type, mode; uint32_t msz; const void *meta;
    memcpy(&beg, b + 0, 8); memcpy(&end, b + 8, 8); memcpy(&type, b + 16, 4);
    memcpy(&msz, b + 20, 4); memcpy(&meta, b + 24, 4); memcpy(&det, b + 32, 8); memcpy(&mode, b + 40, 4);
    out("NTT RESULT on %s: type %d, mode %d, begin %.3f s, detection %.3f s, end %.3f s, metadata %u bytes",
        dec, type, mode, sec(beg), sec(det), sec(end), msz);
    hex("result", p, 48);
    if (meta && msz && msz < 1048576) {
        static int n; char name[64]; FILE *f;
        snprintf(name, sizeof name, "ntt-meta-%02d.bin", n++);
        if ((f = fopen(name, "wb"))) { fwrite(meta, 1, msz, f); fclose(f); out("  metadata -> %s", name); }
        hex("metadata head", meta, msz < 64 ? msz : 64);
    }
}
static void on_eos(const char *dec, void *p) {
    out("NTT END OF SPEECH on %s", dec);
    hex("eos", p, 48);
}

static void *sym(void *h, const char *n) {
    void *s = dlsym(h, n);
    if (!s) { fprintf(stderr, "missing %s\n", n); exit(2); }
    return s;
}

static int16_t *load(const char *path, uint32_t *count) {
    FILE *f = fopen(path, "rb"); long n; uint8_t *d; int16_t *s;
    if (!f) { perror(path); exit(1); }
    fseek(f, 0, SEEK_END); n = ftell(f); fseek(f, 0, SEEK_SET);
    d = malloc(n); if (fread(d, 1, n, f) != (size_t)n) { perror(path); exit(1); } fclose(f);
    if (n > 12 && !memcmp(d, "RIFF", 4) && !memcmp(d + 8, "WAVE", 4)) {
        long o = 12;
        while (o + 8 <= n) {
            uint32_t len; memcpy(&len, d + o + 4, 4);
            if (!memcmp(d + o, "fmt ", 4)) {
                uint16_t fmt, ch, bits; uint32_t rate;
                memcpy(&fmt, d + o + 8, 2); memcpy(&ch, d + o + 10, 2); memcpy(&rate, d + o + 12, 4); memcpy(&bits, d + o + 22, 2);
                if (fmt != 1 || ch != 1 || rate != 16000 || bits != 16) {
                    fprintf(stderr, "%s: need 16 kHz mono s16 PCM (fmt %u ch %u rate %u bits %u)\n", path, fmt, ch, rate, bits); exit(1);
                }
            } else if (!memcmp(d + o, "data", 4)) {
                if (o + 8 + (long)len > n) len = n - o - 8;
                s = malloc(len); memcpy(s, d + o + 8, len); free(d); *count = len / 2; return s;
            }
            o += 8 + len + (len & 1);
        }
        fprintf(stderr, "%s: no data chunk\n", path); exit(1);
    }
    *count = n / 2; return (int16_t *)d;
}

int main(int argc, char **argv) {
    const char *manifest = "/system/local/models/keyword/en-US/ALEXA/pryon.manifest", *dec = "ntt-probe", *ms = "ntt-probe-ms";
    int mode = 1, opt, gap_ms = 3000, nprops = 0, r; double speed = 4; Prop props[16];
    void *h; Fmt fmt; uint64_t idx = 0;
    while ((opt = getopt(argc, argv, "m:M:x:s:p:q")) != -1) {
        switch (opt) {
        case 'm': manifest = optarg; break;
        case 'M': mode = atoi(optarg); break;
        case 'x': speed = atof(optarg); break;
        case 's': gap_ms = atoi(optarg); break;
        case 'q': quiet_log = 1; break;
        case 'p': {
            char *eq = strchr(optarg, '=');
            if (!eq || nprops == 16) { fprintf(stderr, "-p name=value\n"); return 1; }
            *eq = 0; props[nprops].name = optarg; props[nprops].pad = 0; props[nprops].value = atoll(eq + 1); nprops++;
            break;
        }
        default: fprintf(stderr, "usage: %s [-m manifest] [-M mode] [-x speed] [-s ms] [-p name=value]... [-q] file...\n", argv[0]); return 1;
        }
    }
    if (optind >= argc) { fprintf(stderr, "no audio file\n"); return 1; }
    clock_gettime(CLOCK_MONOTONIC, &t0);
    h = dlopen("/system/lib/libpryon.so", RTLD_NOW);
    if (!h) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 2; }
    SetLog = sym(h, "PryonApi_SetLoggingCallback"); SetEnum = sym(h, "PryonApi_SetEnumeratedResultCallback");
    SetNttRes = sym(h, "PryonApi_SetNttResultCallback"); SetNttEos = sym(h, "PryonApi_SetNttEndOfSpeechCallback");
    MsNew = sym(h, "PryonModelSet_New"); FmtDefault = sym(h, "PryonDecoder_NewPryonMultichannelAudioFormat_Default");
    DecNew = sym(h, "PryonDecoder_NewSpotterAudioDecoder"); SetNtt = sym(h, "PryonDecoder_SetNttConfiguration");
    Push = sym(h, "PryonDecoder_PushAudioEventSamples"); PushProps = sym(h, "PryonDecoder_PushClientEvents");
    SessionEnd = sym(h, "PryonDecoder_SessionEnd"); DecDel = sym(h, "PryonDecoder_Delete"); MsDel = sym(h, "PryonModelSet_Delete");
    Attrs = sym(h, "PryonApi_GetAttributes");

    out("library: %.200s", Attrs());
    out("SetLoggingCallback %d, SetEnumeratedResultCallback %d, SetNttResultCallback %d, SetNttEndOfSpeechCallback %d",
        SetLog(on_log), SetEnum(on_enum), SetNttRes(on_ntt), SetNttEos(on_eos));
    r = MsNew(ms, manifest, ""); out("PryonModelSet_New(%s) = %d", manifest, r); if (r) return 3;
    FmtDefault(&fmt);
    r = DecNew(dec, ms, "pryon", fmt, "{}"); out("PryonDecoder_NewSpotterAudioDecoder = %d", r); if (r) return 3;
    r = SetNtt(dec, mode); out("PryonDecoder_SetNttConfiguration(mode %d) = %d", mode, r);
    for (int i = 0; i < nprops; i++) {
        Ev ev = { 1, &props[i] };
        out("PushClientEvents(%s=%lld) = %d", props[i].name, (long long)props[i].value, PushProps(dec, &ev, 1));
    }

    const uint32_t chunk = 160; int16_t zeros[160] = { 0 };
    useconds_t pause = (useconds_t)(10000 / speed);
    for (int f = optind; f < argc; f++) {
        uint32_t n; int16_t *s = load(argv[f], &n);
        out("FILE %s: %.3f s, from %.3f s", argv[f], n / 16000.0, sec(idx));
        for (uint32_t o = 0; o < n; o += chunk) {
            uint32_t c = n - o < chunk ? n - o : chunk;
            if ((r = Push(dec, idx, s + o, c))) out("push = %d at %.3f s", r, sec(idx));
            idx += c; usleep(pause);
        }
        free(s);
        for (int z = 0; z < gap_ms / 10; z++) { Push(dec, idx, zeros, 160); idx += 160; usleep(pause); }
    }
    out("pushed %.3f s; waiting 2 s", sec(idx));
    sleep(2);
    out("SessionEnd = %d", SessionEnd(dec)); sleep(1);
    out("Delete = %d, ModelSet_Delete = %d", DecDel(dec), MsDel(ms));
    return 0;
}
