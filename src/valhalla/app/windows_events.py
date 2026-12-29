import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

WM_HOTKEY = 0x0312
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 7
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
HOTKEY_ID = 1
HOTKEY_TEXT = "Ctrl+Alt+V"
ANY_PROCESS = 0xFFFFFFFF

user32 = ctypes.WinDLL("user32")
wtsapi32 = ctypes.WinDLL("wtsapi32")
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]


class WindowsEvents(QObject):
    hotkey_pressed = Signal()
    session_locked = Signal()

    def __init__(self, app, window_handle: int, parent=None):
        super().__init__(parent)
        self._filter = _MessageFilter(self)
        app.installNativeEventFilter(self._filter)
        self.hotkey_registered = bool(user32.RegisterHotKey(
            None, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("V")))
        self.watches_session = bool(wtsapi32.WTSRegisterSessionNotification(window_handle, 0))
        app.aboutToQuit.connect(lambda: user32.UnregisterHotKey(None, HOTKEY_ID))


class _MessageFilter(QAbstractNativeEventFilter):

    def __init__(self, events: WindowsEvents):
        super().__init__()
        self._events = events

    def nativeEventFilter(self, _event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
            self._events.hotkey_pressed.emit()
        elif msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_LOCK:
            self._events.session_locked.emit()
        return False, 0


# Without this, Windows only flashes the taskbar when the running copy tries to come forward.
def let_running_copy_take_focus():
    user32.AllowSetForegroundWindow(ANY_PROCESS)
