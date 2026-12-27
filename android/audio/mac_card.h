/* MacBook build: the Mac's own sound card by name. */
#ifndef TINYALSA_MAC_CARD_H
#define TINYALSA_MAC_CARD_H

/* The card number Android uses for the Mac's own sound (speakers, headphone jack, microphones).
 * The kernel numbers cards 0 to 31 in the order they appear, which can differ from one start to
 * the next and with a monitor or USB device attached. 32 is never a real card: tinyalsa looks up
 * the real one each time, by the name of its driver. */
#define MAC_CARD 32

/* Drivers: the speaker and jack codecs, and the built-in microphones (AOP). */
#define MAC_CARD_DRIVER "macaudio"
#define MAC_MICS_DRIVER "aop_audio"

/* The names the driver gives its outputs. One card has both, or, on newer chips, each has a card of its own
 * from the same driver: a card is known by the output it has. */
#define MAC_JACK "Primary"
#define MAC_SPEAKERS "Secondary"

/* The connected screen's sound (HDMI or DisplayPort). The kernel gives every screen output a card of its own and
 * says on it whether a screen that plays sound is there: 33 is the first card that says so. */
#define MAC_SCREEN_CARD 33
#define MAC_SCREEN_DRIVER "apple_dcp"
#define MAC_SCREEN_JACK "HDMI/DP Jack"

/* The number of the card with this driver now, or -1. */
int mac_card_find(const char *driver);

/* The same, and with this output. */
int mac_card_find_output(const char *driver, const char *output);

/* The number of the card whose screen is connected now, or -1. */
int mac_card_find_screen(void);

/* card, or for MAC_CARD the number of the card with the jack (MAC_CARD itself when it is not there). The speakers
 * are opened by their plugin (libmacspk), which finds their card. For MAC_SCREEN_CARD the connected screen's. */
unsigned int mac_card_real(unsigned int card);

#endif
