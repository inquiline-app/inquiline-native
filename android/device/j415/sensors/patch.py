# Turns AOSP's sample sub-HAL into the MacBook one: adds MacLightSensor (asahi AOP ambient
# light sensor via IIO sysfs), MacMotionSensor (accelerometer, gyroscope via the IIO buffer) and a sub-HAL that lists only the sensors this Mac has.
import sys,re
d=sys.argv[1]
def rep(f,old,new,count=1):
    p=d+'/'+f; s=open(p).read(); assert s.count(old)==count,(f,old[:40]); open(p,'w').write(s.replace(old,new))
rep('Sensor.h','''class ProximitySensor : public OnChangeSensor {''','''// Ambient light sensor of Apple silicon Macs: the asahi AOP ALS driver (IIO device named
// "aop-sensors-als"), read from sysfs in_illuminance_input (lux).
class MacLightSensor : public OnChangeSensor {
  public:
    MacLightSensor(int32_t sensorHandle, ISensorsEventCallback* callback);
    static bool present();

  protected:
    std::vector<Event> readEvents() override;

  private:
    static std::string findInput();
    std::string mPath;
};

class ProximitySensor : public OnChangeSensor {''')
rep('Sensor.h','#include <thread>\n','#include <string>\n#include <thread>\n')
rep('Sensor.cpp','#include <cmath>\n','''#include <cmath>
#include <dirent.h>
#include <fstream>
#include <log/log.h>
''')
rep('Sensor.cpp','''ProximitySensor::ProximitySensor(int32_t sensorHandle, ISensorsEventCallback* callback)''','''std::string MacLightSensor::findInput() {
    static const char* kIio = "/sys/bus/iio/devices";
    DIR* dir = opendir(kIio);
    if (dir == nullptr) return "";
    std::string found;
    while (struct dirent* e = readdir(dir)) {
        std::string dev = std::string(kIio) + "/" + e->d_name;
        std::ifstream nameFile(dev + "/name");
        std::string name;
        if (nameFile >> name && name == "aop-sensors-als") {
            found = dev + "/in_illuminance_input";
            break;
        }
    }
    closedir(dir);
    return found;
}

bool MacLightSensor::present() {
    return !findInput().empty();
}

MacLightSensor::MacLightSensor(int32_t sensorHandle, ISensorsEventCallback* callback)
    : OnChangeSensor(sensorHandle, callback), mPath(findInput()) {
    mSensorInfo.name = "Ambient Light Sensor";
    mSensorInfo.vendor = "Apple (asahi AOP)";
    mSensorInfo.type = SensorType::LIGHT;
    mSensorInfo.typeAsString = SENSOR_STRING_TYPE_LIGHT;
    mSensorInfo.maxRange = 65535.0f;
    mSensorInfo.resolution = 1.0f;
    mSensorInfo.power = 0.001f;         // mA
    mSensorInfo.minDelay = 100 * 1000;  // microseconds
    ALOGI("ambient light sensor: %s", mPath.c_str());
}

std::vector<Event> MacLightSensor::readEvents() {
    std::vector<Event> events;
    std::ifstream in(mPath);
    float lux;
    if (!(in >> lux)) return events;
    Event event;
    event.sensorHandle = mSensorInfo.sensorHandle;
    event.sensorType = mSensorInfo.type;
    event.timestamp = ::android::elapsedRealtimeNano();
    event.u.vec3.x = 0;
    event.u.vec3.y = 0;
    event.u.vec3.z = 0;
    event.u.vec3.status = SensorStatus::ACCURACY_HIGH;
    event.u.scalar = lux;
    // On-change: report only a new value.
    if (!mPreviousEventSet || mPreviousEvent.u.scalar != lux) {
        mPreviousEvent = event;
        mPreviousEventSet = true;
        events.push_back(event);
    }
    return events;
}

ProximitySensor::ProximitySensor(int32_t sensorHandle, ISensorsEventCallback* callback)''')
rep('SensorsSubHal.h','''template <class SubHalVersion>
class AllSensorsSubHal : public SubHalVersion {''','''// The sensors this Mac has.
template <class SubHalVersion>
class MacBookSensorsSubHal : public SubHalVersion {
  public:
    MacBookSensorsSubHal() {
        if (MacLightSensor::present()) ISensorsSubHalBase::AddSensor<MacLightSensor>();
    }
};

template <class SubHalVersion>
class AllSensorsSubHal : public SubHalVersion {''')
rep('SensorsSubHal.cpp','''        uint32_t* version) {
#if defined SUPPORT_CONTINUOUS_SENSORS && defined SUPPORT_ON_CHANGE_SENSORS
    static ::android::hardware::sensors::V2_1::subhal::implementation::AllSensorsSubHal<
            ::android::hardware::sensors::V2_1::subhal::implementation::SensorsSubHalV2_1>
            subHal;''','''        uint32_t* version) {
#if defined MACBOOK_SENSORS
    static ::android::hardware::sensors::V2_1::subhal::implementation::MacBookSensorsSubHal<
            ::android::hardware::sensors::V2_1::subhal::implementation::SensorsSubHalV2_1>
            subHal;
#elif defined SUPPORT_CONTINUOUS_SENSORS && defined SUPPORT_ON_CHANGE_SENSORS
    static ::android::hardware::sensors::V2_1::subhal::implementation::AllSensorsSubHal<
            ::android::hardware::sensors::V2_1::subhal::implementation::SensorsSubHalV2_1>
            subHal;''')
# MacMotionSensor: accelerometer and gyroscope of Apple silicon laptops.
rep('Sensor.h','''class ProximitySensor : public OnChangeSensor {''','''// Accelerometer or gyroscope of Apple silicon laptops: the AOP motion sensor driver (IIO
// devices "aop-sensors-accel" and "aop-sensors-gyro"), read from the IIO buffer. The sensor
// itself runs only while Android uses it.
class MacMotionSensor : public Sensor {
  public:
    MacMotionSensor(int32_t sensorHandle, ISensorsEventCallback* callback, bool gyro);
    ~MacMotionSensor() override;
    static bool present(bool gyro);
    void batch(int64_t samplingPeriodNs) override;
    void activate(bool enable) override;

  protected:
    std::vector<Event> readEvents() override;

  private:
    void startLocked();
    void stopLocked();
    void updateLidAngle();

    const bool mGyro;
    std::string mSysfs;   // /sys/bus/iio/devices/iio:deviceN
    std::string mLid;     // the lid angle sensor's in_angl_raw
    std::mutex mDeviceMutex;
    int mFd = -1;
    bool mActive = false;
    int64_t mPeriodNs = 20000000;
    int64_t mLidReadNs = 0;
    float mLidSin = 0, mLidCos = 1;
    int mEmptyReads = 0;
};

class MacAccelerometer : public MacMotionSensor {
  public:
    MacAccelerometer(int32_t handle, ISensorsEventCallback* cb) : MacMotionSensor(handle, cb, false) {}
};

class MacGyroscope : public MacMotionSensor {
  public:
    MacGyroscope(int32_t handle, ISensorsEventCallback* cb) : MacMotionSensor(handle, cb, true) {}
};

class ProximitySensor : public OnChangeSensor {''')
rep('Sensor.cpp','#include <dirent.h>\n','#include <dirent.h>\n#include <errno.h>\n#include <fcntl.h>\n#include <string.h>\n#include <unistd.h>\n')
rep('Sensor.h','    void batch(int64_t samplingPeriodNs);','    virtual void batch(int64_t samplingPeriodNs);')
# One lookup for all of the Mac's IIO sensors.
rep('Sensor.cpp','''std::string MacLightSensor::findInput() {
    static const char* kIio = "/sys/bus/iio/devices";
    DIR* dir = opendir(kIio);
    if (dir == nullptr) return "";
    std::string found;
    while (struct dirent* e = readdir(dir)) {
        std::string dev = std::string(kIio) + "/" + e->d_name;
        std::ifstream nameFile(dev + "/name");
        std::string name;
        if (nameFile >> name && name == "aop-sensors-als") {
            found = dev + "/in_illuminance_input";
            break;
        }
    }
    closedir(dir);
    return found;
}
''','''// The sysfs directory of the IIO device with this name, or "".
static std::string findIio(const std::string& wanted) {
    static const char* kIio = "/sys/bus/iio/devices";
    DIR* dir = opendir(kIio);
    if (dir == nullptr) return "";
    std::string found;
    while (struct dirent* e = readdir(dir)) {
        std::string dev = std::string(kIio) + "/" + e->d_name;
        std::ifstream nameFile(dev + "/name");
        std::string name;
        if (nameFile >> name && name == wanted) {
            found = dev;
            break;
        }
    }
    closedir(dir);
    return found;
}

std::string MacLightSensor::findInput() {
    std::string dev = findIio("aop-sensors-als");
    return dev.empty() ? dev : dev + "/in_illuminance_input";
}

namespace {

constexpr float kGravity = 9.80665f;
constexpr float kRawToG = 1.0f / 65536;
constexpr float kRawToRad = static_cast<float>(M_PI / 180 / 65536);
constexpr int kRatesHz[] = {50, 100, 200, 400};
constexpr int64_t kSecondNs = 1000000000;
constexpr int64_t kLidPeriodNs = 200000000;

// One sample of the IIO buffer (x, y, z and timestamp enabled).
struct Scan {
    int32_t axis[3];
    uint32_t pad;
    int64_t timestamp;  // CLOCK_BOOTTIME
};

bool writeFile(const std::string& path, const std::string& value) {
    int fd = open(path.c_str(), O_WRONLY | O_CLOEXEC);
    bool ok = fd >= 0 && write(fd, value.data(), value.size()) == static_cast<ssize_t>(value.size());
    if (!ok) ALOGE("%s = %s: %s", path.c_str(), value.c_str(), strerror(errno));
    if (fd >= 0) close(fd);
    return ok;
}

}  // namespace

bool MacMotionSensor::present(bool gyro) {
    return !findIio(gyro ? "aop-sensors-gyro" : "aop-sensors-accel").empty();
}

MacMotionSensor::MacMotionSensor(int32_t sensorHandle, ISensorsEventCallback* callback, bool gyro)
    : Sensor(sensorHandle, callback),
      mGyro(gyro),
      mSysfs(findIio(gyro ? "aop-sensors-gyro" : "aop-sensors-accel")) {
    std::string lid = findIio("aop-sensors-las");
    if (!lid.empty()) mLid = lid + "/in_angl_raw";
    mSensorInfo.vendor = "Apple (asahi AOP)";
    mSensorInfo.flags = static_cast<uint32_t>(SensorFlagBits::CONTINUOUS_MODE);
    mSensorInfo.power = 0.5f;           // mA
    mSensorInfo.minDelay = 2500;        // microseconds: 400 Hz
    mSensorInfo.maxDelay = 20 * 1000;   // 50 Hz
    if (gyro) {
        mSensorInfo.name = "Gyroscope";
        mSensorInfo.type = SensorType::GYROSCOPE;
        mSensorInfo.typeAsString = SENSOR_STRING_TYPE_GYROSCOPE;
        mSensorInfo.maxRange = 2000 * static_cast<float>(M_PI / 180);
        mSensorInfo.resolution = 2000 * static_cast<float>(M_PI / 180) / 32768;
    } else {
        mSensorInfo.name = "Accelerometer";
        mSensorInfo.type = SensorType::ACCELEROMETER;
        mSensorInfo.typeAsString = SENSOR_STRING_TYPE_ACCELEROMETER;
        mSensorInfo.maxRange = 8 * kGravity;
        mSensorInfo.resolution = 8 * kGravity / 32768;
    }
    ALOGI("%s: %s", mSensorInfo.name.c_str(), mSysfs.c_str());
}

MacMotionSensor::~MacMotionSensor() {
    std::lock_guard<std::mutex> lock(mDeviceMutex);
    stopLocked();
}

void MacMotionSensor::startLocked() {
    if (mFd >= 0) return;
    // The slowest rate that still delivers what was asked for.
    int rate = kRatesHz[std::size(kRatesHz) - 1];
    for (int hz : kRatesHz) {
        if (kSecondNs / hz <= mPeriodNs) {
            rate = hz;
            break;
        }
    }
    const std::string kind = mGyro ? "in_anglvel" : "in_accel";
    const std::string scan = mSysfs + "/scan_elements/";
    if (!writeFile(mSysfs + "/sampling_frequency", std::to_string(rate)) ||
        !writeFile(scan + kind + "_x_en", "1") || !writeFile(scan + kind + "_y_en", "1") ||
        !writeFile(scan + kind + "_z_en", "1") || !writeFile(scan + "in_timestamp_en", "1")) {
        return;
    }
    const std::string dev = "/dev/" + mSysfs.substr(mSysfs.rfind('/') + 1);
    int fd = open(dev.c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        ALOGE("%s: %s", dev.c_str(), strerror(errno));
        return;
    }
    if (!writeFile(mSysfs + "/buffer/enable", "1")) {
        close(fd);
        return;
    }
    mFd = fd;
}

void MacMotionSensor::stopLocked() {
    if (mFd < 0) return;
    writeFile(mSysfs + "/buffer/enable", "0");
    close(mFd);
    mFd = -1;
}

void MacMotionSensor::batch(int64_t samplingPeriodNs) {
    {
        std::lock_guard<std::mutex> lock(mDeviceMutex);
        int64_t period = std::clamp(samplingPeriodNs,
                                    static_cast<int64_t>(mSensorInfo.minDelay) * 1000,
                                    static_cast<int64_t>(mSensorInfo.maxDelay) * 1000);
        if (period != mPeriodNs) {
            mPeriodNs = period;
            if (mActive) {
                stopLocked();
                startLocked();
            }
        }
    }
    Sensor::batch(samplingPeriodNs);
}

void MacMotionSensor::activate(bool enable) {
    {
        std::lock_guard<std::mutex> lock(mDeviceMutex);
        mActive = enable;
        if (enable) {
            startLocked();
        } else {
            stopLocked();
        }
    }
    Sensor::activate(enable);
}

// The sensor sits in the base, Android's axes belong to the screen: turn by the lid angle.
void MacMotionSensor::updateLidAngle() {
    int64_t now = ::android::elapsedRealtimeNano();
    if (mLidReadNs != 0 && now - mLidReadNs < kLidPeriodNs) return;
    mLidReadNs = now;
    std::ifstream in(mLid);
    float degrees;
    // The driver reports 0 until the angle changes for the first time.
    if (!(in >> degrees) || degrees < 1) degrees = 110;
    float turn = (180 - degrees) * static_cast<float>(M_PI / 180);
    mLidSin = std::sin(turn);
    mLidCos = std::cos(turn);
}

std::vector<Event> MacMotionSensor::readEvents() {
    std::vector<Event> events;
    std::lock_guard<std::mutex> lock(mDeviceMutex);
    if (mFd < 0) return events;
    updateLidAngle();
    Scan scans[16];
    ssize_t n;
    while ((n = read(mFd, scans, sizeof(scans))) > 0) {
        for (size_t i = 0; i < n / sizeof(Scan); i++) {
            const Scan& s = scans[i];
            const float scale = mGyro ? kRawToRad : kRawToG * kGravity;
            // Axes of the base: x right, y to the hinge, z up. Apple counts gravity the
            // other way round.
            const float sign = mGyro ? 1 : -1;
            const float x = sign * s.axis[0] * scale;
            const float y = sign * s.axis[1] * scale;
            const float z = sign * s.axis[2] * scale;
            Event event;
            event.sensorHandle = mSensorInfo.sensorHandle;
            event.sensorType = mSensorInfo.type;
            event.timestamp = s.timestamp;
            event.u.vec3.x = x;
            event.u.vec3.y = mLidCos * y + mLidSin * z;
            event.u.vec3.z = -mLidSin * y + mLidCos * z;
            event.u.vec3.status = SensorStatus::ACCURACY_HIGH;
            events.push_back(event);
        }
    }
    if (events.empty()) {
        if (++mEmptyReads == 50) {
            std::string raw = mSysfs + (mGyro ? "/in_anglvel_" : "/in_accel_");
            long reports = -1, length = -1, code = -1;
            std::ifstream(raw + "x_raw") >> reports;
            std::ifstream(raw + "y_raw") >> length;
            std::ifstream(raw + "z_raw") >> code;
            ALOGE("%s: no samples: %ld reports, length %ld, code %lx, %s",
                  mSensorInfo.name.c_str(), reports, length, code & 0xffffffff, strerror(errno));
        }
    } else {
        mEmptyReads = 0;
    }
    return events;
}
''')
rep('SensorsSubHal.h','''ISensorsSubHalBase::AddSensor<MacLightSensor>();
''','''ISensorsSubHalBase::AddSensor<MacLightSensor>();
        if (MacMotionSensor::present(false)) ISensorsSubHalBase::AddSensor<MacAccelerometer>();
        if (MacMotionSensor::present(true)) ISensorsSubHalBase::AddSensor<MacGyroscope>();
''')
print('patched')
