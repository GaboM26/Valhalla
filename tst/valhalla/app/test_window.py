import gc
import json
import os
import tempfile
import time
import unittest
import weakref
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSystemTrayIcon,
)

from src.valhalla import language
from src.valhalla.app import app_language, main
from src.valhalla.app.dialogs import ChangeMasterPasswordDialog, EntryDialog, SettingsDialog, confirm
from src.valhalla.app.settings_store import SettingsError, SettingsStore
from src.valhalla.app.pages import VaultPage
from src.valhalla.app.single_instance import SingleInstance
from src.valhalla.app.window import MainWindow
from src.valhalla.models.entry import ApiCredential, Entry, Login, SecretKey
from src.valhalla.models.settings import Settings
from src.valhalla.vault.store import VaultStore, VaultStoreError
from src.valhalla.vault.vault import Vault

AUTO_LOCK_SECONDS = Settings().auto_lock_minutes * 60
MASTER_PASSWORD = "correct horse battery"
MAIL = Entry(name="Mail", contents=Login(username="gabo", password="mail-secret"), notes="recovery-code")
BILLING = Entry(name="Billing", contents=ApiCredential(client_id="abc", client_secret="billing-secret"))

app = QApplication.instance() or QApplication([])


class WindowTestCase(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = VaultStore(Path(folder.name) / "vault.db")
        QApplication.clipboard().clear()
        # These tests check English text, also on a PC in another language.
        self.set_system_languages("en-US")
        self.addCleanup(app_language.apply, language.ENGLISH)

    def set_system_languages(self, *tags):
        patcher = patch.object(app_language.QLocale, "uiLanguages", return_value=list(tags))
        patcher.start()
        self.addCleanup(patcher.stop)

    def open_window(self, *entries) -> MainWindow:
        return self.open_window_on(Vault.create(self.store, MASTER_PASSWORD), *entries)

    def open_window_on(self, vault, *entries) -> MainWindow:
        for entry in entries:
            vault.save(entry)
        window = MainWindow(self.store)
        window.show()
        self.addCleanup(window.close)
        self.submit(window, MASTER_PASSWORD)
        return window

    @staticmethod
    def submit(window, password, confirmation=""):
        window.unlock_page.password.setText(password)
        window.unlock_page.confirmation.setText(confirmation)
        QTest.keyClick(window.unlock_page.password, Qt.Key.Key_Return)

    @staticmethod
    def at_seconds_from_now(seconds):
        return patch("src.valhalla.app.window.time.monotonic", return_value=time.monotonic() + seconds)


class TestUnlocking(WindowTestCase):

    def test_first_run_creates_a_vault_only_when_passwords_match(self):
        window = MainWindow(self.store)
        self.submit(window, MASTER_PASSWORD, "different")
        self.assertIsNone(self.store.load_header())
        self.submit(window, MASTER_PASSWORD, MASTER_PASSWORD)
        self.assertIsNotNone(window.vault_page)

    def test_wrong_password_stays_locked(self):
        Vault.create(self.store, MASTER_PASSWORD)
        window = MainWindow(self.store)
        self.submit(window, "wrong password")
        self.assertIsNone(window.vault_page)
        self.assertIn("Wrong master password", window.unlock_page.message.text())

    def test_an_unreadable_file_blocks_creation(self):
        self.store.path.write_bytes(b"not a database" * 100)
        window = MainWindow(self.store)
        self.submit(window, MASTER_PASSWORD, MASTER_PASSWORD)
        self.assertIsNone(window.vault_page)
        self.assertEqual(self.store.path.read_bytes(), b"not a database" * 100)

    def test_locking_clears_the_window(self):
        window = self.open_window(MAIL)
        window.vault_page.lock_requested.emit()
        self.assertIsNone(window.vault_page)
        self.assertIs(window.currentWidget(), window.unlock_page)
        self.assertEqual(window.unlock_page.password.text(), "")

    def test_unlocking_works_again_after_a_temporary_file_error(self):
        window = self.open_window(MAIL)
        with patch.object(VaultStore, "load_header", side_effect=VaultStoreError("database is locked")):
            window.lock()
        self.assertIn("database is locked", window.unlock_page.message.text())
        self.submit(window, MASTER_PASSWORD)
        self.assertIsNotNone(window.vault_page)

    def test_locking_closes_an_edited_dialog_without_asking(self):
        window = self.open_window(MAIL)

        def type_then_lock():
            window.vault_page.findChild(EntryDialog).name.setText("Half typed")
            window.lock()

        QTimer.singleShot(50, type_then_lock)
        window.vault_page.edit_button.click()
        self.assertIsNone(window.vault_page)
        self.assertEqual(Vault.open(self.store, MASTER_PASSWORD).entries()[0].name, "Mail")

    def test_locking_during_a_backup_prompt_writes_nothing(self):
        window = self.open_window(MAIL)
        destination = self.store.path.with_name("backup.db")

        def lock_then_choose(*_):
            window.lock()
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            return str(destination), ""

        with patch.object(QFileDialog, "getSaveFileName", side_effect=lock_then_choose):
            window.vault_page._back_up()
        self.assertFalse(destination.exists())


class TestBrowsing(WindowTestCase):

    def test_search_then_enter_copies_the_secret(self):
        page = self.open_window(MAIL, BILLING).vault_page
        QTest.keyClicks(page.search, "mail")
        QTest.keyClick(page.search, Qt.Key.Key_Return)
        self.assertEqual(QApplication.clipboard().text(), "mail-secret")

    def test_enter_prefers_the_secret_over_the_client_id(self):
        page = self.open_window(BILLING).vault_page
        QTest.keyClick(page.search, Qt.Key.Key_Return)
        self.assertEqual(QApplication.clipboard().text(), "billing-secret")

    def test_arrow_keys_move_the_selection_from_the_search_box(self):
        page = self.open_window(MAIL, BILLING).vault_page
        self.assertEqual(page.selected_entry().name, "Billing")
        QTest.keyClick(page.search, Qt.Key.Key_Down)
        self.assertEqual(page.selected_entry().name, "Mail")

    def test_search_matches_visible_fields_but_never_secrets(self):
        page = self.open_window(MAIL, BILLING).vault_page
        page.search.setText("gabo")
        self.assertEqual(page.list.count(), 1)
        page.search.setText("mail-secret")
        self.assertEqual(page.list.count(), 0)

    def test_secrets_are_not_shown(self):
        window = self.open_window(MAIL)
        shown = " ".join(label.text() for label in window.findChildren(QLabel))
        self.assertIn("gabo", shown)
        self.assertNotIn("mail-secret", shown)
        self.assertNotIn("recovery-code", shown)

    def test_enter_without_a_match_copies_nothing(self):
        page = self.open_window(MAIL).vault_page
        page.search.setText("nothing like this")
        QTest.keyClick(page.search, Qt.Key.Key_Return)
        self.assertEqual(QApplication.clipboard().text(), "")

    def test_delete_needs_confirmation(self):
        page = self.open_window(MAIL).vault_page
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
            page.delete_button.click()
        self.assertEqual(page.list.count(), 1)
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
            page.delete_button.click()
        self.assertEqual(page.list.count(), 0)


class TestDialogs(WindowTestCase):

    def setUp(self):
        super().setUp()
        self.vault = Vault.create(self.store, MASTER_PASSWORD)

    def test_adding_api_credentials(self):
        dialog = EntryDialog(self.vault, Entry(contents=ApiCredential()))
        dialog.name.setText("Billing")
        dialog.inputs["api_key"].setText("key")
        dialog.accept()
        self.assertEqual(self.vault.entries()[0].contents, ApiCredential(api_key="key"))

    def test_adding_a_secret_key(self):
        dialog = EntryDialog(self.vault, Entry(contents=SecretKey()))
        self.assertEqual(list(dialog.inputs), ["key"])
        self.assertEqual(dialog.inputs["key"].echoMode(), QLineEdit.EchoMode.Password)
        dialog.name.setText("Signing")
        dialog.inputs["key"].setText("signing-secret")
        dialog.accept()
        reopened = Vault.open(self.store, MASTER_PASSWORD).entries()[0]
        self.assertEqual(reopened.contents, SecretKey(key="signing-secret"))

    def test_generating_a_password_fills_only_the_password(self):
        dialog = EntryDialog(self.vault, Entry(contents=Login(username="gabo")))
        dialog.generate.click()
        self.assertEqual(len(dialog.inputs["password"].text()), 20)
        self.assertEqual(dialog.inputs["password"].echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(dialog.inputs["username"].text(), "gabo")
        self.assertEqual(self.vault.entries(), [])

    def test_replacing_a_saved_password_asks_first(self):
        dialog = EntryDialog(self.vault, self.vault.save(MAIL))
        with patch("src.valhalla.app.dialogs.confirm", side_effect=[False, True]) as confirm:
            dialog.generate.click()
            self.assertEqual(dialog.inputs["password"].text(), "mail-secret")
            dialog.generate.click()
            self.assertNotEqual(dialog.inputs["password"].text(), "mail-secret")
            dialog.generate.click()
        self.assertEqual(confirm.call_count, 2)

    def test_editing_notes_survives_reopening(self):
        dialog = EntryDialog(self.vault, self.vault.save(MAIL))
        dialog.notes.setPlainText("new-code")
        dialog.accept()
        reopened = Vault.open(self.store, MASTER_PASSWORD).entries()[0]
        self.assertEqual(reopened.notes.get_secret_value(), "new-code")
        self.assertEqual(reopened.contents, MAIL.contents)

    def test_an_invalid_entry_keeps_the_dialog_open(self):
        dialog = EntryDialog(self.vault, Entry(contents=Login()))
        dialog.show()
        dialog.accept()
        self.assertTrue(dialog.isVisible())
        self.assertNotEqual(dialog.error.text(), "")
        self.assertEqual(self.vault.entries(), [])

    def test_closing_asks_before_discarding_changes(self):
        dialog = EntryDialog(self.vault, MAIL)
        dialog.show()
        dialog.name.setText("Changed")
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
            dialog.reject()
        self.assertTrue(dialog.isVisible())
        dialog.name.setText("Mail")
        dialog.reject()
        self.assertFalse(dialog.isVisible())

    def test_closed_dialogs_do_not_keep_secrets_alive(self):
        window = self.open_window_on(self.vault, MAIL)
        QTimer.singleShot(50, lambda: window.vault_page.findChild(EntryDialog).reject())
        window.vault_page.edit_button.click()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(window.vault_page.findChildren(QDialog), [])

    def test_secret_inputs_are_masked(self):
        dialog = EntryDialog(self.vault, MAIL)
        self.assertEqual(dialog.inputs["password"].echoMode(), QLineEdit.EchoMode.Password)

    def test_changing_the_master_password(self):
        dialog = ChangeMasterPasswordDialog(self.vault)
        dialog.current.setText(MASTER_PASSWORD)
        dialog.new.setText("a brand new password")
        dialog.confirmation.setText("a typo")
        dialog.accept()
        Vault.open(self.store, MASTER_PASSWORD)
        dialog.confirmation.setText("a brand new password")
        dialog.accept()
        Vault.open(self.store, "a brand new password")


class TestStayingInTheBackground(WindowTestCase):

    def test_locks_after_the_idle_time_and_not_before(self):
        window = self.open_window(MAIL)
        with self.at_seconds_from_now(AUTO_LOCK_SECONDS - 1):
            window.lock_if_due()
            self.assertIsNotNone(window.vault_page)
            QTest.keyClick(window.vault_page.search, Qt.Key.Key_A)
        with self.at_seconds_from_now(AUTO_LOCK_SECONDS + 1):
            window.lock_if_due()
            self.assertIsNotNone(window.vault_page)
        with self.at_seconds_from_now(2 * AUTO_LOCK_SECONDS):
            window.lock_if_due()
        self.assertIsNone(window.vault_page)

    def test_a_key_press_after_the_idle_time_locks_instead_of_extending(self):
        window = self.open_window(MAIL)
        with self.at_seconds_from_now(AUTO_LOCK_SECONDS + 1):
            QTest.keyClick(window.vault_page.search, Qt.Key.Key_A)
        self.assertIsNone(window.vault_page)

    def test_the_input_that_triggers_the_lock_does_nothing_else(self):
        window = self.open_window(MAIL)
        with self.at_seconds_from_now(AUTO_LOCK_SECONDS + 1):
            QTest.keyClick(window.vault_page.search, Qt.Key.Key_Return)
        self.assertIsNone(window.vault_page)
        self.assertEqual(QApplication.clipboard().text(), "")
        self.assertEqual(window.unlock_page.message.text(), "")

    def test_waking_up_to_a_delete_prompt_does_not_delete(self):
        window = self.open_window(MAIL)

        def confirm_after_the_idle_time():
            yes = window.vault_page.findChild(QMessageBox).button(QMessageBox.StandardButton.Yes)
            with self.at_seconds_from_now(AUTO_LOCK_SECONDS + 1):
                QTest.mouseClick(yes, Qt.MouseButton.LeftButton)

        QTimer.singleShot(50, confirm_after_the_idle_time)
        window.vault_page.delete_button.click()
        self.assertIsNone(window.vault_page)
        self.assertEqual(len(Vault.open(self.store, MASTER_PASSWORD).entries()), 1)

    def test_the_idle_check_locks_even_with_a_dialog_open(self):
        window = self.open_window(MAIL)
        window._idle_check.start(50)
        with self.at_seconds_from_now(AUTO_LOCK_SECONDS + 1):
            window.vault_page.edit_button.click()
        self.assertIsNone(window.vault_page)

    def test_hiding_clears_a_half_typed_master_password(self):
        window = MainWindow(self.store)
        window.show()
        QTest.keyClicks(window.unlock_page.password, "half")
        QTest.keyClick(window.unlock_page.password, Qt.Key.Key_Escape)
        self.assertFalse(window.isVisible())
        self.assertEqual(window.unlock_page.password.text(), "")

    def test_enter_hides_the_window_but_a_copy_button_does_not(self):
        window = self.open_window(MAIL)
        window.vault_page.copy_field("username")
        self.assertTrue(window.isVisible())
        QTest.keyClick(window.vault_page.search, Qt.Key.Key_Return)
        self.assertFalse(window.isVisible())
        self.assertEqual(QApplication.clipboard().text(), "mail-secret")

    def test_escape_hides_and_the_window_can_come_back(self):
        window = self.open_window(MAIL)
        QTest.keyClick(window.vault_page.search, Qt.Key.Key_Escape)
        self.assertFalse(window.isVisible())
        window.bring_to_front()
        self.assertTrue(window.isVisible())


class FakeWindowsEvents(QObject):
    hotkey_pressed = Signal()
    add_pressed = Signal()
    session_locked = Signal()

    def __init__(self, _app, _window_handle, _letter, parent=None):
        super().__init__(parent)
        self.missing_shortcuts, self.watches_session = [], True
        self.free_letters = "ABC"

    def register_missing_hotkeys(self, letter):
        if letter in self.free_letters:
            self.missing_shortcuts = []

    def replace_hotkeys(self, letter, commit):
        if letter not in self.free_letters:
            raise SettingsError("taken")
        commit()


class TestSettings(WindowTestCase):

    def connect_windows(self, window) -> FakeWindowsEvents:
        with patch.object(main, "WindowsEvents", FakeWindowsEvents, create=True):
            main.connect_windows_events(app, window)
        return window.windows_events

    @staticmethod
    def save_unchanged_settings(window):
        def save():
            dialog = window.vault_page.findChild(SettingsDialog)
            dialog.accept()
            if dialog.isVisible():
                dialog.reject()

        QTimer.singleShot(50, save)
        window.vault_page.settings_requested.emit()

    def open_window_with(self, **settings) -> MainWindow:
        SettingsStore(self.store.path).save(Settings(**settings))
        return self.open_window(MAIL)

    def test_changes_apply_at_once_and_after_a_restart(self):
        window = self.open_window(MAIL)

        def change():
            dialog = window.vault_page.findChild(SettingsDialog)
            dialog.auto_lock.setValue(1)
            dialog.clear_clipboard.setValue(30)
            dialog.accept()

        QTimer.singleShot(50, change)
        window.vault_page.settings_requested.emit()
        self.assertEqual(window.vault_page.message.text(), "Settings saved.")
        window.vault_page.copy_field("password")
        self.assertIn("30 seconds", window.vault_page.message.text())
        self.assertEqual(window._clipboard._timer.interval(), 30_000)
        self.assertEqual(MainWindow(self.store).settings, Settings(auto_lock_minutes=1, clear_clipboard_seconds=30))
        with self.at_seconds_from_now(61):
            window.lock_if_due()
        self.assertIsNone(window.vault_page)

    def test_cancel_changes_nothing(self):
        window = self.open_window(MAIL)

        def cancel():
            dialog = window.vault_page.findChild(SettingsDialog)
            dialog.auto_lock.setValue(1)
            dialog.reject()

        QTimer.singleShot(50, cancel)
        window.vault_page.settings_requested.emit()
        self.assertEqual(window.settings, Settings())
        self.assertFalse(SettingsStore(self.store.path).path.exists())

    def test_locking_closes_the_settings(self):
        window = self.open_window(MAIL)
        QTimer.singleShot(50, window.lock)
        window.vault_page.settings_requested.emit()
        self.assertIsNone(window.vault_page)

    def test_asks_for_the_password_again_even_while_in_use(self):
        window = self.open_window_with(password_again_hours=1, auto_lock_minutes=60)
        for minutes in (30, 59):
            with self.at_seconds_from_now(minutes * 60):
                QTest.keyClick(window.vault_page.search, Qt.Key.Key_A)
                self.assertIsNotNone(window.vault_page)
        with self.at_seconds_from_now(3601):
            QTest.keyClick(window.vault_page.search, Qt.Key.Key_A)
        self.assertIsNone(window.vault_page)

    def test_asking_again_waits_for_an_open_dialog_but_the_idle_lock_does_not(self):
        window = self.open_window_with(password_again_hours=1, auto_lock_minutes=60)

        open_after_the_limit = []

        def keep_typing_past_the_limit():
            dialog = window.vault_page.findChild(EntryDialog)
            name = dialog.name
            with self.at_seconds_from_now(59 * 60):
                QTest.keyClick(name, Qt.Key.Key_A)
            with self.at_seconds_from_now(3601):
                QTest.keyClick(name, Qt.Key.Key_B)
            open_after_the_limit.append(window.vault_page is not None)
            # The extra second is for Windows, where both readings can be the same and rounding falls just short.
            with self.at_seconds_from_now(3601 + 3601):
                window.lock_if_due()
            # An open dialog would keep the test waiting instead of failing.
            if window.vault_page is not None:
                dialog.done(QDialog.DialogCode.Rejected)

        QTimer.singleShot(50, keep_typing_past_the_limit)
        window.vault_page.edit_button.click()
        self.assertEqual(open_after_the_limit, [True])
        self.assertIsNone(window.vault_page)

    def test_locking_with_windows_can_be_turned_off(self):
        window = self.open_window_with(lock_with_windows=False)
        events = self.connect_windows(window)
        events.session_locked.emit()
        self.assertIsNotNone(window.vault_page)
        window.save_settings(Settings())
        events.session_locked.emit()
        self.assertIsNone(window.vault_page)

    def test_a_damaged_or_out_of_range_file_means_defaults_and_a_message(self):
        path = SettingsStore(self.store.path).path
        for content in ("not json", '{"auto_lock_minutes": 100000}', '{"clear_clipboard_seconds": 0}',
                        '{"hotkey_letter": "VV"}',
                        '{"password_again_hours": 25}', '{"lock_with_windows": "no"}'):
            with self.subTest(content=content), patch.object(QSystemTrayIcon, "showMessage") as message:
                path.write_text(content)
                self.assertEqual(MainWindow(self.store).settings, Settings())
                message.assert_called_once()
                self.assertEqual(path.read_text(), content)
        window = self.open_window(MAIL)
        self.assertIn("could not be read", window.vault_page.message.text())
        window.save_settings(Settings())
        window.lock()
        self.submit(window, MASTER_PASSWORD)
        self.assertEqual(window.vault_page.message.text(), "")

    def test_settings_from_a_newer_version_keep_the_known_ones(self):
        SettingsStore(self.store.path).path.write_text(json.dumps({"auto_lock_minutes": 9, "from_the_future": 1}))
        self.assertEqual(MainWindow(self.store).settings, Settings(auto_lock_minutes=9))

    def test_a_failed_save_keeps_the_dialog_open_and_the_old_settings(self):
        window = self.open_window(MAIL)
        dialog = SettingsDialog(window.settings, window.save_settings, False, window.vault_page)
        dialog.show()
        dialog.auto_lock.setValue(60)
        with patch("src.valhalla.app.settings_store.os.replace", side_effect=OSError("disk full")):
            dialog.accept()
        self.assertTrue(dialog.isVisible())
        self.assertIn("disk full", dialog.error.text())
        self.assertEqual(window.settings, Settings())

    def test_only_a_changed_letter_replaces_the_hotkey(self):
        window = self.open_window(MAIL)
        self.connect_windows(window)
        window.save_settings(Settings(auto_lock_minutes=2))
        with self.assertRaises(SettingsError):
            window.save_settings(Settings(hotkey_letter="K"))
        self.assertEqual(window.settings, Settings(auto_lock_minutes=2))
        self.assertEqual(SettingsStore(self.store.path).load(), window.settings)
        window.save_settings(Settings(hotkey_letter="A"))
        self.assertEqual(SettingsStore(self.store.path).load(), Settings(hotkey_letter="A"))

    def test_saving_retries_a_hotkey_that_was_taken_at_startup(self):
        window = self.open_window_with(hotkey_letter="K")
        events = self.connect_windows(window)
        events.missing_shortcuts = ["Ctrl+Alt+K"]
        self.save_unchanged_settings(window)
        self.assertIn("Ctrl+Alt+K is still used", window.vault_page.message.text())
        events.free_letters = "K"
        self.save_unchanged_settings(window)
        self.assertEqual(events.missing_shortcuts, [])
        self.assertEqual(window.vault_page.message.text(), "Settings saved.")

    def test_the_dialog_keeps_every_field(self):
        settings = Settings(auto_lock_minutes=7, password_again_hours=3, clear_clipboard_seconds=45,
                            lock_with_windows=False, hotkey_letter="K")
        saved = []
        SettingsDialog(settings, saved.append, True).accept()
        self.assertEqual(saved, [settings])

    def test_a_typed_number_moves_to_the_nearest_allowed_one(self):
        dialog = SettingsDialog(Settings(), Mock(), True)
        dialog.clear_clipboard.lineEdit().setText("5 s")
        dialog.clear_clipboard.interpretText()
        self.assertEqual(dialog.clear_clipboard.value(), 10)

    def test_a_shorter_clipboard_time_applies_to_what_is_already_copied(self):
        window = self.open_window_with(clear_clipboard_seconds=200)
        window.vault_page.copy_field("password")
        timer = window._clipboard._timer
        self.assertGreater(timer.remainingTime(), 190_000)
        window.save_settings(Settings(clear_clipboard_seconds=20))
        self.assertLess(timer.remainingTime(), 25_000)
        window.save_settings(Settings(clear_clipboard_seconds=300))
        self.assertLess(timer.remainingTime(), 25_000)


class TestAddingFromAnywhere(WindowTestCase):

    def fill_in(self, window, name):
        def fill():
            dialog = window.vault_page.findChild(EntryDialog)
            dialog.name.setText(name)
            dialog.inputs["password"].setText(f"{name}-secret")
            dialog.accept()

        QTimer.singleShot(50, fill)

    def test_a_new_login_is_selected_so_enter_copies_it(self):
        window = self.open_window(MAIL, BILLING)
        window.vault_page.search.setText("bill")
        window.hide()
        self.fill_in(window, "Zoo")
        window.add_login()
        self.assertTrue(window.isVisible())
        self.assertEqual(window.vault_page.list.count(), 3)
        QTest.keyClick(window.vault_page.search, Qt.Key.Key_Return)
        self.assertEqual(QApplication.clipboard().text(), "Zoo-secret")

    def test_a_locked_vault_asks_for_the_password_first(self):
        window = self.open_window(MAIL)
        window.lock()
        window.add_login()
        self.assertIsNone(window.vault_page)
        self.fill_in(window, "Zoo")
        self.submit(window, MASTER_PASSWORD)
        self.assertEqual(window.vault_page.list.count(), 2)

    def test_hiding_the_locked_window_forgets_the_request(self):
        window = self.open_window(MAIL)
        window.lock()
        window.add_login()
        window.hide()
        window.bring_to_front()
        with patch.object(VaultPage, "add_login") as add_login:
            self.submit(window, MASTER_PASSWORD)
        self.assertIsNotNone(window.vault_page)
        add_login.assert_not_called()

    def test_locking_forgets_the_request(self):
        window = self.open_window(MAIL)
        window.lock()
        window.add_login()
        window.on_windows_locked()
        with patch.object(VaultPage, "add_login") as add_login:
            self.submit(window, MASTER_PASSWORD)
        add_login.assert_not_called()

    def test_an_open_dialog_is_kept(self):
        window = self.open_window(MAIL)
        dialogs = []

        def press_again():
            window.add_login()
            dialogs.extend(window.vault_page.findChildren(EntryDialog))
            dialogs[0].done(QDialog.DialogCode.Rejected)

        QTimer.singleShot(50, press_again)
        window.vault_page.edit_button.click()
        self.assertEqual(len(dialogs), 1)

    def test_an_overdue_lock_comes_first(self):
        window = self.open_window(MAIL)
        with self.at_seconds_from_now(AUTO_LOCK_SECONDS + 1), patch.object(VaultPage, "add_login") as add_login:
            window.add_login()
        add_login.assert_not_called()
        self.assertIsNone(window.vault_page)


class TestImporting(WindowTestCase):

    def import_file(self, window, content, *answers):
        path = self.store.path.with_name("passwords.csv")
        path.write_text(content, encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), \
                patch("src.valhalla.app.pages.confirm", side_effect=answers) as confirm:
            window.vault_page._import_from_browser()
        self.assertEqual(confirm.call_count, len(answers))
        return path

    def test_imports_and_deletes_the_file_when_asked(self):
        window = self.open_window(MAIL)
        path = self.import_file(window, "name,url,username,password,note\nShop,https://shop.example,gabo,pw,\n",
                                True, True)
        self.assertEqual(window.vault_page.list.count(), 2)
        self.assertEqual(window.vault_page.message.text(), "Imported: 1. Already saved: 0. Skipped: 0.")
        self.assertFalse(path.exists())

    def test_keeps_the_file_unless_told_to_delete_it(self):
        window = self.open_window(MAIL)
        content = "url,username,password\nhttps://shop.example,gabo,pw\n"
        self.assertTrue(self.import_file(window, content, True, False).exists())
        self.import_file(window, content, False)
        self.assertEqual(window.vault_page.list.count(), 2)

    def test_does_not_offer_to_delete_a_file_with_skipped_rows(self):
        window = self.open_window(MAIL)
        path = self.import_file(window, "url,username,password\nhttps://a.example,a,\nhttps://b.example,b,pw\n", True)
        self.assertTrue(path.exists())
        self.assertIn("Skipped: 1", window.vault_page.message.text())
        self.assertIn("then delete it", window.vault_page.message.text())

    def test_locking_while_choosing_a_file_imports_nothing(self):
        window = self.open_window(MAIL)
        path = self.store.path.with_name("passwords.csv")
        path.write_text("url,username,password\nhttps://a.example,a,pw\n", encoding="utf-8")

        def lock_meanwhile(*_):
            window.lock()
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            return str(path), ""

        with patch.object(QFileDialog, "getOpenFileName", side_effect=lock_meanwhile), \
                patch("src.valhalla.app.pages.confirm", return_value=True) as confirm:
            window.vault_page._import_from_browser()
        confirm.assert_not_called()
        self.assertEqual(len(Vault.open(self.store, MASTER_PASSWORD).entries()), 1)
        self.assertTrue(path.exists())

    def test_locking_at_either_question_keeps_the_file(self):
        window = self.open_window(MAIL)
        for answers_before_locking, saved in (0, 1), (1, 2):
            with self.subTest(answers_before_locking=answers_before_locking):
                if window.vault_page is None:
                    self.submit(window, MASTER_PASSWORD)
                path = self.store.path.with_name("passwords.csv")
                path.write_text("url,username,password\nhttps://a.example,a,pw\n", encoding="utf-8")
                asked = []

                def answer_or_lock(question, parent):
                    asked.append(question)
                    if len(asked) > answers_before_locking:
                        QTimer.singleShot(50, window.lock)
                        return confirm(question, parent)
                    return True

                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), \
                        patch("src.valhalla.app.pages.confirm", side_effect=answer_or_lock):
                    window.vault_page._import_from_browser()
                self.assertEqual(len(asked), answers_before_locking + 1)
                self.assertIsNone(window.vault_page)
                self.assertTrue(path.exists())
                self.assertEqual(len(Vault.open(self.store, MASTER_PASSWORD).entries()), saved)

    def test_does_not_offer_to_delete_a_file_without_logins(self):
        window = self.open_window(MAIL)
        self.assertTrue(self.import_file(window, "url,username,password\n").exists())
        self.assertIn("Imported: 0", window.vault_page.message.text())

    def test_declining_or_a_wrong_file_changes_nothing(self):
        window = self.open_window(MAIL)
        self.assertTrue(self.import_file(window, "url,username,password\nhttps://a.example,a,pw\n", False).exists())
        self.assertTrue(self.import_file(window, "something,else\n1,2\n").exists())
        self.assertIn("not a password file", window.vault_page.message.text())
        self.assertEqual(window.vault_page.list.count(), 1)


class TestLanguage(WindowTestCase):

    @staticmethod
    def choose_language(window, code):
        def choose():
            dialog = window.vault_page.findChild(SettingsDialog)
            dialog.language.setCurrentIndex(dialog.language.findData(code))
            dialog.accept()

        QTimer.singleShot(50, choose)
        window.vault_page.settings_requested.emit()

    @staticmethod
    def tray_texts(window):
        return [action.text() for action in window.tray.contextMenu().actions()]

    def test_a_new_language_applies_at_once_and_after_a_restart(self):
        window = self.open_window(MAIL)
        self.choose_language(window, "es")
        self.assertIs(window.currentWidget(), window.vault_page)
        self.assertEqual(window.count(), 2)
        self.assertEqual(window.vault_page.edit_button.text(), "Editar")
        self.assertEqual(window.vault_page.message.text(), "Ajustes guardados.")
        self.assertEqual(window.vault_page.list.count(), 1)
        self.assertEqual(self.tray_texts(window), ["Abrir", "Bloquear", "Salir"])
        window.lock()
        self.assertEqual(window.unlock_page.password.placeholderText(), "Contraseña maestra")
        self.assertEqual(window.unlock_page.submit.text(), "Desbloquear")
        self.submit(window, "wrong password")
        self.assertEqual(window.unlock_page.message.text(), "La contraseña maestra es incorrecta o la bóveda está dañada.")

        app_language.apply(language.ENGLISH)
        restarted = MainWindow(self.store)
        self.assertEqual(self.tray_texts(restarted), ["Abrir", "Bloquear", "Salir"])

    def test_going_back_to_english(self):
        window = self.open_window_with_language("fr")
        self.assertEqual(window.vault_page.edit_button.text(), "Modifier")
        self.choose_language(window, "en")
        self.assertEqual(window.vault_page.edit_button.text(), "Edit")
        self.assertEqual(self.buttons_of(EntryDialog(window.vault_page.vault, MAIL)), {"Save", "Cancel"})

    def test_qt_buttons_are_translated(self):
        window = self.open_window_with_language("es")
        self.assertEqual(self.buttons_of(EntryDialog(window.vault_page.vault, MAIL)), {"Guardar", "Cancelar"})

    def test_changing_the_language_does_not_postpone_the_password_limit(self):
        SettingsStore(self.store.path).save(Settings(auto_lock_minutes=60, password_again_hours=1))
        window = self.open_window(MAIL)
        with self.at_seconds_from_now(1800):
            self.choose_language(window, "fr")
        with self.at_seconds_from_now(3601):
            window.lock_if_due()
        self.assertIsNone(window.vault_page)

    def test_locking_after_a_change_releases_the_vault(self):
        window = self.open_window(MAIL)
        vault = weakref.ref(window.vault_page.vault)
        self.choose_language(window, "fr")
        window.lock()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
        self.assertIsNone(vault())

    def test_follows_the_system_unless_a_language_is_chosen(self):
        for tags, expected in ((["fr-CA", "en-US"], "Ouvrir"), (["de-DE"], "Open"), (["en-GB", "es-ES"], "Open")):
            with self.subTest(tags):
                self.set_system_languages(*tags)
                self.assertEqual(self.tray_texts(MainWindow(self.store))[0], expected)
        SettingsStore(self.store.path).save(Settings(language="es"))
        self.assertEqual(self.tray_texts(MainWindow(self.store))[0], "Abrir")

    def test_an_unknown_language_keeps_the_other_settings(self):
        window = self.open_window_with_language("xx", auto_lock_minutes=9)
        self.assertEqual(window.settings.auto_lock_minutes, 9)
        self.assertEqual(window.vault_page.edit_button.text(), "Edit")
        saved = []
        SettingsDialog(window.settings, saved.append, False).accept()
        self.assertEqual(saved, [Settings(auto_lock_minutes=9)])

    def open_window_with_language(self, code, **settings) -> MainWindow:
        SettingsStore(self.store.path).save(Settings(language=code, **settings))
        return self.open_window(MAIL)

    @staticmethod
    def buttons_of(dialog) -> set:
        return {button.text().replace("&", "") for button in dialog.findChild(QDialogButtonBox).buttons()}


class TestSingleInstance(WindowTestCase):

    def test_a_second_copy_wakes_the_first(self):
        first, second = SingleInstance(self.store.path), SingleInstance(self.store.path)
        self.assertTrue(first.claim())
        self.assertFalse(second.claim())
        requests = QSignalSpy(first.show_requested)
        self.assertTrue(second.signal_running_copy())
        QTest.qWait(200)
        self.assertEqual(requests.count(), 1)

    def test_the_same_file_is_recognized_through_another_path(self):
        folder = self.store.path.parent
        first = SingleInstance(self.store.path)
        self.assertTrue(first.claim())
        self.assertFalse(SingleInstance(folder / ".." / folder.name / self.store.path.name).claim())

    def test_other_vaults_are_independent(self):
        first = SingleInstance(self.store.path)
        self.assertTrue(first.claim())
        self.assertTrue(SingleInstance(self.store.path.with_name("other.db")).claim())


class TestClipboard(WindowTestCase):

    def test_clearing_removes_only_the_copied_message(self):
        page = self.open_window(MAIL).vault_page
        page.copy_field("password")
        page._clipboard.clear()
        self.assertEqual(page.message.text(), "")
        page.copy_field("password")
        page.message.setText("The backup failed.")
        page._clipboard.clear()
        self.assertEqual(page.message.text(), "The backup failed.")

    def test_clears_only_what_it_copied(self):
        clipboard = self.open_window()._clipboard
        clipboard.copy("secret")
        clipboard.clear()
        self.assertEqual(QApplication.clipboard().text(), "")
        clipboard.copy("secret")
        QApplication.clipboard().setText("something else")
        clipboard.clear()
        self.assertEqual(QApplication.clipboard().text(), "something else")


if __name__ == "__main__":
    unittest.main()
