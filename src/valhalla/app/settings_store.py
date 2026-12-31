import os
from pathlib import Path

from pydantic import ValidationError

from src.valhalla.language import tr
from src.valhalla.models.settings import Settings


class SettingsError(Exception):
    pass


class SettingsStore:
    """Keeps settings in a plain file beside the vault, because the hotkeys are needed before unlocking."""

    def __init__(self, vault_path: Path):
        self.path = vault_path.with_name(vault_path.name + ".settings.json")

    def load(self) -> Settings:
        try:
            return Settings.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return Settings()
        except (OSError, ValidationError) as error:
            raise SettingsError(tr("Your settings could not be read, so Valhalla is using the defaults. "
                                   "Check them in More > Settings.")) from error

    def save(self, settings: Settings):
        partial = self.path.with_name(self.path.name + ".partial")
        try:
            with open(partial, "w", encoding="utf-8") as file:
                file.write(settings.model_dump_json(indent=2))
                file.flush()
                os.fsync(file.fileno())
            os.replace(partial, self.path)
        except OSError as error:
            raise SettingsError(tr("The settings could not be saved: {error}", error=error)) from error
