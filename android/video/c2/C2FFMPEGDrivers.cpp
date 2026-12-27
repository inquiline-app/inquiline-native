/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Which codecs the video decoders of this machine have. Asked from the drivers, so the same
 * service fits every machine, and one without a decoder gets an empty list.
 */
#define LOG_TAG "C2FFMPEGDrivers"
#include <log/log.h>

#include <fcntl.h>
#include <linux/media.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#include <set>
#include <string>
#include <vector>

#include <android-base/unique_fd.h>
#include "C2FFMPEGDrivers.h"

namespace android {

using base::unique_fd;

static void addFormats(const char* path, std::set<uint32_t>* formats) {
    unique_fd fd(TEMP_FAILURE_RETRY(open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC)));
    if (fd < 0) {
        ALOGE("cannot open %s: %s", path, strerror(errno));
        return;
    }
    for (uint32_t type : {V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, V4L2_BUF_TYPE_VIDEO_OUTPUT}) {
        v4l2_fmtdesc desc = {};
        desc.type = type;
        for (; ioctl(fd.get(), VIDIOC_ENUM_FMT, &desc) == 0; desc.index++) {
            formats->insert(desc.pixelformat);
        }
    }
}

static std::set<uint32_t> findFormats() {
    std::set<uint32_t> formats;
    for (int i = 0; i < 64; i++) {
        const std::string media = "/dev/media" + std::to_string(i);
        if (access(media.c_str(), F_OK)) continue;
        unique_fd fd(TEMP_FAILURE_RETRY(open(media.c_str(), O_RDWR | O_CLOEXEC)));
        if (fd < 0) {
            ALOGE("cannot open %s: %s", media.c_str(), strerror(errno));
            continue;
        }
        media_v2_topology topology = {};
        if (ioctl(fd.get(), MEDIA_IOC_G_TOPOLOGY, &topology) || !topology.num_interfaces) continue;
        std::vector<media_v2_interface> interfaces(topology.num_interfaces);
        const uint32_t count = topology.num_interfaces;
        topology = {};
        topology.num_interfaces = count;
        topology.ptr_interfaces = reinterpret_cast<uintptr_t>(interfaces.data());
        if (ioctl(fd.get(), MEDIA_IOC_G_TOPOLOGY, &topology)) continue;
        for (const media_v2_interface& interface : interfaces) {
            if (interface.intf_type != MEDIA_INTF_T_V4L_VIDEO) continue;
            const dev_t device = makedev(interface.devnode.major, interface.devnode.minor);
            for (int j = 0; j < 256; j++) {
                const std::string video = "/dev/video" + std::to_string(j);
                struct stat st;
                if (stat(video.c_str(), &st) || st.st_rdev != device) continue;
                addFormats(video.c_str(), &formats);
                break;
            }
        }
    }
    return formats;
}

bool driverDecodes(enum AVCodecID codec) {
    static const std::set<uint32_t> formats = findFormats();
    switch (codec) {
        case AV_CODEC_ID_H264: return formats.count(V4L2_PIX_FMT_H264_SLICE);
        case AV_CODEC_ID_HEVC: return formats.count(V4L2_PIX_FMT_HEVC_SLICE);
        case AV_CODEC_ID_VP9:  return formats.count(V4L2_PIX_FMT_VP9_FRAME);
        case AV_CODEC_ID_AV1:  return formats.count(V4L2_PIX_FMT_AV1_FRAME);
        default:               return false;
    }
}

// Some Macs have the encoder's device but no firmware the driver encodes with, and only STREAMON
// says so. So a small stream is started and stopped once; where it fails, Android keeps its own
// software encoder.
static bool startsAvcStream(const char* path) {
    unique_fd fd(TEMP_FAILURE_RETRY(open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC)));
    if (fd < 0) return false;
    bool found = false;
    v4l2_fmtdesc desc = {};
    desc.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    for (; !found && ioctl(fd.get(), VIDIOC_ENUM_FMT, &desc) == 0; desc.index++) {
        found = desc.pixelformat == V4L2_PIX_FMT_H264;
    }
    if (!found) return false;

    for (uint32_t type : {V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE}) {
        const bool coded = type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        v4l2_format format = {};
        format.type = type;
        format.fmt.pix_mp.width = 640;
        format.fmt.pix_mp.height = 480;
        format.fmt.pix_mp.pixelformat = coded ? V4L2_PIX_FMT_H264 : V4L2_PIX_FMT_NV12;
        format.fmt.pix_mp.num_planes = 1;
        if (coded) format.fmt.pix_mp.plane_fmt[0].sizeimage = 1024 * 1024;
        if (ioctl(fd.get(), VIDIOC_S_FMT, &format)) {
            ALOGE("%s: cannot set the format: %s", path, strerror(errno));
            return false;
        }
    }
    for (uint32_t type : {V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE}) {
        v4l2_requestbuffers buffers = {};
        buffers.type = type;
        buffers.memory = V4L2_MEMORY_MMAP;
        buffers.count = 1;
        if (ioctl(fd.get(), VIDIOC_REQBUFS, &buffers)) {
            ALOGE("%s: no buffers: %s", path, strerror(errno));
            return false;
        }
    }
    for (int type : {V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE}) {
        if (ioctl(fd.get(), VIDIOC_STREAMON, &type)) {
            ALOGW("%s: this machine's encoder does not start: %s", path, strerror(errno));
            return false;
        }
    }
    return true;  // closing the device ends the stream
}

bool driverEncodesAvc() {
    static const bool encodes = [] {
        for (int i = 0; i < 64; i++) {
            const std::string video = "/dev/video" + std::to_string(i);
            if (access(video.c_str(), F_OK)) continue;
            if (startsAvcStream(video.c_str())) {
                ALOGI("H.264 encoder: %s", video.c_str());
                return true;
            }
        }
        return false;
    }();
    return encodes;
}

} // namespace android
