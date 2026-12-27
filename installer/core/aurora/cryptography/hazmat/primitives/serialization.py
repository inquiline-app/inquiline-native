# SPDX-License-Identifier: MIT
"""PKCS #8 (RFC 5958) with a P-256 key (RFC 5915), the only kind Apple's service gives."""
import enum
from .asymmetric import ec

class Encoding(enum.Enum):
    X962 = 1

class PublicFormat(enum.Enum):
    UncompressedPoint = 1

_P256 = bytes.fromhex("06072a8648ce3d020106082a8648ce3d030107")      # ecPublicKey, prime256v1

def _take(b, tag):
    """(content, rest) of the DER element at the start of b."""
    if len(b) < 2 or b[0] != tag:
        raise ValueError("unexpected key encoding")
    n, at = b[1], 2
    if n & 0x80:
        k = n & 0x7f
        n, at = int.from_bytes(b[2:2 + k], "big"), 2 + k
    if at + n > len(b):
        raise ValueError("truncated key")
    return b[at:at + n], b[at + n:]

def load_der_private_key(data, password):
    body, _ = _take(data, 0x30)
    _, body = _take(body, 0x02)
    kind, body = _take(body, 0x30)
    if kind != _P256:
        raise ValueError("not a P-256 key")
    key, _ = _take(_take(body, 0x04)[0], 0x30)
    _, key = _take(key, 0x02)
    return ec.EllipticCurvePrivateKey(int.from_bytes(_take(key, 0x04)[0], "big"))
