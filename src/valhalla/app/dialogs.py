from pydantic import SecretStr
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
)

from src.valhalla.app.labels import FIELD_LABELS, KIND_LABELS
from src.valhalla.vault.crypto import DamagedEntryError, VaultCryptoError
from src.valhalla.vault.models.entry import Entry, InvalidEntryError
from src.valhalla.vault.store import VaultStoreError
from src.valhalla.vault.vault import Vault

EXPECTED_ERRORS = (VaultCryptoError, VaultStoreError, InvalidEntryError)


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
        super().__init__(KIND_LABELS[entry.contents.kind], parent)
        self._vault = vault
        self._entry = entry
        self.name = QLineEdit(entry.name)
        self.form.addRow("Name", self.name)
        self.inputs = {}
        for field in entry.contents.field_names():
            self.inputs[field] = password_input() if entry.contents.is_secret(field) else QLineEdit()
            self.inputs[field].setText(entry.contents.reveal(field))
            self.form.addRow(FIELD_LABELS[field], self.inputs[field])
        show_secrets = QCheckBox("Show secrets")
        show_secrets.toggled.connect(self._show_secrets)
        self.form.addRow(show_secrets)
        self.notes = QPlainTextEdit(entry.notes.get_secret_value())
        self.form.addRow("Notes", self.notes)
        self.add_footer()
        self._unchanged = self._edited_entry()

    def reject(self):
        if self._edited_entry() == self._unchanged or confirm("Discard your changes?", self):
            super().reject()

    def save(self):
        self._entry = self._vault.save(self._edited_entry())

    def _edited_entry(self) -> Entry:
        contents = type(self._entry.contents)(**{field: widget.text() for field, widget in self.inputs.items()})
        return self._entry.model_copy(update={"name": self.name.text().strip(), "contents": contents,
                                              "notes": SecretStr(self.notes.toPlainText())})

    def _show_secrets(self, visible: bool):
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        for field, widget in self.inputs.items():
            if self._entry.contents.is_secret(field):
                widget.setEchoMode(mode)


class ChangeMasterPasswordDialog(FormDialog):

    def __init__(self, vault: Vault, parent=None):
        super().__init__("Change master password", parent)
        self._vault = vault
        self.current = password_input()
        self.new = password_input()
        self.confirmation = password_input()
        self.form.addRow("Current", self.current)
        self.form.addRow("New", self.new)
        self.form.addRow("Repeat new", self.confirmation)
        warning = QLabel("Older backups still open with the old password.", wordWrap=True)
        self.form.addRow(warning)
        self.add_footer()

    def save(self):
        if self.new.text() != self.confirmation.text():
            raise InvalidEntryError("The new passwords don't match.")
        try:
            self._vault.change_master_password(self.current.text(), self.new.text())
        except DamagedEntryError as error:
            raise InvalidEntryError("Some entries are damaged. Lock and unlock the vault, then choose "
                                    "More > Remove damaged entries before changing the password.") from error
