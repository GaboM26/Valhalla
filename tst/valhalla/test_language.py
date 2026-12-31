import ast
import json
import re
import unittest
from pathlib import Path

from src.valhalla import language
from src.valhalla.models import entry

SOURCE = Path(language.__file__).parent
CONTENTS = (entry.Login, entry.ApiCredential, entry.SecretKey)


def placeholders(text: str) -> list:
    return sorted(re.findall(r"{(\w*)}", text))


def translated_arguments():
    """The first argument of every tr() call, with the file it is in."""
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "tr":
                yield path, node.args[0]


class TestLanguageFiles(unittest.TestCase):

    def test_only_entry_labels_are_translated_from_a_variable(self):
        for path, argument in translated_arguments():
            if path.name != "entry.py":
                with self.subTest(path.name, line=argument.lineno):
                    self.assertIsInstance(getattr(argument, "value", None), str)

    def test_every_language_translates_all_text(self):
        texts = {argument.value for _, argument in translated_arguments() if isinstance(argument, ast.Constant)}
        for contents in CONTENTS:
            texts.add(contents.english_label)
            texts.update(contents.model_fields[name].title for name in contents.field_names())
        self.assertGreater(len(texts), 50)
        files = list(language.FOLDER.glob("*.json"))
        self.assertGreaterEqual(len(files), 2)
        for path in files:
            translations = json.loads(path.read_text(encoding="utf-8"))["strings"]
            with self.subTest(path.name):
                self.assertEqual(set(translations), texts)
            for text, translation in translations.items():
                with self.subTest(path.name, text=text):
                    self.assertTrue(translation.strip())
                    self.assertEqual(placeholders(translation), placeholders(text))

    def test_messages_name_menus_as_the_menus_do(self):
        for path in language.FOLDER.glob("*.json"):
            translations = json.loads(path.read_text(encoding="utf-8"))["strings"]
            for item in ("Settings", "Remove damaged entries"):
                message = next(text for text in translations if f"More > {item}" in text)
                with self.subTest(path.name, item=item):
                    self.assertIn(f"{translations['More']} > {translations[item + '…'].rstrip('…')}", translations[message])


class TestTranslating(unittest.TestCase):

    def setUp(self):
        self.addCleanup(language.use, language.ENGLISH)

    def test_labels_follow_the_language(self):
        language.use("es")
        self.assertEqual(entry.Login.label(), "Inicio de sesión")
        self.assertEqual(entry.Login.field_label("password"), "Contraseña")
        language.use(language.ENGLISH)
        self.assertEqual(entry.Login.field_label("password"), "Password")

    def test_braces_in_a_value_are_kept(self):
        self.assertEqual(language.tr("Delete “{name}”? This can't be undone.", name="{x}"),
                         "Delete “{x}”? This can't be undone.")


if __name__ == "__main__":
    unittest.main()
