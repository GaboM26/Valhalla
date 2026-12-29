import unittest
from dataclasses import replace

from src.valhalla.vault.crypto import (
    DamagedEntryError,
    UnlockError,
    UnsupportedVaultError,
    WeakMasterPasswordError,
    generate_vault_key,
    unlock,
)
from src.valhalla.vault.models.header import KdfParams, VaultHeader

FAST_KDF = KdfParams(iterations=2, lanes=1, memory_kib=19 * 1024)
MASTER_PASSWORD = "correct horse battery"


class TestEntryEncryption(unittest.TestCase):

    def setUp(self):
        self.key = generate_vault_key()

    def test_round_trips_every_length_across_padding_boundaries(self):
        for length in range(600):
            plaintext = b"x" * length
            sealed = self.key.encrypt_entry("id", plaintext)
            self.assertEqual(self.key.decrypt_entry("id", sealed), plaintext, length)

    def test_round_trips_awkward_content(self):
        for plaintext in (b"\x00", b"ends in zeros\x00\x00", b"--help", "contraseña 🔑".encode()):
            sealed = self.key.encrypt_entry("id", plaintext)
            self.assertEqual(self.key.decrypt_entry("id", sealed), plaintext)

    def test_same_plaintext_encrypts_differently(self):
        self.assertNotEqual(self.key.encrypt_entry("id", b"a"), self.key.encrypt_entry("id", b"a"))

    def test_similar_lengths_are_indistinguishable(self):
        self.assertEqual(len(self.key.encrypt_entry("id", b"a")), len(self.key.encrypt_entry("id", b"a" * 200)))

    def test_any_modified_byte_is_detected(self):
        sealed = self.key.encrypt_entry("id", b"secret")
        for position in range(len(sealed)):
            tampered = bytearray(sealed)
            tampered[position] ^= 1
            with self.assertRaises(DamagedEntryError):
                self.key.decrypt_entry("id", bytes(tampered))

    def test_truncated_data_is_detected(self):
        sealed = self.key.encrypt_entry("id", b"secret")
        for length in (0, 5, 12, 20, len(sealed) - 1):
            with self.assertRaises(DamagedEntryError):
                self.key.decrypt_entry("id", sealed[:length])

    def test_ciphertext_cannot_move_to_another_entry_or_vault(self):
        sealed = self.key.encrypt_entry("id", b"secret")
        with self.assertRaises(DamagedEntryError):
            self.key.decrypt_entry("other-id", sealed)
        with self.assertRaises(DamagedEntryError):
            generate_vault_key().decrypt_entry("id", sealed)


class TestUnlock(unittest.TestCase):

    def setUp(self):
        self.key = generate_vault_key()
        self.header = self.key.wrap(MASTER_PASSWORD, FAST_KDF)

    def test_unlocks_with_the_master_password(self):
        sealed = self.key.encrypt_entry("id", b"secret")
        self.assertEqual(unlock(self.header, MASTER_PASSWORD).decrypt_entry("id", sealed), b"secret")

    def test_rejects_a_wrong_password(self):
        with self.assertRaises(UnlockError):
            unlock(self.header, MASTER_PASSWORD + "!")

    def test_rewrapping_changes_the_password_but_keeps_entries_readable(self):
        sealed = self.key.encrypt_entry("id", b"secret")
        new_header = self.key.wrap("a brand new password", FAST_KDF)
        self.assertEqual(unlock(new_header, "a brand new password").decrypt_entry("id", sealed), b"secret")
        with self.assertRaises(UnlockError):
            unlock(new_header, MASTER_PASSWORD)

    def test_accepts_equivalent_unicode_forms(self):
        header = self.key.wrap("contrase\u00f1a larga", FAST_KDF)
        unlock(header, "contrasen\u0303a larga")

    def test_rejects_short_master_passwords(self):
        with self.assertRaises(WeakMasterPasswordError):
            self.key.wrap("short", FAST_KDF)
        with self.assertRaises(WeakMasterPasswordError):
            self.key.wrap("n\u0303" * 6, FAST_KDF)

    def test_default_settings_round_trip(self):
        unlock(self.key.wrap(MASTER_PASSWORD), MASTER_PASSWORD)

    def test_refuses_to_wrap_with_settings_unlock_would_reject(self):
        with self.assertRaises(UnsupportedVaultError):
            self.key.wrap(MASTER_PASSWORD, replace(FAST_KDF, iterations=1))

    def test_modified_headers_are_detected(self):
        for changes in (
            {"vault_id": "other"},
            {"salt": bytes(16)},
            {"wrapped_key": bytes(60)},
            {"wrapped_key": b""},
            {"kdf": replace(FAST_KDF, iterations=3)},
        ):
            with self.subTest(changes), self.assertRaises(UnlockError):
                unlock(replace(self.header, **changes), MASTER_PASSWORD)

    def test_refuses_unsafe_kdf_settings_before_deriving(self):
        for changes in ({"memory_kib": 8}, {"memory_kib": 2 ** 31}, {"iterations": 0}, {"lanes": 0}):
            with self.subTest(changes), self.assertRaises(UnsupportedVaultError):
                unlock(replace(self.header, kdf=replace(FAST_KDF, **changes)), MASTER_PASSWORD)

    def test_refuses_unknown_format_versions(self):
        with self.assertRaises(UnsupportedVaultError):
            unlock(replace(self.header, format_version=2), MASTER_PASSWORD)


class TestStoredFormat(unittest.TestCase):

    # Existing vaults depend on these bytes. If this fails, bump FORMAT_VERSION instead of editing them.
    def test_reads_data_written_by_format_version_1(self):
        header = VaultHeader(
            vault_id="11111111-1111-4111-8111-111111111111",
            format_version=1,
            kdf=FAST_KDF,
            salt=bytes.fromhex("56061057481722ad89c93778ff3834e3"),
            wrapped_key=bytes.fromhex(
                "ee62657f05cd35804ed5c426d3f15934849e54e2b6b3643178349f37342d7163955e0434e367f12d"
                "b7896e30de85dcd6f2d4c93956788bf11c8014fa"
            ),
        )
        sealed = bytes.fromhex(
            "02f03b6226914111f382940e1a84065108f5cedd3feb78723110c753ffa23729ea8906c965911d09"
            "de6c75c9347cd80e3d937f6b97fa7c8c17aa5def34f4f5921e378c68037ba8d8cd7a3dbb04aed27b"
            "e7bcd3d9d545ed1e4e30a06d1fca9b86197d1a4bde26c35a8513dd68acb9736bb6d451e05db4a516"
            "885a88510b7419700c17a515a7af3718cf22875ad0d98873908dddbb8304fd4a53ec6dcf8ef4630c"
            "bf5cd343a78164a8996d904249ea45a8877c9b0f56bcc7311a138ba27019e1fd741880211384400d"
            "2de51c14c09ef170347fb3d2a85948b0f917b4eab76b370062e4dd562d318c62e252e4f6af0ec248"
            "efad3f8716c09fe50dfcedf070c478f10ee78632e25f68cf5eac052a683d44131715625ecbe31a4f"
            "8d499afa"
        )
        self.assertEqual(unlock(header, MASTER_PASSWORD).decrypt_entry("entry-1", sealed), "contraseña".encode())


if __name__ == "__main__":
    unittest.main()
