/*
 * inq-speaker: runs once at boot, before the sound services.
 *
 * Aurora's sound driver keeps the speakers at their floor until an administrator chooses who
 * protects them ("Speaker Protection Interface"). Android has no UCM to do that, so choose the
 * volume lock here, which speakersafetyd holds. Without that daemon the floor still applies.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <sound/asound.h>

static void say(const char *fmt, ...) {
    char b[200] = "<5>inq-speaker: ";
    va_list ap; va_start(ap, fmt); int n = strlen(b); n += vsnprintf(b + n, sizeof b - n - 2, fmt, ap); va_end(ap);
    strcat(b, "\n");
    int k = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
    if (k >= 0) { (void)!write(k, b, strlen(b)); close(k); }
}

int main(void) {
    for (int c = 0; c < 32; c++) {
        char p[32]; snprintf(p, sizeof p, "/dev/snd/controlC%d", c);
        int fd = open(p, O_RDWR | O_CLOEXEC);
        if (fd < 0) continue;
        struct snd_ctl_card_info ci = {0};
        if (ioctl(fd, SNDRV_CTL_IOCTL_CARD_INFO, &ci) || strcmp((char *)ci.driver, "macaudio")) { close(fd); continue; }
        struct snd_ctl_elem_info in = {0};
        in.id.iface = SNDRV_CTL_ELEM_IFACE_MIXER;
        strcpy((char *)in.id.name, "Speaker Protection Interface");
        if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &in)) { say("%s has no protection choice (%s)", ci.id, strerror(errno)); return 0; }
        unsigned items = in.value.enumerated.items;
        for (unsigned i = 0; i < items; i++) {
            in.value.enumerated.item = i;
            if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &in) || strcmp(in.value.enumerated.name, "Speaker Volume Unlock")) continue;
            struct snd_ctl_elem_value v = {0};
            v.id = in.id; v.value.enumerated.item[0] = i;
            if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, &v) < 0) { say("%s: %s", ci.id, strerror(errno)); return 1; }
            say("%s: volume lock chosen", ci.id); return 0;
        }
        say("%s: no volume lock", ci.id); return 1;
    }
    say("no speaker card"); return 1;
}
