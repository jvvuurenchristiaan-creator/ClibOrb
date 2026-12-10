"""Win32 helpers: hand focus back to the app the user was in and send Ctrl+V, and check the clipboard for the
password-manager flag. Windows only."""
import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN, VK_V = 0x11, 0x12, 0x10, 0x5B, 0x5C, 0x56
KEYEVENTF_KEYUP = 0x0002
SW_RESTORE = 9
# Password managers copy secrets with this registered format; Qt does not list it, so it is checked here.
SECRET_FORMAT = "ExcludeClipboardContentFromMonitorProcessing"

user32.RegisterClipboardFormatW.argtypes = (wintypes.LPCWSTR,)
user32.RegisterClipboardFormatW.restype = wintypes.UINT
user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
user32.AttachThreadInput.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def foreground_window():
    """The window that has focus right now, or 0."""
    return user32.GetForegroundWindow() or 0


def clipboard_is_secret():
    """True when the clipboard holds a copy that its owner asked clipboard managers to leave out."""
    fmt = user32.RegisterClipboardFormatW(SECRET_FORMAT)
    return bool(fmt) and bool(user32.IsClipboardFormatAvailable(fmt))


def _modifiers_down():
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN))


def focus_window(hwnd):
    """Bring hwnd to the front. Windows only lets a process do that while it is allowed to; attaching this
    thread to the target's input queue is the usual way round it. Returns True when focus really moved."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    this_tid = kernel32.GetCurrentThreadId()
    attached = bool(target_tid) and target_tid != this_tid and bool(
        user32.AttachThreadInput(this_tid, target_tid, True))
    try:
        user32.SetForegroundWindow(hwnd)
        return user32.GetForegroundWindow() == hwnd
    finally:
        if attached:
            user32.AttachThreadInput(this_tid, target_tid, False)


def _send_ctrl_v():
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def paste_into(hwnd, settle=0.08):
    """Focus hwnd and send Ctrl+V. Returns False, sending nothing, when Windows refuses the focus change;
    the clip is still on the clipboard, so the user can press Ctrl+V themselves."""
    if not focus_window(hwnd):
        return False
    deadline = time.monotonic() + 0.5          # the hotkey's modifiers must be released, or the app sees Ctrl+V plus them
    while _modifiers_down() and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(settle)
    _send_ctrl_v()
    return True
