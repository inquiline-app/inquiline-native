/*
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef C2_FFMPEG_DRIVERS_H
#define C2_FFMPEG_DRIVERS_H

#include "C2FFMPEGCommon.h"

namespace android {

bool driverDecodes(enum AVCodecID codec);

// True if this machine has an H.264 encoder and a stream really starts on it.
bool driverEncodesAvc();

} // namespace android

#endif // C2_FFMPEG_DRIVERS_H
