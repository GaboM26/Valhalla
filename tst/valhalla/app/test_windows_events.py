import ctypes
import os
import sys
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class TestMessageFilter(unittest.TestCase):

    def test_recognizes_only_its_hotkey_and_the_session_lock(self):
        from src.valhalla.app import windows_events

        for message, parameter, hotkey, locked in (
            (windows_events.WM_HOTKEY, windows_events.HOTKEY_ID, 1, 0),
            (windows_events.WM_HOTKEY, windows_events.HOTKEY_ID + 1, 0, 0),
            (windows_events.WM_WTSSESSION_CHANGE, windows_events.WTS_SESSION_LOCK, 0, 1),
            (windows_events.WM_WTSSESSION_CHANGE, windows_events.WTS_SESSION_LOCK + 1, 0, 0),
        ):
            with self.subTest(message=message, parameter=parameter):
                events = Mock()
                msg = ctypes.wintypes.MSG(message=message, wParam=parameter)
                windows_events._MessageFilter(events).nativeEventFilter(b"", ctypes.addressof(msg))
                self.assertEqual(events.hotkey_pressed.emit.call_count, hotkey)
                self.assertEqual(events.session_locked.emit.call_count, locked)


if __name__ == "__main__":
    unittest.main()
