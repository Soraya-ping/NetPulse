"""Unit tests for AppSettings and SettingsService."""

import json

import pytest

from netpulse.application import AppSettings, SettingsError, SettingsService, ThemeMode
from netpulse.core.errors import ValidationError


def test_defaults_when_settings_file_missing(tmp_path):
    svc = SettingsService(tmp_path / "settings.json")
    settings = svc.load()
    assert settings == AppSettings()
    assert settings.default_interval_seconds == 30
    assert settings.ping_timeout_seconds == 2
    assert settings.ping_attempts == 4
    assert settings.theme is ThemeMode.SYSTEM
    assert settings.dashboard_refresh_seconds == 5
    assert not (tmp_path / "settings.json").exists()


def test_save_update_and_reload_persists_settings(tmp_path):
    path = tmp_path / "nested" / "settings.json"
    svc = SettingsService(path)

    updated = svc.update(
        default_interval_seconds=15,
        ping_timeout_seconds=5,
        ping_attempts=3,
        theme=ThemeMode.DARK,
        dashboard_refresh_seconds=10,
    )
    assert path.is_file()
    assert updated.theme is ThemeMode.DARK

    reloaded = SettingsService(path).load()
    assert reloaded == updated


def test_reset_restores_defaults_and_persists(tmp_path):
    path = tmp_path / "settings.json"
    svc = SettingsService(path)
    svc.update(theme=ThemeMode.LIGHT, ping_attempts=2)
    reset = svc.reset()
    assert reset == AppSettings()
    assert SettingsService(path).load() == AppSettings()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"default_interval_seconds": 0},
        {"default_interval_seconds": 86_401},
        {"default_interval_seconds": True},
        {"ping_timeout_seconds": 0},
        {"ping_timeout_seconds": 31},
        {"ping_attempts": 0},
        {"ping_attempts": 11},
        {"dashboard_refresh_seconds": 0},
        {"dashboard_refresh_seconds": 3601},
        {"theme": "neon"},
    ],
)
def test_invalid_settings_values_raise_validation_error(kwargs):
    with pytest.raises(ValidationError):
        AppSettings(**kwargs)


def test_update_rejects_unknown_field(tmp_path):
    svc = SettingsService(tmp_path / "settings.json")
    with pytest.raises(ValidationError):
        svc.update(nonexistent_field=123)


def test_corrupted_json_raises_and_never_silently_overwrites(tmp_path, caplog):
    path = tmp_path / "settings.json"
    raw_corrupt = "{not valid json"
    path.write_text(raw_corrupt, encoding="utf-8")
    svc = SettingsService(path)

    with pytest.raises(SettingsError):
        svc.load()
    with pytest.raises(SettingsError):
        svc.get()
    assert path.read_text(encoding="utf-8") == raw_corrupt

    with caplog.at_level("WARNING"):
        recovered = svc.load_or_default()
    assert recovered == AppSettings()
    assert "Using default settings" in caplog.text
    # Explicit in-memory recovery must NOT overwrite the corrupted file on disk.
    assert path.read_text(encoding="utf-8") == raw_corrupt

    # Explicit reset overwrites disk with defaults.
    svc.reset()
    assert SettingsService(path).load() == AppSettings()


def test_invalid_values_in_json_raise_settings_error_without_overwriting(tmp_path):
    path = tmp_path / "settings.json"
    raw = json.dumps({"ping_attempts": 999})
    path.write_text(raw, encoding="utf-8")
    svc = SettingsService(path)

    with pytest.raises(SettingsError):
        svc.load()
    assert svc.load_or_default() == AppSettings()
    assert path.read_text(encoding="utf-8") == raw


def test_non_object_json_raises_settings_error(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    svc = SettingsService(path)

    with pytest.raises(SettingsError):
        svc.load()


def test_empty_settings_path_rejected():
    with pytest.raises(ValidationError):
        SettingsService("   ")
