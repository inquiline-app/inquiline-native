// Preloaded into the minigbm allocator: a process that only allocates buffers
// must not keep DRM master, or the display composer cannot become master.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <string.h>
#include <sys/ioctl.h>
#include <errno.h>
#include <android/log.h>

#define DRM_IOCTL_DROP_MASTER 0x641f

static int fix(int fd, const char *path) {
  if (fd >= 0 && path && !strncmp(path, "/dev/dri/card", 13)) { int r = ioctl(fd, DRM_IOCTL_DROP_MASTER, 0); __android_log_print(ANDROID_LOG_ERROR, "dropmaster", "%s fd=%d drop=%d errno=%d", path, fd, r, r ? errno : 0); }
  return fd;
}
#define HOOK(name, ...) \
  typedef int (*fn_##name##_t)(const char *, int, ...); \
  int name(const char *path, int flags, ...) { \
    static fn_##name##_t real; \
    if (!real) real = (fn_##name##_t)dlsym(RTLD_NEXT, #name); \
    mode_t mode = 0; \
    if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); mode = va_arg(ap, int); va_end(ap); } \
    return fix(real(path, flags, mode), path); \
  }
HOOK(open)
HOOK(open64)
int openat(int dirfd, const char *path, int flags, ...) {
  typedef int (*fn_t)(int, const char *, int, ...);
  static fn_t real;
  if (!real) real = (fn_t)dlsym(RTLD_NEXT, "openat");
  mode_t mode = 0;
  if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); mode = va_arg(ap, int); va_end(ap); }
  return fix(real(dirfd, path, flags, mode), path);
}

// FORTIFY'd bionic callers go through these instead of open/openat.
int __open_2(const char *path, int flags) {
  typedef int (*fn_t)(const char *, int);
  static fn_t real;
  if (!real) real = (fn_t)dlsym(RTLD_NEXT, "__open_2");
  return fix(real(path, flags), path);
}
int __openat_2(int dirfd, const char *path, int flags) {
  typedef int (*fn_t)(int, const char *, int);
  static fn_t real;
  if (!real) real = (fn_t)dlsym(RTLD_NEXT, "__openat_2");
  return fix(real(dirfd, path, flags), path);
}
