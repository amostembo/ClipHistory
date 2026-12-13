"""Lock ClipHistory files to the current Windows account.

Windows data protection ties the bytes to this user on this PC. Copying the
folder to another computer, or opening it from another account, does not
reveal the clips.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

SEAL = b"CHDP\x01"
_UI_FORBIDDEN = 0x1

crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(_BLOB),
    wintypes.LPCWSTR,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(_BLOB),
]
crypt32.CryptProtectData.restype = wintypes.BOOL
crypt32.CryptUnprotectData.argtypes = [
    ctypes.POINTER(_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(_BLOB),
]
crypt32.CryptUnprotectData.restype = wintypes.BOOL
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p


def seal(payload: bytes) -> bytes:
    return SEAL + _protect(payload)


def unseal(payload: bytes) -> tuple[bytes, bool]:
    """Return the original bytes and whether they were already locked."""

    if payload.startswith(SEAL):
        return _unprotect(payload[len(SEAL) :]), True
    return payload, False


def _protect(payload: bytes) -> bytes:
    source = ctypes.create_string_buffer(payload, len(payload))
    incoming = _BLOB(len(payload), ctypes.cast(source, ctypes.POINTER(ctypes.c_char)))
    outgoing = _BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(incoming),
        "ClipHistory",
        None,
        None,
        None,
        _UI_FORBIDDEN,
        ctypes.byref(outgoing),
    ):
        raise OSError(ctypes.get_last_error(), "Windows could not lock the history file")
    try:
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(outgoing.pbData, ctypes.c_void_p))


def _unprotect(payload: bytes) -> bytes:
    source = ctypes.create_string_buffer(payload, len(payload))
    incoming = _BLOB(len(payload), ctypes.cast(source, ctypes.POINTER(ctypes.c_char)))
    outgoing = _BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(incoming),
        None,
        None,
        None,
        None,
        _UI_FORBIDDEN,
        ctypes.byref(outgoing),
    ):
        raise OSError(ctypes.get_last_error(), "Windows could not open the history file")
    try:
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(outgoing.pbData, ctypes.c_void_p))
