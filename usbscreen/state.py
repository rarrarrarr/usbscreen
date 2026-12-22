"""Small files that remember things between runs."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_BRIGHTNESS = 70


def state_dir() -> Path:
    path = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "usbscreen"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_brightness(percent: int) -> None:
    (state_dir() / "brightness").write_text(str(percent))


def saved_brightness() -> int:
    """The last brightness set by the user. The screen can't be asked, so it's kept here."""
    try:
        percent = int((state_dir() / "brightness").read_text())
    except (OSError, ValueError):
        return DEFAULT_BRIGHTNESS
    return percent if 1 <= percent <= 100 else DEFAULT_BRIGHTNESS
