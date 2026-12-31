import tempfile
import traceback
import unittest
from pathlib import Path

from src.valhalla.models.entry import ApiCredential, Entry, Login
from src.valhalla.vault.browser_passwords import BrowserFileError, read_browser_passwords

CHROME = "name,url,username,password,note\r\n"


class TestBrowserPasswords(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "passwords.csv"

    def read(self, content, existing=()):
        self.path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return read_browser_passwords(self.path, existing)

    def test_reads_chrome_and_edge(self):
        found = self.read(CHROME + 'Shop,https://shop.example/login,gabo,"a,""b"" ñ ","line 1\nline 2"\r\n')
        entry, = found.new
        self.assertEqual(entry.name, "Shop")
        self.assertEqual(entry.contents, Login(username="gabo", password='a,"b" ñ ', url="https://shop.example/login"))
        self.assertEqual(entry.notes.get_secret_value(), "line 1\nline 2")

    def test_reads_firefox_and_names_entries_after_the_site(self):
        found = self.read('"url","username","password","httpRealm","formActionOrigin","guid"\r\n'
                          '"https://www.shop.example","gabo","pw","","https://www.shop.example","{1}"\r\n')
        self.assertEqual(found.new[0].name, "shop.example")

    def test_every_imported_entry_can_be_saved(self):
        found = self.read(CHROME + ",,,pw,\r\n,http://[bad,,pw,\r\n,,gabo,pw,\r\n")
        self.assertEqual([entry.name for entry in found.new], ["Login", "http://[bad", "gabo"])
        for entry in found.new:
            entry.require_complete()

    def test_accepts_a_byte_order_mark(self):
        self.assertEqual(len(self.read(b"\xef\xbb\xbfurl,username,password\r\nhttps://a.example,a,pw\r\n").new), 1)

    def test_leaves_out_what_is_already_saved_or_repeated(self):
        row = "Shop,https://shop.example,gabo,pw,\r\n"
        login = Login(username="gabo", password="pw", url="https://shop.example")
        existing = [Entry(name="Other name", contents=login), Entry(name="API", contents=ApiCredential(api_key="pw"))]
        found = self.read(CHROME + row, existing)
        self.assertEqual((found.new, found.already_saved), ([], 1))
        found = self.read(CHROME + row + row + row.replace("pw", "changed"))
        self.assertEqual((len(found.new), found.already_saved), (2, 1))

    def test_a_note_that_is_not_saved_yet_is_never_left_out(self):
        content = CHROME + 'Shop,https://shop.example,gabo,pw,"recovery\r\ncode"\r\n'
        login = Login(username="gabo", password="pw", url="https://shop.example")
        found = self.read(content, [Entry(name="Shop", contents=login, notes="something else")])
        self.assertEqual([entry.notes.get_secret_value() for entry in found.new], ["recovery\ncode"])
        self.assertEqual(self.read(content, found.new).already_saved, 1)

    def test_only_whole_lines_of_a_note_count_as_saved(self):
        login = Login(username="gabo", password="pw", url="https://shop.example")
        existing = [Entry(name="Shop", contents=login, notes="id 912345\nPIN 77")]
        for note, saved in (("1234", 0), ("PIN 77", 1), ("", 1)):
            with self.subTest(note):
                found = self.read(CHROME + f"Shop,https://shop.example,gabo,pw,{note}\r\n", existing)
                self.assertEqual((len(found.new), found.already_saved), (1 - saved, saved))

    def test_leaves_out_firefox_sync_keys(self):
        found = self.read(CHROME + ",chrome://FirefoxAccounts,id,keys,\r\n")
        self.assertEqual(found, ([], 0, 0))

    def test_skips_rows_it_cannot_use(self):
        found = self.read(CHROME + "No password,https://a.example,a,,\r\nShort,https://a.example\r\n"
                                   "Long,https://a.example,a,pw,note,extra\r\nGood,https://a.example,a,pw,\r\n")
        self.assertEqual(([entry.name for entry in found.new], found.skipped), (["Good"], 3))

    def test_refuses_other_files_without_leaking_them(self):
        for content in ("", "do-not-leak", "name,url\r\ndo-not-leak,x\r\n", b"\xff\xfe do-not-leak",
                        CHROME + 'A,https://a.example,a,"do-not-leak'):
            with self.subTest(content), self.assertRaises(BrowserFileError) as raised:
                self.read(content)
            self.assertNotIn("do-not-leak", "".join(traceback.format_exception(None, raised.exception, None)))
            self.assertIsNone(raised.exception.__context__)

    def test_a_missing_file_is_reported(self):
        with self.assertRaises(BrowserFileError):
            read_browser_passwords(self.path, [])


if __name__ == "__main__":
    unittest.main()
