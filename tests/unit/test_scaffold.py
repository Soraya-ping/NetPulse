"""M0 smoke tests: package layout, paths, logging and the entry point."""

import importlib
import logging
from pathlib import Path

import pytest

import netpulse
from netpulse.app import main
from netpulse.config.settings import ensure_data_dir, get_data_dir
from netpulse.utils.logging_setup import setup_logging

SUBPACKAGES = [
    "netpulse.config",
    "netpulse.core",
    "netpulse.checks",
    "netpulse.monitor",
    "netpulse.storage",
    "netpulse.services",
    "netpulse.sysinfo",
    "netpulse.gui",
    "netpulse.gui.views",
    "netpulse.gui.widgets",
    "netpulse.utils",
]


def test_version_is_defined():
    assert netpulse.__version__ == "0.1.0"


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackages_import(name):
    assert importlib.import_module(name) is not None


def test_data_dir_windows_uses_localappdata():
    path = get_data_dir(
        platform="win32", environ={"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}, home=Path("/h")
    )
    assert path.name == "NetPulse"
    assert "AppData" in str(path)


def test_data_dir_windows_fallback_without_env():
    path = get_data_dir(platform="win32", environ={}, home=Path("/h"))
    assert path == Path("/h") / "AppData" / "Local" / "NetPulse"


def test_data_dir_non_windows_uses_xdg():
    path = get_data_dir(platform="linux", environ={"XDG_DATA_HOME": "/xdg"}, home=Path("/h"))
    assert path == Path("/xdg") / "netpulse"


def test_ensure_data_dir_creates_directory(tmp_path):
    target = tmp_path / "nested" / "NetPulse"
    assert ensure_data_dir(target) == target
    assert target.is_dir()


def test_setup_logging_creates_file_and_is_idempotent(tmp_path):
    log_file = setup_logging(tmp_path / "logs")
    setup_logging(tmp_path / "logs")  # second call must not duplicate handlers
    logger = logging.getLogger("netpulse")
    assert len(logger.handlers) == 2  # file + console
    logging.getLogger("netpulse.test").info("hello")
    for handler in logger.handlers:
        handler.flush()
    assert log_file.exists()
    assert "hello" in log_file.read_text(encoding="utf-8")


def test_main_returns_zero_and_creates_data(isolated_data_dir):
    assert main([]) == 0
    assert any(isolated_data_dir.rglob("netpulse.log"))


def test_main_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "0.1.0" in capsys.readouterr().out
