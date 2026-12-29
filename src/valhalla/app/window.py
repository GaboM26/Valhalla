from PySide6.QtWidgets import QDialog, QStackedWidget

from src.valhalla.app.clipboard import SecretClipboard
from src.valhalla.app.pages import UnlockPage, VaultPage
from src.valhalla.vault.store import VaultStore
from src.valhalla.vault.vault import Vault


class MainWindow(QStackedWidget):

    def __init__(self, store: VaultStore):
        super().__init__(windowTitle="Valhalla")
        self.resize(420, 480)
        self._clipboard = SecretClipboard(self)
        self.unlock_page = UnlockPage(store)
        self.vault_page = None
        self.unlock_page.unlocked.connect(self._show_vault)
        self.addWidget(self.unlock_page)

    def lock(self):
        if self.vault_page is not None:
            # done() skips the "discard changes?" question, which nobody may be there to answer.
            for dialog in self.vault_page.findChildren(QDialog):
                dialog.done(QDialog.DialogCode.Rejected)
            self.removeWidget(self.vault_page)
            self.vault_page.deleteLater()
            self.vault_page = None
        self.unlock_page.reset()

    def _show_vault(self, vault: Vault):
        self.vault_page = VaultPage(vault, self._clipboard)
        self.vault_page.lock_requested.connect(self.lock)
        self.addWidget(self.vault_page)
        self.setCurrentWidget(self.vault_page)
        self.vault_page.search.setFocus()
