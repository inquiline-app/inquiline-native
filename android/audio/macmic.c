/*
 * libmacmic.so: tinyalsa PCM plugin for the Mac's built-in microphones and the headset microphone.
 *
 * All processing of the built-in microphones is Aurora Silicon's speakerguardd v2, unchanged: its LV2
 * plugin (libsgv2_lv2.so, "mic-<n>ch") runs the Mac's own microphone chain, with parameters compiled
 * from the Mac's own tuning (mic.bin, written by the installer). This file only connects it to
 * Android: it reads the microphone array, runs the plugin and hands out 48 kHz mono 16-bit.
 * No Mac model is named here: the kernel gives every Mac's array the same names, and mic.bin says how
 * many microphones there are.
 *
 * Device 0 of the same card is the headset microphone (see macspk_parser.c): the jack codec's own
 * recording (device 0 of the Mac's sound card, opened with PCM_FORCE_HW) goes straight through.
 */
#define LOG_TAG "macmic"
#include <dlfcn.h>
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <android/log.h>
#include <sound/asound.h>
#include <tinyalsa/mac_card.h>
#include <tinyalsa/asoundlib.h>
#include <tinyalsa/plugin.h>
#include "speaker_conf.h"

#define ALOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)
#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)

#define RATE 48000
#define MAX_MICS 4              /* the plugin's variants */
#define BLOCK 512               /* the plugin's own block */
#define PARAMS SPK_ETC "/mic.bin"
#define JACK_DEVICE 0

struct macmic {
    struct pcm_plugin plugin;
    struct pcm_plugin_hw_constraints con;
    int jack;                   /* the headset microphone, not the array */
    struct pcm *hw;
    unsigned int period_size, period_count, buffer_size;
    uint64_t appl;              /* frames handed to the HAL */
    struct timespec last_ts;
    const lv2_desc *d;          /* the chain, for the array */
    void *chain;
    int mics;
    float raw[BLOCK * MAX_MICS], in[MAX_MICS][BLOCK], out[BLOCK], latency, health;
    double sq_in[MAX_MICS], sq_out; uint64_t heard;   /* loudness of the recording, for its one log line */
};

/* The array's microphone count, from the header of this Mac's parameters (sgv2_core::mic::artifact). */
static int mic_count(void) {
    unsigned char h[24]; int n = 0;
    FILE *f = fopen(PARAMS, "re");
    if (!f) return 0;
    if (fread(h, sizeof(h), 1, f) == 1 && !memcmp(h, "SGV2MIC", 8)) n = h[20] | h[21] << 8 | h[22] << 16 | h[23] << 24;
    fclose(f);
    return n >= 1 && n <= MAX_MICS ? n : 0;
}

static int chain_load(struct macmic *m) {
    char want[80];
    if (!(m->mics = mic_count())) { ALOGE("no microphone description for this Mac"); return -ENODEV; }
    setenv("SGV2_MIC_PARAMS", PARAMS, 1);
    void *so = dlopen(SGV2_LIB, RTLD_NOW | RTLD_LOCAL);     /* stays loaded: the speakers use it too */
    const lv2_desc *(*get)(uint32_t) = so ? (const lv2_desc *(*)(uint32_t))dlsym(so, "lv2_descriptor") : NULL;
    if (!get) { ALOGE("cannot load %s: %s", SGV2_LIB, dlerror()); return -ENODEV; }
    snprintf(want, sizeof(want), SGV2_URI "mic-%dch", m->mics);
    for (uint32_t i = 0; (m->d = get(i)) && strcmp(m->d->uri, want); i++) {}
    if (!m->d || !(m->chain = m->d->instantiate(m->d, RATE, "", NULL))) { ALOGE("no %s plugin", want); return -ENODEV; }
    for (int c = 0; c < m->mics; c++) m->d->connect_port(m->chain, c, m->in[c]);
    m->d->connect_port(m->chain, m->mics, m->out);
    m->d->connect_port(m->chain, m->mics + 1, &m->latency);
    m->d->connect_port(m->chain, m->mics + 2, &m->health);
    m->d->run(m->chain, 0);     /* no sound yet: only the two values */
    if (m->health != 0) { ALOGE("the microphone chain refuses this Mac's description"); return -ENODEV; }
    return 0;
}

static void reset(struct macmic *m) { if (m->chain) m->d->activate(m->chain); }

static int mm_open(struct pcm_plugin **plugin, unsigned int card, unsigned int device, unsigned int flags) {
    if (!(flags & PCM_IN)) return -EINVAL;
    struct macmic *m = calloc(1, sizeof(*m));
    if (!m) return -ENOMEM;
    m->con.access = (1ULL << SNDRV_PCM_ACCESS_RW_INTERLEAVED) | (1ULL << SNDRV_PCM_ACCESS_MMAP_INTERLEAVED);
    m->con.format = 1ULL << SNDRV_PCM_FORMAT_S16_LE;
    m->con.bit_width.min = m->con.bit_width.max = 16;
    m->con.channels.min = m->con.channels.max = 1;
    m->con.rate.min = m->con.rate.max = RATE;
    m->con.periods.min = 2; m->con.periods.max = 16;
    m->con.period_bytes.min = 64 * 2; m->con.period_bytes.max = 8192 * 2;
    m->plugin.card = card; m->plugin.device = device;
    m->plugin.constraints = &m->con;
    m->plugin.priv = m;
    m->jack = device == JACK_DEVICE;
    *plugin = &m->plugin;
    return 0;
}

static double db(double sq, uint64_t n) { return 10 * log10(sq / n + 1e-13); }

static int mm_close(struct pcm_plugin *plugin) {
    struct macmic *m = plugin->priv;
    if (m->heard) {
        char s[96] = ""; int at = 0;
        for (int c = 0; c < m->mics; c++) at += snprintf(s + at, sizeof(s) - at, " %.1f", db(m->sq_in[c], m->heard));
        ALOGI("%s closed after %.1f s, level%s%s %.1f dBFS", m->jack ? "headset mic" : "built-in mics",
              (double)m->heard / RATE, s, m->jack ? "" : " ->", db(m->sq_out, m->heard));
    }
    if (m->hw) pcm_close(m->hw);
    if (m->chain) m->d->cleanup(m->chain);
    free(m);
    return 0;
}

static unsigned int interval(struct snd_pcm_hw_params *p, int which) {
    return p->intervals[which - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL].min;
}

static int mm_hw_params(struct pcm_plugin *plugin, struct snd_pcm_hw_params *params) {
    struct macmic *m = plugin->priv;
    m->period_size = interval(params, SNDRV_PCM_HW_PARAM_PERIOD_SIZE);
    m->period_count = interval(params, SNDRV_PCM_HW_PARAM_PERIODS);
    m->buffer_size = m->period_size * m->period_count;
    if (m->hw) { pcm_close(m->hw); m->hw = NULL; }
    int card = MAC_CARD, dev = JACK_DEVICE;
    if (!m->jack) {
        if (!m->chain) { int r = chain_load(m); if (r) return r; }
        reset(m);
        card = mac_card_find(MAC_MICS_DRIVER);
        if (card < 0) { ALOGE("no built-in microphone card"); return -ENODEV; }
        dev = spk_pcm_device(card, "hpai", 'c');            /* the kernel's name for the array, on every Mac */
        if (dev < 0) { ALOGE("no microphone array on card %d", card); return -ENODEV; }
    }
    struct pcm_config cfg = {
        .channels = m->jack ? 1 : m->mics, .rate = RATE, .period_size = m->period_size,
        .period_count = m->period_count, .format = m->jack ? PCM_FORMAT_S16_LE : PCM_FORMAT_FLOAT_LE,
        .start_threshold = 1, .stop_threshold = m->buffer_size,
    };
    m->hw = pcm_open(card, dev, PCM_IN | PCM_MONOTONIC | PCM_FORCE_HW, &cfg);
    if (!pcm_is_ready(m->hw)) {
        ALOGE("cannot open %s: %s", m->jack ? "headset mic" : "built-in mics", pcm_get_error(m->hw));
        pcm_close(m->hw); m->hw = NULL;
        return -ENODEV;
    }
    if (m->jack) ALOGI("headset mic open: period %u x %u", m->period_size, m->period_count);
    else ALOGI("built-in mics open: %d on card %d,%d, period %u x %u, chain %.0f frames", m->mics, card, dev,
               m->period_size, m->period_count, m->latency);
    return 0;
}

static int mm_sw_params(struct pcm_plugin *plugin, struct snd_pcm_sw_params *params) {
    (void)plugin; (void)params;
    return 0;
}

static int mm_sync_ptr(struct pcm_plugin *plugin, struct snd_pcm_sync_ptr *sp) {
    struct macmic *m = plugin->priv;
    uint64_t hw = m->appl;
    if (m->hw) {
        unsigned int avail; struct timespec ts;
        if (pcm_get_htimestamp(m->hw, &avail, &ts) == 0) {
            hw += avail;
            /* what the chain gives out now was heard this much earlier */
            int64_t t = ts.tv_sec * 1000000000LL + ts.tv_nsec - (int64_t)(m->latency * (1e9 / RATE));
            if (t > 0) m->last_ts = (struct timespec){ t / 1000000000LL, t % 1000000000LL };
        }
    }
    sp->s.status.hw_ptr = (snd_pcm_uframes_t)hw;
    sp->s.status.tstamp = m->last_ts;
    sp->s.status.audio_tstamp = m->last_ts;
    sp->c.control.appl_ptr = (snd_pcm_uframes_t)m->appl;
    return 0;
}

static int mm_writei(struct pcm_plugin *plugin, struct snd_xferi *x) {
    (void)plugin; (void)x;
    return -EINVAL;
}

static inline int16_t to_s16(float v) {
    v *= 32768.0f;
    return !(v > -32768.0f) ? -32768 : v > 32767.0f ? 32767 : (int16_t)lrintf(v);
}

static int mm_readi(struct pcm_plugin *plugin, struct snd_xferi *x) {
    struct macmic *m = plugin->priv;
    int16_t *out = x->buf;
    snd_pcm_uframes_t done = 0;
    if (!m->hw) return -ENODEV;
    while (done < x->frames) {
        size_t n = x->frames - done;
        if (n > BLOCK) n = BLOCK;
        int r = pcm_readi(m->hw, m->jack ? (void *)(out + done) : m->raw, n);
        if (r < 0) {
            ALOGE("mic read failed: %s", pcm_get_error(m->hw));
            if (done) break;
            return r;
        }
        if (!r) break;
        if (!m->jack) {
            for (int c = 0; c < m->mics; c++) for (int s = 0; s < r; s++) {
                float v = m->in[c][s] = m->raw[s * m->mics + c];
                m->sq_in[c] += (double)v * v;
            }
            m->d->run(m->chain, r);
            for (int s = 0; s < r; s++) out[done + s] = to_s16(m->out[s]);
        }
        for (int s = 0; s < r; s++) { double v = out[done + s] / 32768.0; m->sq_out += v * v; }
        m->heard += r; m->appl += r; done += r;
    }
    x->result = done;
    return 0;
}

static int mm_ttstamp(struct pcm_plugin *plugin, int *tstamp) {
    (void)plugin; (void)tstamp;
    return 0;
}

static int mm_prepare(struct pcm_plugin *plugin) {
    struct macmic *m = plugin->priv;
    if (m->hw) pcm_prepare(m->hw);
    return 0;
}

static int mm_start(struct pcm_plugin *plugin) {
    struct macmic *m = plugin->priv;
    return m->hw ? pcm_start(m->hw) : 0;
}

static int mm_drain(struct pcm_plugin *plugin) {
    (void)plugin;
    return 0;
}

static int mm_drop(struct pcm_plugin *plugin) {
    struct macmic *m = plugin->priv;
    if (m->hw) pcm_stop(m->hw);
    reset(m);
    m->appl = 0;
    return 0;
}

static int mm_ioctl(struct pcm_plugin *plugin, int cmd, void *arg) {
    (void)plugin; (void)arg;
    return cmd == (int)SNDRV_PCM_IOCTL_HWSYNC || cmd == (int)SNDRV_PCM_IOCTL_RESET ? 0 : -EINVAL;
}

static void *mm_mmap(struct pcm_plugin *plugin, void *addr, size_t length, int prot, int flags, off_t offset) {
    (void)plugin; (void)addr; (void)length; (void)prot; (void)flags; (void)offset;
    return MAP_FAILED; /* tinyalsa falls back to SYNC_PTR */
}

static int mm_munmap(struct pcm_plugin *plugin, void *addr, size_t length) {
    (void)plugin; (void)addr; (void)length;
    return 0;
}

static int mm_poll(struct pcm_plugin *plugin, struct pollfd *pfd, nfds_t nfds, int timeout) {
    struct macmic *m = plugin->priv;
    if (!m->hw) return -ENODEV;
    int r = pcm_wait(m->hw, timeout);
    if (r > 0 && nfds) pfd[0].revents = POLLIN;
    return r;
}

__attribute__((visibility("default")))
const struct pcm_plugin_ops pcm_plugin_ops = {
    .open = mm_open,
    .close = mm_close,
    .hw_params = mm_hw_params,
    .sw_params = mm_sw_params,
    .sync_ptr = mm_sync_ptr,
    .writei_frames = mm_writei,
    .readi_frames = mm_readi,
    .ttstamp = mm_ttstamp,
    .prepare = mm_prepare,
    .start = mm_start,
    .drain = mm_drain,
    .drop = mm_drop,
    .ioctl = mm_ioctl,
    .mmap = mm_mmap,
    .munmap = mm_munmap,
    .poll = mm_poll,
};
