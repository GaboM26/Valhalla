# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Valhalla is a Windows tray app (Python, PySide6) that keeps passwords, API credentials and secret keys in an encrypted SQLite file. The README covers usage, security properties, packaging and releasing. The repository is public.

## Commands

Run everything from the repository root, because imports are absolute from `src.valhalla`.

```sh
pip install -r requirements.txt
python -m src.valhalla.app.main --vault dev.db      # always pass --vault: the default is the user's real vault

python -m unittest discover tst                     # all tests
python -m unittest tst.valhalla.vault.test_crypto   # one module
```

CI uses Python 3.10 and runs the tests on Windows and Linux. The `test_windows_*` tests only do something on Windows. CI also packages the app, smoke tests it and tests the installer. `tst/installer/test_installer.ps1` installs and uninstalls Valhalla, so it only runs on GitHub. There is no linter configured.

## Architecture

- `vault/` has no UI code. `crypto.py` does the encryption, `browser_passwords.py` reads exported browser files, `store.py` reads and writes SQLite and only ever sees ciphertext, and `vault.py` (`Vault`) combines them into an unlocked vault.
- `models/` holds the entry types, the settings and their limits, the vault header and the signed release description.
- `app/` is the Qt interface. `MainWindow` switches between `UnlockPage` and `VaultPage`, and owns locking, the tray icon, the clipboard and the updater.
- `language.py` translates text with `tr()`. It has no Qt, so every layer can use it. `app/app_language.py` picks the language and loads Qt's own translations.
- `updates/signing.py` signs and checks releases. It is shared by the app (`app/updater.py`) and the release tool (`tools/release.py`).

**Keys.** The master password goes through Argon2id to get a key that unwraps a random vault key, which encrypts each entry with ChaCha20-Poly1305. The vault and entry ids are authenticated with each entry. Changing the master password makes a new vault key and vault id and re-encrypts everything in one transaction. Writes check the vault id, so another session with the old key can't corrupt the file.

**Locking** means dropping every reference to the `Vault`. Anything new that holds a `Vault` or a decrypted entry must be released in `MainWindow.lock`.

**Text.** Wrap everything a user sees in `tr("Text with {name}", name=...)`, called when it is shown and not at import. The English text is the key in `languages/*.json`, so adding or changing text means updating every file there, which `test_language.py` checks. It can't notice text that was never wrapped. Messages that name a menu, such as "More > Settings", must match the translated menu.

**Updating.** The app downloads `update.json` from the latest GitHub release, checks its signature against `PUBLIC_KEY`, downloads the installer and checks its hash. It stays open until the installer creates the `ValhallaSetupStarted` mutex, which means the admin prompt was accepted.

**Settings** are a plain file beside the vault (`app/settings_store.py`), because the hotkeys are needed before unlocking. `MainWindow` owns the current `Settings`, and `save_settings` applies changes. An unreadable file means defaults and a message.

## Do not break

- **Vault format.** Existing vaults must keep opening. Entry models forbid unknown fields, so older versions refuse a vault with new ones. Changing the bytes passed to `_encode_context`, the padding or the header needs a new `FORMAT_VERSION` and a migration.
- **`PUBLIC_KEY`** in `signing.py`. Installed copies only accept updates signed with the key they were built with.
- **`AppId`** in `installer/valhalla.iss`. New installers use it to find the installed copy.
- **Names shared with the installer:** the mutex and the `/relaunch=1` argument appear in both `app/windows_installer.py` and `installer/valhalla.iss`.
- **Secrets** must not reach logs, error messages or exception chains. Never ask for the private signing key: the user pastes it into `tools.release` in their own terminal.

## Releasing

Raise `VERSION` in `src/valhalla/version.py`, merge to `main` and wait for CI. The user then runs `python -m tools.release publish`, which signs the installer that CI built. Never run `publish` yourself: every installed copy is offered the result.
