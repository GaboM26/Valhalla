import sys
import tempfile
from pathlib import Path

from PySide6.QtNetwork import QSslSocket

from src.valhalla import language
from src.valhalla.app import app_language
from src.valhalla.app.window import MainWindow
from src.valhalla.models.entry import ApiCredential, Entry
from src.valhalla.vault.store import VaultStore
from src.valhalla.vault.vault import Vault

THROWAWAY_PASSWORD = "smoke test password"


def run(app) -> int:
    """Checks that a packaged build has every piece it needs. The exit code is the result.

    Fails while another copy is running, because that copy owns the hotkeys.
    """
    with tempfile.TemporaryDirectory() as folder:
        store = VaultStore(Path(folder) / "vault.db")
        saved = Vault.create(store, THROWAWAY_PASSWORD).save(Entry(name="Test", contents=ApiCredential(api_key="value")))
        works = Vault.open(store, THROWAWAY_PASSWORD).entries() == [saved]
        window = MainWindow(store)
        works = works and not window.windowIcon().isNull() and QSslSocket.supportsSsl()
        # Without its files, a packaged build would silently stay in English.
        works = works and len(language.available()) > 1 and all(map(app_language.apply, language.available()))
        if sys.platform == "win32":
            from src.valhalla.app.windows_events import WindowsEvents
            events = WindowsEvents(app, int(window.winId()), window.settings.hotkey_letter)
            works = works and not events.missing_shortcuts and events.watches_session
    return 0 if works else 1
