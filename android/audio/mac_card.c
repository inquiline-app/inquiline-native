/* MacBook build: the Mac's own sound card by name. See mac_card.h. */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <linux/types.h>
#include <sound/asound.h>
#include <tinyalsa/mac_card.h>

int mac_card_find(const char *driver)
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
                  !strncmp((const char *)info.driver, driver, sizeof(info.driver));
        close(fd);
        if (hit)
            return c;
    }
    return -1;
}

unsigned int mac_card_real(unsigned int card)
{
    if (card != MAC_CARD)
        return card;
    int real = mac_card_find(MAC_CARD_DRIVER);
    return real < 0 ? card : (unsigned int)real;
}
