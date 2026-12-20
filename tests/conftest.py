"""Shared pytest fixtures."""

import pytest


@pytest.fixture
def isolated_data_dir(tmp_path, monkeypatch):
    """Redirect NetPulse's data directory into a temp folder for the test."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return tmp_path
