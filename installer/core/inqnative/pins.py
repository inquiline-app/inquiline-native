# SPDX-License-Identifier: MIT
"""Pinned upstream inputs. The user's Mac downloads these from Google; we never redistribute them."""
GOOGLEBOOK = {
    "url": "https://dl.google.com/device/recovery/mica-user/17068098/recovery.zip",
    "zip_size": 7810682625,
    "zip_sha256": "e3b338ead58d73eacd88ae115227815baf03c7f20e555e8685d03e6d6878d57a",
    "raw_name": "android-desktop_signed_recovery_image.bin",
    "raw_size": 19230966272,
    "raw_sha256": "c90a68adb4444de4aa0a12da1a9cc400680abeca151a29d1c477d5f9cd8fd0fc",
    # Google's vendor_a inside super. Ours goes next to it, never over it, so updates can rebuild
    # ours without a new download (vendor.py).
    "stock_vendor": {"offset": 5472518144, "extent": 502714368, "size": 493211648,
                     "sha256": "0946aba6cd8a92f7d718c88a9f4fda48697d469c19a5dbb1a8c5353fe3bcf9e0"},
    # What Android checks its system against; also tells which version is on the disk (upgrade.py).
    "vbmeta": {"size": 7680, "sha256": "90db0c9d3accf2e4b23416c3430299345f18d18c5884adce604cd487267922fb"},
    "terms_url": "https://policies.google.com/terms",
}
