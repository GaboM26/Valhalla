from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from src.valhalla.app.clipboard import CLEAR_AFTER_SECONDS, SecretClipboard
from src.valhalla.app.dialogs import EXPECTED_ERRORS, ChangeMasterPasswordDialog, EntryDialog, password_input
from src.valhalla.app.labels import FIELD_LABELS, KIND_LABELS
from src.valhalla.vault.entry import CREDENTIALS_BY_KIND, FIELDS_BY_KIND, SECRET_FIELDS, Entry, EntryKind
from src.valhalla.vault.store import VaultStore
from src.valhalla.vault.vault import Vault

LIST_NAVIGATION_KEYS = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)


def plain_label(text: str = "") -> QLabel:
    return QLabel(text, wordWrap=True, textFormat=Qt.TextFormat.PlainText)


class UnlockPage(QWidget):
    unlocked = Signal(object)

    def __init__(self, store: VaultStore):
        super().__init__()
        self._store = store
        self._creating = False
        self.intro = plain_label()
        self.password = password_input()
        self.password.setPlaceholderText("Master password")
        self.confirmation = password_input()
        self.confirmation.setPlaceholderText("Repeat master password")
        self.submit = QPushButton()
        self.message = plain_label()
        layout = QVBoxLayout(self)
        layout.addStretch()
        for widget in (self.intro, self.password, self.confirmation, self.submit, self.message):
            layout.addWidget(widget)
        layout.addStretch()
        self.password.returnPressed.connect(self._submit)
        self.confirmation.returnPressed.connect(self._submit)
        self.submit.clicked.connect(self._submit)
        self.reset()

    def reset(self):
        self.password.clear()
        self.confirmation.clear()
        self.message.clear()
        self.submit.setEnabled(True)
        try:
            self._creating = self._store.load_header() is None
        except EXPECTED_ERRORS as error:
            self.message.setText(str(error))
            self.submit.setEnabled(False)
        self.confirmation.setVisible(self._creating)
        self.submit.setText("Create vault" if self._creating else "Unlock")
        self.intro.setText("Choose a master password. It can't be recovered if you forget it."
                           if self._creating else "Valhalla is locked.")
        self.password.setFocus()

    def _submit(self):
        if not self.submit.isEnabled():
            return
        if self._creating and self.password.text() != self.confirmation.text():
            self.message.setText("The passwords don't match.")
            return
        open_vault = Vault.create if self._creating else Vault.open
        try:
            vault = open_vault(self._store, self.password.text())
        except EXPECTED_ERRORS as error:
            self.message.setText(str(error))
            self.password.selectAll()
            return
        self.reset()
        self.unlocked.emit(vault)


class VaultPage(QWidget):
    lock_requested = Signal()

    def __init__(self, vault: Vault, clipboard: SecretClipboard):
        super().__init__()
        self._vault = vault
        self._clipboard = clipboard
        self.search = QLineEdit(placeholderText="Search", clearButtonEnabled=True)
        self.search.installEventFilter(self)
        self.list = QListWidget()
        self.details = plain_label()
        self.copy_label = QLabel("Copy")
        self.copy_buttons = QHBoxLayout()
        self.message = plain_label()
        self.edit_button = QPushButton("Edit")
        self.delete_button = QPushButton("Delete")

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list, stretch=1)
        layout.addWidget(self.details)
        copy_row = QHBoxLayout()
        copy_row.addWidget(self.copy_label)
        copy_row.addLayout(self.copy_buttons, stretch=1)
        layout.addLayout(copy_row)
        layout.addLayout(self._build_actions())
        layout.addWidget(self.message)

        self.search.textChanged.connect(self.refresh)
        self.search.returnPressed.connect(self.copy_main_secret)
        self.list.itemActivated.connect(self.copy_main_secret)
        self.list.currentItemChanged.connect(self._show_selected)
        self.edit_button.clicked.connect(self._edit)
        self.delete_button.clicked.connect(self._delete)
        self.refresh()
        self._report_damage()

    def _build_actions(self) -> QHBoxLayout:
        add_menu = QMenu(self)
        for kind in EntryKind:
            add_menu.addAction(KIND_LABELS[kind], lambda kind=kind: self._open_entry(Entry(kind, "")))
        more_menu = QMenu(self)
        more_menu.addAction("Change master password…", self._change_master_password)
        more_menu.addAction("Back up…", self._back_up)
        self.remove_damaged_action = more_menu.addAction("Remove damaged entries…", self._remove_damaged)
        more_menu.addSeparator()
        more_menu.addAction("Lock", self.lock_requested.emit)

        actions = QHBoxLayout()
        for text, menu in (("Add", add_menu), ("More", more_menu)):
            button = QPushButton(text)
            button.setMenu(menu)
            actions.addWidget(button)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.delete_button)
        return actions

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.Type.KeyPress and event.key() in LIST_NAVIGATION_KEYS:
            QApplication.sendEvent(self.list, event)
            return True
        return super().eventFilter(watched, event)

    def selected_entry(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self, *_):
        previous = self.selected_entry()
        words = self.search.text().casefold().split()
        self.list.clear()
        for entry in self._vault.entries():
            searchable = " ".join([entry.name, *self._visible_fields(entry).values()]).casefold()
            if all(word in searchable for word in words):
                item = QListWidgetItem(entry.name, self.list)
                item.setData(Qt.ItemDataRole.UserRole, entry)
                if previous and entry.id == previous.id:
                    self.list.setCurrentItem(item)
        if self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self._show_selected()

    def copy_main_secret(self, *_):
        entry = self.selected_entry()
        if entry:
            self.copy_field(next(name for name in CREDENTIALS_BY_KIND[entry.kind] if entry.fields.get(name)))

    def copy_field(self, field: str):
        self._clipboard.copy(self.selected_entry().fields[field])
        self.message.setText(f"{FIELD_LABELS[field]} copied. Clears in {CLEAR_AFTER_SECONDS} seconds.")

    @staticmethod
    def _visible_fields(entry: Entry) -> dict:
        return {name: value for name, value in entry.fields.items() if name not in SECRET_FIELDS}

    def _show_selected(self, *_):
        entry = self.selected_entry()
        while self.copy_buttons.count():
            button = self.copy_buttons.takeAt(0).widget()
            button.hide()
            button.deleteLater()
        self.copy_label.setVisible(entry is not None)
        self.edit_button.setEnabled(entry is not None)
        self.delete_button.setEnabled(entry is not None)
        if entry is None:
            self.details.setText("Nothing found." if self.search.text() else "No entries yet.")
            return
        lines = [f"{FIELD_LABELS[name]}: {value}" for name, value in self._visible_fields(entry).items()]
        # Notes often hold recovery codes, so they are only shown on request.
        if entry.notes:
            lines.append("Has notes. Choose Edit to read them.")
        self.details.setText("\n".join(lines))
        for field in FIELDS_BY_KIND[entry.kind]:
            if entry.fields.get(field):
                button = QPushButton(FIELD_LABELS[field])
                button.clicked.connect(lambda _=False, field=field: self.copy_field(field))
                self.copy_buttons.addWidget(button)

    def _open_entry(self, entry: Entry):
        if EntryDialog(self._vault, entry, self).exec():
            self.refresh()

    def _edit(self):
        self._open_entry(self.selected_entry())

    def _delete(self):
        entry = self.selected_entry()
        if self._confirm(f"Delete “{entry.name}”? This can't be undone."):
            self._attempt(lambda: self._vault.delete(entry.id), "Entry deleted.")

    def _remove_damaged(self):
        damaged = list(self._vault.damaged_entry_ids)
        if self._confirm(f"Remove {len(damaged)} unreadable entries? A backup may still have them."):
            self._attempt(lambda: [self._vault.delete(entry_id) for entry_id in damaged], "Damaged entries removed.")
        self.remove_damaged_action.setVisible(bool(self._vault.damaged_entry_ids))

    def _change_master_password(self):
        if ChangeMasterPasswordDialog(self._vault, self).exec():
            self.message.setText("Master password changed.")

    def _back_up(self):
        destination, _ = QFileDialog.getSaveFileName(self, "Back up vault", "valhalla-backup.db", "Vault (*.db)")
        # The vault may have locked itself while the file dialog was open.
        if destination and isValid(self):
            self._attempt(lambda: self._vault.backup(destination), "Backup saved. It opens with this master password.")

    def _report_damage(self):
        damaged = len(self._vault.damaged_entry_ids)
        self.remove_damaged_action.setVisible(damaged > 0)
        if damaged:
            self.message.setText(f"{damaged} entries are damaged and can't be shown.")

    def _confirm(self, question: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, "Valhalla", question,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _attempt(self, action, success: str):
        try:
            action()
        except EXPECTED_ERRORS as error:
            self.message.setText(str(error))
        else:
            self.message.setText(success)
        self.refresh()
