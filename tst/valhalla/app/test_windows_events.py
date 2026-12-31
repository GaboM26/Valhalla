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
            (windows_events.WM_HOTKEY, 2, 1, 0),
            (windows_events.WM_HOTKEY, 1, 0, 0),
            (windows_events.WM_WTSSESSION_CHANGE, windows_events.WTS_SESSION_LOCK, 0, 1),
            (windows_events.WM_WTSSESSION_CHANGE, windows_events.WTS_SESSION_LOCK + 1, 0, 0),
        ):
            with self.subTest(message=message, parameter=parameter):
                events = Mock(hotkey_id=2)
                msg = ctypes.wintypes.MSG(message=message, wParam=parameter)
                windows_events._MessageFilter(events).nativeEventFilter(b"", ctypes.addressof(msg))
                self.assertEqual(events.hotkey_pressed.emit.call_count, hotkey)
                self.assertEqual(events.session_locked.emit.call_count, locked)


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class TestReplacingTheHotkey(unittest.TestCase):

    def setUp(self):
        from PySide6.QtWidgets import QApplication, QWidget
        from src.valhalla.app import windows_events
        self.module = windows_events
        app = QApplication.instance() or QApplication([])
        self.window = QWidget()
        self.events = windows_events.WindowsEvents(app, int(self.window.winId()), "J")
        self.addCleanup(lambda: windows_events.user32.UnregisterHotKey(None, self.events.hotkey_id))
        self.assertTrue(self.events.hotkey_registered)

    def is_free(self, letter) -> bool:
        if not self.module._register_hotkey(99, letter):
            return False
        self.module.user32.UnregisterHotKey(None, 99)
        return True

    def test_switches_and_frees_the_old_letter(self):
        for letter, old in (("K", "J"), ("J", "K")):
            commit = Mock()
            self.events.replace_hotkey(letter, commit)
            commit.assert_called_once()
            self.assertFalse(self.is_free(letter))
            self.assertTrue(self.is_free(old))

    def test_a_taken_letter_keeps_the_old_one_and_saves_nothing(self):
        self.assertTrue(self.module._register_hotkey(98, "K"))
        self.addCleanup(self.module.user32.UnregisterHotKey, None, 98)
        commit = Mock()
        with self.assertRaises(self.module.SettingsError):
            self.events.replace_hotkey("K", commit)
        commit.assert_not_called()
        self.assertFalse(self.is_free("J"))

    def test_a_failed_save_keeps_the_old_letter(self):
        with self.assertRaises(self.module.SettingsError):
            self.events.replace_hotkey("K", Mock(side_effect=self.module.SettingsError("disk full")))
        self.assertTrue(self.is_free("K"))
        self.assertFalse(self.is_free("J"))


if __name__ == "__main__":
    unittest.main()
