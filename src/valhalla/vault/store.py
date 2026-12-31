import os
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path, PurePath
from typing import Callable, Dict, Optional, Tuple

from src.valhalla.language import tr
from src.valhalla.models.header import KdfParams, VaultHeader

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

HEADER_COLUMN_TYPES = (str, int, int, int, int, bytes, bytes)

LOCK_TIMEOUT_SECONDS = 5

SealedEntries = Dict[str, bytes]


class VaultStoreError(Exception):
    pass


class VaultChangedError(VaultStoreError):
    def __init__(self):
        super().__init__(tr("The master password was changed elsewhere. Lock and unlock the vault again."))


class VaultStore:
    """Keeps already encrypted data in a SQLite file. It never sees a key or a secret."""

    def __init__(self, path):
        self.path = Path(path)

    def load_header(self) -> Optional[VaultHeader]:
        if not self.path.exists():
            return None
        with self._transaction() as connection:
            return self._read_header(connection)

    def load(self) -> Tuple[VaultHeader, SealedEntries]:
        with self._transaction() as connection:
            return self._require_header(connection), self._read_entries(connection)

    def create(self, header: VaultHeader):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise VaultStoreError(tr("Can't create the vault folder: {error}", error=error)) from error
        with self._transaction(mode="rwc") as connection:
            if self._read_header(connection) is not None:
                raise VaultStoreError(tr("A vault already exists at {path}.", path=self.path))
            for statement in SCHEMA:
                connection.execute(statement)
            self._write_header(connection, header)

    def save_entries(self, vault_id: str, entries: SealedEntries):
        with self._transaction() as connection:
            self._require_vault(connection, vault_id)
            connection.executemany("INSERT INTO entries (id, sealed) VALUES (?, ?) "
                                   "ON CONFLICT (id) DO UPDATE SET sealed = excluded.sealed", list(entries.items()))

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
        partial = destination.with_name(destination.name + ".partial")
        if self.path.resolve() in (destination.resolve(), partial.resolve()):
            raise VaultStoreError(tr("Choose a different file for the backup."))
        try:
            # The transaction keeps other sessions from writing during the copy. SQLite itself never
            # opens the destination, because many network shares lack the locking it needs.
            with self._transaction() as connection:
                self._require_healthy(connection)
                _copy_durably(self.path, partial)
            os.replace(partial, destination)
        except OSError as error:
            raise VaultStoreError(tr("The backup failed: {error}", error=error)) from error
        finally:
            _remove_quietly(partial)

    @contextmanager
    def _transaction(self, mode: str = "rw"):
        try:
            with closing(_connect(self.path, mode)) as connection:
                connection.execute("PRAGMA secure_delete = ON")
                # In WAL mode, recent changes live in a second file that a backup would miss.
                connection.execute("PRAGMA journal_mode = DELETE")
                connection.execute("BEGIN IMMEDIATE")
                try:
                    yield connection
                except BaseException:
                    # SQLite may already have rolled back, for example when the disk is full.
                    if connection.in_transaction:
                        connection.execute("ROLLBACK")
                    raise
                connection.execute("COMMIT")
        except sqlite3.Error as error:
            raise VaultStoreError(tr("Can't use the vault file: {error}", error=error)) from error

    def _require_vault(self, connection, vault_id: str):
        if self._require_header(connection).vault_id != vault_id:
            raise VaultChangedError()

    def _require_header(self, connection) -> VaultHeader:
        header = self._read_header(connection)
        if header is None:
            raise VaultStoreError(tr("There is no vault in {path}.", path=self.path))
        return header

    def _require_healthy(self, connection):
        if connection.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise VaultStoreError(tr("The vault file is damaged, so it was not backed up."))
        self._require_header(connection)
        self._read_entries(connection)

    @staticmethod
    def _read_header(connection) -> Optional[VaultHeader]:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'vault'").fetchone():
            return None
        row = connection.execute("SELECT vault_id, format_version, kdf_iterations, kdf_lanes, "
                                 "kdf_memory_kib, salt, wrapped_key FROM vault").fetchone()
        if row is None:
            return None
        if tuple(map(type, row)) != HEADER_COLUMN_TYPES:
            raise VaultStoreError(tr("The vault file is damaged."))
        vault_id, format_version, iterations, lanes, memory_kib, salt, wrapped_key = row
        return VaultHeader(vault_id, format_version, KdfParams(iterations, lanes, memory_kib), salt, wrapped_key)

    @staticmethod
    def _write_header(connection, header: VaultHeader):
        connection.execute("INSERT INTO vault VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                           (header.vault_id, header.format_version, header.kdf.iterations, header.kdf.lanes,
                            header.kdf.memory_kib, header.salt, header.wrapped_key))

    @staticmethod
    def _read_entries(connection) -> SealedEntries:
        entries = dict(connection.execute("SELECT id, sealed FROM entries"))
        if not all(type(sealed) is bytes for sealed in entries.values()):
            raise VaultStoreError(tr("The vault file is damaged."))
        return entries


# Unlike a plain connect, mode "rw" never creates an empty file where a vault went missing.
def _connect(path: Path, mode: str) -> sqlite3.Connection:
    return sqlite3.connect(_database_uri(path.absolute(), mode), uri=True, isolation_level=None,
                           timeout=LOCK_TIMEOUT_SECONDS)


def _database_uri(absolute_path: PurePath, mode: str) -> str:
    uri = absolute_path.as_uri()
    # SQLite refuses a host name in the URI, so \\host\share has to become part of the path.
    if not uri.startswith("file:///"):
        uri = uri.replace("file://", "file:////", 1)
    return f"{uri}?mode={mode}"


def _copy_durably(source: Path, destination: Path):
    with open(source, "rb") as reader, open(destination, "wb") as writer:
        shutil.copyfileobj(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())


def _remove_quietly(path: Path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
