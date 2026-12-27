# SPDX-License-Identifier: MIT
"""AES-CTR by macOS's CommonCrypto."""
import ctypes
from . import algorithms, modes   # noqa: F401

_lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
_p, _n = ctypes.c_void_p, ctypes.c_size_t
_lib.CCCryptorCreateWithMode.argtypes = [ctypes.c_uint32] * 4 + [_p, _p, _n, _p, _n, ctypes.c_int, ctypes.c_uint32, _p]
_lib.CCCryptorUpdate.argtypes = [_p, _p, _n, _p, _n, _p]
_lib.CCCryptorRelease.argtypes = [_p]

class _Ctr:
    def __init__(self, key, counter):
        self.ref = _p()
        # encrypt, CTR, AES, no padding, big-endian counter: the same operation both ways
        if len(counter) != 16 or _lib.CCCryptorCreateWithMode(0, 4, 0, 0, counter, key, len(key), None, 0, 0, 2, ctypes.byref(self.ref)):
            raise ValueError("AES-CTR does not start")

    def update(self, data):
        data = bytes(data)
        out, n = ctypes.create_string_buffer(len(data) or 1), _n()
        if _lib.CCCryptorUpdate(self.ref, data, len(data), out, len(data), ctypes.byref(n)) or n.value != len(data):
            raise ValueError("AES-CTR failed")
        return out.raw[:len(data)]

    def finalize(self):
        return b""

    def __del__(self):
        if self.ref:
            _lib.CCCryptorRelease(self.ref)

class Cipher:
    def __init__(self, algorithm, mode):
        self.a = algorithm.key, mode.nonce

    def encryptor(self):
        return _Ctr(*self.a)

    decryptor = encryptor
