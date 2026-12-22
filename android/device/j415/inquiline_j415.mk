# Inquiline Native: MacBook Air M2 15" (J415). Builds the vendor pieces we ship next to the
# Googlebook system image. Based on the 64-bit-only Cuttlefish phone, whose vendor HALs are the
# ones the Googlebook port already uses.
$(call inherit-product, device/google/cuttlefish/vsoc_arm64_only/phone/aosp_cf.mk)

PRODUCT_NAME := inquiline_j415
PRODUCT_DEVICE := j415
PRODUCT_MODEL := MacBook Air M2 15
