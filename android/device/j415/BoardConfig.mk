include device/google/cuttlefish/vsoc_arm64_only/BoardConfig.mk

# Googlebook's system (CL3B, framework matrix 202604) accepts android.hardware.audio.core 1-4.
# Cuttlefish sets audio_hal fcm_version to SYSTEM (the unfrozen version); with no value the
# vendor audio HALs build against the latest frozen one. Cleared here because board config is
# read after all product makefiles.
SOONG_CONFIG_audio_hal_fcm_version :=
