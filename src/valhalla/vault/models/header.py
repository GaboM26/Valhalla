from dataclasses import dataclass


@dataclass(frozen=True)
class KdfParams:
    iterations: int
    lanes: int
    memory_kib: int

    def is_acceptable(self) -> bool:
        return (2 <= self.iterations <= 10
                and 1 <= self.lanes <= 16
                and 19 * 1024 <= self.memory_kib <= 256 * 1024)


@dataclass(frozen=True)
class VaultHeader:
    vault_id: str
    format_version: int
    kdf: KdfParams
    salt: bytes
    wrapped_key: bytes
