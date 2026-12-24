/*
 * libsndcardparser.so for the MacBook audio HAL (tinyalsa plugin card definitions).
 *
 * One card, MAC_CARD (mac_card.h): the Mac's own sound card. Its number is never a real card's;
 * tinyalsa finds the real one by name when it opens the hardware.
 *  - device 1 playback: the built-in speakers, libmacspk.so (the audio policy's "CARD_32_DEV_1").
 *  - device 8 capture: the built-in mics, libmacmic.so (AOP's three raw mics, beamformed to
 *    mono). The HAL opens it for the built-in mic.
 *  - device 0 capture: the headset mic, also libmacmic.so, which passes the jack through. Two
 *    devices, so that the HAL sees a change and reopens a running stream when a headset is
 *    plugged in or out.
 *  - device 0 playback: not claimed, so tinyalsa opens the jack's hardware.
 * Every other card stays plain hardware.
 */
#include <errno.h>
#include <string.h>
#include <tinyalsa/mac_card.h>
#include <tinyalsa/plugin.h>

#define SPEAKER_DEVICE 1
#define MIC_DEVICE 8
#define HEADSET_DEVICE 0

static int mac_card;
static int spk_pcm, mic_pcm, headset_pcm;

static void *open_card(unsigned int card) {
    return card == MAC_CARD ? &mac_card : NULL;
}

static void close_card(void *card) { (void)card; }

static int get_int(void *node, const char *prop, int *val) {
    if (node != &spk_pcm && node != &mic_pcm && node != &headset_pcm) return -EINVAL;
    if (!strcmp(prop, "type")) { *val = 1; /* SND_NODE_TYPE_PLUGIN */ return 0; }
    if (!strcmp(prop, "playback")) { *val = node == &spk_pcm; return 0; }
    if (!strcmp(prop, "capture")) { *val = node != &spk_pcm; return 0; }
    return -EINVAL;
}

static int get_str(void *node, const char *prop, char **val) {
    if (node == &spk_pcm) {
        if (!strcmp(prop, "so-name")) { *val = (char *)"libmacspk.so"; return 0; }
        if (!strcmp(prop, "name")) { *val = (char *)"MacBook Speakers"; return 0; }
    } else if (node == &mic_pcm || node == &headset_pcm) {
        if (!strcmp(prop, "so-name")) { *val = (char *)"libmacmic.so"; return 0; }
        if (!strcmp(prop, "name")) { *val = (char *)"MacBook Microphones"; return 0; }
    }
    return -EINVAL;
}

static void *get_mixer(void *card) { (void)card; return NULL; }

static void *get_pcm(void *card, unsigned int id) {
    if (card != &mac_card) return NULL;
    if (id == SPEAKER_DEVICE) return &spk_pcm;
    if (id == MIC_DEVICE) return &mic_pcm;
    if (id == HEADSET_DEVICE) return &headset_pcm;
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
