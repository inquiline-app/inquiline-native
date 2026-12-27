# SPDX-License-Identifier: MIT
"""Pinned upstream inputs. The user's Mac downloads these from Google; we never redistribute them."""
GOOGLEBOOK = {
    "url": "https://dl.google.com/device/recovery/mica-user/16471258/recovery.zip",
    "zip_size": 7601764157,
    "zip_sha256": "cb68dd6dbd73e568cfeecca0cbd4ceb23338640814dc3ee52aba5507e5a645d7",
    "raw_name": "android-desktop_signed_recovery_image.bin",
    "raw_size": 19230966272,
    "raw_sha256": "b0fd614ffe1a088fa3451a4b81c55a73f83e246286184a46ca306250db9af1f1",
    # Google's vendor_a inside super. Ours goes next to it, never over it, so updates can rebuild
    # ours without a new download (vendor.py).
    "stock_vendor": {"offset": 5471469568, "extent": 385949696, "size": 378634240,
                     "sha256": "2b74b3ca2506e784da366d4a29cd71212205046c98b88c2d3705ee77f4abcfd0"},
    "terms_url": "https://policies.google.com/terms",
}
