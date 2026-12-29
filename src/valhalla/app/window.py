from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QStackedWidget, QSystemTrayIcon

from src.valhalla.app.clipboard import SecretClipboard
from src.valhalla.app.pages import UnlockPage, VaultPage
from src.valhalla.vault.store import VaultStore
from src.valhalla.vault.vault import Vault

AUTO_LOCK_MINUTES = 5
ICON_PATH = Path(__file__).with_name("valhalla.ico")
ACTIVITY_EVENTS = (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.Wheel)


class MainWindow(QStackedWidget):

    def __init__(self, store: VaultStore):
        super().__init__(windowTitle="Valhalla")
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.resize(420, 480)
        self._clipboard = SecretClipboard(self)
        self.unlock_page = UnlockPage(store)
        self.vault_page = None
        self.unlock_page.unlocked.connect(self._show_vault)
        self.addWidget(self.unlock_page)

        self.auto_lock = QTimer(self, singleShot=True, interval=AUTO_LOCK_MINUTES * 60 * 1000)
        self.auto_lock.timeout.connect(self.lock)
        QApplication.instance().installEventFilter(self)

        self.tray = QSystemTrayIcon(self.windowIcon(), self, toolTip="Valhalla")
        self._tray_menu = QMenu()
        self._tray_menu.addAction("Open", self.bring_to_front)
        self._tray_menu.addAction("Lock", self.lock)
        self._tray_menu.addAction("Quit", QApplication.quit)
        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def lock(self):
        self.auto_lock.stop()
        if self.vault_page is not None:
            # done() skips the "discard changes?" question, which nobody may be there to answer.
            for dialog in self.vault_page.findChildren(QDialog):
                dialog.done(QDialog.DialogCode.Rejected)
            self.removeWidget(self.vault_page)
            self.vault_page.deleteLater()
            self.vault_page = None
        self.unlock_page.reset()

    def bring_to_front(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        if self.vault_page is None:
            self.unlock_page.password.setFocus()
        else:
            self.vault_page.search.setFocus()
            self.vault_page.search.selectAll()

    def toggle(self):
        if self.isActiveWindow():
            self.hide()
        else:
            self.bring_to_front()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if event.type() in ACTIVITY_EVENTS and self.vault_page is not None:
            self.auto_lock.start()
        return super().eventFilter(watched, event)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.bring_to_front()

    def _show_vault(self, vault: Vault):
        self.vault_page = VaultPage(vault, self._clipboard)
        self.vault_page.lock_requested.connect(self.lock)
        # Hiding returns focus to the program the secret is for.
        self.vault_page.main_secret_copied.connect(self.hide)
        self.addWidget(self.vault_page)
        self.setCurrentWidget(self.vault_page)
        self.vault_page.search.setFocus()
        self.auto_lock.start()
