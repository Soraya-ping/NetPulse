"""Application settings model and JSON-backed SettingsService."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from netpulse.application.errors import SettingsError
from netpulse.checks.ping import (
    DEFAULT_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_ATTEMPTS,
    MAX_TIMEOUT_SECONDS,
    MIN_ATTEMPTS,
    MIN_TIMEOUT_SECONDS,
)
from netpulse.core.errors import ValidationError
from netpulse.core.models import (
    DEFAULT_INTERVAL_SECONDS,
    MAX_INTERVAL_SECONDS,
    MIN_INTERVAL_SECONDS,
)

logger = logging.getLogger(__name__)

DEFAULT_DASHBOARD_REFRESH_SECONDS = 5
MIN_DASHBOARD_REFRESH_SECONDS = 1
MAX_DASHBOARD_REFRESH_SECONDS = 3600
SETTINGS_FILENAME = "settings.json"


class ThemeMode(StrEnum):
    """Supported GUI theme preferences."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


def _require_int_in_range(value: object, field: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer, got {type(value).__name__}")
    if value < minimum or value > maximum:
        raise ValidationError(f"{field} must be between {minimum} and {maximum}, got {value}")
    return value


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Validated application configuration."""

    default_interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    ping_timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    ping_attempts: int = DEFAULT_ATTEMPTS
    theme: ThemeMode = ThemeMode.SYSTEM
    dashboard_refresh_seconds: int = DEFAULT_DASHBOARD_REFRESH_SECONDS

    def __post_init__(self) -> None:
        _require_int_in_range(
            self.default_interval_seconds,
            "default_interval_seconds",
            minimum=MIN_INTERVAL_SECONDS,
            maximum=MAX_INTERVAL_SECONDS,
        )
        _require_int_in_range(
            self.ping_timeout_seconds,
            "ping_timeout_seconds",
            minimum=MIN_TIMEOUT_SECONDS,
            maximum=MAX_TIMEOUT_SECONDS,
        )
        _require_int_in_range(
            self.ping_attempts,
            "ping_attempts",
            minimum=MIN_ATTEMPTS,
            maximum=MAX_ATTEMPTS,
        )
        _require_int_in_range(
            self.dashboard_refresh_seconds,
            "dashboard_refresh_seconds",
            minimum=MIN_DASHBOARD_REFRESH_SECONDS,
            maximum=MAX_DASHBOARD_REFRESH_SECONDS,
        )
        try:
            theme = ThemeMode(self.theme)
        except ValueError:
            raise ValidationError(f"invalid theme: {self.theme!r}") from None
        object.__setattr__(self, "theme", theme)

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings into a JSON-compatible dictionary."""
        return {
            "default_interval_seconds": self.default_interval_seconds,
            "ping_timeout_seconds": self.ping_timeout_seconds,
            "ping_attempts": self.ping_attempts,
            "theme": self.theme.value,
            "dashboard_refresh_seconds": self.dashboard_refresh_seconds,
        }

    @classmethod
    def from_dict(cls, data: object) -> AppSettings:
        """Construct and validate :class:`AppSettings` from a mapping.

        Missing keys fall back to sensible defaults; unknown keys are ignored
        so forward-compatible files remain readable.
        """
        if not isinstance(data, dict):
            raise ValidationError("settings payload must be a JSON object")
        defaults = cls()
        return cls(
            default_interval_seconds=data.get(
                "default_interval_seconds", defaults.default_interval_seconds
            ),
            ping_timeout_seconds=data.get("ping_timeout_seconds", defaults.ping_timeout_seconds),
            ping_attempts=data.get("ping_attempts", defaults.ping_attempts),
            theme=data.get("theme", defaults.theme),
            dashboard_refresh_seconds=data.get(
                "dashboard_refresh_seconds", defaults.dashboard_refresh_seconds
            ),
        )


class SettingsService:
    """Loads, validates, and persists :class:`AppSettings` in a JSON file.

    Corrupted settings files raise :class:`SettingsError` from :meth:`load` and
    :meth:`get` and are never silently overwritten. Callers that want safe
    in-memory fallback without modifying disk can use :meth:`load_or_default`,
    or explicitly overwrite with defaults via :meth:`reset`.
    """

    def __init__(self, settings_path: str | os.PathLike[str]) -> None:
        raw = os.fspath(settings_path)
        if not raw.strip():
            raise ValidationError("settings_path must be a non-empty file path")
        self._path = Path(raw)
        self._lock = threading.RLock()
        self._cached: AppSettings | None = None

    @property
    def path(self) -> Path:
        """Path to the JSON settings file."""
        return self._path

    def load(self) -> AppSettings:
        """Read settings from disk, returning defaults if the file does not exist.

        Raises :class:`SettingsError` if the file exists but cannot be read,
        contains invalid JSON, or fails validation. Never overwrites the file.
        """
        with self._lock:
            if not self._path.exists():
                settings = AppSettings()
                self._cached = settings
                return settings

            try:
                raw_text = self._path.read_text(encoding="utf-8")
            except OSError as exc:
                logger.exception("Failed to read settings file %s", self._path)
                raise SettingsError(f"Cannot read settings file {self._path}: {exc}") from exc

            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                logger.error("Corrupted JSON in settings file %s: %s", self._path, exc)
                raise SettingsError(
                    f"Settings file {self._path} contains invalid JSON: {exc}"
                ) from exc

            try:
                settings = AppSettings.from_dict(payload)
            except ValidationError as exc:
                logger.error("Invalid settings values in %s: %s", self._path, exc)
                raise SettingsError(f"Settings file {self._path} is invalid: {exc}") from exc

            self._cached = settings
            return settings

    def load_or_default(self) -> AppSettings:
        """Explicit recovery: return defaults in memory if the file is corrupted.

        Does not overwrite or delete the corrupted file on disk.
        """
        try:
            return self.load()
        except SettingsError:
            logger.warning(
                "Using default settings in memory because %s could not be loaded",
                self._path,
            )
            with self._lock:
                defaults = AppSettings()
                self._cached = defaults
                return defaults

    def get(self) -> AppSettings:
        """Return the current settings, loading from disk on first access."""
        with self._lock:
            if self._cached is None:
                return self.load()
            return self._cached

    def save(self, settings: AppSettings) -> AppSettings:
        """Persist ``settings`` atomically to disk and update the cached copy."""
        if not isinstance(settings, AppSettings):
            raise ValidationError("settings must be an AppSettings instance")

        with self._lock:
            self._write_atomic(settings)
            self._cached = settings
            return settings

    def update(self, **changes: Any) -> AppSettings:
        """Apply validated field updates to the current settings and persist them."""
        allowed = {
            "default_interval_seconds",
            "ping_timeout_seconds",
            "ping_attempts",
            "theme",
            "dashboard_refresh_seconds",
        }
        unknown = set(changes) - allowed
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ValidationError(f"Unknown setting field(s): {names}")

        with self._lock:
            current = self.get()
            updated = replace(current, **changes)
            self._write_atomic(updated)
            self._cached = updated
            return updated

    def reset(self) -> AppSettings:
        """Explicitly replace settings on disk with defaults."""
        return self.save(AppSettings())

    def _write_atomic(self, settings: AppSettings) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            serialized = json.dumps(settings.to_dict(), indent=2, sort_keys=True) + "\n"
            fd, temp_name = tempfile.mkstemp(
                prefix=".settings-", suffix=".tmp", dir=str(self._path.parent)
            )
            temp_path = Path(temp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(serialized)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, self._path)
            except BaseException:
                temp_path.unlink(missing_ok=True)
                raise
        except OSError as exc:
            logger.exception("Failed to write settings file %s", self._path)
            raise SettingsError(f"Cannot save settings to {self._path}: {exc}") from exc
