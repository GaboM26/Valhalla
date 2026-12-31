"""Translates the text users see. Has no Qt, so the vault and the release tool can use it too."""
import json
from pathlib import Path
from typing import Dict

ENGLISH = "en"
# One file per language, named after its code. It maps the English text to the translation.
FOLDER = Path(__file__).with_name("languages")

_translations: Dict[str, str] = {}


def available() -> Dict[str, str]:
    """The name of every language in that language, by code."""
    return {ENGLISH: "English", **{path.stem: _read(path)["name"] for path in sorted(FOLDER.glob("*.json"))}}


def use(code: str):
    global _translations
    _translations = {} if code == ENGLISH else _read(FOLDER / f"{code}.json")["strings"]


def tr(text: str, **values) -> str:
    """Call it when the text is shown, not at import, because the language can change."""
    return _translations.get(text, text).format(**values)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
