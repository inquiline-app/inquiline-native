# SPDX-License-Identifier: MIT
class CTR:
    def __init__(self, nonce):
        self.nonce = bytes(nonce)
