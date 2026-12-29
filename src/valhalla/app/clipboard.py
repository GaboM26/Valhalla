from PySide6.QtCore import QMimeData, QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

CLEAR_AFTER_SECONDS = 120

# Windows reads these to keep a value out of clipboard history, cloud sync and clipboard managers.
WINDOWS_PRIVACY_FORMATS = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
)
DWORD_ZERO = bytes(4)


class SecretClipboard(QObject):
    cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._copied = None
        self._timer = QTimer(self, singleShot=True, interval=CLEAR_AFTER_SECONDS * 1000)
        self._timer.timeout.connect(self.clear)
        # Windows keeps the clipboard after the app exits.
        QGuiApplication.instance().aboutToQuit.connect(self.clear)

    def copy(self, text: str):
        data = QMimeData()
        data.setText(text)
        for name in WINDOWS_PRIVACY_FORMATS:
            data.setData(f'application/x-qt-windows-mime;value="{name}"', DWORD_ZERO)
        QGuiApplication.clipboard().setMimeData(data)
        self._copied = text
        self._timer.start()

    def clear(self):
        self._timer.stop()
        if self._copied is not None and QGuiApplication.clipboard().text() == self._copied:
            QGuiApplication.clipboard().clear()
        self._copied = None
        self.cleared.emit()
