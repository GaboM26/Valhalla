"""Reads the password file that Chrome, Edge and Firefox can export."""
import csv
import io
from pathlib import Path
from typing import Iterable, List, NamedTuple
from urllib.parse import urlsplit

from src.valhalla.language import tr
from src.valhalla.models.entry import Entry, Login

REQUIRED_COLUMNS = {"url", "username", "password"}


class BrowserFileError(Exception):
    pass


class BrowserPasswords(NamedTuple):
    new: List[Entry]
    already_saved: int
    # Rows without a password, or that don't match the columns.
    skipped: int


def read_browser_passwords(path: Path, existing: Iterable[Entry]) -> BrowserPasswords:
    try:
        data = path.read_bytes()
    except OSError as error:
        raise BrowserFileError(tr("The file could not be read: {error}", error=error)) from error
    try:
        rows = _read_rows(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, csv.Error):
        rows = None
    # Raised outside the handler, so it doesn't carry the original error, which can hold the whole file.
    if rows is None:
        raise BrowserFileError(tr("This is not a password file from Chrome, Edge or Firefox."))

    known = {_identity(entry.contents) for entry in existing if isinstance(entry.contents, Login)}
    new, already_saved, skipped = [], 0, 0
    for row in rows:
        # The reader marks missing and extra values with None.
        if None in row or None in row.values() or not row["password"]:
            skipped += 1
            continue
        contents = Login(username=row["username"], password=row["password"], url=row["url"])
        if _identity(contents) in known:
            already_saved += 1
            continue
        known.add(_identity(contents))
        name = row.get("name", "").strip() or _site(row["url"]) or row["username"].strip() or Login.label()
        new.append(Entry(name=name, contents=contents, notes=row.get("note", "")))
    return BrowserPasswords(new, already_saved, skipped)


def _read_rows(text: str):
    """None if the columns are not a browser's."""
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    reader.fieldnames = [name.strip().lower() for name in reader.fieldnames or []]
    return list(reader) if REQUIRED_COLUMNS <= set(reader.fieldnames) else None


def _identity(login: Login) -> tuple:
    return login.url, login.username, login.reveal("password")


# Firefox doesn't export names.
def _site(url: str) -> str:
    try:
        return (urlsplit(url).hostname or url).removeprefix("www.").strip()
    except ValueError:
        return url.strip()
