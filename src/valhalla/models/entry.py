import uuid
from datetime import datetime
from typing import Annotated, ClassVar, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, SecretStr, ValidationError

from src.valhalla.language import tr

# Saving is the only thing that turns entries into JSON, and it needs the real value.
Secret = Annotated[SecretStr, PlainSerializer(SecretStr.get_secret_value, when_used="json")]


class InvalidEntryError(ValueError):
    pass


# Unknown fields are refused, because saving the entry again would silently drop them.
class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class _Contents(_Model):
    english_label: ClassVar[str]
    # In the order the app should prefer when copying.
    credentials: ClassVar[Tuple[str, ...]]

    @classmethod
    def label(cls) -> str:
        return tr(cls.english_label)

    @classmethod
    def field_names(cls) -> List[str]:
        return [name for name in cls.model_fields if name != "kind"]

    @classmethod
    def field_label(cls, name: str) -> str:
        return tr(cls.model_fields[name].title)

    @classmethod
    def is_secret(cls, name: str) -> bool:
        return cls.model_fields[name].annotation is SecretStr

    def reveal(self, name: str) -> str:
        value = getattr(self, name)
        return value.get_secret_value() if isinstance(value, SecretStr) else value


class Login(_Contents):
    english_label = "Login"
    credentials = ("password",)

    kind: Literal["login"] = "login"
    username: str = Field("", title="Username")
    password: Secret = Field(SecretStr(""), title="Password")
    url: str = Field("", title="URL")


class ApiCredential(_Contents):
    english_label = "API credentials"
    credentials = ("client_secret", "api_key", "client_id")

    kind: Literal["api"] = "api"
    client_id: str = Field("", title="Client ID")
    client_secret: Secret = Field(SecretStr(""), title="Client secret")
    api_key: Secret = Field(SecretStr(""), title="API key")
    url: str = Field("", title="URL")


class SecretKey(_Contents):
    english_label = "Secret key"
    credentials = ("key",)

    kind: Literal["key"] = "key"
    key: Secret = Field(SecretStr(""), title="Key")


class Entry(_Model):
    version: Literal[1] = 1
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    contents: Annotated[Union[Login, ApiCredential, SecretKey], Field(discriminator="kind", repr=False)]
    notes: Secret = SecretStr("")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def require_complete(self):
        if not self.name.strip():
            raise InvalidEntryError(tr("Give the entry a name."))
        if not any(self.contents.reveal(name) for name in self.contents.credentials):
            raise InvalidEntryError(tr("Fill in at least one credential."))

    def to_bytes(self) -> bytes:
        # The warnings would print the values they complain about.
        return self.model_dump_json(warnings=False).encode("utf-8")

    @classmethod
    def from_bytes(cls, data: bytes) -> "Entry":
        try:
            return cls.model_validate_json(data)
        except ValidationError:
            pass
        # Raised outside the handler, so it doesn't carry the original error, which holds the decrypted entry.
        raise InvalidEntryError(tr("This vault has entries from another Valhalla version. "
                                   "Update the app to open it."))
