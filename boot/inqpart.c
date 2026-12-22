// SPDX-License-Identifier: MIT
// inqpart: turns the "Android area" partition that macOS created into named Android
// partitions, in place (only the GPT changes, no data moves). The installer wrote a layout
// table ("INQAREA1") at the start of the area. Runs on first boot, before Android's init.
//
//   inqpart [--dry-run] DISK      split the area on DISK (block device or image file)
//   as /inqinit (PID 1)           mount devtmpfs, split /dev/nvme0n1 if needed, exec /init
//
// Idempotent: with no area partition left it does nothing. Writes the backup GPT first, then
// the primary, each with correct CRCs, so an interrupted run still leaves one valid table.
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __linux__
#include <linux/fs.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#endif

static const uint8_t AREA_TYPE[16] = { // B6FA30DA-92D2-4A9A-96F1-871EC6486200 (mixed endian)
  0xDA,0x30,0xFA,0xB6, 0xD2,0x92, 0x9A,0x4A, 0x96,0xF1, 0x87,0x1E,0xC6,0x48,0x62,0x00 };

static uint32_t crc32(const uint8_t *p, size_t n) {
  uint32_t c = 0xFFFFFFFF;
  while (n--) { c ^= *p++; for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320 & -(c & 1)); }
  return ~c;
}
static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint64_t le64(const uint8_t *p) { return le32(p) | (uint64_t)le32(p + 4) << 32; }
static void put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = v >> (8 * i); }
static void put64(uint8_t *p, uint64_t v) { for (int i = 0; i < 8; i++) p[i] = v >> (8 * i); }

static int rw(int fd, void *buf, size_t n, uint64_t off, int wr) {
  size_t done = 0;
  while (done < n) {
    ssize_t r = wr ? pwrite(fd, (char *)buf + done, n - done, off + done) : pread(fd, (char *)buf + done, n - done, off + done);
    if (r <= 0) { if (r < 0 && errno == EINTR) continue; return -1; }
    done += r;
  }
  return 0;
}
static int fail(const char *m) {
  fprintf(stderr, "inqpart: %s\n", m);
#ifdef __linux__
  int k = open("/dev/kmsg", O_WRONLY); if (k >= 0) { dprintf(k, "<3>inqpart: %s\n", m); close(k); }
#endif
  return 1;
}

static void random_guid(uint8_t *g) {
  int fd = open("/dev/urandom", O_RDONLY);
  if (fd < 0 || read(fd, g, 16) != 16) { for (int i = 0; i < 16; i++) g[i] = rand(); }
  if (fd >= 0) close(fd);
  g[7] = (g[7] & 0x0F) | 0x40; g[8] = (g[8] & 0x3F) | 0x80;   // version 4
}

int split(const char *path, int dry) {
  int fd = open(path, dry ? O_RDONLY : O_RDWR);
  if (fd < 0) return fail("cannot open disk");
  uint8_t hdr[4096]; uint32_t ss = 0;
  for (uint32_t s = 512; s <= 4096; s *= 8) {           // 512-byte (images) or 4K (Apple NVMe) sectors
    if (rw(fd, hdr, 512, s, 0) == 0 && !memcmp(hdr, "EFI PART", 8)) { ss = s; break; }
  }
  if (!ss) return fail("no GPT");
  rw(fd, hdr, ss, ss, 0);
  uint32_t hsize = le32(hdr + 12), n = le32(hdr + 80), es = le32(hdr + 84);
  uint64_t elba = le64(hdr + 72), alt = le64(hdr + 32);
  if (es != 128 || n > 1024 || hsize > ss) return fail("unexpected GPT geometry");
  uint8_t h2[4096]; memcpy(h2, hdr, ss); put32(h2 + 16, 0);
  if (crc32(h2, hsize) != le32(hdr + 16)) return fail("GPT header CRC");
  size_t elen = (size_t)n * es; uint8_t *ent = malloc(elen);
  if (!ent || rw(fd, ent, elen, elba * ss, 0) || crc32(ent, elen) != le32(hdr + 88)) return fail("GPT entries CRC");
  int area = -1;
  for (uint32_t i = 0; i < n; i++) if (!memcmp(ent + i * es, AREA_TYPE, 16)) { if (area >= 0) return fail("two areas"); area = i; }
  if (area < 0) { printf("inqpart: nothing to do\n"); free(ent); close(fd); return 0; }
  uint64_t a0 = le64(ent + area * es + 32), a1 = le64(ent + area * es + 40);
  uint8_t *lay = malloc(1 << 20);
  if (rw(fd, lay, 1 << 20, a0 * ss, 0) || memcmp(lay, "INQAREA1", 8)) return fail("no layout table in area");
  uint32_t cnt = le32(lay + 8);
  if (cnt == 0 || cnt > 64 || crc32(lay + 16, cnt * 68) != le32(lay + 12)) return fail("layout table CRC");
  uint8_t *ne = malloc(elen); memcpy(ne, ent, elen);
  memset(ne + area * es, 0, es);
  uint32_t slot = 0;
  for (uint32_t k = 0; k < cnt; k++) {
    const uint8_t *L = lay + 16 + k * 68;
    uint64_t off = le64(L + 52), size = le64(L + 60);
    if (off % ss || size % ss || off + size > (a1 - a0 + 1) * ss) return fail("layout entry outside area");
    if (k == 0) slot = area; else { while (slot < n && (memcmp(ne + slot * es, "\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0", 16) || (uint32_t)slot == (uint32_t)area)) slot++; if (slot >= n) return fail("GPT full"); }
    uint8_t *e = ne + slot * es; memset(e, 0, es);
    memcpy(e, L + 36, 16); random_guid(e + 16);
    put64(e + 32, a0 + off / ss); put64(e + 40, a0 + (off + size) / ss - 1);
    char name[37] = {0}; memcpy(name, L, 36);
    for (int c = 0; name[c] && c < 36; c++) e[56 + 2 * c] = name[c];
    printf("inqpart: %-24s slot %3u  LBA %llu-%llu\n", name, slot + 1, (unsigned long long)(a0 + off / ss), (unsigned long long)(a0 + (off + size) / ss - 1));
    if (k == 0) slot = 0;
  }
  if (dry) { printf("inqpart: dry run, nothing written\n"); return 0; }
  uint32_t ecrc = crc32(ne, elen);
  uint8_t bh[4096];
  if (rw(fd, bh, ss, alt * ss, 0) || memcmp(bh, "EFI PART", 8)) return fail("no backup GPT");
  uint64_t belba = le64(bh + 72);
  put32(bh + 88, ecrc); put32(bh + 16, 0); put32(bh + 16, crc32(bh, hsize));
  put32(hdr + 88, ecrc); put32(hdr + 16, 0); put32(hdr + 16, crc32(hdr, hsize));
  if (rw(fd, ne, elen, belba * ss, 1) || rw(fd, bh, ss, alt * ss, 1) ||
      rw(fd, ne, elen, elba * ss, 1) || rw(fd, hdr, ss, ss, 1)) return fail("write failed");
  fsync(fd);
#ifdef __linux__
  if (ioctl(fd, BLKRRPART) && errno != ENOTTY) perror("inqpart: BLKRRPART");
#endif
  close(fd); printf("inqpart: split %u partitions\n", cnt);
  return 0;
}

#ifdef __linux__
// Boot log: kernel messages are copied, as they come, into "recovery_a", a partition Google's image
// leaves empty and Android on this Mac never uses, so macOS can read why a start failed even with no
// screen (sudo dd if=/dev/rdisk0sN). It keeps the last two starts, 16 MiB each: "INQLOG02 <number>".
// A child process keeps running after PID 1 becomes Android's init. Nothing leaves the Mac.
#define LOG_LEN (16u << 20)
#define LOG_SLOTS 2

static uint64_t log_start(int fd) {                    // byte offset of recovery_a on the disk, 0: none
  uint8_t hdr[4096]; uint32_t ss = 0;
  for (uint32_t s = 512; s <= 4096; s *= 8)
    if (rw(fd, hdr, 512, s, 0) == 0 && !memcmp(hdr, "EFI PART", 8)) { ss = s; break; }
  if (!ss || rw(fd, hdr, ss, ss, 0)) return 0;
  uint32_t n = le32(hdr + 80), es = le32(hdr + 84); uint64_t elba = le64(hdr + 72);
  if (es != 128 || n > 1024) return 0;
  uint8_t *ent = malloc((size_t)n * es); if (!ent || rw(fd, ent, (size_t)n * es, elba * ss, 0)) return 0;
  static const char NAME[] = "recovery_a";
  uint64_t r = 0;
  for (uint32_t i = 0; i < n && !r; i++) {
    uint8_t *e = ent + i * es; size_t c = 0;
    while (c < sizeof NAME && e[56 + 2 * c] == NAME[c] && !e[57 + 2 * c]) c++;   // with the final 0
    uint64_t a = le64(e + 32), z = le64(e + 40);
    if (c == sizeof NAME && z >= a && (z - a + 1) * ss >= (uint64_t)LOG_SLOTS * LOG_LEN) r = a * ss;
  }
  free(ent); return r;
}

static void klog(const char *m) {
  int k = open("/dev/kmsg", O_WRONLY); if (k >= 0) { dprintf(k, "<3>inqinit: %s\n", m); close(k); }
}

static void start_logger(void) {
  int disk = open("/dev/nvme0n1", O_RDWR | O_DSYNC), km = open("/dev/kmsg", O_RDONLY | O_NONBLOCK);
  uint64_t a = disk >= 0 ? log_start(disk) : 0;
  if (!a || km < 0) { klog("boot log: no place to write"); return; }
  if (fork() != 0) { close(disk); close(km); return; }
  unsigned long last = 0; int slot = 0;                // overwrite the older of the two
  for (int i = 0; i < LOG_SLOTS; i++) {
    char h[33] = {0}; unsigned long v = 0;
    if (rw(disk, h, 32, a + (uint64_t)i * LOG_LEN, 0) || sscanf(h, "INQLOG02 %lu", &v) != 1) v = 0;
    if (v > last) { last = v; slot = (i + 1) % LOG_SLOTS; }
  }
  a += (uint64_t)slot * LOG_LEN;
  char *buf = calloc(1, LOG_LEN); if (!buf) _exit(1);
  size_t len = snprintf(buf, 64, "INQLOG02 %lu\n", last + 1), flushed = 0; char rec[8192];
  rw(disk, buf, LOG_LEN, a, 1);                        // nothing of the older start may remain
  for (int full = 0; !full;) {
    ssize_t r = read(km, rec, sizeof rec);
    if (r > 0) {
      if (len + r > LOG_LEN) full = 1;                 // keep the start of the boot
      else { memcpy(buf + len, rec, r); len += r; continue; }
    } else if (r < 0 && (errno == EINTR || errno == EPIPE)) continue;
    else if (r == 0 || errno != EAGAIN) full = 1;
    // All that was waiting is collected: write it in one go, then sleep until more comes.
    size_t from = flushed & ~(size_t)4095, to = (len + 4095) & ~(size_t)4095;
    if (len > flushed) rw(disk, buf + from, to - from, a + from, 1);
    flushed = len;
    struct pollfd p = { km, POLLIN, 0 };
    if (!full && poll(&p, 1, -1) < 0 && errno != EINTR) full = 1;
  }
  _exit(0);
}
#endif

int main(int argc, char **argv) {
  const char *me = strrchr(argv[0], '/'); me = me ? me + 1 : argv[0];
#ifdef __linux__
  if (!strcmp(me, "inqinit")) {       // PID 1 in the first-stage ramdisk
    mkdir("/dev", 0755);
    int m = mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
    int i = 0;
    for (; i < 300 && access("/dev/nvme0n1", F_OK); i++) usleep(100000);   // up to 30 s
    char msg[96]; snprintf(msg, sizeof msg, "nvme0n1 %s after %d ms", access("/dev/nvme0n1", F_OK) ? "MISSING" : "found", i * 100);
    klog(msg);
    int r = split("/dev/nvme0n1", 0);
    snprintf(msg, sizeof msg, "split returned %d", r); klog(msg);
    start_logger();
    if (m == 0) umount2("/dev", MNT_DETACH);
    execv("/init", argv);
    klog("exec /init failed");
    return 127;
  }
#endif
  int dry = argc > 2 && !strcmp(argv[1], "--dry-run");
  if (argc < 2 || (dry && argc < 3)) { fprintf(stderr, "usage: inqpart [--dry-run] DISK\n"); return 2; }
  return split(argv[dry ? 2 : 1], dry);
}
