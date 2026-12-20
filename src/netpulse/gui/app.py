"""Main CustomTkinter desktop window, navigation, polling, and shutdown flow."""

from __future__ import annotations

import logging
from collections.abc import Callable

import customtkinter as ctk

from netpulse import __version__
from netpulse.application import AppSettings, NetPulseApplication
from netpulse.gui.theme import (
    APP_TITLE,
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    FONT_BODY_BOLD,
    FONT_SECTION,
    FONT_SMALL,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    PALETTE,
    SIDEBAR_WIDTH,
    resolve_appearance_mode,
)
from netpulse.gui.views import (
    AnalyticsView,
    BaseView,
    ConnectivityView,
    DashboardView,
    DevicesView,
    HistoryView,
    SettingsView,
)

logger = logging.getLogger(__name__)

EVENT_POLL_INTERVAL_MS = 250

NAV_ITEMS: tuple[tuple[str, str], ...] = (
    ("dashboard", "Dashboard"),
    ("devices", "Devices"),
    ("connectivity", "Connectivity Check"),
    ("history", "History"),
    ("analytics", "Analytics"),
    ("settings", "Settings"),
)


class NetPulseWindow(ctk.CTk):
    """Top-level CustomTkinter application window for NetPulse."""

    def __init__(self, app: NetPulseApplication) -> None:
        self._app = app
        self._closing = False
        self._event_poll_job: str | None = None
        self._refresh_job: str | None = None
        self._scheduled_jobs: set[str] = set()
        self._active_page: str | None = None
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._views: dict[str, BaseView] = {}

        # Apply appearance before constructing widgets (dark by default).
        initial_settings = self._app.settings.load_or_default()
        has_saved = self._app.settings.path.exists()
        ctk.set_appearance_mode(
            resolve_appearance_mode(initial_settings.theme, has_saved_file=has_saved)
        )
        ctk.set_default_color_theme("blue")

        super().__init__()

        self.title(APP_TITLE)
        self.geometry(f"{DEFAULT_WINDOW_WIDTH}x{DEFAULT_WINDOW_HEIGHT}")
        self.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        self.resizable(True, True)
        self.configure(fg_color=PALETTE.bg_app)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_content_area()
        self._build_views()

        self.navigate("dashboard")
        self._update_sidebar_monitoring_status()
        self._schedule_event_poll()
        self._schedule_periodic_refresh(initial_settings.dashboard_refresh_seconds)

    @property
    def active_page(self) -> str | None:
        """Key of the currently displayed page."""
        return self._active_page

    @property
    def is_closing(self) -> bool:
        """True once shutdown has begun."""
        return self._closing

    def _build_sidebar(self) -> None:
        self.sidebar = ctk.CTkFrame(
            self,
            width=SIDEBAR_WIDTH,
            corner_radius=0,
            fg_color=PALETTE.bg_sidebar,
        )
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_columnconfigure(0, weight=1)
        self.sidebar.grid_rowconfigure(len(NAV_ITEMS) + 2, weight=1)

        brand_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_frame.grid(row=0, column=0, sticky="ew", padx=18, pady=(20, 18))
        ctk.CTkLabel(
            brand_frame,
            text=APP_TITLE,
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            brand_frame,
            text=f"Network Monitor v{__version__}",
            font=FONT_SMALL,
            text_color=PALETTE.text_muted,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        for idx, (page_key, label) in enumerate(NAV_ITEMS, start=1):
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                height=38,
                corner_radius=8,
                font=FONT_BODY_BOLD,
                fg_color="transparent",
                hover_color=PALETTE.neutral_btn_hover,
                text_color=PALETTE.text_primary,
                command=lambda k=page_key: self.navigate(k),
            )
            btn.grid(row=idx, column=0, sticky="ew", padx=12, pady=3)
            self._nav_buttons[page_key] = btn

        status_box = ctk.CTkFrame(
            self.sidebar,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=8,
        )
        status_box.grid(row=len(NAV_ITEMS) + 3, column=0, sticky="ew", padx=12, pady=16)
        status_box.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            status_box,
            text="Background Monitor",
            font=FONT_SMALL,
            text_color=PALETTE.text_muted,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 2))

        self.sidebar_monitor_label = ctk.CTkLabel(
            status_box,
            text="Idle",
            font=FONT_BODY_BOLD,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.sidebar_monitor_label.grid(row=1, column=0, sticky="w", padx=10, pady=(0, 8))

    def _build_content_area(self) -> None:
        self.content_area = ctk.CTkFrame(self, fg_color=PALETTE.bg_app, corner_radius=0)
        self.content_area.grid(row=0, column=1, sticky="nsew")
        self.content_area.grid_columnconfigure(0, weight=1)
        self.content_area.grid_rowconfigure(0, weight=1)

    def _build_views(self) -> None:
        self._views = {
            "dashboard": DashboardView(
                self.content_area,
                self._app,
                on_monitoring_changed=self._update_sidebar_monitoring_status,
            ),
            "devices": DevicesView(
                self.content_area,
                self._app,
                on_monitoring_changed=self._update_sidebar_monitoring_status,
            ),
            "connectivity": ConnectivityView(self.content_area, self._app),
            "history": HistoryView(self.content_area, self._app),
            "analytics": AnalyticsView(self.content_area, self._app),
            "settings": SettingsView(
                self.content_area,
                self._app,
                on_settings_applied=self._on_settings_applied,
            ),
        }

    def navigate(self, page_key: str) -> None:
        """Switch the main content area to ``page_key``."""
        if self._closing or page_key not in self._views:
            return

        if self._active_page is not None and self._active_page in self._views:
            prev = self._views[self._active_page]
            prev.on_hide()
            prev.grid_remove()

        self._active_page = page_key
        view = self._views[page_key]
        view.grid(row=0, column=0, sticky="nsew")
        view.on_show()

        for key, btn in self._nav_buttons.items():
            if key == page_key:
                btn.configure(fg_color=PALETTE.accent, text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", text_color=PALETTE.text_primary)

    def _on_settings_applied(self, settings: AppSettings) -> None:
        ctk.set_appearance_mode(resolve_appearance_mode(settings.theme, has_saved_file=True))
        self._schedule_periodic_refresh(settings.dashboard_refresh_seconds)

    def _update_sidebar_monitoring_status(self) -> None:
        if self._closing or self._app.is_closed:
            return
        monitored = self._app.monitoring.active_device_ids()
        if monitored:
            self.sidebar_monitor_label.configure(
                text=f"Active ({len(monitored)} device(s))",
                text_color=PALETTE.success,
            )
        else:
            self.sidebar_monitor_label.configure(
                text="Idle",
                text_color=PALETTE.text_secondary,
            )

    def _schedule_job(
        self,
        attr_name: str,
        delay_ms: int,
        callback: Callable[[], None],
    ) -> None:
        if self._closing:
            return
        self._cancel_job(attr_name)
        job_id = self.after(delay_ms, callback)
        self._scheduled_jobs.add(job_id)
        setattr(self, attr_name, job_id)

    def _schedule_event_poll(self) -> None:
        self._schedule_job(
            "_event_poll_job",
            EVENT_POLL_INTERVAL_MS,
            self._poll_monitoring_events,
        )

    def _poll_monitoring_events(self) -> None:
        self._cancel_job("_event_poll_job")
        if self._closing or self._app.is_closed or not self.winfo_exists():
            return

        events = self._app.monitoring.drain_events()
        if events:
            self._update_sidebar_monitoring_status()
            if self._active_page in {"dashboard", "devices", "history"}:
                self._views[self._active_page].refresh_data()

        self._schedule_event_poll()

    def _schedule_periodic_refresh(self, interval_seconds: int) -> None:
        delay_ms = max(1, interval_seconds) * 1000
        self._schedule_job("_refresh_job", delay_ms, self._periodic_refresh)

    def _periodic_refresh(self) -> None:
        self._cancel_job("_refresh_job")
        if self._closing or self._app.is_closed or not self.winfo_exists():
            return

        self._update_sidebar_monitoring_status()
        if self._active_page in {"dashboard", "devices"}:
            self._views[self._active_page].refresh_data()

        interval = self._app.settings.get().dashboard_refresh_seconds
        self._schedule_periodic_refresh(interval)

    def _cancel_job(self, attr_name: str) -> None:
        job_id = getattr(self, attr_name, None)
        if job_id is not None:
            try:
                self.after_cancel(job_id)
            except Exception:
                pass
            self._scheduled_jobs.discard(job_id)
            setattr(self, attr_name, None)

    def _cancel_all_jobs(self) -> None:
        self._cancel_job("_event_poll_job")
        self._cancel_job("_refresh_job")
        for job_id in list(self._scheduled_jobs):
            try:
                self.after_cancel(job_id)
            except Exception:
                pass
        self._scheduled_jobs.clear()

    def on_close(self) -> None:
        """Stop scheduled callbacks, clean up views, shut down services, and exit."""
        if self._closing:
            return
        self._closing = True

        self._cancel_all_jobs()

        for view in self._views.values():
            try:
                view.cleanup()
            except Exception:  # pragma: no cover - defensive cleanup
                logger.exception("Error cleaning up GUI view %s", type(view).__name__)

        try:
            self._app.shutdown()
        except Exception:  # pragma: no cover - defensive cleanup
            logger.exception("Error shutting down NetPulseApplication")

        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:  # pragma: no cover - defensive cleanup
            logger.exception("Error destroying main window")


def run_gui(
    app: NetPulseApplication,
    *,
    window_factory: Callable[[NetPulseApplication], NetPulseWindow] = NetPulseWindow,
) -> int:
    """Create and run the NetPulse CustomTkinter desktop GUI.

    Ensures ``app.shutdown()`` is always called even if window construction or
    ``mainloop()`` exits abnormally.
    """
    try:
        window = window_factory(app)
        window.mainloop()
    finally:
        if not app.is_closed:
            app.shutdown()
    return 0
