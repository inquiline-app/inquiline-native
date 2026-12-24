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

/* The number of the card with this driver now, or -1. */
int mac_card_find(const char *driver);

/* card, or for MAC_CARD the real card's number (MAC_CARD itself when it is not there). */
unsigned int mac_card_real(unsigned int card);

#endif
