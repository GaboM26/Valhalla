import json
import sqlite3
import tempfile
import traceback
import unittest
from contextlib import closing
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

from src.valhalla.models.entry import ApiCredential, Entry, InvalidEntryError, Login, SecretKey
from src.valhalla.vault.crypto import DamagedEntryError, UnlockError, WeakMasterPasswordError
from src.valhalla.vault.store import VaultChangedError, VaultStore, VaultStoreError, _database_uri
from src.valhalla.vault.vault import Vault

MASTER_PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new password"
LOGIN = Entry(name="Mail", contents=Login(username="gabo", password="14-characters!"), notes="recovery codes")
API = Entry(name="billing", contents=ApiCredential(client_id="abc", client_secret="--help", api_key="k" * 500))


class VaultTestCase(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "new-folder" / "vault.db"
        self.store = VaultStore(self.path)
        self.vault = Vault.create(self.store, MASTER_PASSWORD)

    def damage(self, entry_id):
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("UPDATE entries SET sealed = x'00' WHERE id = ?", (entry_id,))
            connection.commit()


class TestVault(VaultTestCase):

    def test_entries_survive_reopening(self):
        saved = [self.vault.save(API), self.vault.save(LOGIN)]
        self.assertEqual(Vault.open(self.store, MASTER_PASSWORD).entries(), saved)

    def test_saving_again_updates_in_place(self):
        saved = self.vault.save(LOGIN)
        self.vault.save(saved.model_copy(update={"name": "Work mail"}))
        entries = Vault.open(self.store, MASTER_PASSWORD).entries()
        self.assertEqual([entry.name for entry in entries], ["Work mail"])
        self.assertEqual(entries[0].created_at, saved.created_at)

    def test_delete(self):
        self.vault.save(LOGIN)
        self.vault.delete(LOGIN.id)
        self.assertEqual(self.vault.entries(), [])
        self.assertEqual(Vault.open(self.store, MASTER_PASSWORD).entries(), [])

    def test_nothing_readable_reaches_the_file(self):
        self.vault.save(LOGIN)
        content = self.path.read_bytes()
        for text in ("Mail", "gabo", "14-characters!", "recovery", "login", MASTER_PASSWORD):
            self.assertNotIn(text.encode(), content)

    def test_wrong_password(self):
        with self.assertRaises(UnlockError):
            Vault.open(self.store, NEW_PASSWORD)

    def test_a_damaged_entry_does_not_hide_the_others(self):
        self.vault.save(LOGIN)
        self.vault.save(API)
        self.damage(LOGIN.id)
        vault = Vault.open(self.store, MASTER_PASSWORD)
        self.assertEqual([entry.id for entry in vault.entries()], [API.id])
        self.assertEqual(vault.damaged_entry_ids, [LOGIN.id])

    def test_saving_over_a_damaged_entry_repairs_it(self):
        self.vault.save(LOGIN)
        self.damage(LOGIN.id)
        vault = Vault.open(self.store, MASTER_PASSWORD)
        vault.save(LOGIN)
        self.assertEqual(vault.damaged_entry_ids, [])

    def test_refuses_to_open_entries_from_another_version(self):
        newer = json.dumps({**json.loads(LOGIN.to_bytes()), "version": 2}).encode()
        with patch.object(Entry, "to_bytes", return_value=newer), patch.object(Entry, "from_bytes"):
            self.vault.save(LOGIN)
        with self.assertRaises(InvalidEntryError):
            Vault.open(self.store, MASTER_PASSWORD)

    def test_never_stores_an_entry_it_could_not_read_back(self):
        self.vault.save(LOGIN)
        with self.assertRaises(InvalidEntryError):
            self.vault.save(API.model_copy(update={"created_at": "not a date"}))
        self.assertEqual(len(Vault.open(self.store, MASTER_PASSWORD).entries()), 1)

    def test_creating_never_overwrites_a_vault(self):
        self.vault.save(LOGIN)
        with self.assertRaises(VaultStoreError):
            Vault.create(self.store, MASTER_PASSWORD)
        self.assertEqual(len(Vault.open(self.store, MASTER_PASSWORD).entries()), 1)


class TestChangeMasterPassword(VaultTestCase):

    def test_old_password_and_old_key_stop_working(self):
        self.vault.save(LOGIN)
        old_header = self.store.load_header()
        self.vault.change_master_password(MASTER_PASSWORD, NEW_PASSWORD)
        self.vault.save(API)
        self.assertEqual(len(Vault.open(self.store, NEW_PASSWORD).entries()), 2)
        with self.assertRaises(UnlockError):
            Vault.open(self.store, MASTER_PASSWORD)
        self.assertNotEqual(self.store.load_header().vault_id, old_header.vault_id)

    def test_needs_the_current_password_and_a_strong_new_one(self):
        with self.assertRaises(UnlockError):
            self.vault.change_master_password(NEW_PASSWORD, NEW_PASSWORD)
        with self.assertRaises(WeakMasterPasswordError):
            self.vault.change_master_password(MASTER_PASSWORD, "short")
        Vault.open(self.store, MASTER_PASSWORD)

    def test_changes_nothing_when_an_entry_is_damaged(self):
        self.vault.save(LOGIN)
        self.vault.save(API)
        self.damage(LOGIN.id)
        with self.assertRaises(DamagedEntryError):
            self.vault.change_master_password(MASTER_PASSWORD, NEW_PASSWORD)
        self.assertEqual([entry.id for entry in Vault.open(self.store, MASTER_PASSWORD).entries()], [API.id])
        self.vault.save(LOGIN)

    def test_keeps_entries_added_by_another_session(self):
        Vault.open(self.store, MASTER_PASSWORD).save(LOGIN)
        self.vault.change_master_password(MASTER_PASSWORD, NEW_PASSWORD)
        self.assertEqual(len(Vault.open(self.store, NEW_PASSWORD).entries()), 1)

    def test_a_session_with_the_old_key_cannot_write(self):
        other = Vault.open(self.store, MASTER_PASSWORD)
        self.vault.change_master_password(MASTER_PASSWORD, NEW_PASSWORD)
        with self.assertRaises(VaultChangedError):
            other.save(LOGIN)
        with self.assertRaises(VaultChangedError):
            other.delete(LOGIN.id)


class TestStore(VaultTestCase):

    def test_missing_vault(self):
        store = VaultStore(self.path.with_name("missing.db"))
        self.assertIsNone(store.load_header())
        self.assertFalse(store.path.exists())
        with self.assertRaises(VaultStoreError):
            Vault.open(store, MASTER_PASSWORD)

    def test_a_file_that_is_not_a_vault_is_never_replaced(self):
        path = self.path.with_name("other.db")
        path.write_bytes(b"not a database" * 100)
        with self.assertRaises(VaultStoreError):
            VaultStore(path).load_header()
        with self.assertRaises(VaultStoreError):
            Vault.create(VaultStore(path), MASTER_PASSWORD)
        self.assertEqual(path.read_bytes(), b"not a database" * 100)

    def test_backup_opens_and_replaces_an_older_backup(self):
        destination = self.path.with_name("backup.db")
        self.vault.backup(destination)
        self.vault.save(LOGIN)
        self.vault.backup(destination)
        self.assertEqual(len(Vault.open(VaultStore(destination), MASTER_PASSWORD).entries()), 1)
        self.assertEqual({path.name for path in self.path.parent.iterdir()}, {"vault.db", "backup.db"})

    def test_a_failed_backup_keeps_the_previous_one(self):
        destination = self.path.with_name("backup.db")
        self.vault.save(LOGIN)
        self.vault.backup(destination)
        good_backup = destination.read_bytes()
        vault_file = self.path.read_bytes()
        broken_files = {
            "missing": None,
            "empty": b"",
            "corrupted": vault_file[:4096] + b"\xff" * (len(vault_file) - 4096),
        }
        for name, content in broken_files.items():
            with self.subTest(name):
                self.path.unlink(missing_ok=True)
                if content is not None:
                    self.path.write_bytes(content)
                with self.assertRaises(VaultStoreError):
                    self.vault.backup(destination)
                self.assertEqual(destination.read_bytes(), good_backup)
                self.assertFalse(destination.with_name("backup.db.partial").exists())

    def test_a_vanished_vault_is_reported_and_not_recreated(self):
        self.path.unlink()
        with self.assertRaises(VaultStoreError) as caught:
            self.vault.save(LOGIN)
        self.assertNotIsInstance(caught.exception, VaultChangedError)
        self.assertFalse(self.path.exists())

    def test_a_full_disk_is_reported_and_changes_nothing(self):
        self.vault.save(LOGIN)
        connect = sqlite3.connect

        def connect_with_full_disk(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connection.execute("PRAGMA max_page_count = 1")
            return connection

        with patch("sqlite3.connect", connect_with_full_disk), self.assertRaisesRegex(VaultStoreError, "full"):
            self.vault.save(Entry(name="Big", contents=Login(password="x" * 100_000)))
        self.assertEqual(len(Vault.open(self.store, MASTER_PASSWORD).entries()), 1)

    def test_saving_several_entries_saves_all_or_none(self):
        with self.assertRaises(InvalidEntryError):
            self.vault.save_all([LOGIN, Entry(name="Empty", contents=Login())])
        self.assertEqual(Vault.open(self.store, MASTER_PASSWORD).entries(), [])
        saved = self.vault.save_all([LOGIN, API])
        self.assertEqual(self.vault.entries(), sorted(saved, key=lambda entry: entry.name.casefold()))
        self.assertEqual(Vault.open(self.store, MASTER_PASSWORD).entries(), self.vault.entries())

    def test_windows_paths_become_uris_sqlite_accepts(self):
        self.assertEqual(_database_uri(PureWindowsPath(r"\\nas\share\my vault.db"), "rw"),
                         "file:////nas/share/my%20vault.db?mode=rw")
        self.assertEqual(_database_uri(PureWindowsPath(r"C:\vault.db"), "rw"), "file:///C:/vault.db?mode=rw")

    def test_backup_refuses_the_vault_itself(self):
        with self.assertRaises(VaultStoreError):
            self.vault.backup(self.path)
        partial = self.path.with_name("copy.db.partial")
        self.path.rename(partial)
        with self.assertRaises(VaultStoreError):
            VaultStore(partial).backup(partial.with_name("copy.db"))
        self.assertTrue(partial.exists())

    def test_backup_is_never_missing_changes_held_in_a_wal_file(self):
        destination = self.path.with_name("backup.db")
        self.vault.backup(destination)
        good_backup = destination.read_bytes()
        with patch("src.valhalla.vault.store.LOCK_TIMEOUT_SECONDS", 0.1), \
                closing(sqlite3.connect(self.path)) as other_program:
            other_program.execute("PRAGMA journal_mode = WAL")
            other_program.execute("SELECT * FROM entries").fetchall()
            with self.assertRaises(VaultStoreError):
                self.vault.backup(destination)
        self.assertEqual(destination.read_bytes(), good_backup)
        self.vault.save(LOGIN)
        self.vault.backup(destination)
        self.assertEqual(len(Vault.open(VaultStore(destination), MASTER_PASSWORD).entries()), 1)


class TestEntry(unittest.TestCase):

    def test_rejects_incomplete_entries(self):
        for entry in (
            Entry(name=" ", contents=Login(password="x")),
            Entry(name="Mail", contents=Login(username="gabo")),
            Entry(name="Billing", contents=ApiCredential(url="https://example.com")),
            Entry(name="Signing", contents=SecretKey()),
        ):
            with self.subTest(entry), self.assertRaises(InvalidEntryError):
                entry.require_complete()

    def test_the_stored_format_does_not_change_by_accident(self):
        self.assertEqual(json.loads(LOGIN.to_bytes()), {
            "version": 1, "id": LOGIN.id, "name": "Mail", "notes": "recovery codes",
            "contents": {"kind": "login", "username": "gabo", "password": "14-characters!", "url": ""},
            "created_at": None, "updated_at": None,
        })
        self.assertEqual(json.loads(Entry(contents=SecretKey(key="k")).to_bytes())["contents"], {"kind": "key", "key": "k"})

    def test_refuses_data_of_the_wrong_shape_without_leaking_it(self):
        stored = json.loads(API.to_bytes())
        for changes in (
            {"contents": {**stored["contents"], "password": "do-not-leak"}},
            {"contents": {**stored["contents"], "kind": "do-not-leak"}},
            {"contents": {**stored["contents"], "api_key": ["do-not-leak"]}},
            {"added_later": "do-not-leak"},
        ):
            with self.subTest(changes), self.assertRaises(InvalidEntryError) as raised:
                Entry.from_bytes(json.dumps({**stored, **changes}).encode())
            self.assertNotIn("do-not-leak", "".join(traceback.format_exception(None, raised.exception, None)))
            self.assertIsNone(raised.exception.__context__)

    def test_every_field_has_a_label(self):
        for contents in (Login, ApiCredential, SecretKey):
            for name in contents.field_names():
                with self.subTest(contents=contents.label(), field=name):
                    self.assertTrue(contents.field_label(name))

    def test_printing_an_entry_hides_its_secrets(self):
        for text in (repr(LOGIN), str(LOGIN), str(LOGIN.model_dump())):
            self.assertNotIn("14-characters!", text)
            self.assertNotIn("recovery", text)
        self.assertNotIn("gabo", repr(LOGIN))


if __name__ == "__main__":
    unittest.main()
