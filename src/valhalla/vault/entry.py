import json
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum

ENTRY_VERSION = 1


class EntryKind(str, Enum):
    LOGIN = "login"
    API = "api"


FIELDS_BY_KIND = {
    EntryKind.LOGIN: ("username", "password", "url"),
    EntryKind.API: ("client_id", "client_secret", "api_key", "url"),
}
# In order of preference when copying "the" credential of an entry.
CREDENTIALS_BY_KIND = {
    EntryKind.LOGIN: ("password",),
    EntryKind.API: ("client_secret", "api_key", "client_id"),
}
SECRET_FIELDS = frozenset({"password", "client_secret", "api_key"})


class InvalidEntryError(ValueError):
    pass


@dataclass(frozen=True)
class Entry:
    kind: EntryKind
    name: str
    fields: dict = field(default_factory=dict, repr=False)
    notes: str = field(default="", repr=False)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = ""
    updated_at: str = ""

    def validate(self):
        if not self.name.strip():
            raise InvalidEntryError("Give the entry a name.")
        unknown = set(self.fields) - set(FIELDS_BY_KIND[self.kind])
        if unknown:
            raise InvalidEntryError(f"Unknown fields: {', '.join(sorted(unknown))}.")
        if not any(self.fields.get(name) for name in CREDENTIALS_BY_KIND[self.kind]):
            raise InvalidEntryError("Fill in at least one credential.")

    def to_bytes(self) -> bytes:
        return json.dumps({"version": ENTRY_VERSION, **asdict(self)}).encode("utf-8")

    @classmethod
    def from_bytes(cls, data: bytes) -> "Entry":
        values = json.loads(data)
        version = values.pop("version")
        if version != ENTRY_VERSION:
            raise InvalidEntryError("This vault has entries from another Valhalla version. Update the app to open it.")
        return cls(**{**values, "kind": EntryKind(values["kind"])})
