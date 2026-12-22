// Charge-limit HAL for Apple silicon Macs (asahi macsmc-power).
// Serves com.android.desktop.power.IDesktopPowerChargeControl/default, the same interface
// Android's charging optimization sends its limit to, and applies the upper bound
// to the SMC charge limit through charge_control_end_threshold.
#include <android/binder_ibinder.h>
#include <android/binder_parcel.h>
#include <android/binder_status.h>
#include <android/log.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define TAG "MacChargeControl"
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, TAG, __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, TAG, __VA_ARGS__)

static const char *DESC = "com.android.desktop.power.IDesktopPowerChargeControl";
static const char *NAME = "com.android.desktop.power.IDesktopPowerChargeControl/default";
static const char *HASH = "aba939fd9c5f7bbfe96770e7ff3bc7c9859a5725";
static const char *NODE = "/sys/class/power_supply/macsmc-battery/charge_control_end_threshold";

enum { TX_SET_STRATEGY = FIRST_CALL_TRANSACTION, TX_HASH = 16777213, TX_VERSION = 16777214 };

static int write_limit(int pct) {
    char b[8];
    int n = snprintf(b, sizeof b, "%d", pct);
    int fd = open(NODE, O_WRONLY | O_CLOEXEC);
    if (fd < 0) { LOGE("open %s failed", NODE); return -1; }
    int r = write(fd, b, n) == n ? 0 : -1;
    close(fd);
    if (r) LOGE("write %d failed", pct); else LOGI("charge limit set to %d%%", pct);
    return r;
}

static binder_status_t reply_ok(AParcel *out) {
    AStatus *s = AStatus_newOk();
    binder_status_t r = AParcel_writeStatusHeader(out, s);
    AStatus_delete(s);
    return r;
}

static binder_status_t set_strategy(const AParcel *in, AParcel *out) {
    int32_t present = 0, tag = -1;
    if (AParcel_readInt32(in, &present) || !present) return STATUS_BAD_VALUE;
    if (AParcel_readInt32(in, &tag)) return STATUS_BAD_VALUE;
    if (tag == 0) {  // SustainParams { int lowerPercent; int upperPercent; }, written as a typed object
        int32_t nonnull = 0;
        if (AParcel_readInt32(in, &nonnull) || !nonnull) { LOGE("null sustain params"); return STATUS_BAD_VALUE; }
        int32_t start = AParcel_getDataPosition(in), size = 0, lower = -1, upper = -1;
        if (AParcel_readInt32(in, &size) || size < 4) { LOGE("bad parcelable size %d", size); return STATUS_BAD_VALUE; }
        if (size >= 8) AParcel_readInt32(in, &lower);
        if (size >= 12) AParcel_readInt32(in, &upper);
        AParcel_setDataPosition(in, start + size);
        LOGI("sustain lower=%d upper=%d", lower, upper);
        // The SMC holds the battery at the limit and resumes 5% below it, like macOS.
        write_limit(upper >= 10 && upper < 100 ? upper : 100);
    } else if (tag == 1) {  // reducedRateMilliamps: the SMC sets its own charge rate.
        int32_t ma = 0;
        AParcel_readInt32(in, &ma);
        LOGI("reduced rate %d mA requested; charging without limit", ma);
        write_limit(100);
    } else {
        return STATUS_BAD_VALUE;
    }
    return reply_ok(out);
}

static binder_status_t on_transact(AIBinder *b, transaction_code_t code, const AParcel *in, AParcel *out) {
    switch (code) {
    case TX_SET_STRATEGY: return set_strategy(in, out);
    case TX_VERSION: { binder_status_t r = reply_ok(out); return r ? r : AParcel_writeInt32(out, 1); }
    case TX_HASH: { binder_status_t r = reply_ok(out); return r ? r : AParcel_writeString(out, HASH, strlen(HASH)); }
    default: return STATUS_UNKNOWN_TRANSACTION;
    }
}

static void *on_create(void *a) { return a; }
static void on_destroy(void *u) {}

int main(void) {
    // Platform (LLNDK) entry points that the public NDK stubs do not list.
    void (*mark_vintf)(AIBinder *) = (void (*)(AIBinder *))dlsym(RTLD_DEFAULT, "AIBinder_markVintfStability");
    binder_exception_t (*add)(AIBinder *, const char *) =
        (binder_exception_t (*)(AIBinder *, const char *))dlsym(RTLD_DEFAULT, "AServiceManager_addService");
    void (*join)(void) = (void (*)(void))dlsym(RTLD_DEFAULT, "ABinderProcess_joinThreadPool");
    if (!mark_vintf || !add || !join) { LOGE("libbinder_ndk platform symbols missing"); return 1; }

    AIBinder_Class *cls = AIBinder_Class_define(DESC, on_create, on_destroy, on_transact);
    AIBinder *b = AIBinder_new(cls, NULL);
    mark_vintf(b);
    binder_exception_t e = add(b, NAME);
    if (e != EX_NONE) { LOGE("addService failed %d", e); return 1; }
    LOGI("ready");
    join();
    return 1;
}
