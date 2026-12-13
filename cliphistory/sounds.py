"""Capture clicks from the bundled wav files.

A new small clip plays soft-copy. A new large clip plays hard-copy.
A clip that is already in history plays existing-copy.
"""

from __future__ import annotations

import ctypes
import io
import sys
import threading
import time
import wave
import winsound
from ctypes import wintypes
from pathlib import Path

HEAVY_TEXT_CHARS = 500
HEAVY_IMAGE_BYTES = 100_000

LIGHT = "soft"
HEAVY = "hard"
DUPLICATE = "existing"

_FILES = {
    LIGHT: "soft-copy.wav",
    HEAVY: "hard-copy.wav",
    DUPLICATE: "existing-copy.wav",
}


def clip_sound(status: str, *, heavy: bool) -> str | None:
    if status == "duplicate":
        return DUPLICATE
    if status == "new":
        return HEAVY if heavy else LIGHT
    return None


def is_heavy_text(text: str) -> bool:
    return len(text) >= HEAVY_TEXT_CHARS


def is_heavy_image(png: bytes) -> bool:
    return len(png) >= HEAVY_IMAGE_BYTES


def play(name: str) -> None:
    payload = SOUNDS.get(name)
    if not payload:
        return
    try:
        _play_through_app(payload)
    except OSError:
        try:
            winsound.PlaySound(payload, winsound.SND_ASYNC | winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        except RuntimeError:
            return


def _sound_path(filename: str) -> Path:
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "cliphistory" / "assets" / "sounds" / filename
    return Path(__file__).resolve().parent / "assets" / "sounds" / filename


def _load() -> dict[str, bytes]:
    sounds: dict[str, bytes] = {}
    for key, filename in _FILES.items():
        payload = _sound_path(filename).read_bytes()
        if not payload.startswith(b"RIFF"):
            raise ValueError(f"{filename} is not a wav file")
        sounds[key] = payload
    return sounds


SOUNDS = _load()

_winmm = ctypes.WinDLL("winmm")
_playbacks: list[dict] = []
_playback_lock = threading.Lock()


class _WaveFormat(ctypes.Structure):
    _fields_ = (
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    )


class _WaveHeader(ctypes.Structure):
    _fields_ = (
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    )


_winmm.waveOutOpen.argtypes = [
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.UINT,
    ctypes.POINTER(_WaveFormat),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
]
_winmm.waveOutOpen.restype = wintypes.UINT
_winmm.waveOutPrepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(_WaveHeader), wintypes.UINT]
_winmm.waveOutPrepareHeader.restype = wintypes.UINT
_winmm.waveOutWrite.argtypes = [wintypes.HANDLE, ctypes.POINTER(_WaveHeader), wintypes.UINT]
_winmm.waveOutWrite.restype = wintypes.UINT
_winmm.waveOutUnprepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(_WaveHeader), wintypes.UINT]
_winmm.waveOutUnprepareHeader.restype = wintypes.UINT
_winmm.waveOutClose.argtypes = [wintypes.HANDLE]
_winmm.waveOutClose.restype = wintypes.UINT


def _play_through_app(wav: bytes) -> None:
    """Play on ClipHistory's own audio session, not the muted System Sounds slider."""

    with wave.open(io.BytesIO(wav)) as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    fmt = _WaveFormat()
    fmt.wFormatTag = 1
    fmt.nChannels = channels
    fmt.nSamplesPerSec = rate
    fmt.wBitsPerSample = width * 8
    fmt.nBlockAlign = channels * width
    fmt.nAvgBytesPerSec = rate * fmt.nBlockAlign
    device = wintypes.HANDLE()
    opened = _winmm.waveOutOpen(ctypes.byref(device), 0xFFFFFFFF, ctypes.byref(fmt), None, None, 0)
    if opened != 0:
        raise OSError(opened)
    buffer = ctypes.create_string_buffer(frames)
    header = _WaveHeader()
    header.lpData = ctypes.addressof(buffer)
    header.dwBufferLength = len(frames)
    prepared = _winmm.waveOutPrepareHeader(device, ctypes.byref(header), ctypes.sizeof(header))
    if prepared != 0:
        _winmm.waveOutClose(device)
        raise OSError(prepared)
    written = _winmm.waveOutWrite(device, ctypes.byref(header), ctypes.sizeof(header))
    if written != 0:
        _winmm.waveOutUnprepareHeader(device, ctypes.byref(header), ctypes.sizeof(header))
        _winmm.waveOutClose(device)
        raise OSError(written)
    state = {"handle": device, "buffer": buffer, "header": header}
    with _playback_lock:
        _playbacks.append(state)
    threading.Thread(target=_release_playback, args=(state,), daemon=True).start()


def _release_playback(state: dict) -> None:
    header = state["header"]
    handle = state["handle"]
    deadline = time.monotonic() + 5
    while not (header.dwFlags & 1) and time.monotonic() < deadline:
        time.sleep(0.02)
    _winmm.waveOutUnprepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
    _winmm.waveOutClose(handle)
    with _playback_lock:
        if state in _playbacks:
            _playbacks.remove(state)
