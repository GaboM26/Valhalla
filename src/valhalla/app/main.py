import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from src.valhalla.app import app_language, smoke_test
from src.valhalla.app.single_instance import SingleInstance
from src.valhalla.app.window import MainWindow
from src.valhalla.language import tr
from src.valhalla.models.settings import SYSTEM_LANGUAGE
from src.valhalla.vault.store import VaultStore

ON_WINDOWS = sys.platform == "win32"
if ON_WINDOWS:
    from src.valhalla.app.windows_events import WindowsEvents, let_running_copy_take_focus


def default_vault_path() -> Path:
    data_folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(data_folder) / "Valhalla" / "vault.db"


def connect_windows_events(app: QApplication, window: MainWindow):
    events = WindowsEvents(app, int(window.winId()), window.settings.hotkey_letter, window)
    events.hotkey_pressed.connect(window.toggle)
    # Queued, because this opens a dialog and Windows is still delivering the key press.
    events.add_pressed.connect(window.add_login, Qt.ConnectionType.QueuedConnection)
    events.session_locked.connect(window.on_windows_locked)
    window.windows_events = events
    if events.missing_shortcuts:
        window.tray.showMessage("Valhalla", tr("{shortcut} is used by another program. Open Valhalla from here.",
                                               shortcut=events.missing_shortcuts[0]))
    if not events.watches_session:
        window.tray.showMessage("Valhalla", tr("Valhalla can't tell when Windows locks. "
                                               "Lock it from here before you leave."))


def main() -> int:
    parser = argparse.ArgumentParser(description="Valhalla password vault")
    parser.add_argument("--vault", type=Path, default=default_vault_path(), help="path to the vault file")
    parser.add_argument("--smoke-test", action="store_true", help="check this build and exit")
    arguments = parser.parse_args()
    app = QApplication(sys.argv[:1])
    if arguments.smoke_test:
        return smoke_test.run(app)
    # Until the window reads the saved choice.
    app_language.apply(SYSTEM_LANGUAGE)

    instance = SingleInstance(arguments.vault)
    if ON_WINDOWS:
        let_running_copy_take_focus()
    if not instance.claim():
        if instance.signal_running_copy():
            return 0
        QMessageBox.warning(None, "Valhalla", tr("Valhalla is already running but isn't responding. "
                                                 "Close it in Task Manager and try again."))
        return 1

    app.setQuitOnLastWindowClosed(not QSystemTrayIcon.isSystemTrayAvailable())
    window = MainWindow(VaultStore(arguments.vault))
    instance.show_requested.connect(window.bring_to_front)
    if ON_WINDOWS:
        connect_windows_events(app, window)
    window.bring_to_front()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
