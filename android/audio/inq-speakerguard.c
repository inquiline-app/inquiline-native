/*
 * inq-speakerguard: starts Aurora Silicon's speakerguardd (v2 speaker protection) on Android.
 *
 * Aurora's supervisor grants the speakers only with a record that this Mac's speaker wiring was
 * proven on its own hardware. On Aurora's Linux the Python program speakerguardd-selfcheck makes
 * that record. Android has no Python, so its hardware half is here, step for step:
 *   - the amps' registers: every amp receives the slot the map plays it on and sends its V and I
 *     on the slots the device tree gives;
 *   - the silent switch test: with a stream of zero samples only, each amp's V and I switches are
 *     turned off in turn, and exactly the one sense channel the map names must go quiet.
 * The other half (deriving the map) ran on the Mac with Aurora's own wiring.py (speaker_conf.h).
 * A passing record bound to this kernel, these parameters and this map is used again.
 *
 * Then it runs speakerguardd, as Aurora's service does: again after a crash, not after a refusal. Any failure leaves the speakers at the kernel's floor.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <dirent.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <signal.h>
#include <sys/wait.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <android/log.h>
#endif
#include <sound/asound.h>
#include <tinyalsa/asoundlib.h>
#include <tinyalsa/mac_card.h>
#include "speaker_conf.h"

#define VERSION "inq1"
#define STATE "/data/vendor/speakerguardd"
#define GUARD "/vendor/bin/speakerguardd"
/* Aurora's constants (speakerguardd-selfcheck) */
#define CAPTURE_FRAMES(rate) ((rate) * 2 / 5)
#define LEASE_MS 50
#define LIVE 16
#define QUIET 4
#define IDLE_RMS_MAX 2048

static struct spk_conf c;
static int lost;                     /* the test lost its own streams: says nothing about the wiring */
static char reason[256];
static int kmsg = -1;

static void say(const char *fmt, ...) {
    char b[400]; va_list a; va_start(a, fmt);
    int n = snprintf(b, sizeof(b), "<6>inq-speakerguard: "); n += vsnprintf(b + n, sizeof(b) - n - 2, fmt, a); va_end(a);
    if (n > (int)sizeof(b) - 2) n = sizeof(b) - 2;
    b[n] = 0;
#ifdef __ANDROID__
    __android_log_write(ANDROID_LOG_INFO, "inq-speakerguard", b + 21);
#endif
    b[n++] = '\n';
    if (kmsg >= 0) (void)!write(kmsg, b, n);
}
#define FAIL(...) do { snprintf(reason, sizeof(reason), __VA_ARGS__); return -1; } while (0)

static void nap(long ms) { struct timespec t = { ms / 1000, (ms % 1000) * 1000000L }; nanosleep(&t, NULL); }

/* The supervisor's own lines, until it ends. */
static void relay(int fd) {
    FILE *f = fdopen(fd, "r"); char l[360];
    if (!f) { close(fd); return; }
    while (fgets(l, sizeof(l), f)) { l[strcspn(l, "\n")] = 0; if (l[0]) say("speakerguardd: %s", l); }
    fclose(f);
}

/* ---------- controls, all on one file: the protection's owner ---------- */
static int ctl = -1;
static struct snd_ctl_elem_id eid(const char *name) {
    struct snd_ctl_elem_id id; memset(&id, 0, sizeof(id));
    id.iface = SNDRV_CTL_ELEM_IFACE_MIXER; snprintf((char *)id.name, sizeof(id.name), "%s", name);
    return id;
}
static int c_write(const char *name, long v) {
    struct snd_ctl_elem_value e; memset(&e, 0, sizeof(e)); e.id = eid(name); e.value.integer.value[0] = v;
    return ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_WRITE, &e) < 0 ? -errno : 0;
}
static int c_lock(const char *name) { struct snd_ctl_elem_id id = eid(name); return ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_LOCK, &id) ? -errno : 0; }
/* An enumerated control: the item number of `item`, or -errno. */
static int c_item(const char *name, const char *item) {
    struct snd_ctl_elem_info i; unsigned n = 1;
    for (unsigned k = 0; k < n; k++) {
        memset(&i, 0, sizeof(i)); i.id = eid(name); i.value.enumerated.item = k;
        if (ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_INFO, &i)) return -errno;
        if (i.type != SNDRV_CTL_ELEM_TYPE_ENUMERATED) return -EINVAL;
        n = i.value.enumerated.items;
        if (!strcmp(i.value.enumerated.name, item)) return (int)k;
    }
    return -ENODATA;
}

/* ---------- registers ---------- */
static int find_i2c(const char *prefix, char *out, size_t n) {
    DIR *d = opendir("/sys/bus/i2c/devices"); struct dirent *e; int found = -1;
    while (d && (e = readdir(d))) {
        char p[320], v[64]; if (e->d_name[0] == '.') continue;
        snprintf(p, sizeof(p), "/sys/bus/i2c/devices/%s/of_node/sound-name-prefix", e->d_name);
        int f = open(p, O_RDONLY | O_CLOEXEC); if (f < 0) continue;
        ssize_t r = read(f, v, sizeof(v) - 1); close(f); if (r <= 0) continue; v[r] = 0;
        if (!strcmp(v, prefix)) { snprintf(out, n, "%s", e->d_name); found = 0; break; }
    }
    if (d) closedir(d);
    return found;
}
static int reg_read(int fd, int reg) {
    char line[64], *e;
    ssize_t r = pread(fd, line, sizeof(line) - 1, 0); if (r <= 0) return -1; line[r] = 0;
    char *nl = strchr(line, '\n'); if (!nl) return -1;
    size_t w = nl - line + 1;
    r = pread(fd, line, w, (off_t)reg * w); if (r != (ssize_t)w) return -1; line[r] = 0;
    if (strtol(line, &e, 16) != reg || *e != ':') return -1;
    return (int)strtol(e + 1, NULL, 16);
}
static int check_registers(void) {
    char mnt[] = SPK_RUN "/regs"; int bad = 0;
    if (!c.have_regs) FAIL("no register check for %s amps", c.family);
    if (unshare(CLONE_NEWNS) || mount(NULL, "/", NULL, MS_REC | MS_SLAVE, NULL)) FAIL("own mounts: %s", strerror(errno));
    mkdir(mnt, 0700);
    if (mount("debugfs", mnt, "debugfs", MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_RDONLY, NULL)) FAIL("amp registers: %s", strerror(errno));
    for (int p = 0; p < c.amps && !bad; p++) {
        struct spk_amp *a = &c.amp[p]; char dev[64], path[200];
        if (find_i2c(a->prefix, dev, sizeof(dev))) { snprintf(reason, sizeof(reason), "%s: no I2C device", a->prefix); bad = 1; break; }
        snprintf(path, sizeof(path), "%s/regmap/%s/registers", mnt, dev);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        int rx = fd < 0 ? -1 : reg_read(fd, c.regs[0]), v = fd < 0 ? -1 : reg_read(fd, c.regs[2]), i = fd < 0 ? -1 : reg_read(fd, c.regs[3]);
        if (fd >= 0) close(fd);
        say("%s (%s): receive %#x, V %#x, I %#x", a->prefix, dev, rx, v, i);
        if (rx < 0 || v < 0 || i < 0) { snprintf(reason, sizeof(reason), "%s: registers not readable", a->prefix); bad = 1; }
        else if ((rx & c.regs[1]) != p) { snprintf(reason, sizeof(reason), "%s receives slot %d, the map plays it on %d", a->prefix, rx & c.regs[1], p); bad = 1; }
        /* 8-bit slots, 16-bit sense channels; 0x40 enables the transmitter */
        else if (!(v & 0x40) || (v & 0x3f) != 2 * a->v_ch) { snprintf(reason, sizeof(reason), "%s: V sense register %#x, the map says channel %d", a->prefix, v, a->v_ch); bad = 1; }
        else if (!(i & 0x40) || (i & 0x3f) != 2 * a->i_ch) { snprintf(reason, sizeof(reason), "%s: I sense register %#x, the map says channel %d", a->prefix, i, a->i_ch); bad = 1; }
    }
    umount2(mnt, MNT_DETACH); rmdir(mnt);
    return bad ? -1 : 0;
}

/* ---------- the silent switch test ---------- */
static atomic_int stop, err, granted_, lapsed;
static struct pcm *spk, *sense;
static pthread_mutex_t lk = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int16_t *cap_buf; static size_t cap_need, cap_have; static int cap_on;

static void fifo(int prio) { struct sched_param p = { .sched_priority = prio }; sched_setscheduler(0, SCHED_FIFO, &p); }
static void *lease_main(void *u) {
    (void)u; fifo(50); int refused = 0;
    while (!atomic_load(&stop)) {
        int r = c_write("Speaker Protection", LEASE_MS);
        if (!r) atomic_store(&granted_, 1);
        else if (r == -ETIMEDOUT) atomic_store(&lapsed, 1);
        else if (r == -EBUSY && !atomic_load(&granted_) && !refused) refused = 1;
        else { atomic_store(&err, r); break; }
        nap(10);
    }
    return NULL;
}
static void *play_main(void *u) {      /* zero samples only */
    (void)u; fifo(20); static const int32_t zero[512 * 16];
    while (!atomic_load(&stop)) if (pcm_writei(spk, zero, 512) < 0) { if (!atomic_load(&stop)) atomic_store(&err, -EPIPE); break; }
    return NULL;
}
static void *read_main(void *u) {
    (void)u; fifo(20); int16_t b[480 * 32];
    while (!atomic_load(&stop)) {
        int r = pcm_wait(sense, 500);
        if (r <= 0 || pcm_readi(sense, b, 480) != 480) { if (!atomic_load(&stop)) atomic_store(&err, -EIO); break; }
        pthread_mutex_lock(&lk);
        if (cap_on) {
            size_t n = cap_need - cap_have; if (n > 480) n = 480;
            memcpy(cap_buf + cap_have * c.sense_pcm, b, n * c.sense_pcm * 2); cap_have += n;
            if (cap_have == cap_need) { cap_on = 0; pthread_cond_signal(&cv); }
        }
        pthread_mutex_unlock(&lk);
    }
    pthread_mutex_lock(&lk); pthread_cond_signal(&cv); pthread_mutex_unlock(&lk);
    return NULL;
}
/* One capture: for each sense channel 1 live, 0 quiet, -1 neither. */
static int capture(int *cls, double *loud) {
    nap(50);
    pthread_mutex_lock(&lk);
    cap_have = 0; cap_on = 1;
    while (cap_on && !atomic_load(&err)) {
        struct timespec t; clock_gettime(CLOCK_REALTIME, &t); t.tv_sec += 1;
        pthread_cond_timedwait(&cv, &lk, &t);
    }
    int ok = !cap_on; cap_on = 0;
    pthread_mutex_unlock(&lk);
    if (!ok || atomic_load(&err) || atomic_load(&lapsed)) lost = 1;
    if (lost) FAIL("the silent test lost its streams (%s%s)", strerror(-atomic_load(&err)), atomic_load(&lapsed) ? ", lease lapsed" : "");
    *loud = 0;
    static uint8_t seen[8192];
    for (int k = 0; k < c.sense; k++) {
        double sum = 0, sq = 0; int distinct = 0; memset(seen, 0, sizeof(seen));
        for (size_t f = 0; f < cap_need; f++) {
            int16_t v = cap_buf[f * c.sense_pcm + k]; uint16_t u = (uint16_t)v;
            sum += v; sq += (double)v * v;
            if (!(seen[u >> 3] & (1 << (u & 7)))) { seen[u >> 3] |= 1 << (u & 7); distinct++; }
        }
        double m = sum / cap_need, rms = sqrt(fmax(0, sq / cap_need - m * m));
        cls[k] = distinct >= LIVE ? 1 : distinct <= QUIET ? 0 : -1;
        if (rms > *loud) *loud = rms;
    }
    return 0;
}
static struct pcm *zopen(int card, int dev, unsigned fl, unsigned ch, enum pcm_format f, unsigned per, unsigned cnt, unsigned start) {
    struct pcm_config k = { .channels = ch, .rate = c.rate, .period_size = per, .period_count = cnt, .format = f, .start_threshold = start, .stop_threshold = per * cnt };
    struct pcm *p = pcm_open(card, dev, fl | PCM_MONOTONIC, &k);
    if (pcm_is_ready(p)) return p;
    snprintf(reason, sizeof(reason), "sound device %d: %s", dev, pcm_get_error(p)); pcm_close(p);
    return NULL;
}
static int switch_name(int amp, int kind, char *b, size_t n) {
    return snprintf(b, n, "%s%s%cSENSE Switch", c.amp[amp].ctl, c.amp[amp].ctl[0] ? " " : "", kind ? 'I' : 'V');
}
static int switch_test(int card) {
    int spk_dev = spk_pcm_device(card, "Secondary", 'p'), sense_dev = spk_pcm_device(card, "Speaker Sense", 'c');
    int nsw = 2 * c.amps, cls[2 * SPK_MAX_AMPS], bad = -1; double loud; char nm[64];
    pthread_t tl, tp, tr; int hl = 0, hp = 0, hr = 0;
    if (spk_dev < 0 || sense_dev < 0) FAIL("the card has no speaker or sense PCM");
    int item = c_item("Speaker Playback Mux", "Secondary");
    if (item != -ENOENT) {
        if (item < 0) FAIL("the speaker mux has no Secondary");
        if (c_lock("Speaker Playback Mux") || c_write("Speaker Playback Mux", item)) FAIL("cannot route the speakers");
    }
    for (int s = 0; s < nsw; s++) { switch_name(s / 2, s & 1, nm, sizeof(nm)); int r = c_write(nm, 1); if (r < 0) FAIL("%s: %s", nm, strerror(-r)); }
    enum pcm_format f = !strcmp(c.format, "S16LE") ? PCM_FORMAT_S16_LE : !strcmp(c.format, "S32LE") ? PCM_FORMAT_S32_LE : PCM_FORMAT_S24_LE;
    cap_need = CAPTURE_FRAMES(c.rate); cap_buf = malloc(cap_need * c.sense_pcm * 2);
    sense = zopen(card, sense_dev, PCM_IN, c.sense_pcm, PCM_FORMAT_S16_LE, 480, 8, 1);
    if (!sense || !cap_buf) goto out;
    if (pcm_start(sense)) { snprintf(reason, sizeof(reason), "sense does not start: %s", pcm_get_error(sense)); goto out; }
    hl = !pthread_create(&tl, NULL, lease_main, NULL);
    for (int i = 0; i < 200 && !atomic_load(&granted_) && !atomic_load(&err); i++) nap(5);
    if (!atomic_load(&granted_)) { snprintf(reason, sizeof(reason), "the kernel granted nothing (%s)", strerror(-atomic_load(&err))); goto out; }
    spk = zopen(card, spk_dev, PCM_OUT, c.speaker_pcm, f, 512, 8, 1024);
    if (!spk) goto out;
    hp = !pthread_create(&tp, NULL, play_main, NULL);
    hr = !pthread_create(&tr, NULL, read_main, NULL);
    nap(100);
    if (capture(cls, &loud)) goto out;
    for (int k = 0; k < c.sense; k++) if (cls[k] != 1) { snprintf(reason, sizeof(reason), "sense channel %d is not live", k); goto out; }
    if (loud > IDLE_RMS_MAX) { snprintf(reason, sizeof(reason), "sense reads %.0f counts in silence", loud); goto out; }
    say("sense live on %d channels, at most %.1f counts in silence", c.sense, loud);
    /* Coded, as Aurora does: capture j has two-of-k switches off, so each switch has its own pattern. */
    int k = 2; while (k * (k - 1) / 2 < nsw) k++;
    uint32_t code[2 * SPK_MAX_AMPS], quiet[2 * SPK_MAX_AMPS] = { 0 }; int n = 0;
    for (int a = 0; a < k; a++) for (int b = a + 1; b < k && n < nsw; b++) code[n++] = 1u << a | 1u << b;
    if (k >= nsw) { k = nsw; for (int s = 0; s < nsw; s++) code[s] = 1u << s; }
    for (int j = 0; j < k; j++) {
        for (int v = 0; v < 2; v++) {
            int r = 0;
            for (int s = 0; s < nsw; s++) if (code[s] >> j & 1) { switch_name(s / 2, s & 1, nm, sizeof(nm)); int w = c_write(nm, v); if (w < 0) r = w; }
            if (r) { snprintf(reason, sizeof(reason), "sense switches: %s", strerror(-r)); goto out; }
            if (v == 0 && capture(cls, &loud)) goto out;
        }
        for (int q = 0; q < c.sense; q++) {
            if (cls[q] < 0) { snprintf(reason, sizeof(reason), "sense channel %d is neither live nor quiet", q); goto out; }
            if (!cls[q]) quiet[q] |= 1u << j;
        }
    }
    bad = 0;
    for (int s = 0; s < nsw && !bad; s++) {
        int want = s & 1 ? c.amp[s / 2].i_ch : c.amp[s / 2].v_ch;
        if (want < 0 || want >= c.sense || quiet[want] != code[s]) {
            snprintf(reason, sizeof(reason), "%s %c: channel %d followed %#x, its switch is %#x", c.amp[s / 2].prefix, s & 1 ? 'I' : 'V', want, want >= 0 && want < c.sense ? quiet[want] : 0, code[s]);
            bad = -1;
        }
    }
out:
    atomic_store(&stop, 1);
    if (hp) pthread_join(tp, NULL);
    if (spk) { pcm_stop(spk); pcm_close(spk); }
    if (hl) pthread_join(tl, NULL);
    c_write("Speaker Protection", 0);
    if (hr) pthread_join(tr, NULL);
    if (sense) { pcm_stop(sense); pcm_close(sense); }
    for (int s = 0; s < nsw; s++) { switch_name(s / 2, s & 1, nm, sizeof(nm)); c_write(nm, 1); }
    free(cap_buf);
    return bad;
}

/* ---------- the record ---------- */
static int bind_text(char *b, size_t n, const char *result, const char *card, const char *kernel) {
    int w = snprintf(b, n, "schema=1\nversion=" VERSION "\nresult=%s\nboard=%s\nkernel=%s\nparams_sha256=%s\nwiring=%s\n"
        "card=%s\namps=%d\nsense=%d\nfamily=%s\nkey=%s\nmethod=%s\n", result, c.board, kernel, c.sha256, c.wiring, card, c.amps, c.sense, c.family, c.key, c.method);
    if (c.cap[0]) w += snprintf(b + w, n - w, "volume_cap_cdb=%s\n", c.cap);
    if (strcmp(result, "pass")) w += snprintf(b + w, n - w, "reason=%s\n", reason);
    return w;
}
static int put(const char *path, const char *b, int n) {
    char t[128]; snprintf(t, sizeof(t), "%s.new", path);
    int f = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (f < 0) return -1;
    int ok = write(f, b, n) == n && !fsync(f); close(f);
    return ok ? rename(t, path) : -1;
}

/* Puts the speakers on Aurora's protection (the kernel starts every boot on its volume lock). */
static int choose_interface(void) {
    int item = c_item("Speaker Protection Interface", "Speaker Protection");
    int e = item < 0 ? 0 : c_write("Speaker Protection Interface", item);
    if (e < 0) say("choosing the protection interface: %s", strerror(-e));
    return e < 0 ? -1 : 0;
}
static void rest(void) { for (;;) pause(); }
/* What the installer wrote when this Mac's speakers or microphones got no description (inqnative/speaker.py). */
static void say_why(void) {
    char l[360]; FILE *f = fopen(SPK_ETC "/off.txt", "re");
    while (f && fgets(l, sizeof(l), f)) { l[strcspn(l, "\n")] = 0; say("the installer says: %s", l); }
    if (f) fclose(f);
}

int main(void) {
    char want[1200], have[1200], num[16], uid[16]; struct utsname u; struct snd_ctl_card_info ci;
    kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
    umask(022);        /* as systemd gives Aurora's service; init's 077 would shut the audio HAL out of the shared folder */
    say_why();
    if (spk_conf_load(&c)) { say("no speaker description for this Mac; the speakers stay off"); rest(); }
    int f = open("/proc/device-tree/compatible", O_RDONLY | O_CLOEXEC); ssize_t r = f < 0 ? -1 : read(f, have, 64);
    if (f >= 0) close(f);
    if (r < 8 || strncmp(have, "apple,", 6) || strcmp(have + 6, c.board)) { say("described for %s, this is another Mac; the speakers stay off", c.board); rest(); }
    uname(&u);
    /* The card registers once its drivers are ready; the supervisor waits for it the same way. */
    int card, tries = 0;
    while ((card = mac_card_find_output(MAC_CARD_DRIVER, MAC_SPEAKERS)) < 0) { if (!tries++) say("waiting for the speaker card"); nap(200); }
    snprintf(num, sizeof(num), "/dev/snd/"); char path[64]; snprintf(path, sizeof(path), "/dev/snd/controlC%d", card);
    ctl = open(path, O_RDWR | O_CLOEXEC);
    memset(&ci, 0, sizeof(ci));
    if (ctl < 0 || ioctl(ctl, SNDRV_CTL_IOCTL_CARD_INFO, &ci)) { say("%s: %s", path, strerror(errno)); return 1; }
    if (choose_interface()) return 1;
    int n = bind_text(want, sizeof(want), "pass", (char *)ci.id, u.release);
    f = open(STATE "/selfcheck.bind", O_RDONLY | O_CLOEXEC); r = f < 0 ? -1 : read(f, have, sizeof(have) - 1); if (f >= 0) close(f);
    if (r == n && !memcmp(have, want, n)) say("this Mac's speaker wiring is already proven (%s)", c.wiring);
    else {
        int ok = 0;
        if (!strcmp(c.method, "derived")) {
            if (c_lock("Speaker Protection")) { say("the speakers' protection has another owner: %s", strerror(errno)); return 1; }
            ok = check_registers() == 0 && switch_test(card) == 0;
        } else ok = c.sense == 0;          /* nothing a silent test could read: Aurora's "static" */
        /* Once per start, as Aurora does: init runs us again. */
        if (!ok && lost && mkdir(SPK_RUN "/again", 0700) == 0) { say("%s; once more", reason); return 1; }
        if (!ok) n = bind_text(want, sizeof(want), "fail", (char *)ci.id, u.release);
        if (put(STATE "/selfcheck.bind", want, n)) say("writing the record: %s", strerror(errno));
        if (ok) say("speaker wiring proven: %s, %d amps, %d sense", c.wiring, c.amps, c.sense);
        else { say("speaker check FAILED, the speakers stay off: %s", reason); close(ctl); rest(); }
    }
    int dev = spk_pcm_device(card, "Secondary", 'p');
    snprintf(num, sizeof(num), "%d", dev); snprintf(uid, sizeof(uid), "%d", 1041 /* audioserver */);
    for (int quick = 0; quick < 5; ) {
        if (choose_interface()) return 1;
        struct timespec a, b; clock_gettime(CLOCK_MONOTONIC, &a);
        close(ctl); ctl = -1;              /* the protection's next owner is the supervisor */
        int out[2] = { -1, -1 };
        if (pipe2(out, O_CLOEXEC)) out[0] = out[1] = -1;
        pid_t me = getpid(), p = fork();
        if (p == 0) {
            prctl(PR_SET_PDEATHSIG, SIGKILL); if (getppid() != me) _exit(1);
            if (out[1] >= 0 || kmsg >= 0) { int o = out[1] >= 0 ? out[1] : kmsg; dup2(o, 1); dup2(o, 2); }
            execl(GUARD, GUARD, "--card", (char *)ci.id, "--pcm", num, "--uid", uid, "--params", SPK_ETC "/params.bin",
                  "--selfcheck", STATE "/selfcheck.bind", (char *)NULL);
            _exit(127);
        }
        if (out[1] >= 0) close(out[1]);
        if (out[0] >= 0) relay(out[0]);
        int st = 0; while (p > 0 && waitpid(p, &st, 0) < 0 && errno == EINTR);
        clock_gettime(CLOCK_MONOTONIC, &b);
        say("speakerguardd ended (%#x)", st);
        if (p < 0 || (WIFEXITED(st) && (WEXITSTATUS(st) == 78 || WEXITSTATUS(st) == 127))) break;   /* a refusal: the same again */
        quick = b.tv_sec - a.tv_sec < 10 ? quick + 1 : 0;
        nap(100);
        if ((ctl = open(path, O_RDWR | O_CLOEXEC)) < 0) return 1;
    }
    say("the speakers stay off");
    rest();
}
