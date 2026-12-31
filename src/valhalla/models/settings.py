from typing import Tuple

from pydantic import BaseModel, ConfigDict, Field

AUTO_LOCK_MINUTES = (1, 60)
PASSWORD_AGAIN_HOURS = (0, 24)
CLEAR_CLIPBOARD_SECONDS = (10, 300)
HOTKEY_PREFIX = "Ctrl+Alt+"
SYSTEM_LANGUAGE = "system"


def shortcuts(letter: str) -> Tuple[str, str]:
    """The one that shows Valhalla and the one that adds a login."""
    return f"{HOTKEY_PREFIX}{letter}", f"{HOTKEY_PREFIX}Shift+{letter}"


class Settings(BaseModel):
    """What the user can adjust. The limits also hold for a file that was edited by hand."""

    # Unknown fields are ignored, so going back to an older version keeps the settings it knows.
    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    auto_lock_minutes: int = Field(5, ge=AUTO_LOCK_MINUTES[0], le=AUTO_LOCK_MINUTES[1])
    # Counted from unlocking, even while in use. 0 turns it off.
    password_again_hours: int = Field(0, ge=PASSWORD_AGAIN_HOURS[0], le=PASSWORD_AGAIN_HOURS[1])
    clear_clipboard_seconds: int = Field(120, ge=CLEAR_CLIPBOARD_SECONDS[0], le=CLEAR_CLIPBOARD_SECONDS[1])
    lock_with_windows: bool = True
    hotkey_letter: str = Field("V", pattern=r"^[A-Z]$")
    # Any text is accepted, so a language this version lacks doesn't reset the other settings.
    language: str = SYSTEM_LANGUAGE
