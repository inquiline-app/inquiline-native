// SPDX-License-Identifier: MIT
// inq-recorder: Android's own messages (logd: main, system, crash) and the kernel's (/dev/kmsg), kept in the unused
// "recovery_a" partition, where macOS can read them when Android does not start any more. Nothing leaves the Mac.
//
// The first 8 MiB belong to inqinit (the kernel's messages from the start of the last two starts). The rest is a ring of
// 256 KiB segments, the oldest is overwritten. Each is a zlib stream of its own behind a 4 KiB header:
//   "INQSEG01", u64 number, u64 start of this run (Unix ms), u32 compressed length, u32 CRC-32 of the compressed bytes
// What was written stays valid while a segment grows, so a crash costs at most the last second.
//
// While there are messages, each second's also get one line of what the graphics are doing: load, speed and power, from
// the graphics driver's own file. A quiet screen has no messages, so nothing is read then and nothing wakes the Mac.
//
//   inq-recorder PARTITION [logd socket] [kernel messages] [graphics file]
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

struct head { char magic[8]; uint64_t seq, run; uint32_t len, crc; };
struct entry { uint16_t len, hdr; int32_t pid; uint32_t tid, sec, nsec, lid, uid; };   // liblog's logger_entry

static int disk;
static uint32_t segs, at;
static struct head h;
static uint8_t seg[SEG] __attribute__((aligned(4096)));
static uint32_t safe;                    // bytes of seg that are on the disk
static z_stream z;
static int pending;

static int64_t ms(clockid_t c) { struct timespec t; clock_gettime(c, &t); return t.tv_sec * 1000ll + t.tv_nsec / 1000000; }

static void put(const void *b, size_t n, uint64_t off) {
  if (pwrite(disk, b, n, off) != (ssize_t)n) { perror("write"); exit(1); }
}

static void fresh(void) {
  memset(seg, 0, sizeof seg); at = (at + 1) % segs; h.seq++; h.len = 0; h.crc = crc32(0, NULL, 0);
  memcpy(h.magic, "INQSEG01", 8); safe = HEAD;
  deflateReset(&z); z.next_out = seg + HEAD; z.avail_out = SEG - HEAD;
  put(seg, HEAD, FIRST + (uint64_t)at * SEG);       // nothing of the older one may look whole
}

static void commit(int last) {
  deflate(&z, last ? Z_FINISH : Z_SYNC_FLUSH);
  uint32_t end = SEG - z.avail_out, from = safe & ~4095u, to = (end + 4095) & ~4095u; uint64_t base = FIRST + (uint64_t)at * SEG;
  h.crc = crc32(h.crc, seg + safe, end - safe); h.len = end - HEAD;
  if (end > safe) put(seg + from, to - from, base + from);
  memcpy(seg, &h, sizeof h); put(seg, HEAD, base); safe = end; pending = 0;
}

static void add(const char *b, size_t n) {
  // deflateBound: even text that does not compress must fit, with everything zlib still holds back
  if (z.avail_out < deflateBound(&z, n) + (64u << 10) + ROOM) {
    commit(0);
    if (z.avail_out < deflateBound(&z, n) + ROOM) { commit(1); fresh(); }
  }
  z.next_in = (Bytef *)b; z.avail_in = n; deflate(&z, Z_NO_FLUSH); pending = 1;
}

static void line(int64_t when, const char *mid, const char *text, size_t n) {
  static char out[12288]; time_t s = when / 1000; struct tm t; gmtime_r(&s, &t);
  while (n && (text[n - 1] == '\n' || !text[n - 1])) n--;
  if (n > 8192) n = 8192;
  int k = strftime(out, 32, "%m-%d %H:%M:%S", &t); k += snprintf(out + k, 400, ".%03d %s", (int)(when % 1000), mid);
  memcpy(out + k, text, n); out[k + n] = '\n'; add(out, k + n + 1);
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
  line(e.sec * 1000ll + e.nsec / 1000000, mid, m + 1, end - m - 1); *last = e;
}

static void kernel(char *b, ssize_t r) {               // "priority,number,microseconds,flags;text\n key=value..."
  b[r] = 0; unsigned pri; unsigned long long n, us; char *t = strchr(b, ';'), *e;
  if (!t || sscanf(b, "%u,%llu,%llu", &pri, &n, &us) != 3) return;
  if ((e = strchr(++t, '\n'))) *e = 0;
  char mid[48]; snprintf(mid, sizeof mid, "K %u: ", pri);
  line(ms(CLOCK_REALTIME) - ms(CLOCK_MONOTONIC) + (int64_t)(us / 1000), mid, t, strlen(t));
}

static int graphics_file(const char *pattern) {
  glob_t g; int f = -1;
  if (!glob(pattern, 0, NULL, &g) && g.gl_pathc) f = open(g.gl_pathv[0], O_RDONLY | O_CLOEXEC);
  globfree(&g); return f;
}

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
  int n = snprintf(o, sizeof o, "gpu: load %lld%%", load);
  if (hz >= 0) n += snprintf(o + n, sizeof o - n, ", %lld MHz", hz / 1000000);
  if (want >= 0) n += snprintf(o + n, sizeof o - n, ", wanted %lld MHz", want / 1000000);
  if (mw >= 0) n += snprintf(o + n, sizeof o - n, ", %lld mW", mw);
  line(ms(CLOCK_REALTIME), "K 6: ", o, n);
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  const char *sock = argc > 2 ? argv[2] : "/dev/socket/logdr", *kmsg = argc > 3 ? argv[3] : "/dev/kmsg";
  if ((disk = open(argv[1], O_RDWR | O_CLOEXEC | O_DSYNC)) < 0) { perror(argv[1]); return 1; }
  off_t size = lseek(disk, 0, SEEK_END);
  if (size < (off_t)(FIRST + 4 * SEG)) return 1;
  segs = (size - FIRST) / SEG;
  for (uint32_t i = 0; i < segs; i++) {                // go on behind the newest
    struct head o; if (pread(disk, &o, sizeof o, FIRST + (uint64_t)i * SEG) != sizeof o || memcmp(o.magic, "INQSEG01", 8)) continue;
    if (o.seq > h.seq) { h.seq = o.seq; at = i; }
  }
  if (!h.seq) at = segs - 1;
  h.run = ms(CLOCK_REALTIME); if (deflateInit(&z, 6) != Z_OK) return 1;
  fresh();
  static uint8_t b[16384]; struct entry last = {0};
  struct pollfd p[2] = { { logd(sock, &last), POLLIN, 0 }, { open(kmsg, O_RDONLY | O_NONBLOCK | O_CLOEXEC), POLLIN, 0 } };
  if (p[0].fd < 0) { fprintf(stderr, "no logd: %s\n", strerror(errno)); return 1; }
  int gpu = graphics_file(argc > 4 ? argv[4] : "/sys/devices/platform/soc*/*.gpu/agx_stats");
  for (int64_t due = 0;;) {
    int64_t now = ms(CLOCK_BOOTTIME);
    if (pending && !due) due = now + EVERY;
    if (pending && now >= due) { if (gpu >= 0) graphics(gpu); commit(0); due = 0; continue; }
    if (!pending) due = 0;
    if (poll(p, 2, pending ? (int)(due - now) : -1) < 0 && errno != EINTR) return 1;
    if (p[1].revents) {
      ssize_t r = read(p[1].fd, b, sizeof b - 1);
      if (r > 0) kernel((char *)b, r); else if (r == 0 || (errno != EAGAIN && errno != EPIPE && errno != EINTR)) p[1].fd = -1;
    }
    if (p[0].revents) {
      ssize_t r = recv(p[0].fd, b, sizeof b, 0);
      if (r > 0) message(b, r, &last);
      else if (r == 0 || errno != EINTR) { if (pending) commit(0); return 1; }     // logd went: init starts this again
    }
  }
}
