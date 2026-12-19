"""Encrypt small secrets for the current Windows user with DPAPI.

Only the same Windows account on the same machine can decrypt the result, so a
copied settings file does not leak the Telegram token.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _call(func, data: bytes) -> bytes:
    source = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1: never show a prompt.
    if not func(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):
        raise OSError("Windows could not encrypt or decrypt the secret")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def protect(text: str) -> str:
    if not text:
        return ""
    return base64.b64encode(
        _call(ctypes.windll.crypt32.CryptProtectData, text.encode("utf-8"))
    ).decode("ascii")


def unprotect(blob: str) -> str:
    if not blob:
        return ""
    return _call(ctypes.windll.crypt32.CryptUnprotectData, base64.b64decode(blob)).decode("utf-8")
