import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QWidget

from src.valhalla.app import windows_installer
from src.valhalla.language import tr
from src.valhalla.updates import signing
from src.valhalla.updates.signing import UntrustedUpdateError
from src.valhalla.version import VERSION

RELEASES_URL = "https://github.com/GaboM26/Valhalla/releases"
MAX_DESCRIPTION_BYTES = 10_000
STALLED_AFTER_MS = 30_000
START_CHECK_MS = 200
TOO_LARGE = "tooLarge"
DOWNLOAD_FOLDER = "valhalla-update-"


class Updater(QObject):
    """Installs the latest release if it is newer. Goes online only when asked to."""

    def __init__(self, window: QWidget, releases_url: str = RELEASES_URL, public_key: str = signing.PUBLIC_KEY):
        super().__init__(window)
        self._window = window
        self._releases_url = releases_url
        self._public_key = public_key
        self._network = QNetworkAccessManager(self)
        self._progress = None
        self._installer_process = None
        self._start_check = QTimer(self, interval=START_CHECK_MS)
        self._start_check.timeout.connect(self._quit_once_installer_started)

    def update(self):
        if self._progress is not None:
            return
        self._progress = QProgressDialog(tr("Checking for updates…"), tr("Cancel"), 0, 0, self._window)
        self._progress.setWindowTitle("Valhalla")
        self._progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._progress.show()
        self._get("latest/download/update.json", MAX_DESCRIPTION_BYTES, self._on_description)

    def _get(self, path: str, max_bytes: int, on_success):
        request = QNetworkRequest(QUrl(f"{self._releases_url}/{path}"))
        request.setTransferTimeout(STALLED_AFTER_MS)
        reply = self._network.get(request)
        reply.downloadProgress.connect(lambda received, _total: self._on_progress(reply, received, max_bytes))
        reply.finished.connect(lambda: self._on_finished(reply, on_success))
        self._progress.canceled.connect(reply.abort)

    def _on_progress(self, reply: QNetworkReply, received: int, max_bytes: int):
        if received > max_bytes:
            reply.setProperty(TOO_LARGE, True)
            reply.abort()
        elif self._progress is not None and self._progress.maximum() > 0:
            self._progress.setValue(received)

    def _on_finished(self, reply: QNetworkReply, on_success):
        reply.deleteLater()
        if self._progress.wasCanceled():
            self._finish()
        elif reply.property(TOO_LARGE):
            self._finish(tr("The download is larger than it should be, so it was not installed."))
        elif reply.error() != QNetworkReply.NetworkError.NoError:
            self._finish(tr("The update could not be downloaded: {error}", error=reply.errorString()))
        else:
            try:
                on_success(reply.readAll().data())
            except UntrustedUpdateError as error:
                self._finish(str(error))
            except OSError as error:
                self._finish(tr("The update could not be started: {error}", error=error))

    def _on_description(self, data: bytes):
        release = signing.read_signed(data, self._public_key)
        if not release.is_newer_than(VERSION):
            self._finish(tr("You have the latest version ({version}).", version=VERSION))
            return
        self._progress.setLabelText(tr("Downloading version {version}…", version=release.version))
        self._progress.setMaximum(release.size)
        self._get(f"download/v{release.version}/Valhalla-setup.exe", release.size,
                  lambda installer: self._install(installer, release))

    def _install(self, installer: bytes, release):
        signing.check_installer(installer, release)
        for leftover in Path(tempfile.gettempdir()).glob(f"{DOWNLOAD_FOLDER}*"):
            shutil.rmtree(leftover, ignore_errors=True)
        # A new folder, because the installer could load a file that someone left beside it.
        path = Path(tempfile.mkdtemp(prefix=DOWNLOAD_FOLDER)) / "Valhalla-setup.exe"
        path.write_bytes(installer)
        self._installer_process = windows_installer.start(path)
        self._progress.setLabelText(tr("Waiting for you to allow the installer…"))
        self._progress.setCancelButton(None)
        self._progress.setMaximum(0)
        self._start_check.start()

    # Staying open until then means that saying no to the admin prompt changes nothing.
    def _quit_once_installer_started(self):
        if windows_installer.has_started():
            self._finish()
            QApplication.quit()
        elif self._installer_process.poll() is not None:
            self._finish(tr("The update was not installed."))

    def _finish(self, message: str = ""):
        self._start_check.stop()
        self._progress.deleteLater()
        self._progress = None
        if message:
            box = QMessageBox(QMessageBox.Icon.Information, "Valhalla", message,
                              QMessageBox.StandardButton.Ok, self._window)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.open()
