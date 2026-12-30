import base64
import json
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from src.valhalla.updates import signing
from src.valhalla.updates.signing import UntrustedUpdateError

INSTALLER = b"installer"
KEY = Ed25519PrivateKey.generate()
PUBLIC_KEY = signing.public_key_of(KEY)
RELEASE = signing.describe(INSTALLER, "2.10.0")


class TestSigning(unittest.TestCase):

    def test_the_built_in_key_is_usable(self):
        Ed25519PublicKey.from_public_bytes(base64.b64decode(signing.PUBLIC_KEY, validate=True))

    def test_a_signed_release_can_be_read_back(self):
        self.assertEqual(signing.read_signed(signing.sign(RELEASE, KEY), PUBLIC_KEY), RELEASE)
        signing.check_installer(INSTALLER, RELEASE)

    def test_another_key_is_rejected(self):
        forged = signing.sign(RELEASE, Ed25519PrivateKey.generate())
        with self.assertRaises(UntrustedUpdateError):
            signing.read_signed(forged, PUBLIC_KEY)

    def test_an_old_release_cannot_be_renamed_to_a_new_version(self):
        signed = json.loads(signing.sign(RELEASE, KEY))
        signed["release"] = signed["release"].replace("2.10.0", "9.0.0")
        with self.assertRaises(UntrustedUpdateError):
            signing.read_signed(json.dumps(signed).encode(), PUBLIC_KEY)

    def test_garbage_is_rejected(self):
        for data in (b"", b"<html>", b"{}", b'{"release": "", "signature": "?"}'):
            with self.subTest(data=data), self.assertRaises(UntrustedUpdateError):
                signing.read_signed(data, PUBLIC_KEY)

    def test_nothing_is_trusted_without_a_public_key(self):
        with self.assertRaises(UntrustedUpdateError):
            signing.read_signed(signing.sign(RELEASE, KEY), "")

    def test_a_different_installer_is_rejected(self):
        with self.assertRaises(UntrustedUpdateError):
            signing.check_installer(b"tampered!", RELEASE)

    def test_versions_compare_as_numbers(self):
        self.assertTrue(RELEASE.is_newer_than("2.9.9"))
        self.assertFalse(RELEASE.is_newer_than("2.10.0"))
        self.assertFalse(RELEASE.is_newer_than("3.0.0"))
