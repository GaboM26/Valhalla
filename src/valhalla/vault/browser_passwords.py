"""Reads the password file that Chrome, Edge and Firefox can export."""
import csv
import io
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple
from urllib.parse import urlsplit

from src.valhalla.language import tr
from src.valhalla.models.entry import Entry, Login

# Firefox keeps its own sync keys among the logins.
BROWSER_INTERNAL = "chrome://"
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

    known_notes: Dict[tuple, List[str]] = {}
    for entry in existing:
        if isinstance(entry.contents, Login):
            known_notes.setdefault(_identity(entry.contents), []).append(entry.notes.get_secret_value())
    new, already_saved, skipped = [], 0, 0
    for row in rows:
        # The reader marks missing and extra values with None.
        if None in row or None in row.values() or not row["password"]:
            skipped += 1
            continue
        if row["url"].startswith(BROWSER_INTERNAL):
            continue
        contents = Login(username=row["username"], password=row["password"], url=row["url"])
        # Editing notes in Valhalla changes the line breaks to this too.
        note = row.get("note", "").replace("\r\n", "\n")
        saved_notes = known_notes.setdefault(_identity(contents), [])
        # A note that isn't saved yet makes the login new, because the file may be deleted afterwards.
        # Whole lines are compared, or a short code could seem saved inside a longer one.
        if any(not note or f"\n{note}\n" in f"\n{saved}\n" for saved in saved_notes):
            already_saved += 1
            continue
        saved_notes.append(note)
        name = row.get("name", "").strip() or _site(row["url"]) or row["username"].strip() or Login.label()
        new.append(Entry(name=name, contents=contents, notes=note))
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
