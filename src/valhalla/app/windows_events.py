import ctypes
from ctypes import wintypes
from typing import Callable, List, Tuple

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

from src.valhalla.app.settings_store import SettingsError
from src.valhalla.language import tr
from src.valhalla.models.settings import shortcuts

WM_HOTKEY = 0x0312
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 7
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x4000
# In the order of shortcuts().
HOTKEY_MODIFIERS = (MOD_CONTROL | MOD_ALT, MOD_CONTROL | MOD_ALT | MOD_SHIFT)
# The second pair is for taking new shortcuts before letting go of the old ones.
HOTKEY_IDS = ((1, 2), (3, 4))
ANY_PROCESS = 0xFFFFFFFF

user32 = ctypes.WinDLL("user32")
wtsapi32 = ctypes.WinDLL("wtsapi32")
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]


class WindowsEvents(QObject):
    hotkey_pressed = Signal()
    add_pressed = Signal()
    session_locked = Signal()

    def __init__(self, app, window_handle: int, hotkey_letter: str, parent=None):
        super().__init__(parent)
        self._filter = _MessageFilter(self)
        app.installNativeEventFilter(self._filter)
        self.hotkey_ids = HOTKEY_IDS[0]
        self.missing_shortcuts = list(shortcuts(hotkey_letter))
        self.register_missing_hotkeys(hotkey_letter)
        self.watches_session = bool(wtsapi32.WTSRegisterSessionNotification(window_handle, 0))
        app.aboutToQuit.connect(lambda: _unregister_hotkeys(self.hotkey_ids))

    def register_missing_hotkeys(self, letter: str):
        self.missing_shortcuts = _register_hotkeys(self.hotkey_ids, letter, self.missing_shortcuts)

    def replace_hotkeys(self, letter: str, commit: Callable[[], None]):
        """Keeps the old hotkeys unless both new ones are free and commit succeeds."""
        new_ids = next(ids for ids in HOTKEY_IDS if ids != self.hotkey_ids)
        try:
            taken = _register_hotkeys(new_ids, letter, shortcuts(letter))
            if taken:
                raise SettingsError(tr("{shortcut} is used by another program. Choose another letter.",
                                       shortcut=taken[0]))
            commit()
        except BaseException:
            _unregister_hotkeys(new_ids)
            raise
        _unregister_hotkeys(self.hotkey_ids)
        self.hotkey_ids = new_ids
        self.missing_shortcuts = []


def _register_hotkeys(ids: Tuple[int, int], letter: str, wanted) -> List[str]:
    """Returns the wanted shortcuts that another program has."""
    return [shortcut for hotkey_id, modifiers, shortcut in zip(ids, HOTKEY_MODIFIERS, shortcuts(letter))
            if shortcut in wanted
            and not user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, ord(letter))]


def _unregister_hotkeys(ids: Tuple[int, int]):
    for hotkey_id in ids:
        user32.UnregisterHotKey(None, hotkey_id)


class _MessageFilter(QAbstractNativeEventFilter):

    def __init__(self, events: WindowsEvents):
        super().__init__()
        self._events = events

    def nativeEventFilter(self, _event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_HOTKEY and msg.wParam == self._events.hotkey_ids[0]:
            self._events.hotkey_pressed.emit()
        elif msg.message == WM_HOTKEY and msg.wParam == self._events.hotkey_ids[1]:
            self._events.add_pressed.emit()
        elif msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_LOCK:
            self._events.session_locked.emit()
        return False, 0


# Without this, Windows only flashes the taskbar when the running copy tries to come forward.
def let_running_copy_take_focus():
    user32.AllowSetForegroundWindow(ANY_PROCESS)
