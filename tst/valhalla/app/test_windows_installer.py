import ctypes
import sys
import unittest

from src.valhalla.app import windows_installer


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestInstallerHasStarted(unittest.TestCase):

    def test_follows_the_mutex_the_installer_creates(self):
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        self.assertFalse(windows_installer.has_started())
        mutex = kernel32.CreateMutexW(None, False, windows_installer.STARTED_MUTEX)
        self.assertTrue(windows_installer.has_started())
        kernel32.CloseHandle(ctypes.c_void_p(mutex))
        self.assertFalse(windows_installer.has_started())
