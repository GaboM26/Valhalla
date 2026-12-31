# Project Valhalla

<img src="docs/logo.jpg" alt="Valhalla logo" width="200">

*Valhalla* – In Norse mythology, Valhalla, the hall of the slain warriors, was, symbolically,
unbreachable. An invincible fortress, protected by Odin himself, where only the worthy made it
inside. Heimdall kept an eye on all, and all warriors within would wait until judgement day,
or Ragnarok, when they would go defend the allfather. Essentially, valhalla would only
be destroyed, and emptied, when Ragnarok came.

This is the less poetic, more useful version: a small Windows pop-up that keeps your passwords,
API credentials and secret keys in an encrypted file on your computer.

## Install
Download `Valhalla-setup.exe` from the [latest release](https://github.com/GaboM26/Valhalla/releases/latest) and run it.
It has no publisher certificate, so Windows may ask you to confirm.

It suggests `C:\Program Files\Valhalla` and replaces a copy you extracted there yourself. If yours is somewhere else,
choose that folder. To update, choose **More > Check for updates**. Installing, updating and uninstalling never touch
your vault.

## Use
The first start asks you to choose a master password of at least 12 characters. **It can't be recovered if you forget it.**

| Do this | To |
|---|---|
| Ctrl+Alt+V | Show or hide Valhalla from anywhere |
| Ctrl+Alt+Shift+V | Add a login from anywhere |
| Type, then Enter | Find an entry, copy its main secret and hide |
| Copy buttons | Copy another field |
| Esc | Hide |
| More > Settings | Change the language, the times below, the shortcut and when Valhalla locks |

Valhalla stays in the tray. By default, it locks 5 minutes after you last used it and when you lock
Windows, and clears copied values after 120 seconds. It can also ask for the master password again a set number of hours
after you unlock. Copied values are always kept out of the Windows clipboard history.

Valhalla speaks English, Spanish and French. It follows the Windows language until you choose one in the settings.

A new login can get a generated password. After you save it, press Enter to copy the password and hide Valhalla.

## Import from a browser
Export your passwords from Chrome, Edge or Firefox to a file, then choose **More > Import from browser**. Logins you
already have are left out, so importing twice is harmless. The exported file is not encrypted: anyone who opens it can
read your passwords. Valhalla offers to delete it if it could read every login, but can't remove copies that a backup or cloud folder made.

## Back up
Your entries are only in `%LOCALAPPDATA%\Valhalla\vault.db`. Use **More > Back up** and keep the copy
somewhere else. To restore, quit Valhalla and put a copy of the backup at that path. A backup opens with the
master password it had when you made it. To look inside one first, start `Valhalla.exe --vault <path>`; changes you
make there are saved to that file only. Backups don't include your settings, which are in `vault.db.settings.json`.

## Security
- Valhalla goes online only when you choose **Check for updates**, and then only to GitHub. It installs an update only if
  it is newer and signed with the maker's key, which isn't stored on GitHub.
- Argon2id turns the master password into a key, which unlocks a random vault key.
- Each entry is encrypted with ChaCha20-Poly1305, names and usernames included. Changes to stored data are detected.
- Changing the master password creates a new vault key and encrypts every entry again.
- Someone who can write to the file can delete entries or restore an older copy without being noticed.
- Settings are not encrypted. Someone who can write to that file can change them, but only within the limits Valhalla allows.
- Nothing protects an unlocked vault from malware running as you.

## Develop
```sh
pip install -r requirements.txt
python -m src.valhalla.app.main --vault dev.db
python -m unittest discover tst
```
Run these from the repository root.

To add a language, copy `src/valhalla/languages/es.json` to a file named after the new language's code, such as `de.json`,
and translate the name and the text on the right. The tests check that nothing is missing. Qt translates its own buttons,
and the smoke test fails if it doesn't have that language.

To package the app on Windows:
```sh
pip install --require-hashes -r requirements-build.txt
pyinstaller valhalla.spec
```
To build the installer after that, open `installer/valhalla.iss` in [Inno Setup](https://jrsoftware.org/isinfo.php) and
compile it.

Python from the Microsoft Store redirects `%LOCALAPPDATA%`, so running from source there uses a different
default vault than the packaged app.

`convert_to_unix.sh` turns all files into unix line endings.

## Release
1. Raise `VERSION` in `src/valhalla/version.py` and merge it to `main`.
2. Once the tests pass there, run `python -m tools.release publish`. It needs the [GitHub CLI](https://cli.github.com) and
   asks for the signing key. Installed copies accept no other key, so keep a backup of it.

## Version 1
The command-line version with MySQL ended at commit `b661a02`. Its entries aren't imported.
