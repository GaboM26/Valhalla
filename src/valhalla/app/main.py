import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from src.valhalla.app.window import MainWindow
from src.valhalla.vault.store import VaultStore


def default_vault_path() -> Path:
    data_folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(data_folder) / "Valhalla" / "vault.db"


def main() -> int:
    parser = argparse.ArgumentParser(description="Valhalla password vault")
    parser.add_argument("--vault", type=Path, default=default_vault_path(), help="path to the vault file")
    arguments = parser.parse_args()
    app = QApplication(sys.argv[:1])
    window = MainWindow(VaultStore(arguments.vault))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
