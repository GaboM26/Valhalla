import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QPushButton, QWidget

from src.valhalla.app import updater as updater_module
from src.valhalla.app.updater import Updater
from src.valhalla.updates import signing
from src.valhalla.version import VERSION

KEY = Ed25519PrivateKey.generate()
INSTALLER = b"new installer" * 1000
NEWER = "99.0.0"
DESCRIPTION_PATH = "/latest/download/update.json"
INSTALLER_PATH = f"/download/v{NEWER}/Valhalla-setup.exe"

app = QApplication.instance() or QApplication([])


def wait_for(condition, timeout_ms) -> bool:
    for _ in range(timeout_ms // 20):
        if condition():
            return True
        QTest.qWait(20)
    return False


class FakeGitHub(BaseHTTPRequestHandler):

    def do_GET(self):
        self.server.requested.append(self.path)
        if self.path == self.server.hold:
            self.server.released.wait(10)
        content = self.server.files.get(self.path)
        self.send_response(404 if content is None else 200)
        self.send_header("Content-Length", str(len(content or b"")))
        try:
            self.end_headers()
            self.wfile.write(content or b"")
        except ConnectionError:
            pass

    def log_message(self, *_):
        pass


class TestUpdater(unittest.TestCase):

    def setUp(self):
        self.github = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        self.github.files, self.github.requested = {}, []
        self.github.hold, self.github.released = None, threading.Event()
        threading.Thread(target=self.github.serve_forever, daemon=True).start()
        self.addCleanup(self.github.server_close)
        self.addCleanup(self.github.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name)
        self.windows = Mock()
        self.windows.has_started.return_value = False
        self.windows.start.return_value.poll.return_value = None
        for patcher in (patch.object(updater_module, "windows_installer", self.windows),
                        patch.object(tempfile, "tempdir", folder.name)):
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(QApplication, "quit")
        self.quit = patcher.start()
        self.addCleanup(patcher.stop)
        self.window = QWidget()
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        self.updater = Updater(self.window, f"http://127.0.0.1:{self.github.server_port}", signing.public_key_of(KEY))

    def publish(self, version, installer=INSTALLER, key=KEY):
        self.github.files = {DESCRIPTION_PATH: signing.sign(signing.describe(INSTALLER, version), key),
                             f"/download/v{version}/Valhalla-setup.exe": installer}

    def message(self) -> str:
        self.assertTrue(wait_for(lambda: self.window.findChildren(QMessageBox), 5000), "no message appeared")
        return self.window.findChild(QMessageBox).text()

    def test_stops_when_there_is_nothing_new(self):
        for version in (VERSION, "0.0.1"):
            with self.subTest(version=version):
                self.publish(version)
                self.updater.update()
                self.assertIn("You have the latest version", self.message())
                self.assertEqual(self.github.requested, [DESCRIPTION_PATH])
                self.window.findChild(QMessageBox).close()
                QTest.qWait(50)
                self.github.requested.clear()
        self.windows.start.assert_not_called()

    def test_installs_a_newer_version_and_quits_once_the_installer_runs(self):
        (self.temp / "valhalla-update-old").mkdir()
        self.publish(NEWER)
        self.updater.update()
        self.assertTrue(wait_for(lambda: self.windows.start.called, 5000))
        [path], _ = self.windows.start.call_args
        self.assertEqual(path.read_bytes(), INSTALLER)
        self.assertEqual(list(self.temp.iterdir()), [path.parent])
        QTest.qWait(500)
        self.quit.assert_not_called()
        self.windows.has_started.return_value = True
        self.assertTrue(wait_for(lambda: self.quit.called, 5000))

    def test_stays_open_when_the_admin_prompt_is_declined(self):
        self.windows.start.return_value.poll.return_value = 1
        self.publish(NEWER)
        self.updater.update()
        self.assertIn("not installed", self.message())
        self.quit.assert_not_called()

    def test_never_starts_an_installer_that_cannot_be_trusted(self):
        for problem, arguments, explanation in (
                ("wrong key", {"key": Ed25519PrivateKey.generate()}, "isn't signed"),
                ("same size, other contents", {"installer": INSTALLER[::-1]}, "doesn't match"),
                ("cut off", {"installer": INSTALLER[:-1]}, "doesn't match"),
                ("too long", {"installer": INSTALLER + b"!"}, "larger than it should be")):
            with self.subTest(problem):
                self.publish(NEWER, **arguments)
                self.updater.update()
                self.assertIn(explanation, self.message())
                self.window.findChild(QMessageBox).close()
                QTest.qWait(50)
                self.windows.start.assert_not_called()
                self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_huge_description_is_refused(self):
        self.github.files = {DESCRIPTION_PATH: b"x" * (updater_module.MAX_DESCRIPTION_BYTES + 1)}
        self.updater.update()
        self.assertIn("larger than it should be", self.message())

    def test_explains_a_failed_download_and_can_try_again(self):
        self.updater.update()
        self.assertIn("could not be downloaded", self.message())
        self.window.findChild(QMessageBox).close()
        QTest.qWait(50)
        self.publish(VERSION)
        self.updater.update()
        self.assertIn("latest version", self.message())

    def test_cancel_stops_quietly_at_any_point(self):
        self.publish(NEWER)
        for path in (DESCRIPTION_PATH, INSTALLER_PATH):
            with self.subTest(path):
                self.github.hold = path
                self.github.released.clear()
                self.github.requested.clear()
                self.updater.update()
                self.assertTrue(wait_for(lambda: path in self.github.requested, 5000))
                self.window.findChild(QProgressDialog).findChild(QPushButton).click()
                # The answer never comes, so only a real abort can end the update.
                self.assertTrue(wait_for(lambda: not self.window.findChildren(QProgressDialog), 2000))
                self.github.released.set()
                QTest.qWait(200)
                self.assertEqual(self.window.findChildren(QMessageBox), [])
                self.windows.start.assert_not_called()
