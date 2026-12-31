import time
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QStackedWidget, QSystemTrayIcon

from src.valhalla.app import app_language
from src.valhalla.app.clipboard import SecretClipboard
from src.valhalla.app.dialogs import SettingsDialog, run_dialog
from src.valhalla.app.pages import UnlockPage, VaultPage
from src.valhalla.app.settings_store import SettingsError, SettingsStore
from src.valhalla.app.updater import Updater
from src.valhalla.language import tr
from src.valhalla.models.settings import Settings
from src.valhalla.vault.store import VaultStore
from src.valhalla.vault.vault import Vault

IDLE_CHECK_SECONDS = 5
ICON_PATH = Path(__file__).with_name("valhalla.ico")
ACTIVITY_EVENTS = (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.Wheel)


class MainWindow(QStackedWidget):

    def __init__(self, store: VaultStore):
        super().__init__(windowTitle="Valhalla")
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.resize(420, 480)
        self._settings_store = SettingsStore(store.path)
        self._settings_problem = ""
        try:
            self.settings = self._settings_store.load()
        except SettingsError as error:
            self.settings = Settings()
            self._settings_problem = str(error)
        app_language.apply(self.settings.language)
        # Set by main.py on Windows, the only place with hotkeys.
        self.windows_events = None
        self._clipboard = SecretClipboard(self.settings.clear_clipboard_seconds, self)
        self.updater = Updater(self)
        self.unlock_page = UnlockPage(store)
        self.vault_page = None
        self.unlock_page.unlocked.connect(self._show_vault)
        self.addWidget(self.unlock_page)

        self._adding_after_unlock = False
        self._last_activity = 0.0
        self._unlocked_at = 0.0
        self._idle_check = QTimer(self, interval=IDLE_CHECK_SECONDS * 1000)
        self._idle_check.timeout.connect(self.lock_if_due)
        QApplication.instance().installEventFilter(self)

        self.tray = QSystemTrayIcon(self.windowIcon(), self, toolTip="Valhalla")
        self._tray_menu = QMenu()
        self._fill_tray_menu()
        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        if self._settings_problem:
            self.tray.showMessage("Valhalla", self._settings_problem)

    def _fill_tray_menu(self):
        self._tray_menu.clear()
        self._tray_menu.addAction(tr("Open"), self.bring_to_front)
        self._tray_menu.addAction(tr("Lock"), self.lock)
        self._tray_menu.addAction(tr("Quit"), QApplication.quit)

    def lock(self):
        self._adding_after_unlock = False
        self._idle_check.stop()
        if self.vault_page is not None:
            # done() skips the "discard changes?" question, which nobody may be there to answer.
            for dialog in self.vault_page.findChildren(QDialog):
                dialog.done(QDialog.DialogCode.Rejected)
            self.removeWidget(self.vault_page)
            self.vault_page.deleteLater()
            self.vault_page = None
        self.unlock_page.reset()

    # Compares clock readings because a plain timer would not count sleep. On Windows, monotonic() does.
    def lock_if_due(self):
        now = time.monotonic()
        idle_too_long = now - self._last_activity >= self.settings.auto_lock_minutes * 60
        password_again = (self.settings.password_again_hours > 0
                          and now - self._unlocked_at >= self.settings.password_again_hours * 3600)
        # Locking discards what is typed in an open dialog, so someone still using one can finish first.
        if idle_too_long or (password_again and QApplication.activeModalWidget() is None):
            self.lock()

    def on_windows_locked(self):
        if self.settings.lock_with_windows:
            self.lock()

    def save_settings(self, settings: Settings):
        def save():
            self._settings_store.save(settings)

        if settings.hotkey_letter != self.settings.hotkey_letter:
            self.windows_events.replace_hotkeys(settings.hotkey_letter, save)
        else:
            save()
            if self._missing_shortcuts():
                self.windows_events.register_missing_hotkeys(settings.hotkey_letter)
        self.settings = settings
        self._settings_problem = ""
        self._clipboard.set_clear_after(settings.clear_clipboard_seconds)

    def _missing_shortcuts(self) -> list:
        return self.windows_events.missing_shortcuts if self.windows_events is not None else []

    def bring_to_front(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        front = QApplication.activeModalWidget() or self
        front.raise_()
        front.activateWindow()
        if front is not self:
            return
        if self.vault_page is None:
            self.unlock_page.password.setFocus()
        else:
            self.vault_page.search.setFocus()
            self.vault_page.search.selectAll()

    def add_login(self):
        """Opens a new login from anywhere, after asking for the master password if needed."""
        if self.vault_page is not None:
            self.lock_if_due()
        self.bring_to_front()
        # An open dialog may hold something half typed.
        if QApplication.activeModalWidget() is not None:
            return
        if self.vault_page is None:
            self._adding_after_unlock = True
        else:
            self.vault_page.add_login()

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

    def hideEvent(self, event):
        self._adding_after_unlock = False
        self.unlock_page.clear_passwords()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if event.type() in ACTIVITY_EVENTS and self.vault_page is not None:
            self.lock_if_due()
            # Swallows the input that caused the lock, which could be a click on "Yes, delete".
            if self.vault_page is None:
                return True
            self._last_activity = time.monotonic()
        return super().eventFilter(watched, event)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.bring_to_front()

    def _open_settings(self):
        dialog = SettingsDialog(self.settings, self.save_settings, self.windows_events is not None, self.vault_page)
        previous_language = self.settings.language
        if run_dialog(dialog):
            if self.settings.language != previous_language:
                self._change_language()
            message = tr("Settings saved.")
            if self._missing_shortcuts():
                message += " " + tr("{shortcut} is still used by another program.",
                                    shortcut=self._missing_shortcuts()[0])
            self.vault_page.message.setText(message)

    # The unlock page needs nothing here: it sets its text whenever the vault locks.
    def _change_language(self):
        app_language.apply(self.settings.language)
        self._fill_tray_menu()
        old_page = self.vault_page
        self._show_vault_page(old_page.vault)
        self.removeWidget(old_page)
        old_page.deleteLater()

    def _show_vault(self, vault: Vault):
        self._show_vault_page(vault)
        self._last_activity = self._unlocked_at = time.monotonic()
        self._idle_check.start()
        if self._adding_after_unlock:
            self._adding_after_unlock = False
            self.vault_page.add_login()

    def _show_vault_page(self, vault: Vault):
        self.vault_page = VaultPage(vault, self._clipboard)
        self.vault_page.lock_requested.connect(self.lock)
        self.vault_page.settings_requested.connect(self._open_settings)
        self.vault_page.update_requested.connect(self.updater.update)
        # Hiding returns focus to the program the secret is for.
        self.vault_page.main_secret_copied.connect(self.hide)
        if self._settings_problem and not self.vault_page.message.text():
            self.vault_page.message.setText(self._settings_problem)
        self.addWidget(self.vault_page)
        self.setCurrentWidget(self.vault_page)
        self.vault_page.search.setFocus()
