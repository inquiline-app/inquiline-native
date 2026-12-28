// SPDX-License-Identifier: MIT
// inq-app-helper: does the two things the Inquiline Native app in Android may not do itself.
// Only that app can reach the socket (SELinux: inquiline_app). One line is asked, one answer given:
//
//   about     this Mac and the version of our drivers, as name=value lines, then an empty line
//   report    the same, then the bytes of "recovery_a", where inq-recorder keeps Android's messages (read only)
//   restart   restarts the Mac, the way Android's own power menu does; the Mac then starts its startup disk
//
//   inq-app-helper PARTITION VERSION-FILE
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/utsname.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

#define MOST (32ll << 20)

static int all(int fd, const char *b, size_t n) {
  while (n) {
    ssize_t k = write(fd, b, n);
    if (k < 0 && errno == EINTR) continue;
    if (k <= 0) return -1;
    b += k; n -= k;
  }
  return 0;
}

static void value(int fd, const char *name, const char *path) {
  char v[256], out[320]; ssize_t n = -1; int f = open(path, O_RDONLY | O_CLOEXEC);
  if (f >= 0) { n = read(f, v, sizeof v - 1); close(f); }
  if (n < 0) n = 0;
  v[n] = 0; v[strcspn(v, "\r\n")] = 0;            // the device tree's texts end with a zero byte
  all(fd, out, snprintf(out, sizeof out, "%s=%s\n", name, v));
}

static void about(int fd, const char *version) {
  char out[320]; struct utsname u; const char *kernel = uname(&u) ? "" : u.release;
  value(fd, "version", version);
  value(fd, "model", "/sys/firmware/devicetree/base/model");
  value(fd, "board", "/sys/firmware/devicetree/base/compatible");
  value(fd, "serial", "/sys/firmware/devicetree/base/serial-number");
  all(fd, out, snprintf(out, sizeof out, "kernel=%s\n\n", kernel));
}

static void messages(int fd, const char *partition) {
  static char b[256 << 10]; int f = open(partition, O_RDONLY | O_CLOEXEC);
  if (f < 0) { perror(partition); return; }
  for (long long at = 0; at < MOST;) {
    ssize_t n = pread(f, b, sizeof b, at);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0 || all(fd, b, n)) break;
    at += n;
  }
  close(f);
}

static void answer(int fd, char **a) {
  struct timeval t = {.tv_sec = 10}; char ask[16]; size_t n = 0;
  setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t); setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t);
  while (n < sizeof ask - 1) {
    ssize_t k = read(fd, ask + n, 1);
    if (k != 1) return;
    if (ask[n] == '\n') break;
    n++;
  }
  ask[n] = 0;
  if (!strcmp(ask, "about")) about(fd, a[2]);
  else if (!strcmp(ask, "report")) { about(fd, a[2]); messages(fd, a[1]); }
#ifdef __ANDROID__
  else if (!strcmp(ask, "restart")) all(fd, "ok\n", __system_property_set("sys.powerctl", "reboot,userrequested") ? 0 : 3);
#endif
}

int main(int c, char **a) {
  const char *s = getenv("ANDROID_SOCKET_inq_app");     // made by init, which writes "-" as "_"
  if (c != 3 || !s) { fprintf(stderr, "started by init: inq-app-helper PARTITION VERSION-FILE\n"); return 2; }
  int l = atoi(s); signal(SIGPIPE, SIG_IGN);
  if (listen(l, 4)) { perror("listen"); return 1; }
  for (;;) {
    int fd = accept4(l, NULL, NULL, SOCK_CLOEXEC);
    if (fd < 0) { if (errno == EINTR || errno == ECONNABORTED) continue; perror("accept"); return 1; }
    answer(fd, a); close(fd);
  }
}
