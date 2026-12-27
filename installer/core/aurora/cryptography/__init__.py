# SPDX-License-Identifier: MIT
"""The few calls Aurora's aea_ro.py makes to the Python package "cryptography", done with what macOS
has, so that the app need not carry that package. Not a general replacement: the only private key
that passes here is the one Apple publishes for its restore images, so nothing has to stay secret,
and everything read with it is checked afterwards against Aurora's list of SHA-256 hashes."""
