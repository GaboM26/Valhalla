import ctypes
import os
import subprocess
import sys
from pathlib import Path

# installer/valhalla.iss creates this once the user has allowed it to run as admin.
STARTED_MUTEX = "ValhallaSetupStarted"
SYNCHRONIZE = 0x00100000
ERROR_ACCESS_DENIED = 5


def start(installer: Path) -> subprocess.Popen:
    if sys.platform != "win32":
        raise OSError("updates need Windows")
    # Otherwise the installer, and the new version it starts, would load libraries from this version.
    ctypes.WinDLL("kernel32").SetDllDirectoryW(None)
    environment = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    return subprocess.Popen([str(installer), "/SILENT", "/NORESTART", "/relaunch=1"], env=environment)


def has_started() -> bool:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenMutexW(SYNCHRONIZE, False, STARTED_MUTEX)
    if handle:
        kernel32.CloseHandle(handle)
        return True
    return ctypes.get_last_error() == ERROR_ACCESS_DENIED
