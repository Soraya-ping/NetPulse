"""Composition root: wires configuration, logging, services, and the desktop GUI."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Callable, Sequence

from netpulse import __version__
from netpulse.application import NetPulseApplication
from netpulse.config.settings import ensure_data_dir
from netpulse.utils.logging_setup import setup_logging

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netpulse",
        description="NetPulse - Network Monitoring and Diagnostics System",
    )
    parser.add_argument("--version", action="version", version=f"NetPulse {__version__}")
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Initialize database and services without launching the desktop GUI.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    launch_gui: Callable[[NetPulseApplication], int] | None = None,
) -> int:
    """Run NetPulse. Returns a process exit code.

    Initializes the data directory, logging, SQLite database, and application
    services, then launches the CustomTkinter desktop GUI unless ``--no-gui``
    is passed.
    """
    args = build_parser().parse_args(argv)

    data_dir = ensure_data_dir()
    setup_logging(data_dir / "logs")
    logger.info("NetPulse %s started (data dir: %s)", __version__, data_dir)

    app = NetPulseApplication(data_dir=data_dir)

    # Under pytest, avoid blocking the test runner with a live Tk mainloop unless
    # a test explicitly injects a ``launch_gui`` callable.
    if args.no_gui or (launch_gui is None and os.environ.get("PYTEST_CURRENT_TEST")):
        app.shutdown()
        return 0

    if launch_gui is not None:
        try:
            return launch_gui(app)
        finally:
            if not app.is_closed:
                app.shutdown()

    from netpulse.gui.app import run_gui

    return run_gui(app)
