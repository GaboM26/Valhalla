import getpass
import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

CONNECT_TIMEOUT_MS = 500


class SingleInstance(QObject):
    """One running copy per user and vault file. Later copies ask the first one to show itself."""

    show_requested = Signal()

    def __init__(self, vault_path: Path, parent=None):
        super().__init__(parent)
        identity = f"{getpass.getuser()}|{vault_path.absolute()}"
        self._name = "valhalla-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)

    def signal_running_copy(self) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        connected = socket.waitForConnected(CONNECT_TIMEOUT_MS)
        socket.disconnectFromServer()
        return connected

    def listen(self) -> bool:
        QLocalServer.removeServer(self._name)
        return self._server.listen(self._name)

    def _on_connection(self):
        self._server.nextPendingConnection().deleteLater()
        self.show_requested.emit()
