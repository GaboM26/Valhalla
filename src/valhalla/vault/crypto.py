import json
import os
import unicodedata
import uuid
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

FORMAT_VERSION = 1
KEY_BYTES = 32
SALT_BYTES = 16
NONCE_BYTES = 12
LENGTH_PREFIX_BYTES = 4
PADDING_BUCKET_BYTES = 256
MIN_MASTER_PASSWORD_LENGTH = 12


class VaultCryptoError(Exception):
    pass


class WeakMasterPasswordError(VaultCryptoError):
    def __init__(self):
        super().__init__(f"The master password needs at least {MIN_MASTER_PASSWORD_LENGTH} characters.")


class UnsupportedVaultError(VaultCryptoError):
    pass


class UnlockError(VaultCryptoError):
    def __init__(self):
        super().__init__("Wrong master password, or the vault is damaged.")


class DamagedEntryError(VaultCryptoError):
    def __init__(self, entry_id):
        super().__init__(f"Entry {entry_id} is damaged and can't be decrypted.")
        self.entry_id = entry_id


@dataclass(frozen=True)
class KdfParams:
    iterations: int
    lanes: int
    memory_kib: int

    def is_acceptable(self) -> bool:
        return (2 <= self.iterations <= 10
                and 1 <= self.lanes <= 16
                and 19 * 1024 <= self.memory_kib <= 256 * 1024)


# RFC 9106, second recommended option.
DEFAULT_KDF_PARAMS = KdfParams(iterations=3, lanes=4, memory_kib=64 * 1024)


@dataclass(frozen=True)
class VaultHeader:
    vault_id: str
    format_version: int
    kdf: KdfParams
    salt: bytes
    wrapped_key: bytes


class VaultKey:

    def __init__(self, vault_id: str, key: bytes):
        self._vault_id = vault_id
        self._key = key

    def encrypt_entry(self, entry_id: str, plaintext: bytes) -> bytes:
        return _seal(self._key, _pad(plaintext), self._entry_context(entry_id))

    def decrypt_entry(self, entry_id: str, sealed: bytes) -> bytes:
        try:
            return _unpad(_open(self._key, sealed, self._entry_context(entry_id)))
        except (InvalidTag, ValueError) as error:
            raise DamagedEntryError(entry_id) from error

    def wrap(self, master_password: str, kdf: KdfParams = DEFAULT_KDF_PARAMS) -> VaultHeader:
        if len(_normalize(master_password)) < MIN_MASTER_PASSWORD_LENGTH:
            raise WeakMasterPasswordError()
        _require_acceptable(kdf)
        salt = os.urandom(SALT_BYTES)
        wrapped_key = _seal(_derive_key(master_password, salt, kdf), self._key,
                            _header_context(self._vault_id, FORMAT_VERSION, kdf, salt))
        return VaultHeader(self._vault_id, FORMAT_VERSION, kdf, salt, wrapped_key)

    # Binding the ids stops stored ciphertexts from being swapped between entries or vaults.
    def _entry_context(self, entry_id: str) -> bytes:
        return _encode_context("entry", FORMAT_VERSION, self._vault_id, entry_id)


def generate_vault_key() -> VaultKey:
    return VaultKey(str(uuid.uuid4()), os.urandom(KEY_BYTES))


def unlock(header: VaultHeader, master_password: str) -> VaultKey:
    if header.format_version != FORMAT_VERSION:
        raise UnsupportedVaultError(f"Vault format {header.format_version} is not supported.")
    # The header is untrusted until the key unwraps, so its cost must be bounded first.
    _require_acceptable(header.kdf)
    context = _header_context(header.vault_id, header.format_version, header.kdf, header.salt)
    try:
        key = _open(_derive_key(master_password, header.salt, header.kdf), header.wrapped_key, context)
    except (InvalidTag, ValueError) as error:
        raise UnlockError() from error
    return VaultKey(header.vault_id, key)


def _require_acceptable(kdf: KdfParams):
    if not kdf.is_acceptable():
        raise UnsupportedVaultError("The vault's key derivation settings are outside the safe range.")


# The same accented character can be typed as different code points on different systems.
def _normalize(master_password: str) -> str:
    return unicodedata.normalize("NFC", master_password)


def _derive_key(master_password: str, salt: bytes, kdf: KdfParams) -> bytes:
    return Argon2id(salt=salt, length=KEY_BYTES, iterations=kdf.iterations,
                    lanes=kdf.lanes, memory_cost=kdf.memory_kib).derive(_normalize(master_password).encode("utf-8"))


def _seal(key: bytes, plaintext: bytes, context: bytes) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + ChaCha20Poly1305(key).encrypt(nonce, plaintext, context)


def _open(key: bytes, sealed: bytes, context: bytes) -> bytes:
    return ChaCha20Poly1305(key).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], context)


def _header_context(vault_id: str, format_version: int, kdf: KdfParams, salt: bytes) -> bytes:
    return _encode_context("vault-key", format_version, vault_id, "argon2id",
                           kdf.iterations, kdf.lanes, kdf.memory_kib, salt.hex())


def _encode_context(*parts) -> bytes:
    return json.dumps(parts, separators=(",", ":")).encode("utf-8")


# Padding hides the exact length of a secret from whoever stores the ciphertext.
def _pad(plaintext: bytes) -> bytes:
    prefixed = len(plaintext).to_bytes(LENGTH_PREFIX_BYTES, "big") + plaintext
    return prefixed + bytes(-len(prefixed) % PADDING_BUCKET_BYTES)


def _unpad(padded: bytes) -> bytes:
    length = int.from_bytes(padded[:LENGTH_PREFIX_BYTES], "big")
    return padded[LENGTH_PREFIX_BYTES:LENGTH_PREFIX_BYTES + length]
