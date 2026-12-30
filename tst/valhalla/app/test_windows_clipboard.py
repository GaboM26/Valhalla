import os
import subprocess
import sys
import unittest

CHECK_PRIVACY_FORMATS = """
import ctypes
from ctypes import wintypes
from PySide6.QtWidgets import QApplication
from src.valhalla.app.clipboard import WINDOWS_PRIVACY_FORMATS, SecretClipboard

user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
user32.GetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wintypes.HANDLE], ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]

app = QApplication([])
clipboard = SecretClipboard(clear_after_seconds=120)
clipboard.copy("secret")
app.processEvents()
assert user32.OpenClipboard(None)
for name in WINDOWS_PRIVACY_FORMATS:
    handle = user32.GetClipboardData(user32.RegisterClipboardFormatW(name))
    assert handle, name + " is missing"
    assert ctypes.string_at(kernel32.GlobalLock(handle), 4) == bytes(4), name + " is not zero"
    kernel32.GlobalUnlock(handle)
user32.CloseClipboard()
clipboard.clear()
assert app.clipboard().text() == ""
"""


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("CI"), "overwrites the real Windows clipboard")
class TestWindowsClipboard(unittest.TestCase):

    def test_secrets_are_kept_out_of_clipboard_history(self):
        result = subprocess.run([sys.executable, "-c", CHECK_PRIVACY_FORMATS], capture_output=True, text=True,
                                env={**os.environ, "QT_QPA_PLATFORM": "windows"}, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
