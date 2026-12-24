/*
 * macjack: one-shot mixer setup for the MacBook headphone jack (macaudio device 0; cs42l84 on the
 * M2 Macs, cs42l83 on the M1 Air).
 *
 * Mirrors the AsahiLinux UCM (alsa-ucm-conf-asahi, conf.d/macaudio/cs42l84/Headphones.conf and
 * laptops/HiFi.conf). Android has no UCM, and the jack path is left enabled: the codec only
 * drives the jack, and Android routes per device (speakers are the libmacspk plugin).
 * Volume stays in Android (software), so the DAC is set to 0 dB.
 */
#include <android/log.h>
#include <tinyalsa/mac_card.h>
#include <tinyalsa/asoundlib.h>

#define TAG "macjack"
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, TAG, __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, TAG, __VA_ARGS__)

static int failures;

static void set_enum(struct mixer *mx, const char *name, const char *val) {
    struct mixer_ctl *c = mixer_get_ctl_by_name(mx, name);
    if (!c || mixer_ctl_set_enum_by_string(c, val)) { LOGE("cannot set '%s' to '%s'", name, val); failures++; }
}

static void set_int(struct mixer *mx, const char *name, int val) {
    struct mixer_ctl *c = mixer_get_ctl_by_name(mx, name);
    if (!c) { LOGE("no control '%s'", name); failures++; return; }
    for (unsigned int i = 0; i < mixer_ctl_get_num_values(c); i++)
        if (mixer_ctl_set_value(c, i, val)) { LOGE("cannot set '%s' to %d", name, val); failures++; return; }
}

int main(void) {
    struct mixer *mx = mixer_open(MAC_CARD);
    if (!mx) { LOGE("no macaudio sound card"); return 1; }

    /* Headphones */
    set_enum(mx, "Headphone Playback Mux", "Primary");
    set_int(mx, "Headphone Switch", 1);
    set_int(mx, "Headset Mic Switch", 1);
    if (!mixer_get_ctl_by_name(mx, "Jack DACA Select")) { /* cs42l83 (UCM cs42l83/Headphones.conf) */
        set_int(mx, "Jack Mixer Volume", 63); /* 0 dB */
        set_int(mx, "Jack ADC Boost Switch", 1);
        goto done;
    }
    set_enum(mx, "Jack DACA Select", "ASP RX CH1");
    set_enum(mx, "Jack DACB Select", "ASP RX CH2");
    set_int(mx, "Jack DAC Playback Volume", 256); /* -128 dB + 256 x 0.5 dB = 0 dB */

    /* Headset microphone */
    set_int(mx, "Jack ADC WNF Switch", 1);
    set_int(mx, "Jack WNF Corner Frequency", 1);
    set_int(mx, "Jack ADC HPF Switch", 1);
    set_int(mx, "Jack HPF Corner Frequency", 1);
    set_int(mx, "Jack ADC Preamp Capture Volume", 2);   /* +20 dB analog */
    set_int(mx, "Jack ADC PGA Capture Volume", 24);     /* 0 dB; reset value is -12 dB */
    set_enum(mx, "Jack SDOUT1 Select", "ADC");

done:
    mixer_close(mx);
    if (failures) { LOGE("headphone jack setup: %d controls failed", failures); return 1; }
    LOGI("headphone jack ready");
    return 0;
}
