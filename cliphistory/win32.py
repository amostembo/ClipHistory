"""Win32 clipboard listener, global hotkey, and paste-back."""

from __future__ import annotations

import ctypes
import hashlib
import io
import queue
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

Image.MAX_IMAGE_PIXELS = 20_000_000

from cliphistory.store import MAX_CLIP_BYTES

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_CLIPBOARDUPDATE = 0x031D
WM_HOTKEY = 0x0312
WM_REBIND_HOTKEY = 0x8000 + 1
WM_SETTINGCHANGE = 0x001A

MOD_ALT = 0x0001
MOD_SHIFT = 0x0004
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
VK_V = 0x56
VK_CONTROL = 0x11
VK_MENU = 0x12

CF_UNICODETEXT = 13
CF_DIB = 8
GMEM_MOVEABLE = 0x0002
EVENT_MODIFY_STATE = 0x0002
SHOW_EVENT_NAME = "Local\\ClipHistoryShow"
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
GA_ROOT = 2
ERROR_ALREADY_EXISTS = 183
ERROR_CLASS_ALREADY_EXISTS = 1410
HOTKEY_ID = 1
HWND_MESSAGE = wintypes.HWND(-3)

WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    # DWORD type is followed by padding so the union aligns to ULONG_PTR.
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", INPUTUNION),
    ]


_EXPECTED_INPUT_SIZE = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
if ctypes.sizeof(INPUT) != _EXPECTED_INPUT_SIZE:
    raise RuntimeError(
        f"INPUT struct is {ctypes.sizeof(INPUT)} bytes, expected {_EXPECTED_INPUT_SIZE}"
    )


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


def _configure_prototypes() -> None:
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = LRESULT
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
    user32.AddClipboardFormatListener.restype = wintypes.BOOL
    user32.RemoveClipboardFormatListener.argtypes = [wintypes.HWND]
    user32.RemoveClipboardFormatListener.restype = wintypes.BOOL
    user32.RegisterHotKey.argtypes = [
        wintypes.HWND,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.SetLastError.argtypes = [wintypes.DWORD]
    kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
    user32.SetWindowRgn.restype = ctypes.c_int
    gdi32.CreateRoundRectRgn.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long


_configure_prototypes()


def _hwnd(value: int | None) -> wintypes.HWND:
    return wintypes.HWND(value or 0)


def foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow() or 0)


_APP_NAMES = {
    "chrome.exe": "Chrome",
    "msedge.exe": "Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "opera.exe": "Opera",
    "explorer.exe": "File Explorer",
    "notepad.exe": "Notepad",
    "code.exe": "VS Code",
    "windowsterminal.exe": "Terminal",
    "cmd.exe": "Command Prompt",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "winword.exe": "Word",
    "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint",
    "outlook.exe": "Outlook",
    "slack.exe": "Slack",
    "discord.exe": "Discord",
    "telegram.exe": "Telegram",
    "spotify.exe": "Spotify",
    "keepass.exe": "KeePass",
    "keepassxc.exe": "KeePassXC",
    "1password.exe": "1Password",
    "bitwarden.exe": "Bitwarden",
    "lastpass.exe": "LastPass",
    "nordpass.exe": "NordPass",
    "dashlane.exe": "Dashlane",
    "protonpass.exe": "Proton Pass",
}


def foreground_source() -> dict | None:
    """Name the app that currently has the keyboard, which is usually the one that copied."""

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    handle = kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(32768)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        exe = Path(buffer.value).name
    finally:
        kernel32.CloseHandle(handle)
    if not exe:
        return None
    return {"exe": exe, "name": _friendly_app(exe)}


def _with_source(payload: dict) -> dict:
    source = foreground_source()
    if source:
        payload["source"] = source["name"]
        payload["exe"] = source["exe"]
    return payload


def app_label(exe: str) -> str:
    if not isinstance(exe, str) or not exe.strip():
        return ""
    return _friendly_app(exe.strip())


def _friendly_app(exe: str) -> str:
    known = _APP_NAMES.get(exe.casefold())
    if known:
        return known
    stem = Path(exe).stem.replace("_", " ").replace("-", " ").strip()
    return stem[:1].upper() + stem[1:] if stem else exe


def parse_hotkey(spec: str) -> tuple[int, int, str] | None:
    """Turn 'ctrl+shift+v' into modifiers, a virtual key, and a display label."""

    parts = [part for part in spec.replace(" ", "").lower().split("+") if part]
    if len(parts) < 2:
        return None
    names = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT, "alt": MOD_ALT}
    modifiers = 0
    for part in parts[:-1]:
        if part not in names:
            return None
        modifiers |= names[part]
    if not modifiers:
        return None
    vk = _virtual_key(parts[-1])
    if vk is None:
        return None
    return modifiers, vk, _hotkey_label(parts)


def _hotkey_label(parts: list[str]) -> str:
    words = {"ctrl": "Ctrl", "control": "Ctrl", "shift": "Shift", "alt": "Alt"}
    label = []
    for part in parts:
        if part in words:
            label.append(words[part])
        elif len(part) == 1:
            label.append(part.upper())
        else:
            label.append(part[:1].upper() + part[1:])
    return "+".join(label)


def _virtual_key(name: str) -> int | None:
    if len(name) == 1 and name.isalnum():
        return ord(name.upper())
    if name.startswith("f") and name[1:].isdigit():
        number = int(name[1:])
        if 1 <= number <= 12:
            return 0x70 + number - 1
    special = {
        "space": 0x20,
        "tab": 0x09,
        "return": 0x0D,
        "enter": 0x0D,
        "left": 0x25,
        "up": 0x26,
        "right": 0x27,
        "down": 0x28,
        "delete": 0x2E,
        "backspace": 0x08,
        "home": 0x24,
        "end": 0x23,
        "prior": 0x21,
        "next": 0x22,
        "insert": 0x2D,
    }
    return special.get(name)


def take_foreground(hwnd: int) -> None:
    """Bring one of our windows forward so it can take keyboard input."""

    root = user32.GetAncestor(_hwnd(hwnd), GA_ROOT)
    target = _hwnd(int(root or hwnd))
    if not hwnd or not user32.IsWindow(target):
        return
    current_thread = kernel32.GetCurrentThreadId()
    foreground = user32.GetForegroundWindow()
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None)
    target_thread = user32.GetWindowThreadProcessId(target, None)
    attached_foreground = False
    attached_target = False
    try:
        if foreground_thread and foreground_thread != current_thread:
            attached_foreground = bool(user32.AttachThreadInput(current_thread, foreground_thread, True))
        if target_thread and target_thread not in (current_thread, foreground_thread):
            attached_target = bool(user32.AttachThreadInput(current_thread, target_thread, True))
        _send_key(VK_MENU, KEYEVENTF_KEYUP)
        user32.SetForegroundWindow(target)
        user32.BringWindowToTop(target)
    finally:
        if attached_target:
            user32.AttachThreadInput(current_thread, target_thread, False)
        if attached_foreground:
            user32.AttachThreadInput(current_thread, foreground_thread, False)


def work_area() -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    if not user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
        return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    return (rect.left, rect.top, rect.right, rect.bottom)


def clip_window_corners(hwnd: int, radius: int = 26) -> None:
    """Round an overrideredirect window so the panel matches the clipboard card."""

    root = user32.GetAncestor(_hwnd(hwnd), GA_ROOT)
    target = _hwnd(int(root or hwnd))
    rect = wintypes.RECT()
    if not hwnd or not user32.GetWindowRect(target, ctypes.byref(rect)):
        return
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    region = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius * 2, radius * 2)
    if region:
        user32.SetWindowRgn(target, region, True)


def use_dark_titlebar(hwnd: int, dark: bool = True) -> None:
    root = user32.GetAncestor(_hwnd(hwnd), GA_ROOT)
    target = _hwnd(int(root or hwnd))
    dark = ctypes.c_int(1 if dark else 0)
    preference = ctypes.c_int(2)
    dwmapi.DwmSetWindowAttribute(target, 20, ctypes.byref(dark), ctypes.sizeof(dark))
    dwmapi.DwmSetWindowAttribute(target, 33, ctypes.byref(preference), ctypes.sizeof(preference))


def related_hwnds(widget_id: int) -> set[int]:
    found = {int(widget_id)}
    parent = user32.GetParent(_hwnd(widget_id))
    if parent:
        found.add(int(parent))
    root = user32.GetAncestor(_hwnd(widget_id), GA_ROOT)
    if root:
        found.add(int(root))
    return found


def _open_clipboard(attempts: int = 3, delay: float = 0.01) -> bool:
    for _ in range(attempts):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def _read_clipboard() -> tuple[str, str | None]:
    """Return (status, text). Status is 'text', 'empty', or 'busy'."""

    if not _open_clipboard():
        return ("busy", None)
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ("empty", None)
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ("busy", None)
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ("busy", None)
        try:
            return ("text", ctypes.wstring_at(pointer))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_clipboard_text(timeout: float = 0.5) -> str | None:
    """Return clipboard text, or None when it is missing, non-text, or still busy."""

    deadline = time.monotonic() + timeout
    while True:
        status, text = _read_clipboard()
        if status == "text":
            return text
        if status == "empty" or time.monotonic() >= deadline:
            return None
        time.sleep(0.02)


def _set_clipboard_data(fmt: int, payload: bytes) -> bool:
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not handle:
        return False
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        return False
    ctypes.memmove(pointer, payload, len(payload))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(fmt, handle):
        kernel32.GlobalFree(handle)
        return False
    return True


def write_clipboard_text(text: str) -> bool:
    encoded = text.encode("utf-16-le") + b"\x00\x00"
    if not _open_clipboard():
        return False
    try:
        if not user32.EmptyClipboard():
            return False
        return _set_clipboard_data(CF_UNICODETEXT, encoded)
    finally:
        user32.CloseClipboard()


def read_clipboard_image() -> Image.Image | None:
    try:
        grabbed = ImageGrab.grabclipboard()
    except Exception:
        return None
    if isinstance(grabbed, Image.Image) and grabbed.width * grabbed.height <= Image.MAX_IMAGE_PIXELS:
        return grabbed
    return None


def image_payload(image: Image.Image) -> dict:
    prepared = image
    if prepared.mode not in ("RGB", "RGBA"):
        prepared = prepared.convert("RGBA")
    buffer = io.BytesIO()
    prepared.save(buffer, "PNG")
    payload = buffer.getvalue()
    return {
        "kind": "image",
        "png": payload,
        "width": prepared.width,
        "height": prepared.height,
        "hash": hashlib.sha256(payload).hexdigest(),
    }


def write_clipboard_image(image: Image.Image) -> bool:
    rgb = image.convert("RGB")
    bitmap = io.BytesIO()
    rgb.save(bitmap, "BMP")
    dib = bitmap.getvalue()[14:]
    png_buffer = io.BytesIO()
    image.save(png_buffer, "PNG")
    png = png_buffer.getvalue()
    png_format = user32.RegisterClipboardFormatW("PNG")
    if not _open_clipboard():
        return False
    try:
        if not user32.EmptyClipboard():
            return False
        if not _set_clipboard_data(CF_DIB, dib):
            return False
        if png_format:
            _set_clipboard_data(png_format, png)
        return True
    finally:
        user32.CloseClipboard()


def signal_running_instance() -> bool:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        handle = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, SHOW_EVENT_NAME)
        if handle:
            try:
                return bool(kernel32.SetEvent(handle))
            finally:
                kernel32.CloseHandle(handle)
        time.sleep(0.1)
    return False


class ShowSignal:
    """Lets a second launch ask the running app to open its window."""

    def __init__(self, events: queue.Queue):
        self.events = events
        self._stop = threading.Event()
        self._handle = kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
        self._thread = threading.Thread(target=self._wait, name="cliphistory-show", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._handle:
            kernel32.SetEvent(self._handle)
        if self._thread.is_alive():
            self._thread.join(timeout=1)
        if self._handle:
            kernel32.CloseHandle(self._handle)
            self._handle = None

    def _wait(self) -> None:
        while not self._stop.is_set():
            if not self._handle:
                return
            result = kernel32.WaitForSingleObject(self._handle, 250)
            if result == 0 and not self._stop.is_set():
                self.events.put(("show", 0))


def _send_inputs(inputs) -> int:
    return user32.SendInput(
        len(inputs),
        ctypes.cast(inputs, ctypes.POINTER(INPUT)),
        ctypes.sizeof(INPUT),
    )


def _send_key(vk: int, flags: int) -> None:
    inputs = (INPUT * 1)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki.wVk = vk
    inputs[0].union.ki.wScan = user32.MapVirtualKeyW(vk, 0)
    inputs[0].union.ki.dwFlags = flags
    _send_inputs(inputs)


def send_ctrl_v() -> None:
    sequence = (
        (VK_CONTROL, 0),
        (VK_V, 0),
        (VK_V, KEYEVENTF_KEYUP),
        (VK_CONTROL, KEYEVENTF_KEYUP),
    )
    inputs = (INPUT * len(sequence))()
    for index, (vk, flags) in enumerate(sequence):
        inputs[index].type = INPUT_KEYBOARD
        inputs[index].union.ki.wVk = vk
        inputs[index].union.ki.wScan = user32.MapVirtualKeyW(vk, 0)
        inputs[index].union.ki.dwFlags = flags
    sent = _send_inputs(inputs)
    if sent != len(sequence):
        raise ctypes.WinError(ctypes.get_last_error() or 0)


class SingleInstance:
    def __init__(self, name: str = "Local\\ClipHistorySingleton"):
        self._name = name
        self._handle = None

    def acquire(self) -> bool:
        kernel32.SetLastError(0)
        handle = kernel32.CreateMutexW(None, False, self._name)
        error = ctypes.get_last_error()
        if not handle:
            raise OSError("Could not create the single-instance mutex")
        if error == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            kernel32.CloseHandle(self._handle)
            self._handle = None


class ClipboardListener:
    """Background message window that reports text copies and the hotkey."""

    def __init__(self, events: queue.Queue):
        self.events = events
        self.hotkey_ok = False
        self.hotkey_error = 0
        self.hotkey_label = ""
        self.requested_hotkey = "ctrl+shift+v"
        self.error: str | None = None
        self._hwnd = 0
        self._ready = threading.Event()
        self._stopped = False
        self._torn_down = False
        self._thread: threading.Thread | None = None
        self._clip_lock = threading.Lock()
        self._suppress_key: str | None = None
        self._suppress_until = 0.0
        self._class_name = f"ClipHistoryListener{id(self)}"
        # Keep the class name buffer and window procedure alive for the window's life.
        self._class_name_buf = ctypes.c_wchar_p(self._class_name)
        self._proc = WNDPROC(self._wnd_proc)
        self._wc = WNDCLASSW()

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run,
            name="cliphistory-win32",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=5)

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._hwnd:
            user32.PostMessageW(_hwnd(self._hwnd), WM_CLOSE, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def use_hotkey(self, spec: str) -> None:
        if parse_hotkey(spec) is None:
            return
        self.requested_hotkey = spec.strip().lower()
        if self._hwnd and not self._stopped:
            user32.PostMessageW(_hwnd(self._hwnd), WM_REBIND_HOTKEY, 0, 0)

    def read_text(self) -> str | None:
        with self._clip_lock:
            return read_clipboard_text()

    def write_text(self, text: str) -> bool:
        with self._clip_lock:
            self._suppress_key = text
            self._suppress_until = time.monotonic() + 0.6
            ok = write_clipboard_text(text)
            if not ok:
                self._suppress_key = None
            return ok

    def write_image(self, image: Image.Image) -> bool:
        payload = image_payload(image)
        with self._clip_lock:
            self._suppress_key = payload["hash"]
            self._suppress_until = time.monotonic() + 0.8
            ok = write_clipboard_image(image)
            if not ok:
                self._suppress_key = None
            return ok

    def read_current(self):
        with self._clip_lock:
            text = read_clipboard_text(timeout=0.2)
            if isinstance(text, str) and text.strip():
                return text
            image = read_clipboard_image()
            if image is not None:
                return image_payload(image)
            return None

    def focus_and_paste(self, hwnd: int, callback=None):
        """Focus *hwnd* and send Ctrl+V.

        When *callback* is provided the retry loop runs on a background
        thread and callback(True/False) is called when done, so the UI is
        never blocked.  When called without a callback (e.g. from tests or
        a worker thread) the method blocks and returns a bool."""
        if not hwnd:
            if callback:
                callback(False)
                return None
            return False

        def _run() -> bool:
            focused = False
            for _ in range(8):
                self._focus(hwnd)
                time.sleep(0.04)
                if foreground_hwnd() == hwnd:
                    focused = True
                    break
            if focused:
                send_ctrl_v()
            return focused

        if callback is not None:
            def _thread_run() -> None:
                result = _run()
                try:
                    callback(result)
                except Exception:
                    pass

            threading.Thread(target=_thread_run, name="cliphistory-paste", daemon=True).start()
            return None
        else:
            return _run()

    def _focus(self, hwnd: int) -> None:
        target = _hwnd(hwnd)
        if not user32.IsWindow(target):
            return
        current_thread = kernel32.GetCurrentThreadId()
        foreground = user32.GetForegroundWindow()
        foreground_thread = user32.GetWindowThreadProcessId(foreground, None)
        target_thread = user32.GetWindowThreadProcessId(target, None)
        attached_foreground = False
        attached_target = False
        try:
            if foreground_thread and foreground_thread != current_thread:
                attached_foreground = bool(
                    user32.AttachThreadInput(current_thread, foreground_thread, True)
                )
            if target_thread and target_thread not in (current_thread, foreground_thread):
                attached_target = bool(
                    user32.AttachThreadInput(current_thread, target_thread, True)
                )
            _send_key(VK_MENU, KEYEVENTF_KEYUP)
            user32.SetForegroundWindow(target)
            user32.BringWindowToTop(target)
        finally:
            if attached_target:
                user32.AttachThreadInput(current_thread, target_thread, False)
            if attached_foreground:
                user32.AttachThreadInput(current_thread, foreground_thread, False)

    def _run(self) -> None:
        try:
            self._create_window()
            self._pump()
        except Exception as exc:
            self.error = str(exc)
            traceback.print_exc()
            if self._hwnd:
                user32.DestroyWindow(_hwnd(self._hwnd))
                self._hwnd = 0
        finally:
            self._ready.set()

    def _create_window(self) -> None:
        self._wc.lpfnWndProc = self._proc
        self._wc.hInstance = kernel32.GetModuleHandleW(None)
        self._wc.lpszClassName = self._class_name_buf
        atom = user32.RegisterClassW(ctypes.byref(self._wc))
        if not atom:
            error = ctypes.get_last_error()
            if error not in (0, ERROR_CLASS_ALREADY_EXISTS):
                raise ctypes.WinError(error)
        hwnd = user32.CreateWindowExW(
            0,
            self._class_name,
            "ClipHistory",
            0,
            0,
            0,
            0,
            0,
            HWND_MESSAGE,
            None,
            self._wc.hInstance,
            None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hwnd = int(hwnd)
        if not user32.AddClipboardFormatListener(hwnd):
            raise ctypes.WinError(ctypes.get_last_error())
        self._register_hotkey(hwnd, announce=False)
        self._ready.set()

    def _register_hotkey(self, hwnd, announce: bool) -> None:
        user32.UnregisterHotKey(hwnd, HOTKEY_ID)
        candidates = []
        requested = parse_hotkey(self.requested_hotkey)
        if requested is not None:
            candidates.append(requested)
        for spec in ("ctrl+shift+v", "ctrl+alt+v"):
            parsed = parse_hotkey(spec)
            if parsed is not None and parsed[:2] not in {item[:2] for item in candidates}:
                candidates.append(parsed)
        for modifiers, vk, label in candidates:
            if self._try_hotkey(hwnd, modifiers | MOD_NOREPEAT, vk) or self._try_hotkey(hwnd, modifiers, vk):
                self.hotkey_ok = True
                self.hotkey_label = label
                if announce:
                    self.events.put(("hotkey-changed", label))
                return
        self.hotkey_ok = False
        self.hotkey_label = ""
        if announce:
            self.events.put(("hotkey-changed", ""))

    def _try_hotkey(self, hwnd, modifiers: int, vk: int) -> bool:
        if user32.RegisterHotKey(hwnd, HOTKEY_ID, modifiers, vk):
            return True
        self.hotkey_error = ctypes.get_last_error()
        if self.hotkey_error == ERROR_HOTKEY_ALREADY_REGISTERED:
            return False
        return False

    def _pump(self) -> None:
        message = wintypes.MSG()
        while True:
            result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
            if result == 0 or result == -1:
                break
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_CLIPBOARDUPDATE:
                self._on_clipboard()
                return 0
            if msg == WM_HOTKEY:
                self.events.put(("hotkey", foreground_hwnd()))
                return 0
            if msg == WM_REBIND_HOTKEY:
                self._register_hotkey(hwnd, announce=True)
                return 0
            if msg == WM_SETTINGCHANGE:
                # ImmersiveColorSet is sent when the user changes light/dark
                # mode or accent colour.  Forward a notification so the app
                # can retheme without polling the registry.
                try:
                    param = ctypes.wstring_at(lparam) if lparam else ""
                except Exception:
                    param = ""
                if param in ("ImmersiveColorSet", "") or wparam == 0:
                    self.events.put(("theme-changed", None))
                return 0
            if msg == WM_CLOSE:
                self._teardown(hwnd)
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            traceback.print_exc()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _teardown(self, hwnd) -> None:
        if self._torn_down:
            return
        self._torn_down = True
        user32.UnregisterHotKey(hwnd, HOTKEY_ID)
        user32.RemoveClipboardFormatListener(hwnd)

    def _on_clipboard(self) -> None:
        for _ in range(6):
            with self._clip_lock:
                status, text = _read_clipboard()
                if status == "busy":
                    pass
                elif status == "text" and isinstance(text, str) and text.strip():
                    if self._suppressed(text) or len(text.encode("utf-8")) > MAX_CLIP_BYTES:
                        return
                    self.events.put(("clipboard", _with_source({"kind": "text", "text": text})))
                    return
                else:
                    image = read_clipboard_image()
                    if image is None:
                        return
                    payload = image_payload(image)
                    if self._suppressed(payload["hash"]):
                        return
                    self.events.put(("clipboard", _with_source(payload)))
                    return
            time.sleep(0.02)

    def _suppressed(self, key: str) -> bool:
        if self._suppress_key is None:
            return False
        if time.monotonic() >= self._suppress_until:
            self._suppress_key = None
            return False
        return key == self._suppress_key
