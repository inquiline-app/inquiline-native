// SPDX-License-Identifier: MIT
// inq-recorder: Android's own messages (logd: main, system, crash) and the kernel's (/dev/kmsg), kept in the unused
// "recovery_a" partition, where macOS can read them when Android does not start any more. Nothing leaves the Mac.
//
// The first 8 MiB belong to inqinit (the kernel's messages from the start of the last two starts). The rest is a ring of
// 256 KiB segments, the oldest is overwritten. Each is a zlib stream of its own behind a 4 KiB header:
//   "INQSEG01", u64 number, u64 start of this run (Unix ms), u32 compressed length, u32 CRC-32 of the compressed bytes
// What was written stays valid while a segment grows, so a crash costs at most the last second.
//
// What the drivers say in detail (their messages for developers, switched on here) goes into books of its own, one for each
// kind of hardware, so that a trackpad that says much cannot push out anything else. A book is a small ring of its own
// at the end of the partition; its segments start with "INQDET01" and have the book's name behind the CRC.
//
// With INQ_QUIET in the environment nothing is switched on: only the usual messages, all in the ring.
//
//   inq-recorder PARTITION [logd socket] [kernel messages] [graphics file] [folder put before the switches' paths]
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#define FIRST (8ull << 20)
#define SEG (256u << 10)
#define HEAD 4096u
#define ROOM 1024u                       // what a last flush may still need
#define EVERY 1000                       // ms: messages of a second go to the disk together

#define OWN 4u                           // segments of a book for one kind of hardware

struct head { char magic[8]; uint64_t seq, run; uint32_t len, crc; char name[24]; };
struct entry { uint16_t len, hdr; int32_t pid; uint32_t tid, sec, nsec, lid, uid; };   // liblog's logger_entry

struct book {
  const char *name;
  struct { const char *file, *word; } on[10];             // what makes the drivers say it
  const char *says[12];                                   // such a message of the kernel belongs here
  uint32_t first, segs, at, safe, held; int open, pending; struct head h; z_stream z;       // safe: bytes of seg on the disk, held: what zlib may still hold back
  uint8_t seg[SEG] __attribute__((aligned(4096)));
};

#define SAY(files) { "/proc/dynamic_debug/control", "file " files " +p" }
static struct book all = { .name = "" }, own[] = {
  { .name = "Trackpad", .on = { { "/sys/module/hid_magicmouse/parameters/log_contacts", "1" } }, .says = { ": contacts: " } },
  // before the others: whose driver it is does not matter while the Mac goes to sleep or wakes up
  { .name = "Sleep", .on = { { "/sys/power/pm_debug_messages", "1" }, { "/sys/power/pm_print_times", "1" } },
    .says = { "PM: calling ", "PM: genpd_", " returned ", "7PM: ", "7apple-pmgr" } },
  { .name = "Sound", .on = { SAY("*drm/apple/audio.c"), SAY("*drm/apple/av.c"), SAY("*sound/soc/apple/*"), SAY("*sound/soc/codecs/*") },
    .says = { "7snd-soc", "7dcp-dp-audio", "7cs42l", "7tas2", "7apple-mca", "7macaudio" } },
  { .name = "External display", .on = { SAY("*drm/apple/dcp.c"), SAY("*drm/apple/dcp-fabric.c"), SAY("*drm/apple/dptxep.c"),
      SAY("*drm/apple/dcp-hdcp.c"), SAY("*drm/apple/epic/*"), SAY("*drivers/usb/typec/*"), SAY("*drivers/phy/apple/*") },
    .says = { "7apple-dcp", "7phy-apple", "7typec", "7tps6598", "7ucsi", "7apple-drm" } },
  // not the place in each ring at every interrupt: five lines that say nothing for one that does
  { .name = "Bluetooth", .on = { SAY("*hci_bcm4377.c"), { "/proc/dynamic_debug/control", "file *hci_bcm4377.c format \"completion ring #\" -p" } },
    .says = { "7hci_bcm4377" } },
  { .name = "Graphics" },                                 // from graphics() below
};
#define OWNS (sizeof own / sizeof *own)
static int disk, quiet;
static uint64_t seq, run;

static int64_t ms(clockid_t c) { struct timespec t; clock_gettime(c, &t); return t.tv_sec * 1000ll + t.tv_nsec / 1000000; }

static void put(const void *b, size_t n, uint64_t off) {
  if (pwrite(disk, b, n, off) != (ssize_t)n) { perror("write"); exit(1); }
}

static void fresh(struct book *k) {
  memset(k->seg, 0, SEG); k->at = (k->at + 1) % k->segs; k->open = 1; k->h.seq = ++seq; k->h.run = run; k->h.len = 0; k->h.crc = crc32(0, NULL, 0);
  memcpy(k->h.magic, *k->name ? "INQDET01" : "INQSEG01", 8); strncpy(k->h.name, k->name, sizeof k->h.name - 1); k->safe = HEAD;
  deflateReset(&k->z); k->z.next_out = k->seg + HEAD; k->z.avail_out = SEG - HEAD;
  put(k->seg, HEAD, FIRST + (uint64_t)(k->first + k->at) * SEG);       // nothing of the older one may look whole
}

static void commit(struct book *k, int last) {
  deflate(&k->z, last ? Z_FINISH : Z_SYNC_FLUSH);
  uint32_t end = SEG - k->z.avail_out, from = k->safe & ~4095u, to = (end + 4095) & ~4095u; uint64_t base = FIRST + (uint64_t)(k->first + k->at) * SEG;
  k->h.crc = crc32(k->h.crc, k->seg + k->safe, end - k->safe); k->h.len = end - HEAD;
  if (end > k->safe) put(k->seg + from, to - from, base + from);
  memcpy(k->seg, &k->h, sizeof k->h); put(k->seg, HEAD, base); k->safe = end; k->held = 0; k->pending = 0;
}

static int waiting(void) { int n = all.pending; for (unsigned i = 0; i < OWNS; i++) n |= own[i].pending; return n; }
static void commit_all(void) { if (all.pending) commit(&all, 0); for (unsigned i = 0; i < OWNS; i++) if (own[i].pending) commit(&own[i], 0); }

static void add(struct book *k, const char *b, size_t n) {
  if (!k->open) fresh(k);
  // deflateBound: even text that does not compress must fit, with everything zlib still holds back. Near the end of a
  // segment it is written out a few times on the way, each time what is held back is smaller.
  if (k->z.avail_out < deflateBound(&k->z, k->held + n) + ROOM) {
    commit(k, 0);
    if (k->z.avail_out < deflateBound(&k->z, n) + ROOM) { commit(k, 1); fresh(k); }
  }
  k->held += n;
  k->z.next_in = (Bytef *)b; k->z.avail_in = n; deflate(&k->z, Z_NO_FLUSH); k->pending = 1;
}

static void line(struct book *k, int64_t when, const char *mid, const char *text, size_t n) {
  static char out[12288]; time_t s = when / 1000; struct tm t; gmtime_r(&s, &t);
  while (n && (text[n - 1] == '\n' || !text[n - 1])) n--;
  if (n > 8192) n = 8192;
  int c = strftime(out, 32, "%m-%d %H:%M:%S", &t); c += snprintf(out + c, 400, ".%03d %s", (int)(when % 1000), mid);
  memcpy(out + c, text, n); out[c + n] = '\n'; add(k, out, c + n + 1);
}

// Graphics: how busy and how fast they are, from their driver's own file, at most ten times a second and only when
// there was a message anyway. A quiet screen has none, so nothing is read then and nothing wakes the Mac.
static long long number(const char *b, const char *name) {      // "name 123" on a line of its own; -1: no number there
  size_t n = strlen(name); char *e;
  for (const char *p = b; p; p = strchr(p, '\n'), p = p ? p + 1 : p)
    if (!strncmp(p, name, n) && p[n] == ' ') { long long v = strtoll(p + n + 1, &e, 10); return e == p + n + 1 ? -1 : v; }
  return -1;
}

static void graphics(int f) {
  char b[2048], o[160]; ssize_t r = pread(f, b, sizeof b - 1, 0);
  if (r <= 0) return;
  b[r] = 0; long long load = number(b, "util_device_percent"), hz = number(b, "achieved_frequency_hz"),
    want = number(b, "requested_frequency_hz"), mw = number(b, "power_mw");
  if (load <= 0) return;                               // they do nothing, or this Mac has no numbers: nothing to say
  int n = snprintf(o, sizeof o, "load %lld%%", load);
  if (hz >= 0) n += snprintf(o + n, sizeof o - n, ", %lld MHz", hz / 1000000);
  if (want >= 0) n += snprintf(o + n, sizeof o - n, ", wanted %lld MHz", want / 1000000);
  if (mw >= 0) n += snprintf(o + n, sizeof o - n, ", %lld mW", mw);
  line(&own[OWNS - 1], ms(CLOCK_REALTIME), "", o, n);
}

static int graphics_file(const char *pattern) {
  glob_t g; int f = -1;
  if (!glob(pattern, 0, NULL, &g) && g.gl_pathc) f = open(g.gl_pathv[0], O_RDONLY | O_CLOEXEC);
  globfree(&g); return f;
}

static void say(const char *before) {
  for (unsigned i = 0; i < OWNS; i++)
    for (unsigned j = 0; j < 10 && own[i].on[j].file; j++) {
      char path[256]; snprintf(path, sizeof path, "%s%s", before, own[i].on[j].file); const char *w = own[i].on[j].word;
      int f = open(path, O_WRONLY | O_CLOEXEC);
      if (f < 0 || write(f, w, strlen(w)) != (ssize_t)strlen(w)) {
        char m[400]; line(&all, ms(CLOCK_REALTIME), "inq-recorder: ", m, snprintf(m, sizeof m, "%s: %s: %s", own[i].name, path, strerror(errno)));
      }
      if (f >= 0) close(f);
    }
}

// The book of a message of the kernel. "7..." in says: only a message for developers (level 7), and it starts so.
static struct book *whose(unsigned level, const char *t) {
  if (own[0].segs && !quiet)
    for (unsigned i = 0; i < OWNS; i++)
      for (unsigned j = 0; j < 12 && own[i].says[j]; j++) {
        const char *w = own[i].says[j];
        if (*w == '7' ? level == 7 && !strncmp(t, w + 1, strlen(w + 1)) : !!strstr(t, w)) return &own[i];
      }
  return &all;
}

static int logd(const char *path, const struct entry *last) {
  struct sockaddr_un a = { .sun_family = AF_UNIX }; strncpy(a.sun_path, path, sizeof a.sun_path - 1);
  int s = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0); char q[96]; int n = snprintf(q, sizeof q, "stream lids=0,3,4");
  if (last->sec) n += snprintf(q + n, sizeof q - n, " start=%u.%09u", last->sec, last->nsec + 1);
  if (connect(s, (struct sockaddr *)&a, sizeof a) || send(s, q, n + 1, 0) < 0) { close(s); return -1; }
  return s;
}

static void message(const uint8_t *b, ssize_t r, struct entry *last) {
  struct entry e; if (r < (ssize_t)sizeof e) return;
  memcpy(&e, b, sizeof e); if (e.hdr < sizeof e || e.hdr + e.len > r || e.len < 3) return;
  const char *p = (const char *)b + e.hdr, *end = p + e.len, *tag = p + 1, *m = memchr(tag, 0, end - tag);
  if (!m) return;
  char mid[320]; snprintf(mid, sizeof mid, "%u %d %u %c %.200s: ", e.uid, e.pid, e.tid, "??VDIWEFS"[(uint8_t)*p < 9 ? *p : 0], tag);
  line(&all, e.sec * 1000ll + e.nsec / 1000000, mid, m + 1, end - m - 1); *last = e;
}

static void kernel(char *b, ssize_t r) {               // "priority,number,microseconds,flags;text\n key=value..."
  b[r] = 0; unsigned pri; unsigned long long n, us; char *t = strchr(b, ';'), *e;
  if (!t || sscanf(b, "%u,%llu,%llu", &pri, &n, &us) != 3) return;
  if ((e = strchr(++t, '\n'))) *e = 0;
  char mid[48]; snprintf(mid, sizeof mid, "K %u: ", pri);
  line(whose(pri & 7, t), ms(CLOCK_REALTIME) - ms(CLOCK_MONOTONIC) + (int64_t)(us / 1000), mid, t, strlen(t));
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  const char *sock = argc > 2 ? argv[2] : "/dev/socket/logdr", *kmsg = argc > 3 ? argv[3] : "/dev/kmsg";
  if ((disk = open(argv[1], O_RDWR | O_CLOEXEC | O_DSYNC)) < 0) { perror(argv[1]); return 1; }
  off_t size = lseek(disk, 0, SEEK_END);
  if (size < (off_t)(FIRST + 4 * SEG)) return 1;
  uint32_t segs = (size - FIRST) / SEG;
  if (segs >= 3 * OWNS * OWN) for (unsigned i = 0; i < OWNS; i++) { own[i].segs = OWN; own[i].first = segs -= OWN; }
  all.segs = segs;
  for (unsigned i = 0; i <= OWNS; i++) {               // each goes on behind its newest, the numbers behind the newest of all
    struct book *k = i ? &own[i - 1] : &all; uint64_t newest = 0; k->at = k->segs - 1;
    for (uint32_t j = 0; j < k->segs; j++) {
      struct head o; if (pread(disk, &o, sizeof o, FIRST + (uint64_t)(k->first + j) * SEG) != sizeof o) continue;
      int det = !memcmp(o.magic, "INQDET01", 8); if (!det && memcmp(o.magic, "INQSEG01", 8)) continue;
      if (o.seq > seq) seq = o.seq;
      if (det == !!i && o.seq > newest) { newest = o.seq; k->at = j; }
    }
    if (k->segs && deflateInit(&k->z, 6) != Z_OK) return 1;
  }
  run = ms(CLOCK_REALTIME); fresh(&all);
  const char *load = argc > 4 ? argv[4] : "/sys/devices/platform/soc*/*.gpu/agx_stats";
  int gpu = -1; int64_t looked = 0, since = ms(CLOCK_BOOTTIME);
  quiet = !!getenv("INQ_QUIET");
  if (own[0].segs && !quiet) { say(argc > 5 ? argv[5] : ""); gpu = graphics_file(load); }
  static uint8_t b[16384]; struct entry last = {0};
  struct pollfd p[2] = { { logd(sock, &last), POLLIN, 0 }, { open(kmsg, O_RDONLY | O_NONBLOCK | O_CLOEXEC), POLLIN, 0 } };
  if (p[0].fd < 0) { fprintf(stderr, "no logd: %s\n", strerror(errno)); return 1; }
  for (int64_t due = 0;;) {
    int64_t now = ms(CLOCK_BOOTTIME); int pending = waiting();
    if (pending && !due) due = now + EVERY;
    if (pending && now >= due) { commit_all(); due = 0; continue; }
    if (!pending) due = 0;
    if (poll(p, 2, pending ? (int)(due - now) : -1) < 0 && errno != EINTR) return 1;
    if (own[0].segs && !quiet && (gpu >= 0 || now - since < 60000) && (p[0].revents || p[1].revents) && (now = ms(CLOCK_BOOTTIME)) - looked >= 100) {
      looked = now; if (gpu < 0) gpu = graphics_file(load);     // their driver may come a little later
      if (gpu >= 0) graphics(gpu);
    }
    if (p[1].revents) {
      ssize_t r = read(p[1].fd, b, sizeof b - 1);
      if (r > 0) kernel((char *)b, r); else if (r == 0 || (errno != EAGAIN && errno != EPIPE && errno != EINTR)) p[1].fd = -1;
    }
    if (p[0].revents) {
      ssize_t r = recv(p[0].fd, b, sizeof b, 0);
      if (r > 0) message(b, r, &last);
      else if (r == 0 || errno != EINTR) { commit_all(); return 1; }     // logd went: init starts this again
    }
  }
}
