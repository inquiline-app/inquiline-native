/*
 * Copyright (C) 2026 Inquiline. Apache License 2.0.
 *
 * Link layer statistics for the Mac's Broadcom Wi-Fi (Linux brcmfmac).
 *
 * The vendor image's Wi-Fi library is Qualcomm's: it asks the driver for these numbers with
 * Qualcomm's own vendor commands, which only Qualcomm's driver knows. The Mac's driver reports
 * the same numbers the standard Linux way, as nl80211 station info (what "iw station dump"
 * shows). This library is put in front of Qualcomm's: it answers the link statistics calls
 * itself and leaves every other function as it was. It is installed as libwifi-hal.so; the
 * image's own copy of that file is the same Qualcomm code (libwifi-hal-qcom.so) plus AOSP's
 * DriverTool, which is at the end of this file.
 *
 * Built by wifi.sh with the NDK.
 */
#define LOG_TAG "WifiHalMac"
#include <dlfcn.h>
#include <errno.h>
#include <linux/genetlink.h>
#include <linux/netlink.h>
#include <linux/nl80211.h>
#include <net/if.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include <functional>
#include <vector>

#include <hardware_legacy/wifi_hal.h>
#pragma GCC visibility push(default)
#include <wifi_hal/driver_tool.h>
#pragma GCC visibility pop
#include <android/log.h>

#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)

namespace {

wifi_hal_fn gVendor; /* Qualcomm's functions */

/* Calls f(type, data, length) for each attribute. */
template <typename F>
void forEachAttr(const char* p, size_t len, F f) {
    while (len >= NLA_HDRLEN) {
        nlattr a;
        memcpy(&a, p, sizeof(a));
        if (a.nla_len < NLA_HDRLEN || a.nla_len > len) return;
        f(a.nla_type & NLA_TYPE_MASK, p + NLA_HDRLEN, size_t(a.nla_len - NLA_HDRLEN));
        size_t step = NLA_ALIGN(a.nla_len);
        if (step >= len) return;
        p += step;
        len -= step;
    }
}

template <typename T>
T value(const char* data, size_t len) {
    T v = 0;
    memcpy(&v, data, len < sizeof(v) ? len : sizeof(v));
    return v;
}

class GenlSocket {
  public:
    GenlSocket()
        : mFd(socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_GENERIC)),
          mError(mFd < 0 ? errno : 0) {}
    ~GenlSocket() {
        if (mFd >= 0) close(mFd);
    }

    /*
     * Sends one request with one attribute, and calls f(attributes, length) for each answer.
     * The kernel always ends with an acknowledgement, an error or the end of the list.
     * Returns 0 or a negative errno.
     */
    int request(uint16_t family, uint8_t cmd, uint16_t flags, uint16_t attr, const void* data,
                uint16_t len, const std::function<void(const char*, size_t)>& f) {
        if (mFd < 0) return -mError;
        alignas(NLMSG_ALIGNTO) char buf[128] = {};
        auto* h = reinterpret_cast<nlmsghdr*>(buf);
        auto* g = reinterpret_cast<genlmsghdr*>(NLMSG_DATA(h));
        auto* a = reinterpret_cast<nlattr*>(reinterpret_cast<char*>(g) + GENL_HDRLEN);
        size_t total = NLMSG_HDRLEN + GENL_HDRLEN + NLA_ALIGN(NLA_HDRLEN + len);
        if (total > sizeof(buf)) return -EINVAL;
        g->cmd = cmd;
        g->version = 1;
        a->nla_type = attr;
        a->nla_len = NLA_HDRLEN + len;
        memcpy(reinterpret_cast<char*>(a) + NLA_HDRLEN, data, len);
        h->nlmsg_len = total;
        h->nlmsg_type = family;
        h->nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK | flags;
        h->nlmsg_seq = ++mSeq;
        sockaddr_nl kernel = {};
        kernel.nl_family = AF_NETLINK;
        if (TEMP_FAILURE_RETRY(sendto(mFd, buf, total, 0, reinterpret_cast<sockaddr*>(&kernel),
                                      sizeof(kernel))) < 0)
            return -errno;

        std::vector<char> in(32768);
        for (;;) {
            ssize_t n = TEMP_FAILURE_RETRY(recv(mFd, in.data(), in.size(), 0));
            if (n < 0) return -errno;
            size_t left = n;
            for (auto* m = reinterpret_cast<nlmsghdr*>(in.data()); NLMSG_OK(m, left);
                 m = NLMSG_NEXT(m, left)) {
                if (m->nlmsg_seq != mSeq) continue;
                if (m->nlmsg_type == NLMSG_DONE || m->nlmsg_type == NLMSG_ERROR) {
                    return m->nlmsg_len >= NLMSG_LENGTH(sizeof(int))
                                   ? *reinterpret_cast<int*>(NLMSG_DATA(m))
                                   : 0;
                }
                if (m->nlmsg_len < NLMSG_LENGTH(GENL_HDRLEN)) continue;
                f(reinterpret_cast<char*>(NLMSG_DATA(m)) + GENL_HDRLEN,
                  m->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN));
            }
        }
    }

  private:
    int mFd;
    int mError;
    uint32_t mSeq = 0;
};

struct Station {
    bool found = false;
    uint8_t mac[6] = {};
    uint32_t rxPackets = 0, txPackets = 0, txRetries = 0, txFailed = 0;
    int8_t signal = 0;
};

/* The first station of the interface: for a client, the access point. */
int readStation(const char* ifname, Station* st) {
    uint32_t index = if_nametoindex(ifname);
    if (!index) return -errno;

    GenlSocket sock;
    uint16_t family = 0;
    int r = sock.request(GENL_ID_CTRL, CTRL_CMD_GETFAMILY, 0, CTRL_ATTR_FAMILY_NAME,
                         NL80211_GENL_NAME, sizeof(NL80211_GENL_NAME),
                         [&](const char* p, size_t n) {
                             forEachAttr(p, n, [&](int type, const char* d, size_t len) {
                                 if (type == CTRL_ATTR_FAMILY_ID) family = value<uint16_t>(d, len);
                             });
                         });
    if (r < 0) return r;
    if (!family) return -ENOENT;

    return sock.request(
            family, NL80211_CMD_GET_STATION, NLM_F_DUMP, NL80211_ATTR_IFINDEX, &index,
            sizeof(index), [&](const char* p, size_t n) {
                if (st->found) return;
                forEachAttr(p, n, [&](int type, const char* d, size_t len) {
                    if (type == NL80211_ATTR_MAC && len == sizeof(st->mac)) {
                        memcpy(st->mac, d, len);
                    } else if (type == NL80211_ATTR_STA_INFO) {
                        st->found = true;
                        forEachAttr(d, len, [&](int t, const char* v, size_t l) {
                            switch (t) {
                                case NL80211_STA_INFO_RX_PACKETS:
                                    st->rxPackets = value<uint32_t>(v, l);
                                    break;
                                case NL80211_STA_INFO_TX_PACKETS:
                                    st->txPackets = value<uint32_t>(v, l);
                                    break;
                                case NL80211_STA_INFO_TX_RETRIES:
                                    st->txRetries = value<uint32_t>(v, l);
                                    break;
                                case NL80211_STA_INFO_TX_FAILED:
                                    st->txFailed = value<uint32_t>(v, l);
                                    break;
                                case NL80211_STA_INFO_SIGNAL:
                                    st->signal = value<int8_t>(v, l);
                                    break;
                            }
                        });
                    }
                });
            });
}

wifi_error getLinkStats(wifi_request_id id, wifi_interface_handle iface,
                        wifi_stats_result_handler handler) {
    char name[IFNAMSIZ] = {};
    wifi_error e = gVendor.wifi_get_iface_name(iface, name, sizeof(name));
    if (e != WIFI_SUCCESS) return e;

    Station st;
    int r = readStation(name, &st);
    if (r < 0) {
        ALOGE("station info of %s: %s", name, strerror(-r));
        return WIFI_ERROR_UNKNOWN;
    }
    if (!st.found) return WIFI_ERROR_NOT_AVAILABLE; /* not connected */

    /* The driver counts all traffic together: report it as best effort, as AOSP's own nl80211
     * library (device/generic/goldfish/wifi) does. */
    wifi_iface_stat stat = {};
    stat.iface = iface;
    memcpy(stat.info.bssid, st.mac, sizeof(st.mac));
    stat.info.time_slicing_duty_cycle_percent = 100;
    stat.rssi_mgmt = stat.rssi_data = st.signal;
    for (int i = 0; i < WIFI_AC_MAX; i++) stat.ac[i].ac = wifi_traffic_ac(i);
    stat.ac[WIFI_AC_BE].tx_mpdu = st.txPackets;
    stat.ac[WIFI_AC_BE].rx_mpdu = st.rxPackets;
    stat.ac[WIFI_AC_BE].retries = st.txRetries;
    stat.ac[WIFI_AC_BE].mpdu_lost = st.txFailed;

    /* One radio; the driver does not report how long it was on. */
    wifi_radio_stat radio = {};
    handler.on_link_stats_results(id, &stat, 1, &radio);
    return WIFI_SUCCESS;
}

/* The driver always counts. */
wifi_error setLinkStats(wifi_interface_handle, wifi_link_layer_params) {
    return WIFI_SUCCESS;
}

wifi_error getSupportedFeatureSet(wifi_interface_handle iface, feature_set* set) {
    wifi_error e = gVendor.wifi_get_supported_feature_set(iface, set);
    if (e == WIFI_SUCCESS) *set |= WIFI_FEATURE_LINK_LAYER_STATS;
    return e;
}

}  // namespace

__attribute__((visibility("default"))) wifi_error init_wifi_vendor_hal_func_table(wifi_hal_fn* fn) {
    if (!fn) return WIFI_ERROR_UNKNOWN;
    void* lib = dlopen("libwifi-hal-qcom.so", RTLD_NOW | RTLD_LOCAL);
    auto init = lib ? reinterpret_cast<decltype(&init_wifi_vendor_hal_func_table)>(
                              dlsym(lib, "init_wifi_vendor_hal_func_table"))
                    : nullptr;
    if (!init) {
        ALOGE("libwifi-hal-qcom.so: %s", dlerror());
        return WIFI_ERROR_UNKNOWN;
    }
    wifi_error e = init(fn);
    if (e != WIFI_SUCCESS) return e;
    gVendor = *fn;
    fn->wifi_get_link_stats = getLinkStats;
    fn->wifi_set_link_stats = setLinkStats;
    fn->wifi_get_supported_feature_set = getSupportedFeatureSet;
    return WIFI_SUCCESS;
}

/*
 * AOSP's DriverTool loads and unloads the Wi-Fi driver module and switches its firmware file. The
 * Mac's driver is part of the kernel and picks its firmware itself: nothing to do, which is also
 * what AOSP's code comes down to when no module or firmware path is set.
 */
namespace android {
namespace wifi_hal {
const int DriverTool::kFirmwareModeSta = 0; /* WIFI_GET_FW_PATH_STA, _AP and _P2P */
const int DriverTool::kFirmwareModeAp = 1;
const int DriverTool::kFirmwareModeP2p = 2;
static bool gLoaded;
bool DriverTool::LoadDriver() { return gLoaded = true; }
bool DriverTool::UnloadDriver() { gLoaded = false; return true; }
bool DriverTool::IsDriverLoaded() { return gLoaded; }
bool DriverTool::IsFirmwareModeChangeNeeded(int) { return false; }
bool DriverTool::ChangeFirmwareMode(int) { return true; }
}  // namespace wifi_hal
}  // namespace android
