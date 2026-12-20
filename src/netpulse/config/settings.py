"""Runtime paths. User data lives outside the project folder."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

APP_DIR_NAME = "NetPulse"


def get_data_dir(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the per-user data directory (does not create it).

    Windows: ``%LOCALAPPDATA%\\NetPulse`` (falls back to ``~/AppData/Local``).
    Other OSes (dev/CI only): ``$XDG_DATA_HOME/netpulse`` or ``~/.local/share/netpulse``.
    Parameters exist so the logic can be tested on any OS.
    """
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else home

    if platform.startswith("win"):
        base = environ.get("LOCALAPPDATA")
        root = Path(base) if base else home / "AppData" / "Local"
        return root / APP_DIR_NAME

    base = environ.get("XDG_DATA_HOME")
    root = Path(base) if base else home / ".local" / "share"
    return root / APP_DIR_NAME.lower()


def ensure_data_dir(path: Path | None = None) -> Path:
    """Create (if needed) and return the data directory."""
    data_dir = get_data_dir() if path is None else path
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir
