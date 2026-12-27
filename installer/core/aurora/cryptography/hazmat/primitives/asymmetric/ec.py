# SPDX-License-Identifier: MIT
"""ECDH on P-256 (SEC 1). Plain arithmetic, not constant time: see the package's note."""
P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
     0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)

class SECP256R1:
    name = "secp256r1"

class ECDH:
    pass

def _add(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % P == 0:
            return None
        m = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, P)
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    x = (m * m - a[0] - b[0]) % P
    return x, (m * (a[0] - x) - a[1]) % P

def _times(k, q):
    r = None
    while k:
        if k & 1:
            r = _add(r, q)
        q, k = _add(q, q), k >> 1
    return r

class EllipticCurvePublicKey:
    def __init__(self, q):
        self.q = q

    @classmethod
    def from_encoded_point(cls, curve, data):
        x, y = int.from_bytes(data[1:33], "big"), int.from_bytes(data[33:], "big")
        if len(data) != 65 or data[0] != 4 or x >= P or y >= P or (y * y - (x * x * x - 3 * x + B)) % P:
            raise ValueError("not a point of P-256")
        return cls((x, y))

    def public_bytes(self, encoding, format):
        return b"\4" + self.q[0].to_bytes(32, "big") + self.q[1].to_bytes(32, "big")

class EllipticCurvePrivateKey:
    curve = SECP256R1()

    def __init__(self, d):
        if not 0 < d < N:
            raise ValueError("invalid P-256 key")
        self.d = d

    def public_key(self):
        return EllipticCurvePublicKey(_times(self.d, G))

    def exchange(self, algorithm, peer):
        return _times(self.d, peer.q)[0].to_bytes(32, "big")
