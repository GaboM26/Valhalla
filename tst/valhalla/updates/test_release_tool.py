import base64
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.valhalla.updates import signing
from tools import release

KEY = Ed25519PrivateKey.generate()
PUBLIC_KEY = signing.public_key_of(KEY)
SHA = "a" * 40
INSTALLER = b"installer built by GitHub"


class TestPublish(unittest.TestCase):

    def setUp(self):
        self.key_on_main = PUBLIC_KEY
        self.runs = [{"id": 7}]
        self.releases = []
        self.pasted = KEY
        self.published = None
        for patcher in (patch.object(release, "gh", self.gh), patch.object(signing, "PUBLIC_KEY", PUBLIC_KEY),
                        patch("builtins.print"), patch.object(release.getpass, "getpass", lambda _: self.pasted_text())):
            patcher.start()
            self.addCleanup(patcher.stop)

    def pasted_text(self) -> str:
        return base64.b64encode(self.pasted.private_bytes_raw()).decode()

    def gh(self, *arguments) -> str:
        if arguments[:2] == ("run", "download"):
            self.assertEqual(arguments[2], "7")
            Path(arguments[-1], "Valhalla-setup.exe").write_bytes(INSTALLER)
            return ""
        if arguments[:2] == ("release", "create"):
            self.published = arguments[2], [Path(file).read_bytes() for file in arguments[3:5]]
            self.assertEqual(arguments[arguments.index("--target") + 1], SHA)
            return "link"
        path = arguments[1]
        if path.endswith("/commits/main"):
            return json.dumps({"sha": SHA, "commit": {"message": "Title\n\nBody"}})
        if "/contents/" in path:
            self.assertTrue(path.endswith(f"?ref={SHA}"))
            text = 'VERSION = "2.1.0"\n' if "version.py" in path else f'import x\n\nPUBLIC_KEY = "{self.key_on_main}"\n'
            return json.dumps({"content": base64.encodebytes(text.encode()).decode()})
        if "/runs?" in path:
            self.assertIn(f"head_sha={SHA}&event=push&status=success", path)
            return json.dumps({"workflow_runs": self.runs})
        self.assertTrue(path.endswith("/releases"))
        return json.dumps(self.releases)

    def assert_refused(self, reason):
        with self.assertRaisesRegex(SystemExit, reason):
            release.publish()
        self.assertIsNone(self.published)

    def test_publishes_what_the_app_accepts(self):
        release.publish()
        tag, (installer, description) = self.published
        self.assertEqual(tag, "v2.1.0")
        signed = signing.read_signed(description, PUBLIC_KEY)
        self.assertEqual(signed.version, "2.1.0")
        signing.check_installer(installer, signed)

    def test_refuses_when_main_has_another_public_key(self):
        for key in ("", signing.public_key_of(Ed25519PrivateKey.generate())):
            with self.subTest(key=key):
                self.key_on_main = key
                self.assert_refused("PUBLIC_KEY on main differs")

    def test_refuses_the_wrong_private_key(self):
        self.pasted = Ed25519PrivateKey.generate()
        self.assert_refused("would reject this key")

    def test_refuses_an_untested_commit(self):
        self.runs = []
        self.assert_refused("tests have not passed")

    def test_refuses_a_version_that_exists(self):
        self.releases = [{"tag_name": "v2.1.0", "draft": False}]
        self.assert_refused("already released")

    def test_explains_an_unfinished_draft(self):
        self.releases = [{"tag_name": "v2.1.0", "draft": True}]
        self.assert_refused("unfinished draft")
