"""Full-page GUI views (dashboard, devices, connectivity check, history, analytics, settings)."""

from netpulse.gui.views.analytics_view import AnalyticsView
from netpulse.gui.views.base_view import BaseView
from netpulse.gui.views.connectivity_view import ConnectivityView
from netpulse.gui.views.dashboard_view import DashboardView
from netpulse.gui.views.devices_view import DevicesView
from netpulse.gui.views.history_view import HistoryView
from netpulse.gui.views.settings_view import SettingsView

__all__ = [
    "AnalyticsView",
    "BaseView",
    "ConnectivityView",
    "DashboardView",
    "DevicesView",
    "HistoryView",
    "SettingsView",
]
