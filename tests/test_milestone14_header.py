#!/usr/bin/env python3
"""
Unit and regression tests for Option B Desktop Shell:
Top Command Bar, Collapsible Left Sidebar, Persistent Collapsible MiniToo Inspector,
Desktop-Only Auto-Collapse, Creator Capture Mode, Hover Feedback, and High-DPI Scaling.
"""
import pytest
import tkinter as tk
from unittest.mock import MagicMock, patch

from config import DashboardConfig, PRESET_ALL, PRESET_AI, PRESET_CRYPTO, PRESET_SYSTEM
from ui_scale import ui_scale
from dashboard_app import DesktopDashboardApp


@pytest.fixture(scope="module")
def shared_root():
    root = tk.Tk()
    root.geometry("1280x760+80+80")
    yield root
    try:
        root.destroy()
    except Exception:
        pass


@pytest.fixture
def mock_tk_app(shared_root):
    for child in list(shared_root.children.values()):
        try:
            child.destroy()
        except Exception:
            pass

    with patch("dashboard_app.DataEngine.start"), \
         patch("dashboard_app.MiniTooController.start"), \
         patch("dashboard_app.DitooController.start"), \
         patch.object(DesktopDashboardApp, "_show_first_run"), \
         patch.object(DesktopDashboardApp, "_schedule_next_refresh"):
        app = DesktopDashboardApp(shared_root)
        app.creator_mode = False
        app.config.creator_mode = False
        app.config.target_device = "minitoo"
        app.sidebar_collapsed = False
        app.inspector_collapsed = False
        app._layout_shell_columns()
        app._render_gui(force=True)
        app.root.update_idletasks()
        app.root.update()
        yield app
        if hasattr(app, "_after_id") and app._after_id:
            try:
                app.root.after_cancel(app._after_id)
            except Exception:
                pass


def test_header_widgets_instantiation(mock_tk_app):
    """Verify Option B top command bar controls are native Tkinter widgets with hand2 cursors."""
    app = mock_tk_app
    assert hasattr(app, "header_frame")
    assert hasattr(app, "btn_device")
    assert hasattr(app, "btn_settings")
    assert hasattr(app, "btn_auto")
    assert hasattr(app, "btn_creator")
    assert hasattr(app, "btn_sidebar_toggle")
    assert hasattr(app, "btn_inspector_toggle")
    assert hasattr(app, "sidebar_nav_rows")

    for btn in (app.btn_device, app.btn_settings, app.btn_auto, app.btn_creator, app.btn_sidebar_toggle, app.btn_inspector_toggle):
        assert btn["cursor"] == "hand2"


def test_sidebar_navigation_and_collapse(mock_tk_app):
    """Verify clicking sidebar nav items updates active view and sidebar collapses cleanly."""
    app = mock_tk_app

    for nav_id in ("ai", "markets", "system", "creator", "settings", "overview"):
        _row, _bar, btn = app.sidebar_nav_rows[nav_id]
        btn.invoke()
        assert app.active_nav == nav_id

    # Collapse & expand sidebar
    assert app.sidebar_collapsed is False
    app.btn_sidebar_toggle.invoke()
    assert app.sidebar_collapsed is True
    assert app.sidebar_frame.cget("width") == ui_scale.sidebar_collapsed_w

    app.btn_sidebar_toggle.invoke()
    assert app.sidebar_collapsed is False
    assert app.sidebar_frame.cget("width") == ui_scale.sidebar_w


def test_inspector_collapse_and_desktop_only_auto_collapse(mock_tk_app):
    """Verify right-hand MiniToo inspector collapses manually and auto-collapses in desktop-only mode."""
    app = mock_tk_app
    app.config.target_device = "minitoo"
    app.inspector_collapsed = False
    app._layout_shell_columns()
    app.root.update_idletasks()
    assert app.inspector_frame.winfo_ismapped()

    # Manual toggle hides inspector
    app.btn_inspector_toggle.invoke()
    app.root.update_idletasks()
    assert app.inspector_collapsed is True
    assert not app.inspector_frame.winfo_ismapped()

    # Expand again
    app.btn_inspector_toggle.invoke()
    app.root.update_idletasks()
    assert app.inspector_collapsed is False
    assert app.inspector_frame.winfo_ismapped()

    # Desktop-only mode auto-collapses inspector
    app._select_device("desktop")
    app.root.update_idletasks()
    assert not app.inspector_frame.winfo_ismapped()

    # Switching back to MiniToo restores inspector
    app._select_device("minitoo")
    app.root.update_idletasks()
    assert app.inspector_frame.winfo_ismapped()


def test_ditoo_mode_header_buttons(mock_tk_app):
    """Verify Ditoo controls (Prev, Pause, Next, Rot) function when Ditoo target is active."""
    app = mock_tk_app
    app.creator_mode = False
    app.config.creator_mode = False
    app.config.target_device = "ditoo"
    app._render_gui(force=True)
    app.root.update_idletasks()
    app.root.update()

    assert app.frame_ditoo_nav.winfo_ismapped()

    app.ditoo.prev_asset = MagicMock()
    app.ditoo.toggle_pause = MagicMock()
    app.ditoo.next_asset = MagicMock()

    app.btn_ditoo_prev.invoke()
    app.ditoo.prev_asset.assert_called_once()

    app.btn_ditoo_pause.invoke()
    app.ditoo.toggle_pause.assert_called_once()

    app.btn_ditoo_next.invoke()
    app.ditoo.next_asset.assert_called_once()

    init_rot = app.config.ditoo_auto_rotation
    app.btn_ditoo_rot.invoke()
    assert app.config.ditoo_auto_rotation != init_rot


def test_creator_mode_header_buttons(mock_tk_app):
    """Verify Creator Mode switches aspect ratios, hides side chrome, and exits cleanly."""
    app = mock_tk_app
    app.creator_mode = False
    app.config.creator_mode = False
    app._toggle_creator()
    app.root.update_idletasks()
    app.root.update()
    assert app.creator_mode is True
    assert app.nav_creator_frame.winfo_ismapped()
    assert not app.sidebar_frame.winfo_ismapped()
    assert not app.inspector_frame.winfo_ismapped()

    app.btn_c_9_16.invoke()
    assert app.creator_aspect == "9:16"

    app.btn_c_16_9.invoke()
    assert app.creator_aspect == "16:9"

    app.btn_creator_exit.invoke()
    app.root.update_idletasks()
    app.root.update()
    assert app.creator_mode is False
    assert not app.nav_creator_frame.winfo_ismapped()
    assert app.nav_normal_frame.winfo_ismapped()


def test_header_hover_feedback_bindings(mock_tk_app):
    """Verify hover feedback (<Enter> and <Leave>) dynamically highlights button borders."""
    app = mock_tk_app
    btn = app.btn_settings
    default_border = btn._default_border
    active_border = btn._active_border

    btn._on_enter(None)
    assert btn["highlightbackground"] == active_border

    btn._on_leave(None)
    assert btn["highlightbackground"] == default_border

    btn.config(state="disabled")
    btn["highlightbackground"] = default_border
    btn._on_enter(None)
    assert btn["highlightbackground"] == default_border
    btn.config(state="normal")


def test_header_independent_of_connection_status(mock_tk_app):
    """Verify disconnected/reconnecting hardware never disables unrelated desktop controls."""
    app = mock_tk_app
    app.creator_mode = False
    app.config.creator_mode = False
    app.config.target_device = "ditoo"
    app.state.set_ditoo_status(False, "DITOO ○ RECONNECTING")
    app._render_gui(force=True)
    app.root.update_idletasks()
    app.root.update()

    assert "reconnecting" in app.lbl_status_pill["text"].lower()
    assert app.btn_settings["state"] == "normal"
    assert app.btn_creator["state"] == "normal"
    assert app.btn_auto["state"] == "disabled"
    assert app.btn_device["state"] == "normal"


def test_header_scales_across_dpis(mock_tk_app):
    """Verify UI scaling factors (100%, 125%, 150%, 200%) apply cleanly without errors."""
    app = mock_tk_app
    for s_opt in ("100%", "125%", "150%", "200%"):
        ui_scale.update_setting(s_opt)
        app._build_header_widgets()
        app._build_sidebar()
        app._build_inspector()
        app._layout_shell_columns()
        app._render_gui(force=True)
        app.root.update_idletasks()
        app.root.update()
        assert app.header_frame.winfo_exists()
        assert app.btn_settings.winfo_exists()
        assert app.btn_device.winfo_exists()
    ui_scale.update_setting("AUTO")
