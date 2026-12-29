// SPDX-License-Identifier: MIT
// inqpart: shows Android its partitions, which all live inside the one "Root" partition that Aurora's
// installer made. The disk itself is never changed: the layout table the installer wrote at the start of
// that partition is read, and the kernel is asked (BLKPG, as partx does) to show each part as a partition
// of its own, numbered from FIRST_PART. Their names reach Android on the command line
// (androidboot.partition_map, core/inqnative/boot.py), its own way for disks without partition names.
//
//   inqpart DISK                  list what would be shown (block device or image file)
//   as /inqinit (PID 1)           mount devtmpfs, show the parts of /dev/nvme0n1, exec /init
//
// Up to 0.2 the disk's partition table was divided instead. Such a disk has nothing to show here and works on.
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __linux__
#include <linux/blkpg.h>
#include <linux/fs.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#endif

#define FIRST_PART 101      // above any number a disk's own table uses here; the same in boot.py
#define MAX_PARTS 64

static const uint8_t AREA_TYPE[16] = { // B6FA30DA-92D2-4A9A-96F1-871EC6486200 (mixed endian): installed by 0.2
  0xDA,0x30,0xFA,0xB6, 0xD2,0x92, 0x9A,0x4A, 0x96,0xF1, 0x87,0x1E,0xC6,0x48,0x62,0x00 };

// Aurora's installer makes the area its "Root" partition (type Linux). It starts with one 4 KiB block
// that installer wrote and may check again ("INQROOT1"); the layout table follows it.
static const uint8_t LINUX_TYPE[16] = { // 0FC63DAF-8483-4772-8E79-3D69D8477DE4
  0xAF,0x3D,0xC6,0x0F, 0x83,0x84, 0x72,0x47, 0x8E,0x79, 0x3D,0x69,0xD8,0x47,0x7D,0xE4 };
#define ROOT_BLOCK 4096

static uint32_t crc32(const uint8_t *p, size_t n) {
  uint32_t c = 0xFFFFFFFF;
  while (n--) { c ^= *p++; for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320 & -(c & 1)); }
  return ~c;
}
static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint64_t le64(const uint8_t *p) { return le32(p) | (uint64_t)le32(p + 4) << 32; }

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

struct part { char name[37]; uint64_t off, size; };
struct layout { int slot, last; int n; struct part p[MAX_PARTS]; };   // slot: Root's own number, last: the table's highest

// 0: found, 1: this disk has no such partition, -1: something is wrong with it
static int read_layout(int fd, struct layout *l) {
  uint8_t hdr[4096]; uint32_t ss = 0; int ret = -1;
  l->slot = l->last = l->n = 0;
  for (uint32_t s = 512; s <= 4096; s *= 8) {           // 512-byte (images) or 4K (Apple NVMe) sectors
    if (rw(fd, hdr, 512, s, 0) == 0 && !memcmp(hdr, "EFI PART", 8)) { ss = s; break; }
  }
  if (!ss || rw(fd, hdr, ss, ss, 0)) { fail("no GPT"); return -1; }
  uint32_t hsize = le32(hdr + 12), n = le32(hdr + 80), es = le32(hdr + 84);
  uint64_t elba = le64(hdr + 72);
  if (es != 128 || n > 1024 || hsize > ss || hsize < 92) { fail("unexpected GPT geometry"); return -1; }
  uint32_t want = le32(hdr + 16); memset(hdr + 16, 0, 4);
  if (crc32(hdr, hsize) != want) { fail("GPT header CRC"); return -1; }
  size_t elen = (size_t)n * es; uint8_t *ent = malloc(elen), *lay = malloc(1 << 20);
  uint64_t base = 0, size = 0; uint32_t table = 0;
  if (!ent || !lay || rw(fd, ent, elen, elba * ss, 0) || crc32(ent, elen) != le32(hdr + 88)) { fail("GPT entries CRC"); goto out; }
  for (uint32_t i = 0; i < n; i++) {
    const uint8_t *e = ent + i * es; uint8_t first[4096]; uint32_t at = 0;
    uint64_t a = le64(e + 32), z = le64(e + 40);
    if (z < a || !memcmp(e, "\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0", 16)) continue;
    l->last = i + 1;
    if (!memcmp(e, LINUX_TYPE, 16)) {
      if (rw(fd, first, sizeof first, a * ss, 0) || memcmp(first, "INQROOT1", 8)) continue;
      at = ROOT_BLOCK;
    } else if (memcmp(e, AREA_TYPE, 16)) continue;
    if (l->slot) { fail("two areas"); goto out; }
    l->slot = i + 1; table = at; base = a * ss; size = (z - a + 1) * ss;
  }
  if (!l->slot) { ret = 1; goto out; }
  if (size < (1 << 20) || rw(fd, lay, (1 << 20) - table, base + table, 0) || memcmp(lay, "INQAREA1", 8)) { fail("no layout table in area"); goto out; }
  uint32_t cnt = le32(lay + 8);
  if (cnt == 0 || cnt > MAX_PARTS || crc32(lay + 16, cnt * 68) != le32(lay + 12)) { fail("layout table CRC"); goto out; }
  uint64_t end = 1 << 20;                              // the table's own block belongs to no part
  for (uint32_t k = 0; k < cnt; k++) {
    const uint8_t *L = lay + 16 + k * 68; struct part *p = &l->p[k];
    p->off = le64(L + 52); p->size = le64(L + 60);
    if (p->off % ss || p->size % ss || !p->size || p->off < end || p->off > size || p->size > size - p->off) { fail("layout entry outside area"); goto out; }
    end = p->off + p->size; p->off += base;
    memcpy(p->name, L, 36); p->name[36] = 0;
  }
  l->n = cnt; ret = 0;
out:
  free(ent); free(lay); return ret;
}

#ifdef __linux__
static int blkpg(int fd, int op, int number, uint64_t start, uint64_t length) {
  struct blkpg_partition p = { .start = start, .length = length, .pno = number };
  struct blkpg_ioctl_arg a = { .op = op, .datalen = sizeof p, .data = &p };
  return ioctl(fd, BLKPG, &a);
}

// Root itself disappears from this start's view (not from the disk): two partitions may not overlap.
static int show(int fd, const char *disk, const struct layout *l) {
  char node[64]; snprintf(node, sizeof node, "%sp%d", disk, l->last);
  for (int i = 0; i < 1500 && access(node, F_OK); i++) usleep(20000);     // the kernel has read the disk's own table
  if (blkpg(fd, BLKPG_DEL_PARTITION, l->slot, 0, 0)) return fail("cannot replace the Root partition");
  for (int k = 0; k < l->n; k++)
    if (blkpg(fd, BLKPG_ADD_PARTITION, FIRST_PART + k, l->p[k].off, l->p[k].size)) return fail(l->p[k].name);
  return 0;
}
#endif

#ifdef __linux__
// Boot log: kernel messages are copied, as they come, into "recovery_a", a partition Google's image
// leaves empty and Android on this Mac never uses, so macOS can read why a start failed even with no
// screen (sudo dd if=/dev/rdisk0sN). It keeps the last two starts, 4 MiB each: "INQLOG02 <number>".
// Behind them, inq-recorder keeps what Android itself says.
// A child process keeps running after PID 1 becomes Android's init. Nothing leaves the Mac.
#define LOG_LEN (4u << 20)
#define LOG_SLOTS 2

static uint64_t log_start(int fd, const struct layout *l) {   // byte offset of recovery_a on the disk, 0: none
  for (int k = 0; k < l->n; k++)
    if (!strcmp(l->p[k].name, "recovery_a")) return l->p[k].size >= (uint64_t)LOG_SLOTS * LOG_LEN ? l->p[k].off : 0;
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

// A Mac without a battery always runs from the wall, and Aurora does not bring every such Mac back from sleep yet
// (aurora-silicon/linux#6674, #6679). So the desktops stay awake, with only the screen going off: a kernel wakelock,
// Android's own way to say "not now", which stays until the Mac is switched off. The device tree tells what is one.
static void stay_awake(void) {
  char kind[32] = {0}; int f, w = -1;
  mkdir("/sys", 0755);
  if (mount("sysfs", "/sys", "sysfs", 0, NULL)) { klog("no sysfs"); return; }
  if ((f = open("/sys/firmware/devicetree/base/chassis-type", O_RDONLY)) >= 0) { if (read(f, kind, sizeof kind - 1) < 0) kind[0] = 0; close(f); }
  if (!strcmp(kind, "desktop") || !strcmp(kind, "all-in-one") || !strcmp(kind, "server")) {
    if ((f = open("/sys/power/wake_lock", O_WRONLY)) >= 0) { w = write(f, "mains", 5); close(f); }
    klog(w == 5 ? "no battery: stays awake" : "cannot stay awake");
  }
  umount2("/sys", MNT_DETACH);
}

static void start_logger(const struct layout *l) {
  int disk = open("/dev/nvme0n1", O_RDWR | O_DSYNC), km = open("/dev/kmsg", O_RDONLY | O_NONBLOCK);
  uint64_t a = disk >= 0 ? log_start(disk, l) : 0;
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
  size_t len = snprintf(buf, 64, "INQLOG02 %lu\n", last + 1), flushed = 0; char rec[8193];
  rw(disk, buf, LOG_LEN, a, 1);                        // nothing of the older start may remain
  for (int full = 0; !full;) {
    ssize_t r = read(km, rec, sizeof rec - 1);
    if (r > 0) {
      rec[r] = 0;
      if ((atoi(rec) & 7) == 7 || strstr(rec, ": contacts: ") || strstr(rec, ": PM: ")) continue;   // the drivers' details: inq-recorder keeps them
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
    for (; i < 1500 && access("/dev/nvme0n1", F_OK); i++) usleep(20000);   // up to 30 s
    char msg[96]; snprintf(msg, sizeof msg, "nvme0n1 %s after %d ms", access("/dev/nvme0n1", F_OK) ? "MISSING" : "found", i * 20);
    klog(msg);
    static struct layout l;
    int fd = open("/dev/nvme0n1", O_RDONLY), r = fd < 0 ? -1 : read_layout(fd, &l);
    if (r == 0) r = show(fd, "/dev/nvme0n1", &l);
    if (fd >= 0) close(fd);
    snprintf(msg, sizeof msg, "%d parts shown, result %d", l.n, r); klog(msg);
    start_logger(&l);
    stay_awake();
    if (m == 0) umount2("/dev", MNT_DETACH);
    execv("/init", argv);
    klog("exec /init failed");
    return 127;
  }
#endif
  if (argc != 2) { fprintf(stderr, "usage: inqpart DISK\n"); return 2; }
  static struct layout l; int fd = open(argv[1], O_RDONLY);
  if (fd < 0) return fail("cannot open disk");
  int r = read_layout(fd, &l); close(fd);
  if (r == 1) printf("inqpart: nothing to show\n");
  for (int k = 0; k < l.n; k++) printf("%d %s %llu %llu\n", FIRST_PART + k, l.p[k].name, (unsigned long long)l.p[k].off, (unsigned long long)l.p[k].size);
  return r < 0;
}
