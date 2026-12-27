// Noise removal for the microphone: Google's own suppressor (WebRTC, set up as in Android's effects library),
// asked for by an app through Android's effect, or by the user through the switches of Android's own panel
// ("studio mic", noise cancellation), which reach the sound service through Google's video chat service.
#include <android/binder_manager.h>
#include <android/log.h>
#include <aidl/com/android/desktop/video_chat/BnVideoChatListener.h>
#include <aidl/com/android/desktop/video_chat/IVideoChatManager.h>
#include <algorithm>
#include <atomic>
#include <memory>
#include <thread>
#include <vector>
#include "modules/audio_processing/include/audio_processing.h"
#define API extern "C" __attribute__((visibility("default")))
#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "macns", __VA_ARGS__)
using namespace aidl::com::android::desktop::video_chat;

static std::atomic<bool> gPanel{false};   // the user's switch
static void take(const VideoChatSettings& s) {
    const bool on = s.voiceIsolation || s.noiseCancellation;
    if (gPanel.exchange(on) != on) LOG("panel: %s", on ? "on" : "off");
}
struct Listener : BnVideoChatListener {
    ndk::ScopedAStatus onSettingsChanged(const VideoChatSettings& s) override { take(s); return ndk::ScopedAStatus::ok(); }
    ndk::ScopedAStatus onCapabilitiesChanged(const std::vector<uint8_t>&) override { return ndk::ScopedAStatus::ok(); }
};
static void connect() {   // returns when the service is there; its end starts this again
    static constexpr uint8_t kNoiseCancellation = 5;   // VideoChatFeature.NOISE_CANCELLATION
    static const auto listener = ndk::SharedRefBase::make<Listener>();
    static AIBinder_DeathRecipient* const death = AIBinder_DeathRecipient_new([](void*) { std::thread(connect).detach(); });
    ndk::SpAIBinder binder(AServiceManager_waitForService("com.android.desktop.video_chat.IVideoChatManager/default"));
    static std::shared_ptr<IVideoChatManager> manager;   // the death notice needs the binder to stay referenced
    manager = IVideoChatManager::fromBinder(binder);
    if (!manager) { LOG("no video chat service"); return; }
    AIBinder_linkToDeath(binder.get(), death, nullptr);
    std::vector<uint8_t> can;
    manager->getCapabilities(&can);
    if (std::find(can.begin(), can.end(), kNoiseCancellation) == can.end()) {
        can.push_back(kNoiseCancellation);
        manager->setCapabilities(can);
    }
    auto status = manager->registerListener(listener);
    VideoChatSettings now;
    if (status.isOk()) status = manager->getSettings(&now);
    if (status.isOk()) take(now); else LOG("video chat service: %s", status.getDescription().c_str());
}
API void macns_watch_panel() { std::thread(connect).detach(); }

struct Ns {
    webrtc::StreamConfig config;
    size_t block;                        // samples in 10 ms, what the suppressor takes at a time
    rtc::scoped_refptr<webrtc::AudioProcessing> apm;
    std::vector<int16_t> in, out;        // what does not fill a block yet, what is ready
};
API void* macns_create(int rate, int channels) {
    return new Ns{webrtc::StreamConfig(rate, channels), size_t(rate / 100 * channels), nullptr, {}, {}};
}
API void macns_destroy(void* p) { delete static_cast<Ns*>(p); }
// In place. Returns by how many frames the sound comes later.
API int macns_process(void* p, int16_t* samples, size_t frames, bool wanted) {
    auto& n = *static_cast<Ns*>(p);
    if (!wanted && !gPanel) { if (n.apm) { n.apm = nullptr; LOG("off"); } return 0; }
    if (!n.apm) {
        n.apm = webrtc::AudioProcessingBuilder().Create();
        if (!n.apm) return 0;
        auto c = n.apm->GetConfig();
        c.noise_suppression.enabled = true;
        c.noise_suppression.level = webrtc::AudioProcessing::Config::NoiseSuppression::kModerate;
        n.apm->ApplyConfig(c);
        n.in.clear();
        n.out.assign(n.block, 0);        // one block ahead, so that every call can be answered in full
        LOG("on");
    }
    const size_t count = frames * n.config.num_channels();
    n.in.insert(n.in.end(), samples, samples + count);
    size_t done = 0;
    for (; n.in.size() - done >= n.block; done += n.block) {
        n.apm->ProcessStream(&n.in[done], n.config, n.config, &n.in[done]);
        n.out.insert(n.out.end(), &n.in[done], &n.in[done] + n.block);
    }
    n.in.erase(n.in.begin(), n.in.begin() + done);
    std::copy_n(n.out.begin(), count, samples);
    n.out.erase(n.out.begin(), n.out.begin() + count);
    return int(n.block / n.config.num_channels());
}
