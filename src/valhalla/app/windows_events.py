import ctypes
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

from src.valhalla.app.settings_store import SettingsError
from src.valhalla.language import tr
from src.valhalla.models.settings import HOTKEY_PREFIX

WM_HOTKEY = 0x0312
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 7
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
HOTKEY_IDS = (1, 2)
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

    def __init__(self, app, window_handle: int, hotkey_letter: str, parent=None):
        super().__init__(parent)
        self._filter = _MessageFilter(self)
        app.installNativeEventFilter(self._filter)
        self.hotkey_id = HOTKEY_IDS[0]
        self.register_hotkey(hotkey_letter)
        self.watches_session = bool(wtsapi32.WTSRegisterSessionNotification(window_handle, 0))
        app.aboutToQuit.connect(lambda: user32.UnregisterHotKey(None, self.hotkey_id))

    def register_hotkey(self, letter: str):
        self.hotkey_registered = _register_hotkey(self.hotkey_id, letter)

    def replace_hotkey(self, letter: str, commit: Callable[[], None]):
        """Keeps the old hotkey unless the new one is free and commit succeeds."""
        new_id = next(hotkey_id for hotkey_id in HOTKEY_IDS if hotkey_id != self.hotkey_id)
        if not _register_hotkey(new_id, letter):
            raise SettingsError(tr("{shortcut} is used by another program. Choose another letter.",
                                   shortcut=HOTKEY_PREFIX + letter))
        try:
            commit()
        except BaseException:
            user32.UnregisterHotKey(None, new_id)
            raise
        user32.UnregisterHotKey(None, self.hotkey_id)
        self.hotkey_id = new_id
        self.hotkey_registered = True


def _register_hotkey(hotkey_id: int, letter: str) -> bool:
    return bool(user32.RegisterHotKey(None, hotkey_id, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord(letter)))


class _MessageFilter(QAbstractNativeEventFilter):

    def __init__(self, events: WindowsEvents):
        super().__init__()
        self._events = events

    def nativeEventFilter(self, _event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_HOTKEY and msg.wParam == self._events.hotkey_id:
            self._events.hotkey_pressed.emit()
        elif msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_LOCK:
            self._events.session_locked.emit()
        return False, 0


# Without this, Windows only flashes the taskbar when the running copy tries to come forward.
def let_running_copy_take_focus():
    user32.AllowSetForegroundWindow(ANY_PROCESS)
