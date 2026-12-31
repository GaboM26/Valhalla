from pathlib import Path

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
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from src.valhalla.app.clipboard import SecretClipboard
from src.valhalla.app.dialogs import (
    EXPECTED_ERRORS,
    ChangeMasterPasswordDialog,
    EntryDialog,
    confirm,
    password_input,
    run_dialog,
)
from src.valhalla.language import tr
from src.valhalla.models.entry import ApiCredential, Entry, Login, SecretKey
from src.valhalla.vault.browser_passwords import read_browser_passwords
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
        self.confirmation = password_input()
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

    def clear_passwords(self):
        self.password.clear()
        self.confirmation.clear()

    def reset(self):
        self.clear_passwords()
        self.password.setPlaceholderText(tr("Master password"))
        self.confirmation.setPlaceholderText(tr("Repeat master password"))
        self.message.clear()
        try:
            self._creating = self._store.load_header() is None
        except EXPECTED_ERRORS as error:
            self._creating = False
            self.message.setText(str(error))
        self.confirmation.setVisible(self._creating)
        self.submit.setText(tr("Create vault") if self._creating else tr("Unlock"))
        self.intro.setText(tr("Choose a master password. It can't be recovered if you forget it.")
                           if self._creating else tr("Unlock your vault."))
        self.password.setFocus()

    def _submit(self):
        if self._creating and self.password.text() != self.confirmation.text():
            self.message.setText(tr("The passwords don't match."))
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
    main_secret_copied = Signal()
    settings_requested = Signal()
    update_requested = Signal()

    def __init__(self, vault: Vault, clipboard: SecretClipboard):
        super().__init__()
        self.vault = vault
        self._clipboard = clipboard
        self._copied_message = ""
        self.search = QLineEdit(placeholderText=tr("Search"), clearButtonEnabled=True)
        self.search.installEventFilter(self)
        self.list = QListWidget()
        self.details = plain_label()
        self.copy_label = QLabel(tr("Copy"))
        self.copy_buttons = QHBoxLayout()
        self.message = plain_label()
        self.edit_button = QPushButton(tr("Edit"))
        self.delete_button = QPushButton(tr("Delete"))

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
        self._clipboard.cleared.connect(self._clear_copied_message)
        self.refresh()
        self._report_damage()

    def _build_actions(self) -> QHBoxLayout:
        add_menu = QMenu(self)
        for contents in (Login(), ApiCredential(), SecretKey()):
            add_menu.addAction(contents.label(),
                               lambda contents=contents: self._open_entry(Entry(contents=contents)))
        more_menu = QMenu(self)
        more_menu.addAction(tr("Change master password…"), self._change_master_password)
        more_menu.addAction(tr("Import from browser…"), self._import_from_browser)
        more_menu.addAction(tr("Back up…"), self._back_up)
        self.remove_damaged_action = more_menu.addAction(tr("Remove damaged entries…"), self._remove_damaged)
        more_menu.addAction(tr("Settings…"), self.settings_requested.emit)
        more_menu.addAction(tr("Check for updates"), self.update_requested.emit)
        more_menu.addSeparator()
        more_menu.addAction(tr("Lock"), self.lock_requested.emit)

        actions = QHBoxLayout()
        for text, menu in ((tr("Add"), add_menu), (tr("More"), more_menu)):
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
        for entry in self.vault.entries():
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
            self.copy_field(next(name for name in entry.contents.credentials if entry.contents.reveal(name)))
            self.main_secret_copied.emit()

    def copy_field(self, field: str):
        contents = self.selected_entry().contents
        self._clipboard.copy(contents.reveal(field))
        self._copied_message = tr("Copied: {field}. Clears in {seconds} seconds.", field=contents.field_label(field),
                                  seconds=self._clipboard.clear_after_seconds)
        self.message.setText(self._copied_message)

    def _clear_copied_message(self):
        if self.message.text() == self._copied_message:
            self.message.clear()

    @staticmethod
    def _visible_fields(entry: Entry) -> dict:
        contents = entry.contents
        return {name: contents.reveal(name) for name in contents.field_names()
                if not contents.is_secret(name) and contents.reveal(name)}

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
            self.details.setText(tr("Nothing found.") if self.search.text() else tr("No entries yet."))
            return
        lines = [f"{entry.contents.field_label(name)}: {value}" for name, value in self._visible_fields(entry).items()]
        # Notes often hold recovery codes, so they are only shown on request.
        if entry.notes.get_secret_value():
            lines.append(tr("Has notes. Choose Edit to read them."))
        self.details.setText("\n".join(lines))
        for field in entry.contents.field_names():
            if entry.contents.reveal(field):
                button = QPushButton(entry.contents.field_label(field))
                button.clicked.connect(lambda _=False, field=field: self.copy_field(field))
                self.copy_buttons.addWidget(button)

    def _open_entry(self, entry: Entry):
        dialog = EntryDialog(self.vault, entry, self)
        if run_dialog(dialog):
            if entry.created_at is None:
                self.search.clear()
            self.refresh()
            self._select(dialog.entry.id)
            self.search.setFocus()

    def _select(self, entry_id: str):
        for row in range(self.list.count()):
            if self.list.item(row).data(Qt.ItemDataRole.UserRole).id == entry_id:
                self.list.setCurrentRow(row)

    def add_login(self):
        self._open_entry(Entry(contents=Login()))

    def _edit(self):
        self._open_entry(self.selected_entry())

    def _delete(self):
        entry = self.selected_entry()
        if confirm(tr("Delete “{name}”? This can't be undone.", name=entry.name), self):
            self._attempt(lambda: self.vault.delete(entry.id), tr("Entry deleted."))

    def _remove_damaged(self):
        damaged = list(self.vault.damaged_entry_ids)
        if confirm(tr("Remove unreadable entries ({count})? A backup may still have them.", count=len(damaged)), self):
            self._attempt(lambda: [self.vault.delete(entry_id) for entry_id in damaged],
                          tr("Damaged entries removed."))
            self.remove_damaged_action.setVisible(bool(self.vault.damaged_entry_ids))

    def _change_master_password(self):
        if run_dialog(ChangeMasterPasswordDialog(self.vault, self)):
            self.message.setText(tr("Master password changed."))

    def _import_from_browser(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Import from browser"), "",
                                              tr("Exported passwords") + " (*.csv)")
        # The vault can lock while the file dialog is open.
        if not path or not isValid(self):
            return
        try:
            found = read_browser_passwords(Path(path), self.vault.entries())
            counts = {"new": len(found.new), "saved": found.already_saved, "skipped": found.skipped}
            if found.new:
                if not confirm(tr("New logins to import: {new}. Already saved: {saved}. "
                                  "Skipped, because they have no password or can't be read: {skipped}. "
                                  "Import them?", **counts), self):
                    return
                self.vault.save_all(found.new)
        except EXPECTED_ERRORS as error:
            self.message.setText(str(error))
            return
        self.refresh()
        self.message.setText(tr("Imported: {new}. Already saved: {saved}. Skipped: {skipped}.", **counts))
        # The file is the only place that still has the skipped ones.
        if found.skipped:
            self.message.setText(self.message.text() + "\n" + tr(
                "Check the exported file for the skipped ones, then delete it. "
                "Anyone who opens it can read your passwords."))
            return
        if (found.new or found.already_saved) and confirm(
                tr("Anyone who opens the exported file can read your passwords. Delete it now?"), self):
            try:
                Path(path).unlink()
            except OSError as error:
                self.message.setText(tr("The exported file could not be deleted: {error}", error=error))

    def _back_up(self):
        destination, _ = QFileDialog.getSaveFileName(self, tr("Back up vault"), "valhalla-backup.db",
                                                     tr("Vault") + " (*.db)")
        # The vault can lock while the file dialog is open.
        if destination and isValid(self):
            self._attempt(lambda: self.vault.backup(destination),
                          tr("Backup saved. It opens with this master password."))

    def _report_damage(self):
        damaged = len(self.vault.damaged_entry_ids)
        self.remove_damaged_action.setVisible(damaged > 0)
        if damaged:
            self.message.setText(tr("Damaged entries that can't be shown: {count}.", count=damaged))

    def _attempt(self, action, success: str):
        try:
            action()
        except EXPECTED_ERRORS as error:
            self.message.setText(str(error))
        else:
            self.message.setText(success)
        self.refresh()
