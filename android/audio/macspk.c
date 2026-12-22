/*
 * libmacspk.so: tinyalsa PCM plugin for the built-in speakers of the MacBook Air 15" M2 (J415).
 *
 * The six speaker amps (2 tweeters, 4 woofers) sit on the macaudio "Secondary" front end
 * (card 0, device 1, 6 channels). They need a crossover and correction, which Asahi Linux
 * does in PipeWire with asahi-audio. This plugin does the same in the audio HAL process:
 * stereo 48 kHz in, asahi-audio's FIR correction per driver, the woofer band compressor and
 * limiter, and the six channels out in asahi-audio's order (LW1 RW1 LT RT LW2 RW2).
 * Speaker safety stays with the kernel volume lock and speakersafetyd.
 */
#define LOG_TAG "macspk"
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <android/log.h>
#include <sound/asound.h>
#include <tinyalsa/asoundlib.h>
#include <tinyalsa/plugin.h>

#include "ir_j415.h"

#define ALOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)
#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)

#define HW_CARD 0
#define HW_DEVICE 1
#define OUT_CH 6
#define RATE 48000
#define N 256            /* block size; also the plugin's fixed extra latency */
#define FFTN (2 * N)
#define NBINS (N + 1)
#define LOOKAHEAD 240    /* 5 ms, as asahi-audio's compressors */
#define PW ((int)((sizeof(ir_woofer) / sizeof(float) + N - 1) / N))
#define PT ((int)((sizeof(ir_tweeter) / sizeof(float) + N - 1) / N))

/* ---------- FFT (radix-2, complex, in place) ---------- */
typedef struct { float re, im; } cpx;
static cpx tw[FFTN / 2];
static int rev[FFTN];
static int fft_ready;

static void fft_init(void) {
    if (fft_ready) return;
    int bits = 0;
    while ((1 << bits) < FFTN) bits++;
    for (int i = 0; i < FFTN; i++) {
        int r = 0;
        for (int b = 0; b < bits; b++) if (i & (1 << b)) r |= 1 << (bits - 1 - b);
        rev[i] = r;
    }
    for (int i = 0; i < FFTN / 2; i++) {
        double a = -2.0 * M_PI * i / FFTN;
        tw[i].re = cos(a); tw[i].im = sin(a);
    }
    fft_ready = 1;
}

static void fft(cpx *x, int inverse) {
    for (int i = 0; i < FFTN; i++) if (i < rev[i]) { cpx t = x[i]; x[i] = x[rev[i]]; x[rev[i]] = t; }
    for (int len = 2; len <= FFTN; len <<= 1) {
        int step = FFTN / len;
        for (int i = 0; i < FFTN; i += len) {
            for (int j = 0; j < len / 2; j++) {
                cpx w = tw[j * step];
                if (inverse) w.im = -w.im;
                cpx a = x[i + j], b = x[i + j + len / 2];
                cpx t = { b.re * w.re - b.im * w.im, b.re * w.im + b.im * w.re };
                x[i + j].re = a.re + t.re; x[i + j].im = a.im + t.im;
                x[i + j + len / 2].re = a.re - t.re; x[i + j + len / 2].im = a.im - t.im;
            }
        }
    }
}

/* Filter spectra, shared by all streams (computed once). */
static cpx *Hw, *Ht; /* [P][NBINS] */

static cpx *make_filter(const float *h, int len, int parts) {
    cpx *H = calloc((size_t)parts * NBINS, sizeof(cpx));
    cpx buf[FFTN];
    for (int p = 0; p < parts; p++) {
        memset(buf, 0, sizeof(buf));
        for (int i = 0; i < N && p * N + i < len; i++) buf[i].re = h[p * N + i];
        fft(buf, 0);
        /* Fold in the 1/FFTN of the inverse transform. */
        for (int k = 0; k < NBINS; k++) {
            H[p * NBINS + k].re = buf[k].re / FFTN;
            H[p * NBINS + k].im = buf[k].im / FFTN;
        }
    }
    return H;
}

/* Uniformly partitioned overlap-save convolver state for one input channel. */
struct conv_in {
    float prev[N];
    cpx *fdl;   /* [PW][NBINS] frequency-domain delay line (PW >= PT) */
    int head;
};

/* ---------- dynamics (as asahi-audio's LSP compressors) ---------- */
struct biquad { float b0, b1, b2, a1, a2, z1, z2; };
static void bq_set(struct biquad *q, int highpass, double f) {
    double w = 2 * M_PI * f / RATE, c = cos(w), s = sin(w), al = s / (2 * M_SQRT1_2);
    double a0 = 1 + al;
    if (highpass) { q->b0 = (1 + c) / 2 / a0; q->b1 = -(1 + c) / a0; q->b2 = q->b0; }
    else { q->b0 = (1 - c) / 2 / a0; q->b1 = (1 - c) / a0; q->b2 = q->b0; }
    q->a1 = -2 * c / a0; q->a2 = (1 - al) / a0; q->z1 = q->z2 = 0;
}
static inline float bq(struct biquad *q, float x) {
    float y = q->b0 * x + q->z1;
    q->z1 = q->b1 * x - q->a1 * y + q->z2;
    q->z2 = q->b2 * x - q->a2 * y;
    return y;
}

struct comp {
    float thr_db, ratio, knee_lo, knee_hi, att, rel, env;
};
static void comp_set(struct comp *c, double thr_lin, double ratio, double knee_lin,
                     double att_ms, double rel_ms) {
    c->thr_db = 20 * log10(thr_lin);
    c->ratio = ratio;
    double k = -20 * log10(knee_lin); /* LSP knee: [thr*knee, thr/knee] */
    c->knee_lo = c->thr_db - k; c->knee_hi = c->thr_db + k;
    c->att = 1 - exp(-1.0 / (att_ms * 1e-3 * RATE));
    c->rel = 1 - exp(-1.0 / (rel_ms * 1e-3 * RATE));
    c->env = 0;
}
/* Gain (linear) for a detector input level x (linear peak). */
static inline float comp_gain(struct comp *c, float x) {
    c->env += (x > c->env ? c->att : c->rel) * (x - c->env);
    if (c->env < 1e-6f) return 1;
    float l = 20 * log10f(c->env), out;
    if (l <= c->knee_lo) return 1;
    if (l >= c->knee_hi) out = c->thr_db + (l - c->thr_db) / c->ratio;
    else { /* quadratic soft knee between knee_lo and knee_hi */
        float w = c->knee_hi - c->knee_lo, d = l - c->knee_lo;
        out = l + (1 / c->ratio - 1) * d * d / (2 * w);
    }
    return powf(10, (out - l) / 20);
}

struct delay { float buf[LOOKAHEAD]; int pos; };
static inline float dly(struct delay *d, float x) {
    float y = d->buf[d->pos]; d->buf[d->pos] = x; d->pos = (d->pos + 1) % LOOKAHEAD; return y;
}

/* ---------- plugin ---------- */
struct macspk {
    struct pcm_plugin plugin;
    struct pcm_plugin_hw_constraints con;
    struct pcm *hw;
    unsigned int period_size, period_count, buffer_size;
    uint64_t appl;              /* frames the HAL has written */
    struct timespec last_ts;
    uint64_t last_hw;
    /* block FIFOs: input (stereo float) and output (6ch s16) */
    float in_fifo[N][2];
    int in_fill;
    int16_t *out_fifo;          /* ring of 2N frames x 6 */
    int out_rd, out_count;
    int16_t *xfer;              /* scratch for hw writes */
    size_t xfer_frames;
    struct conv_in cin[2];
    struct biquad lp[2][2], hp[2][2];
    struct comp band, lim;
    struct delay d_low[2], d_high[2], d_lim[2], d_tw1[2], d_tw2[2];
};

static void dsp_reset(struct macspk *m) {
    for (int c = 0; c < 2; c++) {
        memset(m->cin[c].prev, 0, sizeof(m->cin[c].prev));
        memset(m->cin[c].fdl, 0, (size_t)PW * NBINS * sizeof(cpx));
        m->cin[c].head = 0;
        for (int s = 0; s < 2; s++) { bq_set(&m->lp[c][s], 0, 200); bq_set(&m->hp[c][s], 1, 200); }
        memset(&m->d_low[c], 0, sizeof(struct delay)); memset(&m->d_high[c], 0, sizeof(struct delay));
        memset(&m->d_lim[c], 0, sizeof(struct delay));
        memset(&m->d_tw1[c], 0, sizeof(struct delay)); memset(&m->d_tw2[c], 0, sizeof(struct delay));
    }
    /* woofer_bp band 0 (below 200 Hz) and woofer_lim, from asahi-audio j415/graph.json */
    comp_set(&m->band, 0.725, 1.75, 0.125, 1.0, 100.0);
    comp_set(&m->lim, 1.0, 15.0, 0.5, 1.0, 100.0);
    m->in_fill = 0;
    /* N frames of silence ahead of the first block: a fixed N-frame latency */
    memset(m->out_fifo, 0, (size_t)2 * N * OUT_CH * sizeof(int16_t));
    m->out_rd = 0; m->out_count = N;
}

static inline int16_t to_s16(float v) {
    v *= 32768.0f;
    if (v > 32767.0f) return 32767;
    if (v < -32768.0f) return -32768;
    return (int16_t)lrintf(v);
}

/* Convolve one N-frame block of both inputs; outputs woofer and tweeter signals. */
static void process_block(struct macspk *m) {
    float wo[2][N], tw_[2][N];
    cpx X[FFTN], Y[FFTN];
    for (int c = 0; c < 2; c++) {
        struct conv_in *ci = &m->cin[c];
        for (int i = 0; i < N; i++) { X[i].re = ci->prev[i]; X[i].im = 0; X[N + i].re = m->in_fifo[i][c]; X[N + i].im = 0; }
        for (int i = 0; i < N; i++) ci->prev[i] = m->in_fifo[i][c];
        fft(X, 0);
        ci->head = (ci->head + PW - 1) % PW;
        memcpy(&ci->fdl[ci->head * NBINS], X, NBINS * sizeof(cpx));
        for (int pass = 0; pass < 2; pass++) {
            const cpx *H = pass ? Ht : Hw;
            int parts = pass ? PT : PW;
            for (int k = 0; k < NBINS; k++) { Y[k].re = 0; Y[k].im = 0; }
            for (int p = 0; p < parts; p++) {
                const cpx *Xp = &ci->fdl[((ci->head + p) % PW) * NBINS];
                const cpx *Hp = &H[p * NBINS];
                for (int k = 0; k < NBINS; k++) {
                    Y[k].re += Xp[k].re * Hp[k].re - Xp[k].im * Hp[k].im;
                    Y[k].im += Xp[k].re * Hp[k].im + Xp[k].im * Hp[k].re;
                }
            }
            for (int k = 1; k < N; k++) { Y[FFTN - k].re = Y[k].re; Y[FFTN - k].im = -Y[k].im; }
            fft(Y, 1);
            float *dst = pass ? tw_[c] : wo[c];
            for (int i = 0; i < N; i++) dst[i] = Y[N + i].re;
        }
    }
    int w = (m->out_rd + m->out_count) % (2 * N);
    for (int i = 0; i < N; i++) {
        float low[2], high[2], s[2];
        for (int c = 0; c < 2; c++) {
            low[c] = bq(&m->lp[c][1], bq(&m->lp[c][0], wo[c][i]));
            high[c] = bq(&m->hp[c][1], bq(&m->hp[c][0], wo[c][i]));
        }
        float g1 = comp_gain(&m->band, fmaxf(fabsf(low[0]), fabsf(low[1])));
        for (int c = 0; c < 2; c++) s[c] = dly(&m->d_low[c], low[c]) * g1 + dly(&m->d_high[c], high[c]);
        float g2 = comp_gain(&m->lim, fmaxf(fabsf(s[0]), fabsf(s[1])));
        float lw = dly(&m->d_lim[0], s[0]) * g2, rw = dly(&m->d_lim[1], s[1]) * g2;
        float lt = dly(&m->d_tw2[0], dly(&m->d_tw1[0], tw_[0][i]));
        float rt = dly(&m->d_tw2[1], dly(&m->d_tw1[1], tw_[1][i]));
        int16_t *o = &m->out_fifo[(size_t)w * OUT_CH];
        o[0] = to_s16(lw); o[1] = to_s16(rw); o[2] = to_s16(lt);
        o[3] = to_s16(rt); o[4] = o[0]; o[5] = o[1];
        w = (w + 1) % (2 * N);
    }
    m->out_count += N;
}

static void set_mixer(void) {
    struct mixer *mx = mixer_open(HW_CARD);
    if (!mx) { ALOGE("cannot open mixer of card %d", HW_CARD); return; }
    struct mixer_ctl *c = mixer_get_ctl_by_name(mx, "Speaker Playback Mux");
    if (!c || mixer_ctl_set_enum_by_string(c, "Secondary")) ALOGE("Speaker Playback Mux not set");
    c = mixer_get_ctl_by_name(mx, "Speaker Switch");
    if (c) mixer_ctl_set_value(c, 0, 1);
    mixer_close(mx);
}

static int mp_open(struct pcm_plugin **plugin, unsigned int card, unsigned int device,
                   unsigned int flags) {
    if (flags & PCM_IN) return -EINVAL;
    fft_init();
    if (!Hw) {
        Hw = make_filter(ir_woofer, sizeof(ir_woofer) / sizeof(float), PW);
        Ht = make_filter(ir_tweeter, sizeof(ir_tweeter) / sizeof(float), PT);
    }
    struct macspk *m = calloc(1, sizeof(*m));
    if (!m) return -ENOMEM;
    m->con.access = (1ULL << SNDRV_PCM_ACCESS_RW_INTERLEAVED) | (1ULL << SNDRV_PCM_ACCESS_MMAP_INTERLEAVED);
    m->con.format = 1ULL << SNDRV_PCM_FORMAT_S16_LE;
    m->con.bit_width.min = m->con.bit_width.max = 16;
    m->con.channels.min = m->con.channels.max = 2;
    m->con.rate.min = m->con.rate.max = RATE;
    m->con.periods.min = 2; m->con.periods.max = 16;
    m->con.period_bytes.min = 64 * 4; m->con.period_bytes.max = 8192 * 4;
    m->plugin.card = card; m->plugin.device = device;
    m->plugin.constraints = &m->con;
    m->plugin.priv = m;
    for (int c = 0; c < 2; c++) m->cin[c].fdl = calloc((size_t)PW * NBINS, sizeof(cpx));
    m->out_fifo = calloc((size_t)2 * N * OUT_CH, sizeof(int16_t));
    dsp_reset(m);
    *plugin = &m->plugin;
    return 0;
}

static int mp_close(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    if (m->hw) pcm_close(m->hw);
    for (int c = 0; c < 2; c++) free(m->cin[c].fdl);
    free(m->out_fifo); free(m->xfer); free(m);
    return 0;
}

static unsigned int interval(struct snd_pcm_hw_params *p, int which) {
    return p->intervals[which - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL].min;
}

static int mp_hw_params(struct pcm_plugin *plugin, struct snd_pcm_hw_params *params) {
    struct macspk *m = plugin->priv;
    m->period_size = interval(params, SNDRV_PCM_HW_PARAM_PERIOD_SIZE);
    m->period_count = interval(params, SNDRV_PCM_HW_PARAM_PERIODS);
    m->buffer_size = m->period_size * m->period_count;
    if (m->hw) { pcm_close(m->hw); m->hw = NULL; }
    set_mixer();
    struct pcm_config cfg = {
        .channels = OUT_CH, .rate = RATE, .period_size = m->period_size,
        .period_count = m->period_count, .format = PCM_FORMAT_S16_LE,
        .start_threshold = m->period_size, .stop_threshold = m->buffer_size,
    };
    m->hw = pcm_open(HW_CARD, HW_DEVICE, PCM_OUT | PCM_MONOTONIC, &cfg);
    if (!pcm_is_ready(m->hw)) {
        ALOGE("cannot open speakers (card %d device %d): %s", HW_CARD, HW_DEVICE, pcm_get_error(m->hw));
        pcm_close(m->hw); m->hw = NULL;
        return -ENODEV;
    }
    free(m->xfer);
    m->xfer_frames = m->buffer_size;
    m->xfer = malloc(m->xfer_frames * OUT_CH * sizeof(int16_t));
    ALOGI("speakers open: period %u x %u", m->period_size, m->period_count);
    return 0;
}

static int mp_sw_params(struct pcm_plugin *plugin, struct snd_pcm_sw_params *params) {
    (void)plugin; (void)params;
    return 0;
}

static int mp_sync_ptr(struct pcm_plugin *plugin, struct snd_pcm_sync_ptr *sp) {
    struct macspk *m = plugin->priv;
    uint64_t hw = m->last_hw;
    if (m->hw && m->appl) {
        unsigned int avail; struct timespec ts;
        if (pcm_get_htimestamp(m->hw, &avail, &ts) == 0) {
            uint64_t queued = avail >= m->buffer_size ? 0 : m->buffer_size - avail;
            hw = m->appl > queued ? m->appl - queued : 0;
            m->last_ts = ts;
        }
    }
    if (hw < m->last_hw) hw = m->last_hw;
    if (hw > m->appl) hw = m->appl;
    m->last_hw = hw;
    sp->s.status.hw_ptr = (snd_pcm_uframes_t)hw;
    sp->s.status.tstamp = m->last_ts;
    sp->s.status.audio_tstamp = m->last_ts;
    sp->c.control.appl_ptr = (snd_pcm_uframes_t)m->appl;
    return 0;
}

static int mp_writei(struct pcm_plugin *plugin, struct snd_xferi *x) {
    struct macspk *m = plugin->priv;
    const int16_t *in = x->buf;
    snd_pcm_uframes_t done = 0;
    if (!m->hw) return -ENODEV;
    while (done < x->frames) {
        size_t chunk = x->frames - done;
        if (chunk > m->xfer_frames) chunk = m->xfer_frames;
        /* One frame in, one frame out: the output ring holds at most 2N frames. */
        for (size_t i = 0; i < chunk; i++) {
            m->in_fifo[m->in_fill][0] = in[2 * (done + i)] / 32768.0f;
            m->in_fifo[m->in_fill][1] = in[2 * (done + i) + 1] / 32768.0f;
            if (++m->in_fill == N) { process_block(m); m->in_fill = 0; }
            memcpy(&m->xfer[i * OUT_CH], &m->out_fifo[(size_t)m->out_rd * OUT_CH], OUT_CH * sizeof(int16_t));
            m->out_rd = (m->out_rd + 1) % (2 * N);
            m->out_count--;
        }
        int r = pcm_writei(m->hw, m->xfer, chunk);
        if (r < 0) ALOGE("speaker write failed: %s", pcm_get_error(m->hw));
        done += chunk;
        m->appl += chunk;
    }
    x->result = done;
    return 0;
}

static int mp_readi(struct pcm_plugin *plugin, struct snd_xferi *x) {
    (void)plugin; (void)x;
    return -EINVAL;
}

static int mp_ttstamp(struct pcm_plugin *plugin, int *tstamp) {
    (void)plugin; (void)tstamp;
    return 0;
}

static int mp_prepare(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    if (m->hw) pcm_prepare(m->hw);
    return 0;
}

static int mp_start(struct pcm_plugin *plugin) {
    (void)plugin; /* the speakers start on their own once a period is queued */
    return 0;
}

static int mp_drain(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    if (m->hw) pcm_drain(m->hw);
    return 0;
}

static int mp_drop(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    if (m->hw) pcm_stop(m->hw);
    dsp_reset(m);
    m->appl = 0; m->last_hw = 0;
    return 0;
}

static int mp_ioctl(struct pcm_plugin *plugin, int cmd, void *arg) {
    (void)plugin; (void)arg;
    switch (cmd) {
    case SNDRV_PCM_IOCTL_HWSYNC:
    case SNDRV_PCM_IOCTL_RESET:
        return 0;
    default:
        return -EINVAL;
    }
}

static void *mp_mmap(struct pcm_plugin *plugin, void *addr, size_t length, int prot,
                     int flags, off_t offset) {
    (void)plugin; (void)addr; (void)length; (void)prot; (void)flags; (void)offset;
    return MAP_FAILED; /* tinyalsa falls back to SYNC_PTR */
}

static int mp_munmap(struct pcm_plugin *plugin, void *addr, size_t length) {
    (void)plugin; (void)addr; (void)length;
    return 0;
}

static int mp_poll(struct pcm_plugin *plugin, struct pollfd *pfd, nfds_t nfds, int timeout) {
    struct macspk *m = plugin->priv;
    if (!m->hw) return -ENODEV;
    int r = pcm_wait(m->hw, timeout);
    if (r > 0 && nfds) pfd[0].revents = POLLOUT;
    return r;
}

__attribute__((visibility("default")))
const struct pcm_plugin_ops pcm_plugin_ops = {
    .open = mp_open,
    .close = mp_close,
    .hw_params = mp_hw_params,
    .sw_params = mp_sw_params,
    .sync_ptr = mp_sync_ptr,
    .writei_frames = mp_writei,
    .readi_frames = mp_readi,
    .ttstamp = mp_ttstamp,
    .prepare = mp_prepare,
    .start = mp_start,
    .drain = mp_drain,
    .drop = mp_drop,
    .ioctl = mp_ioctl,
    .mmap = mp_mmap,
    .munmap = mp_munmap,
    .poll = mp_poll,
};
