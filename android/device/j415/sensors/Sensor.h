/*
 * Copyright (C) 2019 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#pragma once

#include <android/hardware/sensors/2.1/types.h>

#include <condition_variable>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

using ::android::hardware::sensors::V1_0::OperationMode;
using ::android::hardware::sensors::V1_0::Result;
using ::android::hardware::sensors::V2_1::Event;
using ::android::hardware::sensors::V2_1::SensorInfo;
using ::android::hardware::sensors::V2_1::SensorType;

namespace android {
namespace hardware {
namespace sensors {
namespace V2_1 {
namespace subhal {
namespace implementation {

class ISensorsEventCallback {
  public:
    virtual ~ISensorsEventCallback(){};
    virtual void postEvents(const std::vector<Event>& events, bool wakeup) = 0;
};

class Sensor {
  public:
    Sensor(int32_t sensorHandle, ISensorsEventCallback* callback);
    virtual ~Sensor();

    const SensorInfo& getSensorInfo() const;
    virtual void batch(int64_t samplingPeriodNs);
    virtual void activate(bool enable);
    Result flush();

    void setOperationMode(OperationMode mode);
    bool supportsDataInjection() const;
    Result injectEvent(const Event& event);

  protected:
    void run();
    virtual std::vector<Event> readEvents();
    static void startThread(Sensor* sensor);

    bool isWakeUpSensor();

    bool mIsEnabled;
    int64_t mSamplingPeriodNs;
    int64_t mLastSampleTimeNs;
    SensorInfo mSensorInfo;

    std::atomic_bool mStopThread;
    std::condition_variable mWaitCV;
    std::mutex mRunMutex;
    std::thread mRunThread;

    ISensorsEventCallback* mCallback;

    OperationMode mMode;
};

class OnChangeSensor : public Sensor {
  public:
    OnChangeSensor(int32_t sensorHandle, ISensorsEventCallback* callback);

    virtual void activate(bool enable) override;

  protected:
    virtual std::vector<Event> readEvents() override;

  protected:
    Event mPreviousEvent;
    bool mPreviousEventSet;
};

class ContinuousSensor : public Sensor {
  public:
    ContinuousSensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

class AccelSensor : public ContinuousSensor {
  public:
    AccelSensor(int32_t sensorHandle, ISensorsEventCallback* callback);

  protected:
    std::vector<Event> readEvents() override;
};

class GyroSensor : public ContinuousSensor {
  public:
    GyroSensor(int32_t sensorHandle, ISensorsEventCallback* callback);

  protected:
    std::vector<Event> readEvents() override;
};

class PressureSensor : public ContinuousSensor {
  public:
    PressureSensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

class MagnetometerSensor : public ContinuousSensor {
  public:
    MagnetometerSensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

class AmbientTempSensor : public OnChangeSensor {
  public:
    AmbientTempSensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

class LightSensor : public OnChangeSensor {
  public:
    LightSensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

// Ambient light sensor of Apple silicon Macs: the asahi AOP ALS driver (IIO device named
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

// Accelerometer or gyroscope of Apple silicon laptops: the AOP motion sensor driver (IIO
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

class ProximitySensor : public OnChangeSensor {
  public:
    ProximitySensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

class RelativeHumiditySensor : public OnChangeSensor {
  public:
    RelativeHumiditySensor(int32_t sensorHandle, ISensorsEventCallback* callback);
};

}  // namespace implementation
}  // namespace subhal
}  // namespace V2_1
}  // namespace sensors
}  // namespace hardware
}  // namespace android
