import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Callable, Dict, Optional

from src.valhalla.vault.crypto import KdfParams, VaultHeader

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS vault (
        only_row INTEGER PRIMARY KEY CHECK (only_row = 1),
        vault_id TEXT NOT NULL,
        format_version INTEGER NOT NULL,
        kdf_iterations INTEGER NOT NULL,
        kdf_lanes INTEGER NOT NULL,
        kdf_memory_kib INTEGER NOT NULL,
        salt BLOB NOT NULL,
        wrapped_key BLOB NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS entries (
        id TEXT PRIMARY KEY NOT NULL,
        sealed BLOB NOT NULL
    ) STRICT""",
)

SealedEntries = Dict[str, bytes]


class VaultStoreError(Exception):
    pass


class VaultChangedError(VaultStoreError):
    def __init__(self):
        super().__init__("The master password was changed elsewhere. Lock and unlock the vault again.")


class VaultStore:
    """Keeps already encrypted data in a SQLite file. It never sees a key or a secret."""

    def __init__(self, path):
        self.path = Path(path)

    def load_header(self) -> Optional[VaultHeader]:
        if not self.path.exists():
            return None
        with self._transaction() as connection:
            return self._read_header(connection)

    def create(self, header: VaultHeader):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as connection:
            if self._read_header(connection) is not None:
                raise VaultStoreError(f"A vault already exists at {self.path}.")
            for statement in SCHEMA:
                connection.execute(statement)
            self._write_header(connection, header)

    def load_entries(self) -> SealedEntries:
        with self._transaction() as connection:
            return self._read_entries(connection)

    def save_entry(self, vault_id: str, entry_id: str, sealed: bytes):
        with self._transaction() as connection:
            self._require_vault(connection, vault_id)
            connection.execute("INSERT INTO entries (id, sealed) VALUES (?, ?) "
                               "ON CONFLICT (id) DO UPDATE SET sealed = excluded.sealed", (entry_id, sealed))

    def delete_entry(self, vault_id: str, entry_id: str):
        with self._transaction() as connection:
            self._require_vault(connection, vault_id)
            connection.execute("DELETE FROM entries WHERE id = ?", (entry_id,))

    def rekey(self, vault_id: str, header: VaultHeader, reseal: Callable[[SealedEntries], SealedEntries]):
        with self._transaction() as connection:
            self._require_vault(connection, vault_id)
            resealed = reseal(self._read_entries(connection))
            connection.execute("DELETE FROM vault")
            self._write_header(connection, header)
            connection.executemany("UPDATE entries SET sealed = ? WHERE id = ?",
                                   [(sealed, entry_id) for entry_id, sealed in resealed.items()])

    def backup(self, destination):
        destination = Path(destination)
        if destination.resolve() == self.path.resolve():
            raise VaultStoreError("Choose a different file for the backup.")
        partial = destination.with_name(destination.name + ".partial")
        try:
            partial.unlink(missing_ok=True)
            with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(partial)) as target:
                source.backup(target)
            os.replace(partial, destination)
        except (sqlite3.Error, OSError) as error:
            raise VaultStoreError(f"The backup failed: {error}") from error

    @contextmanager
    def _transaction(self):
        try:
            with closing(sqlite3.connect(self.path, isolation_level=None)) as connection:
                connection.execute("PRAGMA secure_delete = ON")
                connection.execute("BEGIN IMMEDIATE")
                try:
                    yield connection
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
                connection.execute("COMMIT")
        except sqlite3.Error as error:
            raise VaultStoreError(f"Can't use the vault file: {error}") from error

    def _require_vault(self, connection, vault_id: str):
        header = self._read_header(connection)
        if header is None or header.vault_id != vault_id:
            raise VaultChangedError()

    @staticmethod
    def _read_header(connection) -> Optional[VaultHeader]:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'vault'").fetchone():
            return None
        row = connection.execute("SELECT vault_id, format_version, kdf_iterations, kdf_lanes, "
                                 "kdf_memory_kib, salt, wrapped_key FROM vault").fetchone()
        if row is None:
            return None
        vault_id, format_version, iterations, lanes, memory_kib, salt, wrapped_key = row
        return VaultHeader(vault_id, format_version, KdfParams(iterations, lanes, memory_kib), salt, wrapped_key)

    @staticmethod
    def _write_header(connection, header: VaultHeader):
        connection.execute("INSERT INTO vault VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                           (header.vault_id, header.format_version, header.kdf.iterations, header.kdf.lanes,
                            header.kdf.memory_kib, header.salt, header.wrapped_key))

    @staticmethod
    def _read_entries(connection) -> SealedEntries:
        return dict(connection.execute("SELECT id, sealed FROM entries"))
