/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Lets a V4L2 stateless decoder write its pictures straight into the graphic blocks Android
 * shows: FFmpeg asks for a picture here, and gets a block of the output pool.
 */
#ifndef C2_FFMPEG_BLOCK_FRAMES_H
#define C2_FFMPEG_BLOCK_FRAMES_H

#include <memory>
#include <mutex>
#include <vector>

#include <C2Buffer.h>
#include "C2FFMPEGCommon.h"

namespace android {

class C2FFMPEGBlockFrames : public std::enable_shared_from_this<C2FFMPEGBlockFrames> {
public:
    // CAPTURE buffers a decoder is set up with. videobuf2's own limit is 32.
    static constexpr int kSlots = 32;
    // The same for every block, so that the output surface never has to replace its buffers.
    static C2MemoryUsage usage();

    // AVCodecContext.get_buffer2() for AV_PIX_FMT_DRM_PRIME.
    int getBuffer(AVCodecContext* ctx, AVFrame* frame, const std::shared_ptr<C2BlockPool>& pool);

    // The block a decoded frame is in. |shown| tells if it went out before: a block that was
    // handed over once is the surface's, so showing it again (VP9 and AV1 can) takes a copy.
    static std::shared_ptr<C2GraphicBlock> takeBlock(const AVFrame* frame, bool* shown);
    static c2_status_t copyBlock(const std::shared_ptr<C2GraphicBlock>& from,
                                 const std::shared_ptr<C2BlockPool>& pool,
                                 std::shared_ptr<C2GraphicBlock>* to);

    // Whether a frame had no block since the last call. FFmpeg goes on without the picture, but
    // the client has to know: only then can it turn to another decoder.
    bool takeFailure();

    // Gives back the blocks that wait for the decoder.
    void clear();

private:
    struct Slot {
        uint64_t inode = 0;  // of the DMA-BUF, 0: free
        uint64_t used = 0;   // when it was last taken
        bool busy = false;   // a frame, shown or a reference, is in it
    };
    struct Picture;

    static void release(void* opaque, uint8_t* data);
    int fetch(const AVV4L2RequestFramesContext* frames, const std::shared_ptr<C2BlockPool>& pool,
              std::shared_ptr<C2GraphicBlock>* block, int* slot);
    int find_l(uint64_t inode) const;

    std::mutex mLock;
    uint64_t mSession = 0;  // changes with FFmpeg's frames context
    const void* mFrames = nullptr;
    uint64_t mClock = 0;
    bool mFailed = false;
    Slot mSlots[kSlots];
    // Blocks the pool handed out again while the decoder still reads them as references.
    std::vector<std::shared_ptr<C2GraphicBlock>> mWaiting;
};

} // namespace android

#endif // C2_FFMPEG_BLOCK_FRAMES_H
