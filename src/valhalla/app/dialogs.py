import string
from typing import Callable, Tuple

from pydantic import SecretStr
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
)

from src.valhalla.app import app_language
from src.valhalla.app.settings_store import SettingsError
from src.valhalla.language import tr
from src.valhalla.models.entry import Entry, InvalidEntryError
from src.valhalla.models.settings import (
    AUTO_LOCK_MINUTES,
    CLEAR_CLIPBOARD_SECONDS,
    HOTKEY_PREFIX,
    PASSWORD_AGAIN_HOURS,
    Settings,
)
from src.valhalla.vault.browser_passwords import BrowserFileError
from src.valhalla.vault.crypto import DamagedEntryError, VaultCryptoError
from src.valhalla.vault.password_generator import generate_password
from src.valhalla.vault.store import VaultStoreError
from src.valhalla.vault.vault import Vault

EXPECTED_ERRORS = (VaultCryptoError, VaultStoreError, InvalidEntryError, SettingsError, BrowserFileError)


def password_input() -> QLineEdit:
    return QLineEdit(echoMode=QLineEdit.EchoMode.Password)


def run_dialog(dialog: QDialog) -> int:
    """Deletes the dialog afterwards. A closed dialog would otherwise keep its secrets while its parent lives."""
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def confirm(question: str, parent) -> bool:
    box = QMessageBox(QMessageBox.Icon.Warning, "Valhalla", question,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return run_dialog(box) == QMessageBox.StandardButton.Yes


class FormDialog(QDialog):
    """Stays open with a message when saving fails, so nothing typed is lost."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent, windowTitle=title)
        self.form = QFormLayout(self)
        self.error = QLabel(wordWrap=True)

    def add_footer(self):
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.form.addRow(self.error)
        self.form.addRow(buttons)

    def accept(self):
        try:
            self.save()
        except EXPECTED_ERRORS as error:
            self.error.setText(str(error))
        else:
            super().accept()

    def save(self):
        raise NotImplementedError


class EntryDialog(FormDialog):

    def __init__(self, vault: Vault, entry: Entry, parent=None):
        super().__init__(entry.contents.label(), parent)
        self._vault = vault
        self.entry = entry
        self.name = QLineEdit(entry.name)
        self.form.addRow(tr("Name"), self.name)
        self.inputs = {}
        for field in entry.contents.field_names():
            self.inputs[field] = password_input() if entry.contents.is_secret(field) else QLineEdit()
            self.inputs[field].setText(entry.contents.reveal(field))
            self.form.addRow(entry.contents.field_label(field), self.inputs[field])
        show_secrets = QCheckBox(tr("Show secrets"))
        show_secrets.toggled.connect(self._show_secrets)
        options = QHBoxLayout()
        options.addWidget(show_secrets)
        if "password" in self.inputs:
            self.generate = QPushButton(tr("Generate password"), autoDefault=False)
            self.generate.clicked.connect(self._generate_password)
            options.addWidget(self.generate)
        self.form.addRow(options)
        self.notes = QPlainTextEdit(entry.notes.get_secret_value())
        self.form.addRow(tr("Notes"), self.notes)
        self.add_footer()
        self._unchanged = self._edited_entry()

    def reject(self):
        if self._edited_entry() == self._unchanged or confirm(tr("Discard your changes?"), self):
            super().reject()

    def save(self):
        self.entry = self._vault.save(self._edited_entry())

    def _edited_entry(self) -> Entry:
        contents = type(self.entry.contents)(**{field: widget.text() for field, widget in self.inputs.items()})
        return self.entry.model_copy(update={"name": self.name.text().strip(), "contents": contents,
                                              "notes": SecretStr(self.notes.toPlainText())})

    def _generate_password(self):
        saved = self.entry.contents.reveal("password")
        if saved and self.inputs["password"].text() == saved and not confirm(
                tr("Replace the saved password? You may still need the old one to change it on the site."), self):
            return
        self.inputs["password"].setText(generate_password())

    def _show_secrets(self, visible: bool):
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        for field, widget in self.inputs.items():
            if self.entry.contents.is_secret(field):
                widget.setEchoMode(mode)


class ChangeMasterPasswordDialog(FormDialog):

    def __init__(self, vault: Vault, parent=None):
        super().__init__(tr("Change master password"), parent)
        self._vault = vault
        self.current = password_input()
        self.new = password_input()
        self.confirmation = password_input()
        self.form.addRow(tr("Current"), self.current)
        self.form.addRow(tr("New"), self.new)
        self.form.addRow(tr("Repeat new"), self.confirmation)
        warning = QLabel(tr("Older backups still open with the old password."), wordWrap=True)
        self.form.addRow(warning)
        self.add_footer()

    def save(self):
        if self.new.text() != self.confirmation.text():
            raise InvalidEntryError(tr("The new passwords don't match."))
        try:
            self._vault.change_master_password(self.current.text(), self.new.text())
        except DamagedEntryError as error:
            raise InvalidEntryError(tr("Some entries are damaged. Lock and unlock the vault, then choose "
                                       "More > Remove damaged entries before changing the password.")) from error


class SettingsDialog(FormDialog):

    def __init__(self, settings: Settings, save: Callable[[Settings], None], on_windows: bool, parent=None):
        super().__init__(tr("Settings"), parent)
        self._save = save
        self.language = QComboBox()
        for code, name in app_language.choices().items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(settings.language)))
        self.auto_lock = _number_input(settings.auto_lock_minutes, AUTO_LOCK_MINUTES, " min")
        self.password_again = _number_input(settings.password_again_hours, PASSWORD_AGAIN_HOURS, " h")
        self.password_again.setSpecialValueText(tr("Off"))
        self.password_again.setToolTip(tr("Up to {hours} hours, counted from when you unlock, "
                                          "even while you use Valhalla.", hours=PASSWORD_AGAIN_HOURS[1]))
        self.clear_clipboard = _number_input(settings.clear_clipboard_seconds, CLEAR_CLIPBOARD_SECONDS, " s")
        self.clear_clipboard.setSingleStep(10)
        self.lock_with_windows = QCheckBox(tr("Lock when Windows locks"), checked=settings.lock_with_windows)
        self.hotkey = QComboBox()
        for letter in string.ascii_uppercase:
            self.hotkey.addItem(HOTKEY_PREFIX + letter, letter)
        self.hotkey.setCurrentIndex(self.hotkey.findData(settings.hotkey_letter))

        self.form.addRow(tr("Language"), self.language)
        self.form.addRow(tr("Lock when not used for"), self.auto_lock)
        self.form.addRow(tr("Always ask for the password after"), self.password_again)
        self.form.addRow(tr("Clear copied values after"), self.clear_clipboard)
        if on_windows:
            self.form.addRow(self.lock_with_windows)
            self.form.addRow(tr("Shortcut"), self.hotkey)
            self.form.addRow(QLabel(tr("Hold Shift too to add a login from anywhere."), wordWrap=True))
            self.form.addRow(QLabel(tr("If your keyboard has AltGr, the shortcut also replaces AltGr with that letter, "
                                       "with or without Shift."),
                                    wordWrap=True))
        self.add_footer()

    def save(self):
        self._save(Settings(auto_lock_minutes=self.auto_lock.value(),
                            password_again_hours=self.password_again.value(),
                            clear_clipboard_seconds=self.clear_clipboard.value(),
                            lock_with_windows=self.lock_with_windows.isChecked(),
                            hotkey_letter=self.hotkey.currentData(),
                            language=self.language.currentData()))


def _number_input(value: int, limits: Tuple[int, int], suffix: str) -> QSpinBox:
    return QSpinBox(minimum=limits[0], maximum=limits[1], value=value, suffix=suffix,
                    correctionMode=QSpinBox.CorrectionMode.CorrectToNearestValue,
                    toolTip=tr("{lowest} to {highest}", lowest=limits[0], highest=limits[1]) + suffix)
