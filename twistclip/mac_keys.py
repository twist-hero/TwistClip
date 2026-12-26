"""Encrypt saved keys on a Mac, the way DPAPI does it on Windows.

The settings file holds only ciphertext. The one key that opens it is random and
lives in this person's login Keychain. Both parts come with macOS, so nothing has
to be installed: Security.framework for the Keychain, CommonCrypto for AES.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import os
import threading

SERVICE = b"TwistClip"
ACCOUNT = b"settings key"
_NOT_FOUND, _DUPLICATE = -25300, -25299

_lock = threading.Lock()
_master: bytes | None = None


def _security() -> ctypes.CDLL:
    lib = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    u32, text, ptr = ctypes.c_uint32, ctypes.c_char_p, ctypes.c_void_p
    lib.SecKeychainFindGenericPassword.argtypes = [
        ptr, u32, text, u32, text, ctypes.POINTER(u32), ctypes.POINTER(ptr), ptr,
    ]
    lib.SecKeychainFindGenericPassword.restype = ctypes.c_int32
    lib.SecKeychainAddGenericPassword.argtypes = [ptr, u32, text, u32, text, u32, text, ptr]
    lib.SecKeychainAddGenericPassword.restype = ctypes.c_int32
    lib.SecKeychainItemFreeContent.argtypes = [ptr, ptr]
    lib.SecKeychainItemFreeContent.restype = ctypes.c_int32
    return lib


def _find(lib: ctypes.CDLL) -> bytes | None:
    size, data = ctypes.c_uint32(), ctypes.c_void_p()
    code = lib.SecKeychainFindGenericPassword(
        None, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT, ctypes.byref(size), ctypes.byref(data), None
    )
    if code == _NOT_FOUND:
        return None
    if code != 0:
        raise OSError(code, "the Keychain did not give the key")
    try:
        return base64.b64decode(ctypes.string_at(data, size.value), validate=True)
    finally:
        lib.SecKeychainItemFreeContent(None, data)


def _keychain_key(*, create: bool) -> bytes:
    global _master
    with _lock:
        if _master is not None:
            return _master
        lib = _security()
        found = _find(lib)
        if found is None:
            if not create:
                raise OSError(_NOT_FOUND, "the Keychain has no key for this file")
            text = base64.b64encode(os.urandom(32))
            code = lib.SecKeychainAddGenericPassword(
                None, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT, len(text), text, None
            )
            if code not in (0, _DUPLICATE):
                raise OSError(code, "the Keychain did not keep the key")
            # Read it back: another copy of the app may have been first.
            found = _find(lib)
        if found is None or len(found) != 32:
            raise OSError(0, "the key in the Keychain is not usable")
        _master = found
        return found


def _aes(key: bytes, iv: bytes, data: bytes, *, encrypt: bool) -> bytes:
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    size, text = ctypes.c_size_t, ctypes.c_char_p
    lib.CCCrypt.argtypes = [
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, text, size, text, text, size,
        ctypes.c_void_p, size, ctypes.POINTER(size),
    ]
    lib.CCCrypt.restype = ctypes.c_int32
    out, moved = ctypes.create_string_buffer(len(data) + 16), size()
    # AES in CBC mode with PKCS7 padding.
    code = lib.CCCrypt(0 if encrypt else 1, 0, 1, key, len(key), iv, data, len(data), out, len(out), ctypes.byref(moved))
    if code != 0:
        raise OSError(code, "AES failed")
    return out.raw[: moved.value]


def _part(master: bytes, name: bytes) -> bytes:
    return hmac.new(master, b"twistclip-settings-v1:" + name, hashlib.sha256).digest()


def protect(data: bytes) -> bytes:
    master = _keychain_key(create=True)
    iv = os.urandom(16)
    body = iv + _aes(_part(master, b"aes"), iv, data, encrypt=True)
    return body + hmac.new(_part(master, b"check"), body, hashlib.sha256).digest()


def unprotect(blob: bytes) -> bytes:
    if len(blob) < 16 + 16 + 32:
        raise ValueError("too short to be a saved key")
    master = _keychain_key(create=False)
    body, tag = blob[:-32], blob[-32:]
    if not hmac.compare_digest(tag, hmac.new(_part(master, b"check"), body, hashlib.sha256).digest()):
        raise ValueError("this saved key was changed or belongs to another Mac")
    return _aes(_part(master, b"aes"), body[:16], body[16:], encrypt=False)
