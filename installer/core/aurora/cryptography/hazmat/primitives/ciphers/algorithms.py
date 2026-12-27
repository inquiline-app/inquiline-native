# SPDX-License-Identifier: MIT
class AES:
    def __init__(self, key):
        if len(key) not in (16, 24, 32):
            raise ValueError("invalid AES key size")
        self.key = bytes(key)
