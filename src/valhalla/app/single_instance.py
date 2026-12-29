import getpass
import hashlib
import os
import time
from pathlib import Path

from PySide6.QtCore import QDir, QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

CONNECT_ATTEMPTS = 10
CONNECT_TIMEOUT_MS = 500
CONNECT_RETRY_SECONDS = 0.2


class SingleInstance(QObject):
    """One running copy per user and vault file. Later copies ask the first one to show itself."""

    show_requested = Signal()

    def __init__(self, vault_path: Path, parent=None):
        super().__init__(parent)
        identity = f"{getpass.getuser()}|{os.path.normcase(vault_path.resolve())}"
        self._name = "valhalla-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        self._lock = QLockFile(QDir.temp().filePath(self._name + ".lock"))
        # By default a lock counts as abandoned after 30 seconds, even if its owner still runs.
        self._lock.setStaleLockTime(0)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)

    def claim(self) -> bool:
        if not self._lock.tryLock(0) and self._lock.error() == QLockFile.LockError.LockFailedError:
            return False
        QLocalServer.removeServer(self._name)
        self._server.listen(self._name)
        return True

    # Retries because the first copy may have claimed the vault but not be listening yet.
    def signal_running_copy(self) -> bool:
        for _ in range(CONNECT_ATTEMPTS):
            socket = QLocalSocket()
            socket.connectToServer(self._name)
            if socket.waitForConnected(CONNECT_TIMEOUT_MS):
                socket.disconnectFromServer()
                return True
            time.sleep(CONNECT_RETRY_SECONDS)
        return False

    def _on_connection(self):
        self._server.nextPendingConnection().deleteLater()
        self.show_requested.emit()
