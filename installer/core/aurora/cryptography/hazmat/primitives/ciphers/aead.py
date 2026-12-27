# SPDX-License-Identifier: MIT
"""AES-GCM (NIST SP 800-38D), for the one 48-byte wrapped key."""
import hmac
from . import Cipher, algorithms, modes

def _mul(x, y):
    z = 0
    for i in range(127, -1, -1):
        if y >> i & 1:
            z ^= x
        x = x >> 1 ^ (0xE1 << 120 if x & 1 else 0)
    return z

class AESGCM:
    def __init__(self, key):
        self.key = bytes(key)

    def _ctr(self, counter, data):
        return Cipher(algorithms.AES(self.key), modes.CTR(counter)).encryptor().update(data)

    def _tag(self, nonce, sealed, aad):
        h, y = int.from_bytes(self._ctr(bytes(16), bytes(16)), "big"), 0      # E(0)
        pad = lambda b: b + bytes(-len(b) % 16)
        text = pad(aad) + pad(sealed) + (8 * len(aad)).to_bytes(8, "big") + (8 * len(sealed)).to_bytes(8, "big")
        for i in range(0, len(text), 16):
            y = _mul(y ^ int.from_bytes(text[i:i + 16], "big"), h)
        return self._ctr(nonce + b"\0\0\0\1", y.to_bytes(16, "big"))

    def decrypt(self, nonce, data, aad):
        if len(nonce) != 12 or len(data) < 16:
            raise ValueError("invalid AES-GCM input")
        sealed, tag = data[:-16], data[-16:]
        if not hmac.compare_digest(self._tag(nonce, sealed, aad or b""), tag):
            raise ValueError("AES-GCM authentication failed")
        return self._ctr(nonce + b"\0\0\0\2", sealed)
