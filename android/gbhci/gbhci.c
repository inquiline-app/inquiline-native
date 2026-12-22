// gbhci: bridge the kernel's Bluetooth controller (HCI user channel) to a pseudo-terminal
// carrying H4, so an HCI-over-serial Bluetooth HAL can drive a Linux-driven controller.
#define _GNU_SOURCE
#include <errno.h>
#include <stdarg.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

#define BTPROTO_HCI 1
#define HCI_CHANNEL_USER 1
#define HCIDEVDOWN _IOW('H', 202, int)
struct sockaddr_hci { sa_family_t hci_family; unsigned short hci_dev; unsigned short hci_channel; };

static void klog(const char *fmt, ...) {
  char b[256]; va_list ap; va_start(ap, fmt); int n = vsnprintf(b, sizeof b, fmt, ap); va_end(ap);
  int fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
  if (fd >= 0) { dprintf(fd, "GBHCI %.*s\n", n, b); close(fd); }
}

static int open_user_channel(void) {
  for (int tries = 0;; tries++) {
    int ctl = socket(AF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI);
    if (ctl >= 0) { ioctl(ctl, HCIDEVDOWN, 0); close(ctl); }
    int s = socket(AF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI);
    if (s >= 0) {
      struct sockaddr_hci a = { .hci_family = AF_BLUETOOTH, .hci_dev = 0, .hci_channel = HCI_CHANNEL_USER };
      if (bind(s, (struct sockaddr *)&a, sizeof a) == 0) { klog("user channel open after %d tries", tries); return s; }
      if (tries % 10 == 0) klog("bind hci0 user channel: %s", strerror(errno));
      close(s);
    } else if (tries % 10 == 0) klog("socket: %s", strerror(errno));
    sleep(1);
  }
}

// Length of a complete H4 packet at the start of buf, or 0 if more bytes are needed, -1 if bad type.
static long h4_len(const uint8_t *b, size_t n) {
  if (n < 1) return 0;
  switch (b[0]) {
  case 1: return n < 4 ? 0 : 4 + b[3];                                  // command
  case 2: return n < 5 ? 0 : 5 + (b[3] | b[4] << 8);                      // ACL
  case 3: return n < 4 ? 0 : 4 + b[3];                                  // SCO
  case 5: return n < 5 ? 0 : 5 + ((b[3] | b[4] << 8) & 0x3fff);           // ISO
  default: return -1;
  }
}


// The BCM4387 needs the same fixups the Linux stack applies for it (hci_bcm4377 quirks), since
// Android's stack talks to the raw controller: it wrongly claims LE Coded PHY support (connections
// then fail to establish) and puts flags in the PHY fields of extended advertising reports.
static void fixup_event(uint8_t *b, ssize_t n) {
  if (n < 3 || b[0] != 4) return;
  if (b[1] == 0x0e && n >= 15 && b[4] == 0x03 && b[5] == 0x20 && b[6] == 0) {
    if (b[8] & 0x08) { b[8] &= ~0x08; klog("cleared LE Coded PHY feature"); }
  } else if (b[1] == 0x3e && n >= 5 && b[3] == 0x0d) {
    ssize_t o = 5;
    for (int r = 0; r < b[4] && o + 24 <= n; r++) {
      b[o + 9] &= 0x1f; b[o + 10] &= 0x1f;
      o += 24 + b[o + 23];
    }
  }
}

int main(int argc, char **argv) {
  const char *link = argc > 1 ? argv[1] : "/data/vendor/gbhci/hci";
  int m = posix_openpt(O_RDWR | O_NOCTTY | O_CLOEXEC);
  if (m < 0 || grantpt(m) || unlockpt(m)) { klog("pty: %s", strerror(errno)); return 1; }
  const char *sn = ptsname(m);
  // Hold the slave open ourselves so the master never sees EIO while the HAL is closed.
  int sl = open(sn, O_RDWR | O_NOCTTY | O_CLOEXEC);
  struct termios t; tcgetattr(sl, &t); cfmakeraw(&t); tcsetattr(sl, TCSANOW, &t);
  chown(sn, 1002, 1002); chmod(sn, 0660);
  unlink(link);
  if (symlink(sn, link)) klog("symlink %s: %s", link, strerror(errno));
  klog("pty %s -> %s", link, sn);

  int s = open_user_channel();
  uint8_t in[4096 + 8]; size_t have = 0; uint8_t pkt[4096 + 8];
  for (;;) {
    struct pollfd p[2] = { { s, POLLIN, 0 }, { m, POLLIN, 0 } };
    if (poll(p, 2, -1) < 0) { if (errno == EINTR) continue; break; }
    if (p[0].revents & (POLLERR | POLLHUP)) { klog("user channel closed"); close(s); s = open_user_channel(); continue; }
    if (p[0].revents & POLLIN) {
      ssize_t r = read(s, pkt, sizeof pkt);
      if (r > 0) { fixup_event(pkt, r); ssize_t o = 0; while (o < r) { ssize_t w = write(m, pkt + o, r - o); if (w <= 0) break; o += w; } }
    }
    if (p[1].revents & POLLIN) {
      ssize_t r = read(m, in + have, sizeof in - have);
      if (r > 0) {
        have += r;
        for (;;) {
          long l = h4_len(in, have);
          if (l < 0) { klog("bad H4 type 0x%02x, dropping %zu bytes", in[0], have); have = 0; break; }
          if (l == 0 || (size_t)l > have) break;
          if (write(s, in, l) < 0) klog("send: %s", strerror(errno));
          memmove(in, in + l, have - l); have -= l;
        }
        if (have == sizeof in) have = 0;
      }
    }
  }
  return 0;
}
