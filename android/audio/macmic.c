/*
 * libmacmic.so: tinyalsa PCM plugin for the built-in microphones of the MacBook Air 15" M2 (J415).
 *
 * The three mics sit behind the AOP coprocessor; the kernel's AOP audio driver gives them as a
 * raw capture device ("... HPAI" card, 3 channels, 32-bit float, 48 kHz). Asahi Linux turns
 * them into one usable mic in PipeWire with asahi-audio's j415/mic.json graph and the triforce
 * MVDR beamformer. This plugin runs the same graph in the audio HAL process:
 *
 *   mics x (2, 2, 3) -> triforce beamformer -> x 7.25 x 7.25 -> 120 Hz high-pass -> x 0.343
 *
 * and hands Android 48 kHz mono 16-bit.
 *
 * Device 0 of the same card is the headset mic (see macspk_parser.c): there the plugin passes
 * the jack codec's own capture (macaudio device 0, opened with PCM_FORCE_HW) straight through.
 *
 * The beamformer is a C port of triforce (Copyright (C) 2024 James Calligeros, GPL-2.0-or-later,
 * https://github.com/chadmed/triforce) with its Hilbert IIR (Signalsmith Audio, 0BSD).
 * This file is therefore GPL-2.0-or-later.
 */
#define LOG_TAG "macmic"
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

#define ALOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)
#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)

#define RATE 48000
#define MICS 3

/* asahi-audio firs/<model>/mic.json: the J415's; the J313 differs in these two (see find_aop_card) */
static float in_gain[MICS] = {2.0f, 2.0f, 3.0f};
static float h_angle = 80.0f;
#define H_ANGLE h_angle
#define V_ANGLE 0.0f
#define OPT_FREQ 1100.0f
#define T_WIN 500.0f
static const float mic_x[MICS] = {0.0f, 0.02f, 0.01f};
static const float mic_y[MICS] = {0.0f, 0.00f, 0.0173f};
#define OUT_GAIN (7.25f * 7.25f * 0.343f) /* boostInter, boostFinal, source default volume */
#define HPF_FREQ 120.0
#define HPF_Q 0.707

/* ---------- complex helpers ---------- */
typedef struct { float re, im; } cpx;
static inline cpx cmul(cpx a, cpx b) { return (cpx){a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re}; }
static inline cpx cconjmul(cpx a, cpx b) { /* conj(a) * b */
    return (cpx){a.re * b.re + a.im * b.im, a.re * b.im - a.im * b.re};
}

/* ---------- Hilbert IIR (Signalsmith hilbert-iir, 0BSD; as in triforce) ---------- */
#define ORDER 12
static const float H_COEFFS[ORDER][2] = {
    {-0.000224352093802f, 0.00543499018201f}, {0.010750055781500f, -0.01738906856810f},
    {-0.045679587391700f, 0.02291669314290f}, {0.112825005820000f, 0.00278413661237f},
    {-0.208067578452000f, -0.10462895867500f}, {0.287178375010000f, 0.33619239719000f},
    {-0.254675294431000f, -0.68303389965500f}, {0.048108183502600f, 0.95406158937400f},
    {0.227861357867000f, -0.89127357456900f}, {-0.365411839137000f, 0.52508831727100f},
    {0.280729061131000f, -0.15513120660600f}, {-0.093506178772800f, 0.00512245855404f},
};
static const float H_POLES[ORDER][2] = {
    {-0.00495335976478f, 0.0092579876872f}, {-0.01785949130200f, 0.0273493725543f},
    {-0.04137143731550f, 0.0744756910287f}, {-0.08821484088850f, 0.1783496774570f},
    {-0.17922965812000f, 0.3960134022300f}, {-0.33826180075300f, 0.8292295333540f},
    {-0.55768869973200f, 1.6129853832800f}, {-0.73515773614800f, 2.7998739868200f},
    {-0.71905738117200f, 4.1639616612800f}, {-0.51787102520900f, 5.2972482680400f},
    {-0.28019746947100f, 5.9959860238800f}, {-0.08527513545310f, 6.3048492377000f},
};
#define H_DIRECT 0.000262057212648f

struct hilbert { float cr[ORDER], ci[ORDER], pr[ORDER], pi[ORDER], direct; };
struct hstate { float re[ORDER], im[ORDER]; };

static void hilbert_init(struct hilbert *h, float rate, float gain) {
    float ff = fminf(0.46f, 20000.0f / rate);
    h->direct = H_DIRECT * 2.0f * gain * ff;
    for (int i = 0; i < ORDER; i++) {
        h->cr[i] = H_COEFFS[i][0] * ff * gain;
        h->ci[i] = H_COEFFS[i][1] * ff * gain;
        float a = H_POLES[i][0] * ff, b = H_POLES[i][1] * ff, e = expf(a);
        h->pr[i] = e * cosf(b);
        h->pi[i] = e * sinf(b);
    }
}

static void hstate_init(struct hstate *s) {
    /* Upstream starts the state at -1, a loud decaying burst; harmless where PipeWire
     * instantiates the filter once, but this plugin restarts with every recording. */
    for (int i = 0; i < ORDER; i++) { s->re[i] = 0.0f; s->im[i] = 0.0f; }
}

static inline cpx hilbert_step(const struct hilbert *h, struct hstate *s, float x) {
    float ra = x * h->direct, ia = 0.0f;
    for (int j = 0; j < ORDER; j++) {
        float r = s->re[j] * h->pr[j] - s->im[j] * h->pi[j] + x * h->cr[j];
        float i = s->re[j] * h->pi[j] + s->im[j] * h->pr[j] + x * h->ci[j];
        ra += r; ia += i;
        s->re[j] = r; s->im[j] = i;
    }
    return (cpx){ra, ia};
}

/* ---------- 3x3 Hermitian pseudo-inverse ----------
 * nalgebra's SVD pseudo-inverse in triforce. The covariance is Hermitian positive
 * semi-definite, so its singular values are its eigenvalues. Diagonalize the real 6x6
 * symmetric embedding [[Re, -Im], [Im, Re]] with cyclic Jacobi; every eigenvalue appears
 * twice, and summing (1/l) v v^T over the kept ones gives the embedding of the
 * pseudo-inverse. */
static void pinv3(const cpx A[3][3], float eps, cpx out[3][3]) {
    double a[6][6], v[6][6];
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) {
            a[i][j] = A[i][j].re; a[i + 3][j + 3] = A[i][j].re;
            a[i + 3][j] = A[i][j].im; a[i][j + 3] = -A[i][j].im;
        }
    for (int i = 0; i < 6; i++)
        for (int j = 0; j < 6; j++) v[i][j] = i == j;
    for (int sweep = 0; sweep < 50; sweep++) {
        double off = 0;
        for (int p = 0; p < 6; p++)
            for (int q = p + 1; q < 6; q++) off += a[p][q] * a[p][q];
        if (off < 1e-30) break;
        for (int p = 0; p < 6; p++)
            for (int q = p + 1; q < 6; q++) {
                if (fabs(a[p][q]) < 1e-300) continue;
                double theta = (a[q][q] - a[p][p]) / (2 * a[p][q]);
                double t = (theta >= 0 ? 1 : -1) / (fabs(theta) + sqrt(theta * theta + 1));
                double c = 1 / sqrt(t * t + 1), s = t * c;
                for (int k = 0; k < 6; k++) { /* columns p, q */
                    double akp = a[k][p], akq = a[k][q];
                    a[k][p] = c * akp - s * akq;
                    a[k][q] = s * akp + c * akq;
                }
                for (int k = 0; k < 6; k++) { /* rows p, q */
                    double apk = a[p][k], aqk = a[q][k];
                    a[p][k] = c * apk - s * aqk;
                    a[q][k] = s * apk + c * aqk;
                }
                for (int k = 0; k < 6; k++) {
                    double vkp = v[k][p], vkq = v[k][q];
                    v[k][p] = c * vkp - s * vkq;
                    v[k][q] = s * vkp + c * vkq;
                }
            }
    }
    double r[6][6] = {{0}};
    for (int e = 0; e < 6; e++) {
        double l = a[e][e];
        if (!(fabs(l) > eps)) continue;
        for (int i = 0; i < 6; i++)
            for (int j = 0; j < 6; j++) r[i][j] += v[i][e] * v[j][e] / l;
    }
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) out[i][j] = (cpx){(float)r[i][j], (float)r[i + 3][j]};
}

/* ---------- triforce MVDR beamformer ---------- */
struct triforce {
    struct hilbert h;
    struct hstate hs[MICS];
    cpx sv[MICS];
    cpx covar[3][3];
    cpx w[MICS];
    cpx *win[MICS];   /* covariance window */
    size_t win_len, win_cap;
    cpx *in[MICS];    /* analytic input of the current block */
    size_t in_cap;
    size_t since_update;
};

static void steering(struct triforce *t) {
    float theta = H_ANGLE * (float)M_PI / 180.0f, phi = V_ANGLE * (float)M_PI / 180.0f;
    float k = 2.0f * (float)M_PI * OPT_FREQ / 343.0f;
    float ux = sinf(phi) * cosf(theta), uy = sinf(phi) * sinf(theta);
    for (int i = 0; i < MICS; i++) {
        float ph = -k * (mic_x[i] * ux + mic_y[i] * uy);
        t->sv[i] = (cpx){cosf(ph), sinf(ph)};
    }
}

static void mvdr_weights(struct triforce *t) {
    cpx ri[3][3], num[3];
    pinv3(t->covar, 1e-4f, ri);
    for (int i = 0; i < 3; i++) {
        num[i] = (cpx){0, 0};
        for (int j = 0; j < 3; j++) {
            cpx p = cmul(ri[i][j], t->sv[j]);
            num[i].re += p.re; num[i].im += p.im;
        }
    }
    cpx den = {0, 0};
    for (int i = 0; i < 3; i++) {
        cpx p = cconjmul(t->sv[i], num[i]);
        den.re += p.re; den.im += p.im;
    }
    float d = den.re * den.re + den.im * den.im;
    for (int i = 0; i < 3; i++) /* num / den */
        t->w[i] = (cpx){(num[i].re * den.re + num[i].im * den.im) / d,
                        (num[i].im * den.re - num[i].re * den.im) / d};
}

static void update_covar(struct triforce *t) {
    size_t n = t->win_len;
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) t->covar[i][j] = (cpx){0, 0};
    for (size_t s = 0; s < n; s++)
        for (int i = 0; i < 3; i++)
            for (int j = 0; j < 3; j++) { /* x x^H */
                cpx p = cconjmul(t->win[j][s], t->win[i][s]);
                t->covar[i][j].re += p.re; t->covar[i][j].im += p.im;
            }
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) {
            t->covar[i][j].re /= (float)n; t->covar[i][j].im /= (float)n;
        }
    for (int i = 0; i < 3; i++) t->covar[i][i].re += 1e-4f;
}

static int grow(cpx **b, size_t need, size_t *cap, int count) {
    if (need <= *cap) return 0;
    for (int i = 0; i < count; i++) {
        cpx *p = realloc(b[i], need * sizeof(cpx));
        if (!p) return -ENOMEM;
        b[i] = p;
    }
    *cap = need;
    return 0;
}

static void triforce_init(struct triforce *t) {
    hilbert_init(&t->h, RATE, 2.0f);
    for (int i = 0; i < MICS; i++) hstate_init(&t->hs[i]);
    memset(t->covar, 0, sizeof(t->covar));
    memset(t->w, 0, sizeof(t->w));
    t->win_len = 0;
    t->since_update = SIZE_MAX;
    steering(t);
    /* triforce computes the weights once the parameters are set, from a zero covariance */
    mvdr_weights(t);
}

static int triforce_process(struct triforce *t, const float *const mic[MICS], float *out, size_t n) {
    if (grow(t->in, n, &t->in_cap, MICS)) return -ENOMEM;
    for (size_t s = 0; s < n; s++)
        for (int c = 0; c < MICS; c++) t->in[c][s] = hilbert_step(&t->h, &t->hs[c], mic[c][s]);
    if ((float)t->since_update >= (T_WIN / 1000.0f) * RATE) {
        t->since_update = 0;
        size_t third = n / 3;
        if (grow(t->win, t->win_len + n, &t->win_cap, MICS)) return -ENOMEM;
        for (int c = 0; c < MICS; c++) memcpy(&t->win[c][t->win_len], t->in[c], third * sizeof(cpx));
        t->win_len += third;
        update_covar(t);
        for (int c = 0; c < MICS; c++) memcpy(t->win[c], &t->in[c][third], (n - third) * sizeof(cpx));
        t->win_len = n - third;
        mvdr_weights(t);
    } else {
        t->since_update += n;
    }
    for (size_t s = 0; s < n; s++) {
        float o = 0;
        for (int c = 0; c < MICS; c++) o += cconjmul(t->w[c], t->in[c][s]).re;
        out[s] = isfinite(o) ? fminf(fmaxf(o, -10.0f), 10.0f) : 0.0f;
    }
    return 0;
}

static void triforce_free(struct triforce *t) {
    for (int c = 0; c < MICS; c++) { free(t->win[c]); free(t->in[c]); }
}

/* ---------- 120 Hz high-pass (RBJ biquad, as PipeWire's bq_highpass) ---------- */
struct biquad { float b0, b1, b2, a1, a2, z1, z2; };
static void hpf_init(struct biquad *q) {
    double w = 2 * M_PI * HPF_FREQ / RATE, al = sin(w) / (2 * HPF_Q), c = cos(w), a0 = 1 + al;
    q->b0 = (float)((1 + c) / 2 / a0); q->b1 = (float)(-(1 + c) / a0); q->b2 = q->b0;
    q->a1 = (float)(-2 * c / a0); q->a2 = (float)((1 - al) / a0);
    q->z1 = q->z2 = 0;
}
static inline float bq(struct biquad *q, float x) {
    float y = q->b0 * x + q->z1;
    q->z1 = q->b1 * x - q->a1 * y + q->z2;
    q->z2 = q->b2 * x - q->a2 * y;
    return y;
}

/* ---------- plugin ---------- */
#define JACK_CARD MAC_CARD /* found by name, see mac_card.h */
#define JACK_DEVICE 0

struct macmic {
    struct pcm_plugin plugin;
    int jack;                   /* 1: headset mic passthrough */
    struct pcm_plugin_hw_constraints con;
    struct pcm *hw;
    int hw_card;
    unsigned int period_size, period_count, buffer_size;
    uint64_t appl;              /* frames handed to the HAL */
    struct timespec last_ts;
    float *raw, *m[MICS], *bf;
    size_t cap;
    struct triforce tf;
    struct biquad hpf;
    /* level log, once a second */
    double sq_in[MICS], sq_out;
    double jack_dc;
    int jack_peak;
    size_t lvl_n;
};

/* The AOP capture card, by its driver's name (see aop_audio.rs). */
static int find_aop_card(void) {
    int c = mac_card_find(MAC_MICS_DRIVER);
    struct mixer *mx = c < 0 ? NULL : mixer_open(c);
    if (!mx) return -1;
    const char *name = mixer_get_name(mx);
    if (name && strstr(name, "J313")) { in_gain[2] = 2.0f; h_angle = 120.0f; }
    mixer_close(mx);
    return c;
}

/* The jack codec's own recording settings, as they are when a recording starts. */
static void log_jack_controls(void) {
    struct mixer *mx = mixer_open(MAC_CARD);
    if (!mx) { ALOGE("jack controls: no macaudio card"); return; }
    for (unsigned int i = 0; i < mixer_get_num_ctls(mx); i++) {
        struct mixer_ctl *c = mixer_get_ctl(mx, i);
        const char *n = c ? mixer_ctl_get_name(c) : NULL;
        if (!n || (!strstr(n, "Headset") && !(strstr(n, "Jack") && (strstr(n, "ADC") || strstr(n, "WNF") || strstr(n, "HPF"))))) continue;
        ALOGI("jack control: %s = %d", n, mixer_ctl_get_value(c, 0));
    }
    mixer_close(mx);
}

static void dsp_reset(struct macmic *m) {
    triforce_init(&m->tf);
    hpf_init(&m->hpf);
}

static int mm_open(struct pcm_plugin **plugin, unsigned int card, unsigned int device,
                   unsigned int flags) {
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
    m->hw_card = -1;
    dsp_reset(m);
    *plugin = &m->plugin;
    return 0;
}

static int mm_close(struct pcm_plugin *plugin) {
    struct macmic *m = plugin->priv;
    if (m->hw) pcm_close(m->hw);
    triforce_free(&m->tf);
    free(m->raw); free(m->bf);
    for (int c = 0; c < MICS; c++) free(m->m[c]);
    free(m);
    return 0;
}

static unsigned int interval(struct snd_pcm_hw_params *p, int which) {
    return p->intervals[which - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL].min;
}

static int ensure(struct macmic *m, size_t n) {
    if (n <= m->cap) return 0;
    float *r = realloc(m->raw, n * MICS * sizeof(float));
    if (!r) return -ENOMEM;
    m->raw = r;
    for (int c = 0; c < MICS; c++) {
        float *p = realloc(m->m[c], n * sizeof(float));
        if (!p) return -ENOMEM;
        m->m[c] = p;
    }
    float *b = realloc(m->bf, n * sizeof(float));
    if (!b) return -ENOMEM;
    m->bf = b;
    m->cap = n;
    return 0;
}

static int mm_hw_params(struct pcm_plugin *plugin, struct snd_pcm_hw_params *params) {
    struct macmic *m = plugin->priv;
    m->period_size = interval(params, SNDRV_PCM_HW_PARAM_PERIOD_SIZE);
    m->period_count = interval(params, SNDRV_PCM_HW_PARAM_PERIODS);
    m->buffer_size = m->period_size * m->period_count;
    if (m->hw) { pcm_close(m->hw); m->hw = NULL; }
    m->jack = plugin->device == JACK_DEVICE;
    if (m->jack) {
        struct pcm_config jc = {
            .channels = 1, .rate = RATE, .period_size = m->period_size,
            .period_count = m->period_count, .format = PCM_FORMAT_S16_LE,
            .start_threshold = 1, .stop_threshold = m->buffer_size,
        };
        m->hw = pcm_open(JACK_CARD, JACK_DEVICE, PCM_IN | PCM_MONOTONIC | PCM_FORCE_HW, &jc);
        if (!pcm_is_ready(m->hw)) {
            ALOGE("cannot open headset mic: %s", pcm_get_error(m->hw));
            pcm_close(m->hw); m->hw = NULL;
            return -ENODEV;
        }
        ALOGI("headset mic open: period %u x %u", m->period_size, m->period_count);
        log_jack_controls();
        return 0;
    }
    if (m->hw_card < 0) m->hw_card = find_aop_card();
    if (m->hw_card < 0) { ALOGE("no AOP microphone card"); return -ENODEV; }
    dsp_reset(m); /* the model's angle is known now */
    struct pcm_config cfg = {
        .channels = MICS, .rate = RATE, .period_size = m->period_size,
        .period_count = m->period_count, .format = PCM_FORMAT_FLOAT_LE,
        .start_threshold = 1, .stop_threshold = m->buffer_size,
    };
    m->hw = pcm_open(m->hw_card, 0, PCM_IN | PCM_MONOTONIC | PCM_FORCE_HW, &cfg);
    if (!pcm_is_ready(m->hw)) {
        ALOGE("cannot open mics (card %d): %s", m->hw_card, pcm_get_error(m->hw));
        pcm_close(m->hw); m->hw = NULL;
        return -ENODEV;
    }
    if (ensure(m, m->buffer_size)) return -ENOMEM;
    ALOGI("built-in mics open: card %d, period %u x %u", m->hw_card, m->period_size, m->period_count);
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
            m->last_ts = ts;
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
    if (v > 32767.0f) return 32767;
    if (v < -32768.0f) return -32768;
    return (int16_t)lrintf(v);
}

static int mm_readi(struct pcm_plugin *plugin, struct snd_xferi *x) {
    struct macmic *m = plugin->priv;
    int16_t *out = x->buf;
    snd_pcm_uframes_t done = 0;
    if (!m->hw) return -ENODEV;
    if (m->jack) {
        int r = pcm_readi(m->hw, out, x->frames);
        if (r < 0) { ALOGE("headset mic read failed: %s", pcm_get_error(m->hw)); return r; }
        for (int s = 0; s < r; s++) {
            int v = out[s], a = v < 0 ? -v : v;
            m->sq_out += (double)v * v;
            m->jack_dc += v;
            if (a > m->jack_peak) m->jack_peak = a;
        }
        m->lvl_n += r;
        if (m->lvl_n >= RATE) {
            ALOGI("level: headset mic %.1f dBFS, peak %d, offset %.0f",
                  10 * log10(m->sq_out / m->lvl_n / (32768.0 * 32768.0) + 1e-13), m->jack_peak, m->jack_dc / m->lvl_n);
            m->sq_out = 0; m->jack_dc = 0; m->jack_peak = 0; m->lvl_n = 0;
        }
        x->result = r;
        m->appl += r;
        return 0;
    }
    while (done < x->frames) {
        size_t n = x->frames - done;
        if (n > m->buffer_size) n = m->buffer_size;
        int r = pcm_readi(m->hw, m->raw, n);
        if (r < 0) {
            ALOGE("mic read failed: %s", pcm_get_error(m->hw));
            if (done) break;
            return r;
        }
        n = (size_t)r;
        if (!n) break;
        for (size_t s = 0; s < n; s++)
            for (int c = 0; c < MICS; c++) m->m[c][s] = m->raw[s * MICS + c] * in_gain[c];
        if (triforce_process(&m->tf, (const float *const *)m->m, m->bf, n)) return -ENOMEM;
        for (size_t s = 0; s < n; s++) {
            out[done + s] = to_s16(bq(&m->hpf, m->bf[s] * OUT_GAIN));
            for (int c = 0; c < MICS; c++) m->sq_in[c] += (double)m->raw[s * MICS + c] * m->raw[s * MICS + c];
            m->sq_out += (double)out[done + s] * out[done + s];
        }
        m->lvl_n += n;
        if (m->lvl_n >= RATE) {
            ALOGI("level: mics %.2e %.2e %.2e, out %.1f dBFS", sqrt(m->sq_in[0] / m->lvl_n),
                  sqrt(m->sq_in[1] / m->lvl_n), sqrt(m->sq_in[2] / m->lvl_n),
                  10 * log10(m->sq_out / m->lvl_n / (32768.0 * 32768.0) + 1e-13));
            memset(m->sq_in, 0, sizeof(m->sq_in)); m->sq_out = 0; m->lvl_n = 0;
        }
        done += n;
        m->appl += n;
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
    if (m->hw) return pcm_start(m->hw);
    return 0;
}

static int mm_drain(struct pcm_plugin *plugin) {
    (void)plugin;
    return 0;
}

static int mm_drop(struct pcm_plugin *plugin) {
    struct macmic *m = plugin->priv;
    if (m->hw) pcm_stop(m->hw);
    dsp_reset(m);
    m->appl = 0;
    return 0;
}

static int mm_ioctl(struct pcm_plugin *plugin, int cmd, void *arg) {
    (void)plugin; (void)arg;
    switch (cmd) {
    case SNDRV_PCM_IOCTL_HWSYNC:
    case SNDRV_PCM_IOCTL_RESET:
        return 0;
    default:
        return -EINVAL;
    }
}

static void *mm_mmap(struct pcm_plugin *plugin, void *addr, size_t length, int prot,
                     int flags, off_t offset) {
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
