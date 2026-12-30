# Project Valhalla

*Valhalla* – In Norse mythology, Valhalla, the hall of the slain warriors, was, symbolically,
unbreachable. An invincible fortress, protected by Odin himself, where only the worthy made it
inside. Heimdall kept an eye on all, and all warriors within would wait until judgement day,
or Ragnarok, when they would go defend the allfather. Essentially, valhalla would only
be destroyed, and emptied, when Ragnarok came.

This is the less poetic, more useful version: a small Windows pop-up that keeps your passwords
and API credentials in an encrypted file on your computer.

## Install
Download `Valhalla-setup` from the latest [tests run](https://github.com/GaboM26/Valhalla/actions/workflows/tests.yml)
on `main`, extract it and run `Valhalla-setup.exe`. You need to be signed in to GitHub, and downloads expire;
if there is none, start a new run or build it yourself (see Develop). The installer isn't signed, so Windows may ask
you to confirm.

It suggests `C:\Program Files\Valhalla` and replaces a copy you extracted there yourself. If yours is somewhere else,
choose that folder. To update, quit Valhalla and run a newer installer: it finds the folder you used last time.
Installing, updating and uninstalling never touch your vault.

## Use
The first start asks you to choose a master password of at least 12 characters. **It can't be recovered if you forget it.**

| Do this | To |
|---|---|
| Ctrl+Alt+V | Show or hide Valhalla from anywhere |
| Type, then Enter | Find an entry, copy its main secret and hide |
| Copy buttons | Copy another field |
| Esc | Hide |

Valhalla stays in the tray. It locks 5 minutes after you last used it and when you lock Windows.
Copied values are cleared after 120 seconds and kept out of the Windows clipboard history.

## Back up
Your entries are only in `%LOCALAPPDATA%\Valhalla\vault.db`. Use **More > Back up** and keep the copy
somewhere else. To restore, quit Valhalla and put a copy of the backup at that path. A backup opens with the
master password it had when you made it. To look inside one first, start `Valhalla.exe --vault <path>`; changes you
make there are saved to that file only.

## Security
- Argon2id turns the master password into a key, which unlocks a random vault key.
- Each entry is encrypted with ChaCha20-Poly1305, names and usernames included. Changes to stored data are detected.
- Changing the master password creates a new vault key and encrypts every entry again.
- Someone who can write to the file can delete entries or restore an older copy without being noticed.
- Nothing protects an unlocked vault from malware running as you.

## Develop
```sh
pip install -r requirements.txt
python -m src.valhalla.app.main --vault dev.db
python -m unittest discover tst
```
Run these from the repository root. To package the app on Windows:
```sh
pip install --require-hashes -r requirements-build.txt
pyinstaller valhalla.spec
```
To build the installer after that, open `installer/valhalla.iss` in [Inno Setup](https://jrsoftware.org/isinfo.php) and
compile it.

Python from the Microsoft Store redirects `%LOCALAPPDATA%`, so running from source there uses a different
default vault than the packaged app.

`convert_to_unix.sh` turns all files into unix line endings.

## Version 1
The command-line version with MySQL ended at commit `b661a02`. Its entries aren't imported.
