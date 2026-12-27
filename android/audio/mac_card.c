/* MacBook build: the Mac's own sound card by name. See mac_card.h. */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <linux/types.h>
#include <sound/asound.h>
#include <tinyalsa/mac_card.h>

/* An output's name is followed by a space and the kernel's own addition, if anything. */
static int has_output(int fd, const char *output)
{
    size_t n = strlen(output);
    int dev = -1;
    while (ioctl(fd, SNDRV_CTL_IOCTL_PCM_NEXT_DEVICE, &dev) == 0 && dev >= 0) {
        struct snd_pcm_info info;
        memset(&info, 0, sizeof(info));
        info.device = dev;
        info.stream = SNDRV_PCM_STREAM_PLAYBACK;
        if (ioctl(fd, SNDRV_CTL_IOCTL_PCM_INFO, &info) == 0 && !strncmp((const char *)info.id, output, n) &&
            (!info.id[n] || info.id[n] == ' '))
            return 1;
    }
    return 0;
}

int mac_card_find(const char *driver)
{
    return mac_card_find_output(driver, NULL);
}

int mac_card_find_output(const char *driver, const char *output)
{
    for (int c = 0; c < MAC_CARD; c++) {
        char fn[32];
        struct snd_ctl_card_info info;
        snprintf(fn, sizeof(fn), "/dev/snd/controlC%d", c);
        int fd = open(fn, O_RDONLY | O_CLOEXEC);
        if (fd < 0)
            continue;
        memset(&info, 0, sizeof(info));
        int hit = ioctl(fd, SNDRV_CTL_IOCTL_CARD_INFO, &info) == 0 &&
                  !strncmp((const char *)info.driver, driver, sizeof(info.driver)) &&
                  (!output || has_output(fd, output));
        close(fd);
        if (hit)
            return c;
    }
    return -1;
}

/* ALSA's own control for a jack: on while something is plugged in. */
static int jack_on(int fd, const char *jack)
{
    struct snd_ctl_elem_value v;
    memset(&v, 0, sizeof(v));
    v.id.iface = SNDRV_CTL_ELEM_IFACE_CARD;
    strncpy((char *)v.id.name, jack, sizeof(v.id.name) - 1);
    return ioctl(fd, SNDRV_CTL_IOCTL_ELEM_READ, &v) == 0 && v.value.integer.value[0];
}

int mac_card_find_screen(void)
{
    for (int c = 0; c < MAC_CARD; c++) {
        char fn[32];
        struct snd_ctl_card_info info;
        snprintf(fn, sizeof(fn), "/dev/snd/controlC%d", c);
        int fd = open(fn, O_RDONLY | O_CLOEXEC);
        if (fd < 0)
            continue;
        memset(&info, 0, sizeof(info));
        int hit = ioctl(fd, SNDRV_CTL_IOCTL_CARD_INFO, &info) == 0 &&
                  !strncmp((const char *)info.driver, MAC_SCREEN_DRIVER, sizeof(info.driver)) &&
                  jack_on(fd, MAC_SCREEN_JACK);
        close(fd);
        if (hit)
            return c;
    }
    return -1;
}

unsigned int mac_card_real(unsigned int card)
{
    if (card == MAC_SCREEN_CARD) {
        int screen = mac_card_find_screen();
        return screen < 0 ? card : (unsigned int)screen;
    }
    if (card != MAC_CARD)
        return card;
    int real = mac_card_find_output(MAC_CARD_DRIVER, MAC_JACK);
    return real < 0 ? card : (unsigned int)real;
}
