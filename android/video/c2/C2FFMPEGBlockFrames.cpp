/*
 * SPDX-License-Identifier: Apache-2.0
 */
#define LOG_TAG "C2FFMPEGBlockFrames"
#include <log/log.h>

#include <sys/stat.h>
#include <unistd.h>

#include <utility>

#include <android/hardware/graphics/common/1.0/types.h>
#include <system/graphics.h>

#include <C2PlatformSupport.h>
#include "C2FFMPEGBlockFrames.h"

using android::hardware::graphics::common::V1_0::BufferUsage;

namespace android {

struct C2FFMPEGBlockFrames::Picture {
    AVDRMFrameDescriptor descriptor = {};
    std::shared_ptr<C2FFMPEGBlockFrames> owner;
    std::shared_ptr<C2GraphicBlock> block;
    uint64_t session = 0;
    int slot = 0;
    bool shown = false;
};

C2MemoryUsage C2FFMPEGBlockFrames::usage() {
    return C2MemoryUsage(C2MemoryUsage::CPU_READ | C2MemoryUsage::CPU_WRITE |
                         static_cast<uint64_t>(BufferUsage::VIDEO_DECODER));
}

static int blockFd(const std::shared_ptr<C2GraphicBlock>& block) {
    const C2Handle* handle = block->handle();
    return handle && handle->numFds > 0 ? handle->data[0] : -1;
}

static uint64_t blockInode(const std::shared_ptr<C2GraphicBlock>& block) {
    struct stat st;
    return fstat(blockFd(block), &st) == 0 ? st.st_ino : 0;
}

// The decoder writes with its own idea of the layout: the block has to have the same.
static bool fits(const std::shared_ptr<C2GraphicBlock>& block,
                 const AVV4L2RequestFramesContext* frames) {
    const off_t size = lseek(blockFd(block), 0, SEEK_END);
    C2GraphicView view = block->map().get();
    if (view.error() != C2_OK) {
        ALOGE("cannot map a block: %d", view.error());
        return false;
    }
    const C2PlanarLayout layout = view.layout();
    const uint32_t stride = layout.planes[C2PlanarLayout::PLANE_Y].rowInc;
    const uint8_t* const* data = view.data();
    const ptrdiff_t chroma = data[C2PlanarLayout::PLANE_U] - data[C2PlanarLayout::PLANE_Y];
    const bool nv12 = layout.planes[C2PlanarLayout::PLANE_U].colInc == 2 &&
                      data[C2PlanarLayout::PLANE_V] == data[C2PlanarLayout::PLANE_U] + 1;
    if (nv12 && stride == frames->capture_stride &&
        chroma == (ptrdiff_t)frames->capture_stride * frames->capture_height &&
        size >= (off_t)frames->capture_size) {
        return true;
    }
    ALOGE("block %u x %u: nv12 %d, stride %u, chroma at %td, %lld bytes; the decoder needs stride %u, "
          "height %u, %u bytes",
          block->width(), block->height(), nv12, stride, chroma, (long long)size,
          frames->capture_stride, frames->capture_height, frames->capture_size);
    return false;
}

int C2FFMPEGBlockFrames::find_l(uint64_t inode) const {
    for (int i = 0; i < kSlots; i++) {
        if (mSlots[i].inode == inode) return i;
    }
    return -1;
}

int C2FFMPEGBlockFrames::fetch(const AVV4L2RequestFramesContext* frames,
                               const std::shared_ptr<C2BlockPool>& pool,
                               std::shared_ptr<C2GraphicBlock>* out, int* slot) {
    const int count = std::min(frames->nb_dmabuf_capture, kSlots);
    for (int i = 0; i <= kSlots; i++) {
        std::shared_ptr<C2GraphicBlock> block;
        {
            std::lock_guard<std::mutex> lock(mLock);
            for (auto it = mWaiting.begin(); it != mWaiting.end(); ++it) {
                const int s = find_l(blockInode(*it));
                if (s < 0 || !mSlots[s].busy) {
                    block = *it;
                    mWaiting.erase(it);
                    break;
                }
            }
        }
        if (!block) {
            c2_status_t err = pool->fetchGraphicBlock(frames->capture_stride, frames->capture_height,
                                                      HAL_PIXEL_FORMAT_YCBCR_420_888, usage(), &block);
            if (err != C2_OK) {
                ALOGE("failed to fetch a block %u x %u: %d", frames->capture_stride,
                      frames->capture_height, err);
                return AVERROR(ENOMEM);
            }
        }

        const uint64_t inode = blockInode(block);
        if (!inode) return AVERROR(EINVAL);

        std::lock_guard<std::mutex> lock(mLock);
        int s = find_l(inode);
        if (s >= 0 && mSlots[s].busy) {
            mWaiting.push_back(std::move(block));
            continue;
        }
        if (s < 0) {
            if (!fits(block, frames)) return AVERROR(EINVAL);
            // A slot that was never used, else the one used longest ago.
            for (int j = 0; j < count; j++) {
                if (!mSlots[j].busy && (s < 0 || mSlots[j].used < mSlots[s].used)) s = j;
            }
            if (s < 0) {
                ALOGE("all %d slots are in use", count);
                return AVERROR(ENOMEM);
            }
            mSlots[s].inode = inode;
        }
        mSlots[s].busy = true;
        mSlots[s].used = ++mClock;
        *slot = s;
        *out = std::move(block);
        return 0;
    }
    ALOGE("every block is still in use by the decoder");
    return AVERROR(ENOMEM);
}

int C2FFMPEGBlockFrames::getBuffer(AVCodecContext* ctx, AVFrame* frame,
                                   const std::shared_ptr<C2BlockPool>& pool) {
    if (!ctx->hw_frames_ctx || !pool) return AVERROR(EINVAL);
    auto* hwfc = reinterpret_cast<AVHWFramesContext*>(ctx->hw_frames_ctx->data);
    const auto* frames = static_cast<const AVV4L2RequestFramesContext*>(hwfc->hwctx);
    if (frames->nb_dmabuf_capture <= 0) return AVERROR(EINVAL);

    auto picture = std::make_unique<Picture>();
    {
        std::lock_guard<std::mutex> lock(mLock);
        if (mFrames != hwfc) {
            // A new size or a new stream: its decoder starts without buffers.
            mFrames = hwfc;
            mSession++;
            mWaiting.clear();
            for (Slot& slot : mSlots) slot = Slot();
        }
        picture->session = mSession;
    }

    int err = fetch(frames, pool, &picture->block, &picture->slot);
    if (err < 0) {
        std::lock_guard<std::mutex> lock(mLock);
        mFailed = true;
        return err;
    }
    picture->owner = shared_from_this();

    AVDRMFrameDescriptor& d = picture->descriptor;
    d.nb_objects = 1;
    d.objects[0].fd = blockFd(picture->block);
    d.objects[0].size = frames->capture_size;
    d.objects[0].format_modifier = DRM_FORMAT_MOD_LINEAR;
    d.nb_layers = 1;
    d.layers[0].format = DRM_FORMAT_NV12;
    d.layers[0].nb_planes = 2;
    d.layers[0].planes[0].pitch = frames->capture_stride;
    d.layers[0].planes[1].pitch = frames->capture_stride;
    d.layers[0].planes[1].offset = (ptrdiff_t)frames->capture_stride * frames->capture_height;

    Picture* p = picture.get();
    frame->buf[0] = av_buffer_create(reinterpret_cast<uint8_t*>(p), sizeof(*p), release, p, 0);
    if (!frame->buf[0]) {
        release(picture.release(), nullptr);
        return AVERROR(ENOMEM);
    }
    picture.release();
    frame->hw_frames_ctx = av_buffer_ref(ctx->hw_frames_ctx);
    if (!frame->hw_frames_ctx) {
        av_buffer_unref(&frame->buf[0]);
        return AVERROR(ENOMEM);
    }
    frame->data[0] = reinterpret_cast<uint8_t*>(&p->descriptor);
    frame->data[1] = reinterpret_cast<uint8_t*>(static_cast<uintptr_t>(p->slot));
    frame->extended_data = frame->data;
    frame->format = AV_PIX_FMT_DRM_PRIME;
    // The picture's size, not the block's, which is rounded up: FFmpeg only takes off the stream's crop.
    frame->width = ctx->coded_width;
    frame->height = ctx->coded_height;
    return 0;
}

// The last frame in the block is gone: neither shown by us nor a reference any more.
void C2FFMPEGBlockFrames::release(void* opaque, uint8_t* /* data */) {
    std::unique_ptr<Picture> picture(static_cast<Picture*>(opaque));
    std::shared_ptr<C2FFMPEGBlockFrames> owner = std::move(picture->owner);
    std::lock_guard<std::mutex> lock(owner->mLock);
    if (picture->session == owner->mSession) owner->mSlots[picture->slot].busy = false;
}

std::shared_ptr<C2GraphicBlock> C2FFMPEGBlockFrames::takeBlock(const AVFrame* frame, bool* shown) {
    if (frame->format != AV_PIX_FMT_DRM_PRIME || !frame->buf[0]) return nullptr;
    auto* picture = reinterpret_cast<Picture*>(frame->buf[0]->data);
    *shown = picture->shown;
    picture->shown = true;
    return picture->block;
}

c2_status_t C2FFMPEGBlockFrames::copyBlock(const std::shared_ptr<C2GraphicBlock>& from,
                                           const std::shared_ptr<C2BlockPool>& pool,
                                           std::shared_ptr<C2GraphicBlock>* to) {
    c2_status_t err = pool->fetchGraphicBlock(from->width(), from->height(),
                                              HAL_PIXEL_FORMAT_YCBCR_420_888, usage(), to);
    if (err != C2_OK) return err;
    C2GraphicView src = from->map().get();
    C2GraphicView dst = (*to)->map().get();
    if (src.error() != C2_OK) return src.error();
    if (dst.error() != C2_OK) return dst.error();
    const uint32_t width = from->width(), height = from->height();
    const C2PlanarLayout sl = src.layout(), dl = dst.layout();
    for (int plane : {C2PlanarLayout::PLANE_Y, C2PlanarLayout::PLANE_U}) {
        const uint32_t rows = plane == C2PlanarLayout::PLANE_Y ? height : height / 2;
        for (uint32_t y = 0; y < rows; y++) {
            memcpy(dst.data()[plane] + (ptrdiff_t)y * dl.planes[plane].rowInc,
                   src.data()[plane] + (ptrdiff_t)y * sl.planes[plane].rowInc, width);
        }
    }
    return C2_OK;
}

bool C2FFMPEGBlockFrames::takeFailure() {
    std::lock_guard<std::mutex> lock(mLock);
    return std::exchange(mFailed, false);
}

void C2FFMPEGBlockFrames::clear() {
    std::vector<std::shared_ptr<C2GraphicBlock>> waiting;
    std::lock_guard<std::mutex> lock(mLock);
    waiting.swap(mWaiting);
}

} // namespace android
