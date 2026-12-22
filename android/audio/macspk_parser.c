/*
 * libsndcardparser.so for the MacBook audio HAL (tinyalsa plugin card definitions).
 *
 * Two plugin devices:
 *  - card 1 device 0 (playback): the built-in speakers, libmacspk.so. The audio policy routes
 *    the speakers to "CARD_1_DEV_0". Card 1 does not exist (macaudio is card 0, the AOP mics
 *    are card 2), so tinyalsa falls back to the plugin.
 *  - card 0 device 0 (capture): libmacmic.so. The AIDL HAL sends every capture device without
 *    a CARD_ address there (it renames the built-in mic's address to "bottom", and the
 *    wired headset has none), so this one plugin serves both: the headset mic when the jack
 *    reports one, else the built-in mics (AOP's three raw mics, beamformed to mono).
 *    tinyalsa (MacBook build) takes this claimed capture plugin before the hardware node;
 *    playback on card 0 device 0 stays the jack's hardware.
 * Every other card and device stays plain hardware.
 */
#include <errno.h>
#include <string.h>
#include <tinyalsa/plugin.h>

#define SPEAKER_CARD 1
#define MIC_CARD 0

static int spk_card, mic_card;
static int spk_pcm, mic_pcm;

static void *open_card(unsigned int card) {
    if (card == SPEAKER_CARD) return &spk_card;
    if (card == MIC_CARD) return &mic_card;
    return NULL;
}

static void close_card(void *card) { (void)card; }

static int get_int(void *node, const char *prop, int *val) {
    if (node != &spk_pcm && node != &mic_pcm) return -EINVAL;
    if (!strcmp(prop, "type")) { *val = 1; /* SND_NODE_TYPE_PLUGIN */ return 0; }
    if (!strcmp(prop, "playback")) { *val = node == &spk_pcm; return 0; }
    if (!strcmp(prop, "capture")) { *val = node == &mic_pcm; return 0; }
    return -EINVAL;
}

static int get_str(void *node, const char *prop, char **val) {
    if (node == &spk_pcm) {
        if (!strcmp(prop, "so-name")) { *val = (char *)"libmacspk.so"; return 0; }
        if (!strcmp(prop, "name")) { *val = (char *)"MacBook Speakers"; return 0; }
    } else if (node == &mic_pcm) {
        if (!strcmp(prop, "so-name")) { *val = (char *)"libmacmic.so"; return 0; }
        if (!strcmp(prop, "name")) { *val = (char *)"MacBook Microphones"; return 0; }
    }
    return -EINVAL;
}

static void *get_mixer(void *card) { (void)card; return NULL; }

static void *get_pcm(void *card, unsigned int id) {
    if (id != 0) return NULL;
    if (card == &spk_card) return &spk_pcm;
    if (card == &mic_card) return &mic_pcm;
    return NULL;
}

__attribute__((visibility("default")))
const struct snd_node_ops snd_card_ops = {
    .open_card = open_card,
    .close_card = close_card,
    .get_int = get_int,
    .get_str = get_str,
    .get_mixer = get_mixer,
    .get_pcm = get_pcm,
};
