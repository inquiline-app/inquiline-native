/*
 * libmacspk.so: tinyalsa PCM plugin for the Mac's built-in speakers.
 *
 * All sound processing and speaker protection is Aurora Silicon's speakerguardd v2, unchanged:
 * its LV2 plugins (libsgv2_lv2.so) voice the stereo program for this Mac's speakers and protect
 * them, with parameters compiled from the Mac's own tuning. This file only connects them to
 * Android, which has no PipeWire: it is the host of the two plugins, the speaker and sense PCMs'
 * owner, and the "session helper" that tells the supervisor whether anything wants to play.
 * No Mac model is named here: the shape of the machine comes from speaker_conf.h's file.
 *
 *   Android -> ring -> [voicing -> protect] -> speaker PCM ("Secondary")
 *                                  ^------------ V/I sense PCM ("Speaker Sense")
 *
 * One real-time thread runs the plugins in blocks of 512 frames for as long as something wants to
 * play. The kernel starts the speakers only under the supervisor's grant, and the supervisor
 * grants only while the plugins run, so the thread first runs them on silence by the clock, and
 * opens the speakers once granted. Without a grant nothing is ever sent. After the last sound the
 * speakers stay on for a while, as with Aurora's session helper: a short pause costs nothing.
 *
 * The threads outlive a stream, and tinyalsa unloads its plugin with each one: the library is linked
 * with -z nodelete, which keeps it (and the engine) in the process.
 *
 * On a Mac without a description, or with no grant, the plugin takes the sound and drops it at
 * normal speed, so apps keep playing.
 */
#define LOG_TAG "macspk"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <android/log.h>
#define ALOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)
#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)
#else
#define ALOGI(...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#define ALOGE ALOGI
#endif
#include <sound/asound.h>
#include <tinyalsa/mac_card.h>
#include <tinyalsa/asoundlib.h>
#include <tinyalsa/plugin.h>
#include "speaker_conf.h"

int pcm_state(struct pcm *pcm);     /* tinyalsa exports it, but its header leaves it out */

#define BLOCK 512               /* the plugins' quantum: the tuning was measured with it */
#define QUEUE 3                 /* blocks of silence ahead of the program in the speaker PCM */
#define PCM_PERIODS 8
#ifndef IDLE_HOLD_MS
#define IDLE_HOLD_MS 5000       /* the speakers stay on this long after the last sound: Aurora's IDLE_HOLD_S */
#endif
#define NO_GRANT_NS 2000000000LL   /* no grant for this long: none is coming */
#define RATE_NS(n) ((int64_t)(n) * 1000000000LL / conf.rate)

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}
static void sleep_until(int64_t ns) {
    struct timespec t = { ns / 1000000000LL, ns % 1000000000LL };
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL) == EINTR) {}
}

/* ---------- the engine: one per process ---------- */
static struct spk_conf conf;
static struct {
    pthread_once_t once;
    int ready;
    const lv2_desc *vd, *pd;
    void *voice, *protect;
    pthread_mutex_t lock;
    pthread_cond_t cond;         /* work for the threads, room or progress for the writer */
    /* under lock */
    int want;                    /* a stream is open and has sound to play */
    int draining;                /* play a last partial block instead of waiting to fill it */
    float *ring; size_t cap, rd, fill;   /* stereo frames */
    uint64_t taken;              /* program frames given to the plugins since the last flush */
    int64_t behind, stamp;       /* of those, not yet out of the speakers at time stamp */
    int engaged, primed;
    void *owner;
    /* engine thread only */
    struct mixer *mx; struct mixer_ctl *grant;
    int card, spk_dev, sense_dev;
    struct pcm *spk, *sense;
    atomic_int play;             /* what the report says */
    atomic_int report;           /* the reporter runs */
} E = { .once = PTHREAD_ONCE_INIT, .lock = PTHREAD_MUTEX_INITIALIZER, .cond = PTHREAD_COND_INITIALIZER };

static float in_[2][BLOCK], lane[SPK_MAX_AMPS][BLOCK], out_[SPK_MAX_AMPS][BLOCK], sns[2 * SPK_MAX_AMPS][BLOCK];
static float c_volume = 1.0f, c_db = 0.0f, c_vhealth, c_latency, c_health, c_delay;
static int32_t spk_buf[BLOCK * 16];
static int16_t sense_buf[BLOCK * 32];

/* How loud Android plays: the gain it has applied to the loudest sound in the mix. Each app's sound keeps its own
 * volume that way. The voicing gets it as the position of this Mac's volume control (Aurora's law, the other way
 * round), for everything that depends on it: quiet sound needs more bass. It must not attenuate a second time. */
static _Atomic float level = 1.0f;
__attribute__((visibility("default"))) void macspk_set_level(float gain) { if (gain > 0 && gain <= 1) atomic_store(&level, gain); }
static float volume_position(float gain) {
    if (!conf.have_volume) return 1.0f;
    double db = 20 * log10(gain), s = conf.volume < 0 ? 1 - db / conf.volume : pow(10, db / 60);
    if (conf.volume < 0) s = s > 0 ? s * s : 0;
    return s < 0.01 ? 0.01f : (float)s;                     /* 0 would be a mute */
}

static void sense_ports(int on) {
    for (int i = 0; i < conf.unit_sense; i++) E.pd->connect_port(E.protect, 2 * conf.amps + i, on ? sns[i] : NULL);
}

static void low_init(void);
static void engine_load(void) {
    pthread_condattr_t ca;
    pthread_condattr_init(&ca); pthread_condattr_setclock(&ca, CLOCK_MONOTONIC); pthread_cond_init(&E.cond, &ca);
    pthread_mutexattr_t ma;
    pthread_mutexattr_init(&ma); pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_INHERIT); pthread_mutex_init(&E.lock, &ma);
    if (spk_conf_load(&conf)) { ALOGI("no speaker description for this Mac: speakers stay off"); return; }
    char page[96], want[80];
    snprintf(page, sizeof(page), SPK_RUN "/%u/engine", getuid());
    setenv("SGV2_PARAMS", SPK_ETC "/params.bin", 1);
    setenv("SGV2_ENGINE_PAGE", page, 1);
    void *so = dlopen(SGV2_LIB, RTLD_NOW | RTLD_LOCAL);
    const lv2_desc *(*get)(uint32_t) = so ? (const lv2_desc *(*)(uint32_t))dlsym(so, "lv2_descriptor") : NULL;
    if (!get) { ALOGE("cannot load %s: %s", SGV2_LIB, dlerror()); return; }
    for (uint32_t i = 0; ; i++) {
        const lv2_desc *d = get(i);
        if (!d) break;
        snprintf(want, sizeof(want), SGV2_URI "%s", conf.plugin);
        if (!strcmp(d->uri, want)) E.pd = d;
        snprintf(want, sizeof(want), SGV2_URI "voicing-%dch", conf.amps);
        if (!strcmp(d->uri, want)) E.vd = d;
    }
    if (!E.pd || !E.vd) { ALOGE("no speaker plugin for %s", conf.plugin); return; }
    E.voice = E.vd->instantiate(E.vd, conf.rate, "", NULL);
    E.protect = E.pd->instantiate(E.pd, conf.rate, "", NULL);
    if (!E.voice || !E.protect) { ALOGE("speaker plugins did not start"); return; }
    const int n = conf.amps;
    E.vd->connect_port(E.voice, 0, in_[0]); E.vd->connect_port(E.voice, 1, in_[1]);
    for (int i = 0; i < n; i++) E.vd->connect_port(E.voice, 2 + i, lane[i]);
    E.vd->connect_port(E.voice, n + 2, &c_volume);
    E.vd->connect_port(E.voice, n + 3, &c_db);              /* 0 dB: Android has applied the volume */
    E.vd->connect_port(E.voice, n + 4, &c_vhealth);
    for (int i = 0; i < n; i++) { E.pd->connect_port(E.protect, i, lane[i]); E.pd->connect_port(E.protect, n + i, out_[i]); }
    sense_ports(0);
    E.pd->connect_port(E.protect, 2 * n + conf.unit_sense, &c_latency);
    E.pd->connect_port(E.protect, 2 * n + conf.unit_sense + 1, &c_health);
    E.pd->connect_port(E.protect, 2 * n + conf.unit_sense + 2, &c_delay);
    low_init();
    E.ready = 1;
}

/* Takes one block of the program (silence where there is none). Returns the program frames taken. */
static int take_block(int program) {
    int n = 0;
    pthread_mutex_lock(&E.lock);
    if (program) {
        size_t need = E.primed ? 1 : BLOCK * 2;            /* two blocks before the first sound */
        if (need > E.cap) need = E.cap;
        if (E.fill >= need || (E.draining && E.fill)) {
            n = E.fill < BLOCK ? (int)E.fill : BLOCK;
            E.primed = n == BLOCK;
            for (int i = 0; i < n; i++) {
                in_[0][i] = E.ring[2 * E.rd]; in_[1][i] = E.ring[2 * E.rd + 1];
                E.rd = (E.rd + 1) % E.cap;
            }
            E.fill -= n; E.taken += n;
        } else E.primed = 0;
    }
    pthread_cond_broadcast(&E.cond);
    pthread_mutex_unlock(&E.lock);
    for (int c = 0; c < 2; c++) memset(&in_[c][n], 0, (BLOCK - n) * sizeof(float));
    return n;
}

/* The low-pass Aurora puts ahead of some speakers' voicing (PipeWire's bq_lowpass, in series). */
static struct { double b0, b1, b2, a1, a2, z[2][2]; } low[8];
static void low_init(void) {
    for (int s = 0; s < conf.lows; s++) {
        double w = 2 * M_PI * conf.low_hz / conf.rate, a = sin(w) / (2 * conf.low_q[s]), a0 = 1 + a, k = 1 - cos(w);
        memset(&low[s], 0, sizeof(low[s]));
        low[s].b0 = low[s].b2 = k / 2 / a0; low[s].b1 = k / a0; low[s].a1 = -2 * cos(w) / a0; low[s].a2 = (1 - a) / a0;
    }
}
static void run_plugins(void) {
    static int last_h = -1, last_v = -1;
    static float told;
    float g = atomic_load(&level);
    if (g != told) { told = g; c_volume = volume_position(g); }
    for (int s = 0; s < conf.lows; s++) for (int c = 0; c < 2; c++) for (int i = 0; i < BLOCK; i++) {
        double x = in_[c][i], y = low[s].b0 * x + low[s].z[c][0];
        low[s].z[c][0] = low[s].b1 * x - low[s].a1 * y + low[s].z[c][1];
        low[s].z[c][1] = low[s].b2 * x - low[s].a2 * y;
        in_[c][i] = (float)y;
    }
    E.vd->run(E.voice, BLOCK);
    for (int a = 0; a < conf.amps; a++) if (conf.gain[a] != 1.0f) for (int i = 0; i < BLOCK; i++) lane[a][i] *= conf.gain[a];
    E.pd->run(E.protect, BLOCK);
    if ((int)c_health != last_h || (int)c_vhealth != last_v) {
        last_h = (int)c_health; last_v = (int)c_vhealth;
        ALOGI("speaker protection health %#x, voicing %d", last_h, last_v);
    }
}

static void put_frames(void) {
    const int w = conf.speaker_pcm;
    const float scale = !strcmp(conf.format, "S16LE") ? 32768.0f : !strcmp(conf.format, "S32LE") ? 2147483648.0f : 8388608.0f;
    int16_t *s16 = (int16_t *)spk_buf;
    const int half = scale == 32768.0f;
    memset(spk_buf, 0, (size_t)BLOCK * w * (half ? 2 : 4));
    for (int a = 0; a < conf.amps; a++) {
        const float *x = out_[conf.unit[a]];
        for (int i = 0; i < BLOCK; i++) {
            double v = (double)x[i] * scale;                /* the plugin bounds its output to 1.0 */
            if (!(v > -scale)) v = -scale;
            if (v > scale - 1) v = scale - 1;
            if (half) s16[i * w + a] = (int16_t)lrint(v); else spk_buf[i * w + a] = (int32_t)lrint(v);
        }
    }
}

static void amps_close(void) {
    if (E.spk) { pcm_stop(E.spk); pcm_close(E.spk); E.spk = NULL; }
    if (E.sense) { pcm_stop(E.sense); pcm_close(E.sense); E.sense = NULL; }
    sense_ports(0);
}

static struct pcm *open_pcm(int dev, unsigned flags, unsigned ch, enum pcm_format f, unsigned start) {
    struct pcm_config c = { .channels = ch, .rate = conf.rate, .period_size = BLOCK, .period_count = PCM_PERIODS,
                            .format = f, .start_threshold = start, .stop_threshold = BLOCK * PCM_PERIODS };
    struct pcm *p = pcm_open(E.card, dev, flags | PCM_MONOTONIC | PCM_NORESTART | PCM_FORCE_HW, &c);
    if (pcm_is_ready(p)) return p;
    ALOGE("speaker card %d device %d: %s", E.card, dev, pcm_get_error(p));
    pcm_close(p);
    return NULL;
}

/* Under a grant: opens the sense and the speakers and starts both on silence. */
static int amps_open(void) {
    enum pcm_format f = !strcmp(conf.format, "S16LE") ? PCM_FORMAT_S16_LE :
                        !strcmp(conf.format, "S32LE") ? PCM_FORMAT_S32_LE : PCM_FORMAT_S24_LE;
    if (conf.unit_sense) {
        E.sense = open_pcm(E.sense_dev, PCM_IN, conf.sense_pcm, PCM_FORMAT_S16_LE, 1);
        if (!E.sense || pcm_start(E.sense)) { ALOGE("speaker sense does not start"); amps_close(); return -1; }
    }
    E.spk = open_pcm(E.spk_dev, PCM_OUT, conf.speaker_pcm, f, QUEUE * BLOCK);
    if (!E.spk) { amps_close(); return -1; }
    memset(spk_buf, 0, sizeof(spk_buf));
    for (int i = 0; i < QUEUE; i++)
        if (pcm_writei(E.spk, spk_buf, BLOCK) < 0) { ALOGE("speakers do not start: %s", pcm_get_error(E.spk)); amps_close(); return -1; }
    sense_ports(1);
    return 0;
}

/* Waits for one block's time to pass on the speakers' own clock, and takes its sense. */
static int amps_wait(void) {
    if (!E.sense) {
        /* room for a block, never less than the silence queue behind it */
        unsigned avail; struct timespec ts;
        for (;;) {
            /* A system sleep and a withdrawn grant stop the stream. Its position then stands still and
             * tinyalsa reports it without an error: waiting for it to move would never end. */
            int state = pcm_state(E.spk);
            if (state != PCM_STATE_RUNNING) { ALOGE("speakers stopped (state %d)", state); return -1; }
            if (pcm_get_htimestamp(E.spk, &avail, &ts)) return -1;
            int queued = BLOCK * PCM_PERIODS - (int)avail;
            if (queued <= (QUEUE - 1) * BLOCK) return 0;
            sleep_until(now_ns() + RATE_NS(queued - (QUEUE - 1) * BLOCK));
        }
    }
    int r = pcm_wait(E.sense, 100);
    if (r <= 0) { ALOGE("speaker sense stopped (%d)", r); return -1; }
    r = pcm_readi(E.sense, sense_buf, BLOCK);
    if (r != BLOCK) { ALOGE("speaker sense: %s", pcm_get_error(E.sense)); return -1; }
    for (int k = 0; k < conf.unit_sense; k++) {
        float *d = sns[conf.port[k]];
        for (int i = 0; i < BLOCK; i++) d[i] = sense_buf[i * conf.sense_pcm + k] / 32768.0f;
    }
    return 0;
}

static int granted(void) {
    /* The starter's own hardware test holds a grant too, before the supervisor makes our page. */
    return E.grant && mixer_ctl_get_value(E.grant, 0) == 1 && access(getenv("SGV2_ENGINE_PAGE"), F_OK) == 0;
}

/* The card can come after us (or change its number): looked up at each start of sound. */
static int find_card(void) {
    if (E.mx) { mixer_close(E.mx); E.mx = NULL; E.grant = NULL; }
    E.card = mac_card_find_output(MAC_CARD_DRIVER, MAC_SPEAKERS);
    if (E.card < 0) return -1;
    E.spk_dev = spk_pcm_device(E.card, "Secondary", 'p');
    E.sense_dev = conf.unit_sense ? spk_pcm_device(E.card, "Speaker Sense", 'c') : 0;
    E.mx = mixer_open(E.card);
    E.grant = E.mx ? mixer_get_ctl_by_name(E.mx, "Speaker Protection") : NULL;
    return E.grant && E.spk_dev >= 0 && E.sense_dev >= 0 ? 0 : -1;
}

static void realtime(int prio) {
    struct sched_param p = { .sched_priority = prio };
    if (sched_setscheduler(0, SCHED_FIFO | SCHED_RESET_ON_FORK, &p)) ALOGE("no real-time priority: %s", strerror(errno));
}

static void *engine_main(void *arg) {
    (void)arg;
    pthread_setname_np(pthread_self(), "macspk-engine");
    realtime(3);
#ifdef __aarch64__
    uint64_t fpcr; __asm__ volatile("mrs %0, fpcr" : "=r"(fpcr)); fpcr |= 1u << 24; __asm__ volatile("msr fpcr, %0" : : "r"(fpcr));
#endif
    for (;;) {
        pthread_mutex_lock(&E.lock);
        E.engaged = 0;
        pthread_cond_broadcast(&E.cond);
        while (!E.want) pthread_cond_wait(&E.cond, &E.lock);
        E.engaged = 1; E.primed = 0;
        pthread_mutex_unlock(&E.lock);
        int card_ok = find_card() == 0;
        if (!card_ok) ALOGE("the speaker card is not there");
        E.vd->activate(E.voice); E.pd->activate(E.protect);
        atomic_store(&E.play, 1);
        pthread_mutex_lock(&E.lock); pthread_cond_broadcast(&E.cond); pthread_mutex_unlock(&E.lock);
        int64_t next = now_ns(), since = next /* sound waits for the speakers */, retry = 0, ended = 0;
        int was = -1, quiet = 0, played = 0, clear = 0;
        for (;;) {
            pthread_mutex_lock(&E.lock);
            int want = E.want;
            pthread_mutex_unlock(&E.lock);
            int g = card_ok && granted();
            if (E.spk) {
                /* the speakers play: their clock */
                if (want) quiet = 0;
                else if (++quiet > (int)((int64_t)IDLE_HOLD_MS * conf.rate / 1000 / BLOCK)) { amps_close(); next = now_ns(); played = 0; continue; }
                int ok = amps_wait() == 0, n = 0;
                if (ok) {
                    n = take_block(want);
                    run_plugins();
                    put_frames();
                    ok = pcm_writei(E.spk, spk_buf, BLOCK) >= 0;
                    if (!ok) ALOGE("speakers stopped: %s", pcm_get_error(E.spk));
                }
                if (ok) {
                    played = 1;
                    unsigned avail; struct timespec ts;
                    if (!pcm_get_htimestamp(E.spk, &avail, &ts)) {
                        pthread_mutex_lock(&E.lock);
                        E.behind = (int64_t)BLOCK * PCM_PERIODS - avail - (BLOCK - n) + (int64_t)c_latency;
                        if (E.behind < 0) E.behind = 0;
                        E.stamp = ts.tv_sec * 1000000000LL + ts.tv_nsec;
                        pthread_mutex_unlock(&E.lock);
                    }
                    continue;
                }
                amps_close();
                next = now_ns();
                /* a lost stream starts again at once; one that never ran, like one that does not open */
                if (played) since = next; else retry = next + 250000000LL;
                played = 0;
                continue;
            }
            if (want) {
                if (ended) { since = now_ns(); was = -1; }      /* sound came back before we were done */
                ended = clear = 0;
                atomic_store(&E.play, 1);
            }
            if (want && g && now_ns() >= retry) {
                if (was != 1) { ALOGI("speakers granted after %lld ms", (long long)((now_ns() - since) / 1000000)); was = 1; }
                if (amps_open() == 0) continue;
                retry = now_ns() + 250000000LL;
            } else if (want && !g && was == 1) { ALOGI("speaker grant withdrawn"); was = 0; }
            if (!want) {
                /* Nothing plays. Closing the speakers can take longer than the supervisor lets their
                 * state go unread: it then takes the grant back as after a fault, and the next one
                 * waits until the plugins have run steadily for a while. They do that now, not when
                 * the next sound is waiting: once it would grant again, say that nothing plays and
                 * run on until the grant has gone back. */
                if (!ended) ended = now_ns();
                if (g || now_ns() - ended > NO_GRANT_NS) clear = 1;
                if (clear) { atomic_store(&E.play, 0); if (!g) break; }
            }
            /* No grant: the plugins run on silence by the clock. The program waits, and once it is
             * clear that no grant is coming it is dropped at normal speed. */
            int drop = want && now_ns() - since > NO_GRANT_NS;
            int n = take_block(drop);
            memset(in_, 0, sizeof(in_));
            run_plugins();
            pthread_mutex_lock(&E.lock);
            E.behind = 0; E.stamp = now_ns(); (void)n;
            pthread_mutex_unlock(&E.lock);
            next += RATE_NS(BLOCK);
            if (now_ns() > next + 100000000LL) next = now_ns();
            sleep_until(next);
        }
    }
    return NULL;
}

/* The supervisor's "session helper": every 50 ms while the engine runs, whether something plays.
 * The path it vouches for lives in this process: nothing else can reach the plugins. */
static void *report_main(void *arg) {
    (void)arg;
    pthread_setname_np(pthread_self(), "macspk-report");
    char path[96], tmp[112], line[256], stat[1024];
    snprintf(path, sizeof(path), SPK_RUN "/%u/helper/session", getuid());
    snprintf(tmp, sizeof(tmp), "%s.new", path);
    unsigned long long start = 0;
    int fd = open("/proc/self/stat", O_RDONLY | O_CLOEXEC);
    ssize_t n = fd >= 0 ? read(fd, stat, sizeof(stat) - 1) : -1;
    if (fd >= 0) close(fd);
    if (n > 0) {
        stat[n] = 0;
        char *p = strrchr(stat, ')');
        for (int f = 2; p && f < 22; f++) p = strchr(p + 1, ' ');
        if (p) start = strtoull(p + 1, NULL, 10);
    }
    int last_play = 0, failed = 0;
    for (;;) {
        int play = atomic_load(&E.play);
        if (play || last_play) {
            int len = snprintf(line, sizeof(line), "links=1 carrier=1 mono_ns=%lld pid=%d start=%llu wiring=%s play=%d\n",
                               (long long)now_ns(), getpid(), start, conf.wiring, play);
            fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0640);
            /* the supervisor reads it through the group; init gave us a mask that takes that away */
            int ok = fd >= 0 && fchmod(fd, 0640) == 0 && write(fd, line, len) == len;
            if (fd >= 0) close(fd);
            ok = ok && rename(tmp, path) == 0;
            if (!ok && !failed) ALOGE("cannot tell the speaker supervisor: %s", strerror(errno));
            failed = !ok;
        }
        pthread_mutex_lock(&E.lock);
        if (play || last_play) {
            int64_t t = now_ns() + 50000000LL;
            struct timespec ts = { t / 1000000000LL, t % 1000000000LL };
            while (atomic_load(&E.play) == play && pthread_cond_timedwait(&E.cond, &E.lock, &ts) == 0) {}
        } else while (!atomic_load(&E.play)) pthread_cond_wait(&E.cond, &E.lock);
        pthread_mutex_unlock(&E.lock);
        last_play = play;
    }
    return NULL;
}

static void engine_start(void) {
    engine_load();
    if (!E.ready) return;
    pthread_t t;
    if (pthread_create(&t, NULL, report_main, NULL) || pthread_create(&t, NULL, engine_main, NULL)) { E.ready = 0; return; }
    ALOGI("speakers of %s: %d amps, %d sense, %s, wiring %s", conf.board, conf.amps, conf.unit_sense, conf.format, conf.wiring);
}

/* ---------- the plugin ---------- */
struct macspk {
    struct pcm_plugin plugin;
    struct pcm_plugin_hw_constraints con;
    unsigned int period_size, period_count, buffer_size;
    uint64_t appl, last_hw;
    struct timespec last_ts;
    /* no speakers: a clock that uses up the sound */
    int mute, mute_run;
    uint64_t mute_base;
    int64_t mute_t0;
};
#define MUTE_RATE 48000

static uint64_t mute_pos(struct macspk *m) {
    int64_t t = now_ns();
    m->last_ts.tv_sec = t / 1000000000LL; m->last_ts.tv_nsec = t % 1000000000LL;
    if (!m->mute_run) return m->appl;
    uint64_t pos = m->mute_base + (uint64_t)((t - m->mute_t0) / 1000 * MUTE_RATE / 1000000);
    if (pos >= m->appl) { pos = m->appl; m->mute_run = 0; }
    return pos;
}
static void mute_sleep(uint64_t frames) { sleep_until(now_ns() + (int64_t)(frames * 1000000000ULL / MUTE_RATE) + 1); }
static void mute_write(struct macspk *m, uint64_t left) {
    while (left) {
        uint64_t pos = mute_pos(m), room = m->buffer_size - (m->appl - pos);
        if (!room) { mute_sleep(m->period_size); continue; }
        uint64_t n = left < room ? left : room;
        if (!m->mute_run) { m->mute_base = m->appl; m->mute_t0 = now_ns(); m->mute_run = 1; }
        m->appl += n; left -= n;
    }
}

static int mine(struct macspk *m) { return E.ready && E.owner == m; }
/* under lock */
static void flush(void) { E.rd = E.fill = 0; E.taken = 0; E.behind = 0; E.primed = 0; E.draining = 0; }
static void release_engine(struct macspk *m) {
    pthread_mutex_lock(&E.lock);
    if (mine(m)) {
        E.want = 0; flush();
        pthread_cond_broadcast(&E.cond);
        E.owner = NULL;
    }
    pthread_mutex_unlock(&E.lock);
}

static int mp_open(struct pcm_plugin **plugin, unsigned int card, unsigned int device, unsigned int flags) {
    if (flags & PCM_IN) return -EINVAL;
    pthread_once(&E.once, engine_start);
    struct macspk *m = calloc(1, sizeof(*m));
    if (!m) return -ENOMEM;
    m->con.access = (1ULL << SNDRV_PCM_ACCESS_RW_INTERLEAVED) | (1ULL << SNDRV_PCM_ACCESS_MMAP_INTERLEAVED);
    m->con.format = 1ULL << SNDRV_PCM_FORMAT_S16_LE;
    m->con.bit_width.min = m->con.bit_width.max = 16;
    m->con.channels.min = m->con.channels.max = 2;
    m->con.rate.min = m->con.rate.max = E.ready ? conf.rate : MUTE_RATE;
    m->con.periods.min = 2; m->con.periods.max = 16;
    m->con.period_bytes.min = 64 * 4; m->con.period_bytes.max = 8192 * 4;
    m->plugin.card = card; m->plugin.device = device;
    m->plugin.constraints = &m->con;
    m->plugin.priv = m;
    *plugin = &m->plugin;
    return 0;
}

static int mp_close(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    release_engine(m);
    free(m);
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
    m->appl = m->last_hw = 0;
    pthread_mutex_lock(&E.lock);
    if (E.ready && (!E.owner || E.owner == m)) {
        /* What is on its way through the plugins and the speaker PCM is part of the stream's buffer. */
        int cap = (int)m->buffer_size - (QUEUE + 1) * BLOCK;
        if (cap < 2 * BLOCK) cap = 2 * BLOCK;
        float *r = calloc((size_t)cap, 2 * sizeof(float));
        if (r) { free(E.ring); E.ring = r; E.cap = cap; flush(); E.owner = m; }
    }
    m->mute = !mine(m);
    pthread_mutex_unlock(&E.lock);
    return 0;
}

static int mp_sw_params(struct pcm_plugin *plugin, struct snd_pcm_sw_params *params) { (void)plugin; (void)params; return 0; }

static int mp_sync_ptr(struct pcm_plugin *plugin, struct snd_pcm_sync_ptr *sp) {
    struct macspk *m = plugin->priv;
    uint64_t hw;
    if (m->mute) hw = mute_pos(m);
    else {
        pthread_mutex_lock(&E.lock);
        hw = E.taken > (uint64_t)E.behind ? E.taken - E.behind : 0;
        int64_t t = E.stamp ? E.stamp : now_ns();
        pthread_mutex_unlock(&E.lock);
        m->last_ts.tv_sec = t / 1000000000LL; m->last_ts.tv_nsec = t % 1000000000LL;
        if (m->appl > hw + m->buffer_size) hw = m->appl - m->buffer_size;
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
    if (m->mute) { mute_write(m, x->frames); x->result = x->frames; return 0; }
    const int16_t *in = x->buf;
    size_t left = x->frames;
    pthread_mutex_lock(&E.lock);
    if (!E.want) { E.want = 1; pthread_cond_broadcast(&E.cond); }
    E.draining = 0;
    while (left) {
        while (E.fill == E.cap) pthread_cond_wait(&E.cond, &E.lock);
        size_t w = (E.rd + E.fill) % E.cap, n = E.cap - E.fill;
        if (n > left) n = left;
        if (n > E.cap - w) n = E.cap - w;
        for (size_t i = 0; i < 2 * n; i++) E.ring[2 * w + i] = in[i] / 32768.0f;
        in += 2 * n; E.fill += n; left -= n; m->appl += n;
    }
    pthread_mutex_unlock(&E.lock);
    x->result = x->frames;
    return 0;
}

static int mp_readi(struct pcm_plugin *plugin, struct snd_xferi *x) { (void)plugin; (void)x; return -EINVAL; }
static int mp_ttstamp(struct pcm_plugin *plugin, int *tstamp) { (void)plugin; (void)tstamp; return 0; }
static int mp_prepare(struct pcm_plugin *plugin) { (void)plugin; return 0; }
static int mp_start(struct pcm_plugin *plugin) { (void)plugin; return 0; }   /* starts once sound is written */

static int mp_drain(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    if (m->mute) { uint64_t pos = mute_pos(m); if (m->appl > pos) mute_sleep(m->appl - pos); return 0; }
    pthread_mutex_lock(&E.lock);
    E.draining = 1;
    while (E.want && E.fill) pthread_cond_wait(&E.cond, &E.lock);
    E.draining = 0;
    int64_t behind = E.behind;
    pthread_mutex_unlock(&E.lock);
    if (behind) sleep_until(now_ns() + RATE_NS(behind));
    return 0;
}

static int mp_drop(struct pcm_plugin *plugin) {
    struct macspk *m = plugin->priv;
    if (!m->mute) {
        pthread_mutex_lock(&E.lock);
        E.want = 0; flush();
        pthread_cond_broadcast(&E.cond);
        pthread_mutex_unlock(&E.lock);
    }
    m->appl = 0; m->last_hw = 0; m->mute_run = 0;
    return 0;
}

static int mp_ioctl(struct pcm_plugin *plugin, int cmd, void *arg) {
    (void)plugin; (void)arg;
    return cmd == (int)SNDRV_PCM_IOCTL_HWSYNC || cmd == (int)SNDRV_PCM_IOCTL_RESET ? 0 : -EINVAL;
}
static void *mp_mmap(struct pcm_plugin *plugin, void *addr, size_t length, int prot, int flags, off_t offset) {
    (void)plugin; (void)addr; (void)length; (void)prot; (void)flags; (void)offset;
    return MAP_FAILED; /* tinyalsa falls back to SYNC_PTR */
}
static int mp_munmap(struct pcm_plugin *plugin, void *addr, size_t length) { (void)plugin; (void)addr; (void)length; return 0; }

static int mp_poll(struct pcm_plugin *plugin, struct pollfd *pfd, nfds_t nfds, int timeout) {
    struct macspk *m = plugin->priv;
    int64_t end = timeout < 0 ? INT64_MAX : now_ns() + timeout * 1000000LL;
    for (;;) {
        int room;
        if (m->mute) room = m->appl - mute_pos(m) <= m->buffer_size - m->period_size;
        else { pthread_mutex_lock(&E.lock); room = E.cap - E.fill >= m->period_size; pthread_mutex_unlock(&E.lock); }
        if (room) { if (nfds) pfd[0].revents = POLLOUT; return 1; }
        int64_t t = now_ns() + 2000000LL;
        if (t > end) return 0;
        sleep_until(t);
    }
}

__attribute__((visibility("default")))
const struct pcm_plugin_ops pcm_plugin_ops = {
    .open = mp_open, .close = mp_close, .hw_params = mp_hw_params, .sw_params = mp_sw_params,
    .sync_ptr = mp_sync_ptr, .writei_frames = mp_writei, .readi_frames = mp_readi, .ttstamp = mp_ttstamp,
    .prepare = mp_prepare, .start = mp_start, .drain = mp_drain, .drop = mp_drop, .ioctl = mp_ioctl,
    .mmap = mp_mmap, .munmap = mp_munmap, .poll = mp_poll,
};
