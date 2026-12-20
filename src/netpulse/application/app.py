"""Central application container wiring storage, monitoring, and services."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from types import TracebackType

from netpulse.application.analytics_service import AnalyticsService
from netpulse.application.dashboard_service import DashboardService
from netpulse.application.device_service import DeviceService
from netpulse.application.errors import ApplicationLifecycleError
from netpulse.application.export_service import ExportService
from netpulse.application.history_service import HistoryService
from netpulse.application.monitoring_service import MonitoringService
from netpulse.application.settings_service import SETTINGS_FILENAME, SettingsService
from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.config.settings import ensure_data_dir
from netpulse.monitor.events import DEFAULT_EVENT_QUEUE_SIZE
from netpulse.monitor.manager import DEFAULT_STOP_TIMEOUT_SECONDS, MonitorManager
from netpulse.monitor.worker import TargetChecker
from netpulse.storage.database import Database
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository

logger = logging.getLogger(__name__)

DATABASE_FILENAME = "netpulse.db"


class NetPulseApplication:
    """Composition root for NetPulse's backend application services.

    Initializes a single shared :class:`Database`, repositories,
    :class:`MonitorManager`, and all application services. GUI code interacts
    with NetPulse exclusively through the services exposed here and calls
    :meth:`shutdown` (or uses a ``with`` block) on exit.
    """

    def __init__(
        self,
        *,
        data_dir: str | os.PathLike[str] | None = None,
        database_path: str | os.PathLike[str] | None = None,
        settings_path: str | os.PathLike[str] | None = None,
        checker: TargetChecker | None = None,
        event_queue_size: int = DEFAULT_EVENT_QUEUE_SIZE,
    ) -> None:
        self._lifecycle_lock = threading.RLock()
        self._closed = False

        resolved_data_dir: Path | None = None
        if database_path is None or settings_path is None:
            resolved_data_dir = (
                ensure_data_dir() if data_dir is None else ensure_data_dir(Path(data_dir))
            )

        self._settings_path = (
            Path(settings_path)
            if settings_path is not None
            else (resolved_data_dir or Path(".")) / SETTINGS_FILENAME
        )
        self._database_path = (
            Path(database_path)
            if database_path is not None
            else (resolved_data_dir or Path(".")) / DATABASE_FILENAME
        )

        self._settings_service = SettingsService(self._settings_path)
        current_settings = self._settings_service.load_or_default()

        self._database = Database(self._database_path)
        self._database.initialize()

        self._device_repo = DeviceRepository(self._database)
        self._history_repo = MonitoringHistoryRepository(self._database)

        resolved_checker: TargetChecker = (
            checker
            if checker is not None
            else ConnectivityChecker(
                attempts=current_settings.ping_attempts,
                timeout_seconds=current_settings.ping_timeout_seconds,
            )
        )
        self._monitor_manager = MonitorManager(
            self._device_repo,
            self._history_repo,
            resolved_checker,
            event_queue_size=event_queue_size,
        )

        self._device_service = DeviceService(self._device_repo, self._monitor_manager)
        self._monitoring_service = MonitoringService(self._monitor_manager, self._device_repo)
        self._dashboard_service = DashboardService(
            self._device_repo,
            self._history_repo,
            self._monitor_manager,
        )
        self._history_service = HistoryService(self._history_repo, self._device_repo)
        self._analytics_service = AnalyticsService(self._history_repo, self._device_repo)
        self._export_service = ExportService(self._history_repo, self._device_repo)

    @property
    def is_closed(self) -> bool:
        """Return True after :meth:`shutdown` has been called."""
        with self._lifecycle_lock:
            return self._closed

    @property
    def database_path(self) -> Path:
        return self._database_path

    @property
    def settings_path(self) -> Path:
        return self._settings_path

    @property
    def devices(self) -> DeviceService:
        self._ensure_open()
        return self._device_service

    @property
    def monitoring(self) -> MonitoringService:
        self._ensure_open()
        return self._monitoring_service

    @property
    def dashboard(self) -> DashboardService:
        self._ensure_open()
        return self._dashboard_service

    @property
    def history(self) -> HistoryService:
        self._ensure_open()
        return self._history_service

    @property
    def analytics(self) -> AnalyticsService:
        self._ensure_open()
        return self._analytics_service

    @property
    def export(self) -> ExportService:
        self._ensure_open()
        return self._export_service

    @property
    def settings(self) -> SettingsService:
        self._ensure_open()
        return self._settings_service

    def start_monitoring(self, *, stagger_seconds: float = 0.0) -> list[int]:
        """Start monitoring all active, enabled devices."""
        self._ensure_open()
        return self._monitoring_service.start_all(stagger_seconds=stagger_seconds)

    def shutdown(self, *, join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS) -> bool:
        """Stop all monitoring workers cleanly and mark the application closed.

        Idempotent: calling ``shutdown()`` more than once is safe.
        """
        with self._lifecycle_lock:
            if self._closed:
                return True
            self._closed = True

        logger.info("Shutting down NetPulseApplication")
        return self._monitor_manager.stop_all(join_timeout=join_timeout)

    def _ensure_open(self) -> None:
        with self._lifecycle_lock:
            if self._closed:
                raise ApplicationLifecycleError("NetPulseApplication has been shut down")

    def __enter__(self) -> NetPulseApplication:
        self._ensure_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.shutdown()
