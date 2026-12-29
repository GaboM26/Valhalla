import sys
import tempfile
from pathlib import Path

from src.valhalla.app.window import MainWindow
from src.valhalla.vault.entry import Entry, EntryKind
from src.valhalla.vault.store import VaultStore
from src.valhalla.vault.vault import Vault

THROWAWAY_PASSWORD = "smoke test password"


def run(app) -> int:
    """Checks that a packaged build has every piece it needs. The exit code is the result.

    Fails while another copy is running, because that copy owns the hotkey.
    """
    with tempfile.TemporaryDirectory() as folder:
        store = VaultStore(Path(folder) / "vault.db")
        Vault.create(store, THROWAWAY_PASSWORD).save(Entry(EntryKind.API, "Test", {"api_key": "value"}))
        works = Vault.open(store, THROWAWAY_PASSWORD).entries()[0].fields == {"api_key": "value"}
        window = MainWindow(store)
        works = works and not window.windowIcon().isNull()
        if sys.platform == "win32":
            from src.valhalla.app.windows_events import WindowsEvents
            events = WindowsEvents(app, int(window.winId()))
            works = works and events.hotkey_registered and events.watches_session
    return 0 if works else 1
