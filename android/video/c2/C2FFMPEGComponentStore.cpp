/*
 * Copyright (C) 2022 Michael Goffioul <michael.goffioul@gmail.com>
 * Copyright (C) 2025 KonstaKANG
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

#define LOG_TAG "C2FFMPEGComponentStore"

#include "C2FFMPEGCommon.h"
#include "C2FFMPEGDrivers.h"
#include "C2FFMPEGVideoDecodeComponent.h"
#include "C2FFMPEGVideoDecodeInterface.h"

#include <v4l2_codec2/components/EncodeInterface.h>
#include <v4l2_codec2/v4l2/V4L2ComponentCommon.h>
#include <v4l2_codec2/v4l2/V4L2Device.h>
#include <v4l2_codec2/v4l2/V4L2EncodeComponent.h>

#include "C2FFMPEGComponentStore.h"

namespace android {

static const C2FFMPEGComponentInfo kFFMPEGVideoComponents[] = {
    { "c2.v4l2.av1.decoder"  , MEDIA_MIMETYPE_VIDEO_AV1  , AV_CODEC_ID_AV1  },
    { "c2.v4l2.avc.decoder"  , MEDIA_MIMETYPE_VIDEO_AVC  , AV_CODEC_ID_H264 },
    { "c2.v4l2.hevc.decoder" , MEDIA_MIMETYPE_VIDEO_HEVC , AV_CODEC_ID_HEVC },
    { "c2.v4l2.vp9.decoder"  , MEDIA_MIMETYPE_VIDEO_VP9  , AV_CODEC_ID_VP9  },
};

static const size_t kNumVideoComponents =
    (sizeof(kFFMPEGVideoComponents) / sizeof(kFFMPEGVideoComponents[0]));

// In front of Android's own software decoders, which are at 0x200.
static constexpr uint32_t kRank = 0x100;

C2FFMPEGComponentStore::C2FFMPEGComponentStore()
    : mReflectorHelper(std::make_shared<C2ReflectorHelper>()),
      mInterface(mReflectorHelper) {
}

C2FFMPEGComponentStore::~C2FFMPEGComponentStore() = default;

C2String C2FFMPEGComponentStore::getName() const {
    return "ffmpeg";
}

c2_status_t C2FFMPEGComponentStore::createComponent(
        C2String name,
        std::shared_ptr<C2Component>* const component) {
    ALOGD("createComponent: %s", name.c_str());
    if (name == V4L2ComponentName::kH264Encoder) {
        auto interface_ = std::make_shared<EncodeInterface>(
                name, mReflectorHelper, V4L2Device::queryEncodingCapabilities(VideoCodec::H264));
        if (interface_->status() != C2_OK) return interface_->status();
        *component = V4L2EncodeComponent::create(name, 0, std::move(interface_),
                                                 std::default_delete<C2Component>());
        return *component ? C2_OK : C2_NO_MEMORY;
    }
    for (int i = 0; i < kNumVideoComponents; i++) {
        auto info = &kFFMPEGVideoComponents[i];
        if (name == info->name) {
            component->reset();
            *component = std::shared_ptr<C2Component>(
                    new C2FFMPEGVideoDecodeComponent(
                            info, std::make_shared<C2FFMPEGVideoDecodeInterface>(info, mReflectorHelper)));
            return C2_OK;
        }
    }
    return C2_NOT_FOUND;
}

c2_status_t C2FFMPEGComponentStore::createInterface(
        C2String name,
        std::shared_ptr<C2ComponentInterface>* const interface) {
    ALOGD("createInterface: %s", name.c_str());
    if (name == V4L2ComponentName::kH264Encoder) {
        auto interface_ = std::make_shared<EncodeInterface>(
                name, mReflectorHelper, V4L2Device::queryEncodingCapabilities(VideoCodec::H264));
        if (interface_->status() != C2_OK) return interface_->status();
        *interface = std::make_shared<SimpleInterface<EncodeInterface>>(
                name.c_str(), 0, std::move(interface_));
        return C2_OK;
    }
    for (int i = 0; i < kNumVideoComponents; i++) {
        auto info = &kFFMPEGVideoComponents[i];
        if (name == info->name) {
            interface->reset();
            *interface = std::shared_ptr<C2ComponentInterface>(
                    new SimpleInterface<C2FFMPEGVideoDecodeInterface>(
                            info->name, 0, std::make_shared<C2FFMPEGVideoDecodeInterface>(info, mReflectorHelper)));
            return C2_OK;
        }
    }
    ALOGE("createInterface: unknown component = %s", name.c_str());
    return C2_NOT_FOUND;
}

std::vector<std::shared_ptr<const C2Component::Traits>>
        C2FFMPEGComponentStore::listComponents() {
    std::vector<std::shared_ptr<const C2Component::Traits>> ret;
    for (const auto& info : kFFMPEGVideoComponents) {
        if (!driverDecodes(info.codecID)) continue;
        auto traits = std::make_shared<C2Component::Traits>();
        traits->name = info.name;
        traits->domain = C2Component::DOMAIN_VIDEO;
        traits->kind = C2Component::KIND_DECODER;
        traits->mediaType = info.mediaType;
        traits->rank = kRank;
        ret.push_back(traits);
        ALOGI("listComponents: %s", info.name);
    }
    if (driverEncodesAvc()) {
        auto traits = std::make_shared<C2Component::Traits>();
        traits->name = V4L2ComponentName::kH264Encoder;
        traits->domain = C2Component::DOMAIN_VIDEO;
        traits->kind = C2Component::KIND_ENCODER;
        traits->mediaType = MEDIA_MIMETYPE_VIDEO_AVC;
        traits->rank = kRank;
        ret.push_back(traits);
        ALOGI("listComponents: %s", traits->name.c_str());
    }
    return ret;
}

c2_status_t C2FFMPEGComponentStore::copyBuffer(
        std::shared_ptr<C2GraphicBuffer> /* src */,
        std::shared_ptr<C2GraphicBuffer> /* dst */) {
    return C2_OMITTED;
}

c2_status_t C2FFMPEGComponentStore::query_sm(
        const std::vector<C2Param*>& stackParams,
        const std::vector<C2Param::Index>& heapParamIndices,
        std::vector<std::unique_ptr<C2Param>>* const heapParams) const {
    return mInterface.query(stackParams, heapParamIndices, C2_MAY_BLOCK, heapParams);
}

c2_status_t C2FFMPEGComponentStore::config_sm(
        const std::vector<C2Param*>& params,
        std::vector<std::unique_ptr<C2SettingResult>>* const failures) {
    return mInterface.config(params, C2_MAY_BLOCK, failures);
}

std::shared_ptr<C2ParamReflector> C2FFMPEGComponentStore::getParamReflector() const {
    return mReflectorHelper;
}

c2_status_t C2FFMPEGComponentStore::querySupportedParams_nb(
        std::vector<std::shared_ptr<C2ParamDescriptor>>* const params) const {
    return mInterface.querySupportedParams(params);
}

c2_status_t C2FFMPEGComponentStore::querySupportedValues_sm(
        std::vector<C2FieldSupportedValuesQuery>& fields) const {
    return mInterface.querySupportedValues(fields, C2_MAY_BLOCK);
}

} // namespace android
