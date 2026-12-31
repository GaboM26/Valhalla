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

        for message, parameter, hotkey, add, locked in (
            (windows_events.WM_HOTKEY, 3, 1, 0, 0),
            (windows_events.WM_HOTKEY, 4, 0, 1, 0),
            (windows_events.WM_HOTKEY, 1, 0, 0, 0),
            (windows_events.WM_WTSSESSION_CHANGE, windows_events.WTS_SESSION_LOCK, 0, 0, 1),
            (windows_events.WM_WTSSESSION_CHANGE, windows_events.WTS_SESSION_LOCK + 1, 0, 0, 0),
        ):
            with self.subTest(message=message, parameter=parameter):
                events = Mock(hotkey_ids=(3, 4))
                msg = ctypes.wintypes.MSG(message=message, wParam=parameter)
                windows_events._MessageFilter(events).nativeEventFilter(b"", ctypes.addressof(msg))
                self.assertEqual(events.hotkey_pressed.emit.call_count, hotkey)
                self.assertEqual(events.add_pressed.emit.call_count, add)
                self.assertEqual(events.session_locked.emit.call_count, locked)


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class TestReplacingTheHotkey(unittest.TestCase):

    def setUp(self):
        from PySide6.QtWidgets import QApplication, QWidget
        from src.valhalla.app import windows_events
        self.module = windows_events
        self.app = QApplication.instance() or QApplication([])
        self.window = QWidget()
        self.events = windows_events.WindowsEvents(self.app, int(self.window.winId()), "J")
        self.addCleanup(lambda: windows_events._unregister_hotkeys(self.events.hotkey_ids))
        self.assertEqual(self.events.missing_shortcuts, [])

    def take(self, letter, modifiers) -> bool:
        return bool(self.module.user32.RegisterHotKey(None, 99, modifiers, ord(letter)))

    def is_free(self, letter) -> bool:
        """Whether both shortcuts are free. Fails if only one is."""
        free = []
        for modifiers in self.module.HOTKEY_MODIFIERS:
            free.append(self.take(letter, modifiers))
            if free[-1]:
                self.module.user32.UnregisterHotKey(None, 99)
        self.assertEqual(len(set(free)), 1, free)
        return free[0]

    def test_switches_and_frees_the_old_letter(self):
        for letter, old in (("K", "J"), ("J", "K")):
            commit = Mock()
            self.events.replace_hotkeys(letter, commit)
            commit.assert_called_once()
            self.assertFalse(self.is_free(letter))
            self.assertTrue(self.is_free(old))

    def test_a_taken_letter_keeps_the_old_one_and_saves_nothing(self):
        for modifiers, shortcut in zip(self.module.HOTKEY_MODIFIERS, ("Ctrl+Alt+K", "Ctrl+Alt+Shift+K")):
            with self.subTest(shortcut):
                self.assertTrue(self.take("K", modifiers))
                commit = Mock()
                try:
                    with self.assertRaises(self.module.SettingsError) as raised:
                        self.events.replace_hotkeys("K", commit)
                finally:
                    self.module.user32.UnregisterHotKey(None, 99)
                self.assertTrue(str(raised.exception).startswith(shortcut + " "))
                commit.assert_not_called()
                self.assertTrue(self.is_free("K"))
                self.assertFalse(self.is_free("J"))

    def test_a_shortcut_taken_at_startup_can_be_registered_later(self):
        self.assertTrue(self.take("K", self.module.HOTKEY_MODIFIERS[1]))
        try:
            events = self.module.WindowsEvents(self.app, int(self.window.winId()), "K")
            self.addCleanup(lambda: self.module._unregister_hotkeys(events.hotkey_ids))
            self.assertEqual(events.missing_shortcuts, ["Ctrl+Alt+Shift+K"])
        finally:
            self.module.user32.UnregisterHotKey(None, 99)
        events.register_missing_hotkeys("K")
        self.assertEqual(events.missing_shortcuts, [])
        self.assertFalse(self.is_free("K"))

    def test_a_failed_save_keeps_the_old_letter(self):
        with self.assertRaises(self.module.SettingsError):
            self.events.replace_hotkeys("K", Mock(side_effect=self.module.SettingsError("disk full")))
        self.assertTrue(self.is_free("K"))
        self.assertFalse(self.is_free("J"))


if __name__ == "__main__":
    unittest.main()
