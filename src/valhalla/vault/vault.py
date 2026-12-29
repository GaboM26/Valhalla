from datetime import datetime, timezone
from typing import List

from src.valhalla.vault.crypto import DamagedEntryError, VaultKey, generate_vault_key, unlock
from src.valhalla.vault.models.entry import Entry
from src.valhalla.vault.models.header import VaultHeader
from src.valhalla.vault.store import SealedEntries, VaultStore


class Vault:
    """An unlocked vault. Drop every reference to it to lock it."""

    def __init__(self, store: VaultStore, header: VaultHeader, key: VaultKey, sealed_entries: SealedEntries):
        self._store = store
        self._header = header
        self._key = key
        self._entries = {}
        self.damaged_entry_ids = []
        for entry_id, sealed in sealed_entries.items():
            try:
                self._entries[entry_id] = Entry.from_bytes(key.decrypt_entry(entry_id, sealed))
            except DamagedEntryError:
                self.damaged_entry_ids.append(entry_id)

    @classmethod
    def create(cls, store: VaultStore, master_password: str) -> "Vault":
        key = generate_vault_key()
        header = key.wrap(master_password)
        store.create(header)
        return cls(store, header, key, {})

    @classmethod
    def open(cls, store: VaultStore, master_password: str) -> "Vault":
        header, sealed_entries = store.load()
        return cls(store, header, unlock(header, master_password), sealed_entries)

    def entries(self) -> List[Entry]:
        return sorted(self._entries.values(), key=lambda entry: entry.name.casefold())

    def save(self, entry: Entry) -> Entry:
        entry.require_complete()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        saved = entry.model_copy(update={"created_at": entry.created_at or now, "updated_at": now})
        data = saved.to_bytes()
        # One unreadable entry would stop the whole vault from opening.
        Entry.from_bytes(data)
        self._store.save_entry(self._header.vault_id, saved.id, self._key.encrypt_entry(saved.id, data))
        self._entries[saved.id] = saved
        self._forget_damage(saved.id)
        return saved

    def delete(self, entry_id: str):
        self._store.delete_entry(self._header.vault_id, entry_id)
        self._entries.pop(entry_id, None)
        self._forget_damage(entry_id)

    # A new vault key, not just a new wrapping, so a leaked old password can't open later entries.
    def change_master_password(self, current: str, new: str):
        unlock(self._header, current)
        new_key = generate_vault_key()
        new_header = new_key.wrap(new)

        def reseal(sealed_entries: SealedEntries) -> SealedEntries:
            return {entry_id: new_key.encrypt_entry(entry_id, self._key.decrypt_entry(entry_id, sealed))
                    for entry_id, sealed in sealed_entries.items()}

        self._store.rekey(self._header.vault_id, new_header, reseal)
        self._header, self._key = new_header, new_key

    def backup(self, destination):
        self._store.backup(destination)

    def _forget_damage(self, entry_id: str):
        if entry_id in self.damaged_entry_ids:
            self.damaged_entry_ids.remove(entry_id)
