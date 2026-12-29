from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
)

from src.valhalla.app.labels import FIELD_LABELS, KIND_LABELS
from src.valhalla.vault.crypto import VaultCryptoError
from src.valhalla.vault.entry import FIELDS_BY_KIND, SECRET_FIELDS, Entry, InvalidEntryError
from src.valhalla.vault.store import VaultStoreError
from src.valhalla.vault.vault import Vault

EXPECTED_ERRORS = (VaultCryptoError, VaultStoreError, InvalidEntryError)


def password_input() -> QLineEdit:
    return QLineEdit(echoMode=QLineEdit.EchoMode.Password)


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
        super().__init__(KIND_LABELS[entry.kind], parent)
        self._vault = vault
        self._entry = entry
        self.name = QLineEdit(entry.name)
        self.form.addRow("Name", self.name)
        self.inputs = {}
        for field in FIELDS_BY_KIND[entry.kind]:
            self.inputs[field] = password_input() if field in SECRET_FIELDS else QLineEdit()
            self.inputs[field].setText(entry.fields.get(field, ""))
            self.form.addRow(FIELD_LABELS[field], self.inputs[field])
        show_secrets = QCheckBox("Show secrets")
        show_secrets.toggled.connect(self._show_secrets)
        self.form.addRow(show_secrets)
        self.notes = QPlainTextEdit(entry.notes)
        self.form.addRow("Notes", self.notes)
        self.add_footer()

    def save(self):
        fields = {field: widget.text() for field, widget in self.inputs.items() if widget.text()}
        self._entry = self._vault.save(replace(self._entry, name=self.name.text().strip(), fields=fields,
                                               notes=self.notes.toPlainText()))

    def _show_secrets(self, visible: bool):
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        for field in SECRET_FIELDS & self.inputs.keys():
            self.inputs[field].setEchoMode(mode)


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
        self._vault.change_master_password(self.current.text(), self.new.text())
