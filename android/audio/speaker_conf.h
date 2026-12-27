/*
 * This Mac's speaker description, /vendor/etc/speakerguardd/wiring.conf: "key=value" lines the
 * installer writes with Aurora Silicon's own wiring.py, from this Mac's device tree and tuning.
 * Nothing here names a Mac model.
 */
#ifndef SPEAKER_CONF_H
#define SPEAKER_CONF_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SPK_ETC "/vendor/etc/speakerguardd"
#define SPK_RUN "/dev/speakerguardd"       /* speakerguardd's /run/speakerguardd: Android has no /run */
#define SPK_MAX_AMPS 8
#define SGV2_LIB "libsgv2_lv2.so"               /* Aurora's plugins */
#define SGV2_URI "https://aurora-silicon.org/lv2/sgv2#"

/* The LV2 C ABI (lv2core). */
typedef struct lv2_desc {
    const char *uri;
    void *(*instantiate)(const struct lv2_desc *, double, const char *, const void *const *);
    void (*connect_port)(void *, uint32_t, void *);
    void (*activate)(void *);
    void (*run)(void *, uint32_t);
    void (*deactivate)(void *);
    void (*cleanup)(void *);
    const void *(*extension_data)(const char *);
} lv2_desc;

struct spk_amp { char prefix[44]; char ctl[44]; int v_ch, i_ch; };
struct spk_conf {
    char board[16], key[16], family[24], method[24], wiring[20], sha256[68], plugin[16], format[16], cap[16];
    int rate, amps, speaker_pcm, sense_pcm;
    int sense;                         /* V/I channels the amps send (the silent test proves them) */
    int unit_sense;                    /* of those, what the protection takes: all or none */
    float gain[SPK_MAX_AMPS];          /* per unit channel, at most 1 */
    float low_hz, low_q[8]; int lows;  /* low-pass ahead of the voicing: none, or this many sections */
    int unit[SPK_MAX_AMPS];            /* physical channel -> unit channel */
    int port[2 * SPK_MAX_AMPS];        /* sense channel -> unit sense port */
    int regs[4]; int have_regs;        /* rx, mask, vsense, isense */
    float volume; int have_volume;     /* dB at the quiet end of this Mac's own volume control; 0: cubic */
    struct spk_amp amp[SPK_MAX_AMPS];
};

static int spk_ints(const char *s, int *out, int max) {
    int n = 0;
    while (*s && n < max) { char *e; long v = strtol(s, &e, 0); if (e == s) return -1; out[n++] = (int)v; if (*e == ',') e++; s = e; }
    return *s ? -1 : n;
}
static int spk_floats(const char *s, float *out, int max) {
    int n = 0;
    while (*s && n < max) { char *e; float v = strtof(s, &e); if (e == s) return -1; out[n++] = v; if (*e == ',') e++; s = e; }
    return *s ? -1 : n;
}
#define SPK_STR(f) else if (!strcmp(k, #f)) snprintf(c->f, sizeof(c->f), "%s", v)
#define SPK_NUM(f) else if (!strcmp(k, #f)) c->f = atoi(v)

/* 0 when the file is there and complete. */
__attribute__((unused)) static int spk_conf_load(struct spk_conf *c) {
    char line[512]; int nu = -1, np = -1, na = 0, ng = 0;
    memset(c, 0, sizeof(*c));
    for (int i = 0; i < SPK_MAX_AMPS; i++) c->gain[i] = 1.0f;
    FILE *f = fopen(SPK_ETC "/wiring.conf", "re");
    if (!f) return -1;
    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\n")] = 0;
        char *k = line, *v = strchr(line, '=');
        if (!v) continue;
        *v++ = 0;
        if (0) {}
        SPK_STR(board); SPK_STR(key); SPK_STR(family); SPK_STR(method); SPK_STR(wiring); SPK_STR(sha256);
        SPK_STR(plugin); SPK_STR(format); SPK_STR(cap);
        SPK_NUM(rate); SPK_NUM(amps); SPK_NUM(sense); SPK_NUM(unit_sense); SPK_NUM(speaker_pcm); SPK_NUM(sense_pcm);
        else if (!strcmp(k, "unit")) nu = spk_ints(v, c->unit, SPK_MAX_AMPS);
        else if (!strcmp(k, "port")) np = spk_ints(v, c->port, 2 * SPK_MAX_AMPS);
        else if (!strcmp(k, "gain")) ng = spk_floats(v, c->gain, SPK_MAX_AMPS);
        else if (!strcmp(k, "lowpass")) { float x[9]; int n = spk_floats(v, x, 9); if (n < 2) c->lows = -1; else { c->low_hz = x[0]; c->lows = n - 1; memcpy(c->low_q, x + 1, (n - 1) * sizeof(float)); } }
        else if (!strcmp(k, "volume")) { c->volume = strtof(v, NULL); c->have_volume = 1; }
        else if (!strcmp(k, "regs")) c->have_regs = spk_ints(v, c->regs, 4) == 4;
        else if (!strcmp(k, "amp") && na < SPK_MAX_AMPS) {      /* prefix|control prefix|v|i */
            struct spk_amp *a = &c->amp[na];
            char *p2 = strchr(v, '|'), *p3 = p2 ? strchr(p2 + 1, '|') : NULL;
            if (!p3) continue;
            *p2++ = 0; *p3++ = 0;
            snprintf(a->prefix, sizeof(a->prefix), "%s", v); snprintf(a->ctl, sizeof(a->ctl), "%s", p2);
            if (sscanf(p3, "%d|%d", &a->v_ch, &a->i_ch) == 2) na++;
        }
    }
    fclose(f);
    if (np < 0) np = 0;
    if (c->amps < 1 || c->amps > SPK_MAX_AMPS || nu != c->amps || na != c->amps || np != c->sense ||
        c->sense > 2 * c->amps || c->rate < 8000 || c->speaker_pcm < c->amps || c->sense_pcm < c->sense ||
        c->speaker_pcm > 16 || c->sense_pcm > 32 || strlen(c->wiring) != 16 ||
        (c->unit_sense && c->unit_sense != c->sense) || (ng && ng != c->amps) || c->lows < 0 ||
        !(c->volume <= 0 && c->volume >= -200)) return -1;
    for (int i = 0; i < c->amps; i++) if (!(c->gain[i] >= 0 && c->gain[i] <= 1)) return -1;
    for (int i = 0; i < c->amps; i++) if (c->unit[i] < 0 || c->unit[i] >= c->amps) return -1;
    for (int i = 0; i < c->sense; i++) if (c->port[i] < 0 || c->port[i] >= c->sense) return -1;
    return 0;
}

/* The number of the card's PCM whose id is `id` ("Secondary", 'p'), or -1. */
static int spk_pcm_device(int card, const char *id, char dir) {
    for (int d = 0; d < 32; d++) {
        char p[64], line[128]; int hit = 0;
        snprintf(p, sizeof(p), "/proc/asound/card%d/pcm%d%c/info", card, d, dir);
        FILE *f = fopen(p, "re");
        if (!f) continue;
        while (fgets(line, sizeof(line), f))
            if (!strncmp(line, "id: ", 4)) { line[strcspn(line, "\n")] = 0; size_t n = strlen(id); hit = !strncmp(line + 4, id, n) && (!line[4 + n] || line[4 + n] == ' '); }
        fclose(f);
        if (hit) return d;
    }
    return -1;
}
#endif
