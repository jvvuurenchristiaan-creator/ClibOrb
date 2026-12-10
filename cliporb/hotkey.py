"""System-wide hotkey through Win32 RegisterHotKey. WM_HOTKEY arrives as a native Windows event."""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

user32 = ctypes.WinDLL("user32", use_last_error=True)

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 0xC11B

user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
user32.UnregisterHotKey.restype = wintypes.BOOL


class _MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]


def parse_combo(text):
    """'Ctrl+1' -> (modifier flags, virtual-key code). Raises ValueError for anything it does not understand."""
    mods, key = 0, None
    for part in (p.strip().lower() for p in str(text).split("+")):
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("win", "windows"):
            mods |= MOD_WIN
        elif key is not None:
            raise ValueError(f"hotkey {text!r} names more than one key")
        elif len(part) == 1 and part.isalnum():
            key = ord(part.upper())
        elif part[:1] == "f" and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            key = 0x70 + int(part[1:]) - 1
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {text!r}")
    if key is None:
        raise ValueError(f"hotkey {text!r} has no key")
    return mods, key


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, on_hotkey):
        super().__init__()
        self.on_hotkey = on_hotkey

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.on_hotkey()
                return True, 0
        return False, 0


class GlobalHotKey(QObject):
    pressed = Signal()

    def __init__(self, combo):
        super().__init__()
        self.combo = combo
        self.mods, self.key = parse_combo(combo)
        self._filter = _Filter(self.pressed.emit)
        self.registered = bool(user32.RegisterHotKey(None, HOTKEY_ID, self.mods | MOD_NOREPEAT, self.key))
        if self.registered:
            QCoreApplication.instance().installNativeEventFilter(self._filter)

    def close(self):
        if self.registered:
            user32.UnregisterHotKey(None, HOTKEY_ID)
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
            self.registered = False
