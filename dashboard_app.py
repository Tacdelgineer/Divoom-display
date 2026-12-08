#!/usr/bin/env python3
"""
AI Desk Dashboard — Desktop Companion App & Divoom MiniToo Controller.
Option B: Modern Information-Dense Developer Dashboard (Linear + TradingView inspired).

Architecture:
- Persistent Top Command Bar (breadcrumb, freshness, device selector, status pill, toggles)
- Collapsible Left Sidebar (Overview, AI Usage, Markets, System, Creator, Settings)
- Dense Responsive Center Workspace (KPI ribbon, TradingView-style watchlists with sparklines,
  AI quotas & truthful Claude diagnostics, workstation & agent telemetry, inline Settings)
- Persistent Collapsible Right-Hand MiniToo Inspector (true 5:4 retro pixel LCD mirror,
  Prev/Next/Cycle, active display page quick-selector, one-click Fix connection)
- Auto-collapses Device Inspector in Desktop-Only mode
- Zero-flicker dirty-checked canvas updates + native High-DPI interactive controls
"""
from __future__ import annotations

import os
import sys
import time
import threading
import tkinter as tk
from tkinter import simpledialog
from typing import Optional, Dict, Tuple, Any, List
from PIL import Image, ImageTk

# 1. Enable High-DPI awareness on Windows BEFORE creating any Tk root handle
from ui_scale import (
    enable_high_dpi_awareness,
    ui_scale,
    UI_SCALE_OPTIONS,
    PALETTE,
    UI_FONT_SANS,
    UI_FONT_MONO,
)

enable_high_dpi_awareness()

from config import (
    DashboardConfig,
    get_log_path,
    ALL_PAGE_IDS,
    PAGE_LABELS,
    ALL_SECTIONS,
    SECTION_TITLES,
    SECTION_CRYPTO,
    SECTION_AI_USAGE,
    SECTION_SYSTEM,
    SECTION_STOCKS,
    SECTION_SIGNALS,
    ALL_PRESETS,
    PRESET_ALL,
    PRESET_AI,
    PRESET_CRYPTO,
    PRESET_STOCKS,
    PRESET_SIGNALS,
    PRESET_MARKETS,
    PRESET_SYSTEM,
)
from ui_components import FirstRunDialog, SettingsDialog, ClaudeAccountsDialog, DevicePanelDialog
from detector import get_all_com_ports, open_windows_bluetooth_settings
from engine import (
    DashboardState,
    DataEngine,
    MiniTooController,
    DitooController,
    WindowsAutostart,
)
from models import PageData, MetricItem, StockQuote, PredictionMarketSignal
from src.renderers.ditoo_16 import (
    Crypto16Renderer,
    Stock16Renderer,
    format_abbreviated_price,
    format_delta_pct,
    BRAND_COLORS,
    CRYPTO_BRAND_COLORS,
)


def rgb_to_hex(color: Any, default: str = "#3B82F6") -> str:
    """Convert RGB tuple or string to valid Tkinter hex color string."""
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return f"#{int(color[0]):02x}{int(color[1]):02x}{int(color[2]):02x}"
    if isinstance(color, str):
        return color
    return default


def _log_startup(msg: str) -> None:
    log_file = get_log_path()
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def setup_logging():
    log_file = get_log_path()
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            f.write(f"\n[{ts}] === AI Desk Dashboard Launch (Option B Developer Dashboard) ===\n")
            f.write(f"[{ts}] Python: {sys.version.split()[0]} | Frozen: {getattr(sys, 'frozen', False)} | PID: {os.getpid()}\n")
            f.write(f"[{ts}] Executable: {sys.executable}\n")
            f.write(f"[{ts}] CWD: {os.getcwd()}\n")
    except Exception:
        pass

    def excepthook(exc_type, exc_val, exc_tb):
        import traceback
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                f.write(f"[{ts}] UNCAUGHT EXCEPTION:\n")
                traceback.print_exception(exc_type, exc_val, exc_tb, file=f)
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc_val, exc_tb)

    sys.excepthook = excepthook


# Option B Restrained Dark Graphite + Ice Blue Palette
P = PALETTE
NAV_ITEMS = [
    ("overview", "◫", "Overview"),
    ("ai", "✦", "AI Usage"),
    ("markets", "↗", "Markets"),
    ("system", "⬡", "System"),
    ("creator", "▣", "Creator"),
    ("settings", "⚙", "Settings"),
]

NAV_LABELS = {k: lbl for k, _, lbl in NAV_ITEMS}


class DesktopDashboardApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self._closing = False
        self.root.title("AI Desk Dashboard")
        self.root.configure(bg=P["bg_base"])
        self._apply_window_chrome()

        # 1. Load Persistent Configuration & Initialize UI Scale
        self.config = DashboardConfig.load()
        self.config.start_with_windows = False
        ui_scale.update_setting(self.config.ui_scale)

        # Normalize legacy single-section presets when opening Option B Overview
        # so the overview shows AI, Markets, and System simultaneously.
        if (
            self.config.active_preset != PRESET_ALL
            and any(self.config.enabled_sections.values())
            and not all(self.config.enabled_sections.values())
        ):
            self.config.apply_preset(PRESET_ALL)
            self.config.save()

        self.active_nav: str = getattr(self.config, "active_nav", "overview") or "overview"
        if self.active_nav not in NAV_LABELS:
            self.active_nav = "overview"
        self.sidebar_collapsed: bool = bool(getattr(self.config, "sidebar_collapsed", False))
        self.inspector_collapsed: bool = bool(getattr(self.config, "inspector_collapsed", False))
        self.watch_tab: str = "crypto"  # "crypto", "stocks", "signals"

        self.focus_section: Optional[str] = None
        self.creator_mode: bool = bool(getattr(self.config, "creator_mode", False))
        self.creator_aspect: str = getattr(self.config, "creator_aspect", "16:9")
        self.is_fullscreen: bool = False

        # Compute initial window geometry
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        win_w = self.config.window_width if (self.config.window_width and self.config.window_width >= 760) else ui_scale.default_window_w
        win_h = self.config.window_height if (self.config.window_height and self.config.window_height >= 580) else ui_scale.default_window_h
        win_w = min(win_w, max(760, screen_w - 40))
        win_h = min(win_h, max(580, screen_h - 80))

        if self.config.window_x is not None and self.config.window_y is not None:
            wx = max(0, min(self.config.window_x, screen_w - 140))
            wy = max(0, min(self.config.window_y, screen_h - 140))
            self.root.geometry(f"{win_w}x{win_h}+{wx}+{wy}")
        else:
            cx = max(0, (screen_w - win_w) // 2)
            cy = max(0, (screen_h - win_h) // 2)
            self.root.geometry(f"{win_w}x{win_h}+{cx}+{cy}")

        self.root.minsize(ui_scale.min_window_w, ui_scale.min_window_h)
        self.root.resizable(True, True)

        if self.config.window_maximized:
            try:
                self.root.state("zoomed")
            except Exception:
                pass

        # 2. Initialize Shared State & Background Workers
        self.state = DashboardState(config=self.config)
        self.engine = DataEngine(self.state, config=self.config)
        self.minitoo = MiniTooController(self.state, config=self.config)
        self.ditoo = DitooController(self.state, config=self.config)
        self.autostart_enabled = WindowsAutostart.is_enabled()

        # Render / interaction state
        self._data_version: int = 0
        self._last_canvas_sig: Optional[Tuple[Any, ...]] = None
        self._last_inspector_pages_sig: Optional[Tuple[str, ...]] = None
        self._fixing_inline: bool = False
        self._fix_inline_msg: str = ""
        self._fix_inline_color: str = P["text_muted"]
        self._ditoo_photo = None
        self._minitoo_photo = None
        self._last_win_size: Optional[Tuple[int, int]] = None
        self._resize_job = None
        self._after_id = None

        # Hitboxes for canvas interactive regions
        self.hovered_key: Optional[str] = None
        self.click_targets: List[Tuple[str, Tuple[int, int, int, int], Any]] = []
        self.card_bounds: Dict[str, Tuple[int, int, int, int]] = {}
        self.stock_mode_bounds: Dict[str, Tuple[int, int, int, int]] = {}
        self.ditoo_btn_bounds: Dict[str, Tuple[int, int, int, int]] = {}
        self.ditoo_crypto_bounds: Dict[str, Tuple[int, int, int, int]] = {}
        self.ditoo_stock_bounds: Dict[str, Tuple[int, int, int, int]] = {}

        # 3. Build Persistent Option B Shell (Top Bar + Sidebar + Center + Right Inspector)
        self.header_frame = tk.Frame(self.root, bg=P["bg_topbar"])
        self.header_frame.pack(side="top", fill="x")
        self._build_header_widgets()

        self.header_divider = tk.Frame(self.root, bg=P["border"], height=1)
        self.header_divider.pack(side="top", fill="x")

        self.shell_frame = tk.Frame(self.root, bg=P["bg_base"])
        self.shell_frame.pack(side="top", fill="both", expand=True)

        # Left Collapsible Sidebar
        self.sidebar_frame = tk.Frame(self.shell_frame, bg=P["bg_sidebar"])
        self.sidebar_divider = tk.Frame(self.shell_frame, bg=P["border"], width=1)
        self._build_sidebar()

        # Right Persistent Collapsible MiniToo Inspector
        self.inspector_divider = tk.Frame(self.shell_frame, bg=P["border"], width=1)
        self.inspector_frame = tk.Frame(self.shell_frame, bg=P["bg_topbar"])
        self._build_inspector()

        # Center Main Container (Canvas for data views + Embedded Frame for Settings)
        self.center_frame = tk.Frame(self.shell_frame, bg=P["bg_base"])

        self.canvas_holder = tk.Frame(self.center_frame, bg=P["bg_base"])
        self.canvas = tk.Canvas(
            self.canvas_holder,
            bg=P["bg_base"],
            highlightthickness=0,
            bd=0,
        )
        self.canvas_vscroll = tk.Scrollbar(
            self.canvas_holder,
            orient="vertical",
            command=self.canvas.yview,
            bg=P["bg_panel"],
            troughcolor=P["bg_base"],
            bd=0,
            width=10,
        )
        self.canvas.configure(yscrollcommand=self.canvas_vscroll.set)
        self.canvas.pack(side="left", fill="both", expand=True)

        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Leave>", self._on_mouse_leave)
        self.canvas.bind("<Button-1>", self._on_mouse_click)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)

        # Inline Settings Frame (shown when active_nav == "settings")
        self.inline_settings_holder = tk.Frame(self.center_frame, bg=P["bg_base"])
        self._settings_built = False

        # Pack shell columns cleanly
        self._layout_shell_columns()

        self.root.bind("<Configure>", self._on_window_configure)

        # 4. Keyboard Shortcuts
        self.root.bind("<Control-comma>", lambda e: self._switch_nav("settings"))
        self.root.bind("<Control-p>", lambda e: self._switch_nav("settings"))
        self.root.bind("1", lambda e: self._on_number_shortcut("overview", PRESET_ALL))
        self.root.bind("2", lambda e: self._on_number_shortcut("ai", PRESET_AI))
        self.root.bind("3", lambda e: self._on_number_shortcut("markets", PRESET_CRYPTO))
        self.root.bind("4", lambda e: self._on_number_shortcut("markets", PRESET_STOCKS, watch="stocks"))
        self.root.bind("5", lambda e: self._on_number_shortcut("markets", PRESET_SIGNALS, watch="signals"))
        self.root.bind("6", lambda e: self._on_number_shortcut("system", PRESET_SYSTEM))
        self.root.bind("<F11>", lambda e: self._toggle_fullscreen())
        self.root.bind("<Escape>", lambda e: self._on_escape())

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # 5. Start Workers (defer hardware worker if first-run wizard must probe first!)
        self.state.add_listener(self._on_state_event)
        self.engine.start()

        if not self.config.first_run_completed:
            self.root.after(150, self._show_first_run)
        else:
            self._sync_hardware_workers()

        self._render_gui(force=True)
        # Guarantee the main window is visible and raised when launched from Explorer/shortcut
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    # ==========================================================================
    # WIDGET FACTORY HELPERS
    # ==========================================================================
    def _apply_window_chrome(self):
        """Apply custom app icon and Windows 10/11 native dark title bar when supported."""
        try:
            base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
            icon_path = os.path.join(base_dir, "assets", "icon.png")
            if os.path.exists(icon_path):
                self._app_icon = ImageTk.PhotoImage(Image.open(icon_path).resize((32, 32), Image.Resampling.LANCZOS))
                self.root.iconphoto(True, self._app_icon)
        except Exception:
            pass
        if sys.platform == "win32":
            def _set_dark_bar():
                try:
                    import ctypes
                    hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
                    val = ctypes.c_int(1)
                    # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win11/20H1+, 19 on older Win10)
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
                except Exception:
                    pass
            self.root.after(10, _set_dark_bar)

    def _create_flat_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        fg: str = P["text_primary"],
        bg: str = P["bg_btn"],
        active_fg: Optional[str] = None,
        active_bg: str = P["bg_btn_hover"],
        border: str = P["border"],
        active_border: str = P["border_hover"],
        font: Optional[Any] = None,
        anchor: str = "center",
    ) -> tk.Button:
        if font is None:
            font = ui_scale.f_btn
        if active_fg is None:
            active_fg = P["text_bright"]
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            font=font,
            fg=fg,
            bg=bg,
            activeforeground=active_fg,
            activebackground=active_bg,
            relief="flat",
            bd=1,
            highlightthickness=1,
            highlightbackground=border,
            highlightcolor=active_border,
            cursor="hand2",
            anchor=anchor,
        )
        btn._default_border = border
        btn._active_border = active_border
        btn._default_bg = bg
        btn._hover_bg = active_bg

        def on_enter(_e):
            if btn["state"] != "disabled":
                btn.config(highlightbackground=btn._active_border, bg=btn._hover_bg)

        def on_leave(_e):
            if btn["state"] != "disabled":
                btn.config(highlightbackground=btn._default_border, bg=btn._default_bg)

        btn._on_enter = on_enter
        btn._on_leave = on_leave
        btn.bind("<Enter>", on_enter)
        btn.bind("<Leave>", on_leave)
        return btn

    # ==========================================================================
    # TOP COMMAND BAR
    # ==========================================================================
    def _build_header_widgets(self):
        """Construct the Option B Top Command Bar and Creator Mode Bar."""
        for w in self.header_frame.winfo_children():
            w.destroy()

        # 1. Normal Top Command Bar
        self.nav_normal_frame = tk.Frame(self.header_frame, bg=P["bg_topbar"])
        self.nav_normal_frame.pack(fill="x", padx=ui_scale.s(12), pady=ui_scale.s(7))

        # Left side: Sidebar toggle + Brand mark + Title / Breadcrumb
        self.btn_sidebar_toggle = self._create_flat_button(
            self.nav_normal_frame,
            text="☰",
            command=self._toggle_sidebar,
            fg=P["text_secondary"],
            bg=P["bg_topbar"],
            active_bg=P["bg_hover"],
            border=P["bg_topbar"],
            active_border=P["border"],
            font=ui_scale.sans(10, "normal"),
        )
        self.btn_sidebar_toggle.pack(side="left", padx=(0, ui_scale.s(8)), ipadx=ui_scale.s(4), ipady=ui_scale.s(1))

        brand_dot = tk.Canvas(
            self.nav_normal_frame,
            width=ui_scale.s(10),
            height=ui_scale.s(10),
            bg=P["bg_topbar"],
            highlightthickness=0,
        )
        brand_dot.create_rectangle(0, 0, ui_scale.s(10), ui_scale.s(10), fill=P["accent"], outline="")
        brand_dot.pack(side="left", padx=(0, ui_scale.s(8)))

        self.lbl_title = tk.Label(
            self.nav_normal_frame,
            text="AI Desk Dashboard",
            font=ui_scale.f_app_title,
            fg=P["text_bright"],
            bg=P["bg_topbar"],
        )
        self.lbl_title.pack(side="left")

        tk.Label(
            self.nav_normal_frame,
            text="/",
            font=ui_scale.f_body,
            fg=P["text_dim"],
            bg=P["bg_topbar"],
        ).pack(side="left", padx=ui_scale.s(7))

        self.lbl_breadcrumb = tk.Label(
            self.nav_normal_frame,
            text=NAV_LABELS.get(self.active_nav, "Overview"),
            font=ui_scale.f_body,
            fg=P["text_secondary"],
            bg=P["bg_topbar"],
        )
        self.lbl_breadcrumb.pack(side="left")

        # Ditoo quick transport bar (only mapped when Ditoo target is active)
        self.frame_ditoo_nav = tk.Frame(self.nav_normal_frame, bg=P["bg_topbar"])
        self.btn_ditoo_prev = self._create_flat_button(
            self.frame_ditoo_nav, text="◀ Prev", command=self._on_ditoo_prev
        )
        self.btn_ditoo_prev.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(6), ipady=ui_scale.s(1))
        self.btn_ditoo_pause = self._create_flat_button(
            self.frame_ditoo_nav, text="Pause", command=self._on_ditoo_pause, fg=P["green_text"]
        )
        self.btn_ditoo_pause.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(6), ipady=ui_scale.s(1))
        self.btn_ditoo_next = self._create_flat_button(
            self.frame_ditoo_nav, text="Next ▶", command=self._on_ditoo_next
        )
        self.btn_ditoo_next.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(6), ipady=ui_scale.s(1))
        self.btn_ditoo_rot = self._create_flat_button(
            self.frame_ditoo_nav, text="Rot: On", command=self._on_ditoo_rot, fg=P["green_text"]
        )
        self.btn_ditoo_rot.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(6), ipady=ui_scale.s(1))

        # Expanding spacer
        tk.Frame(self.nav_normal_frame, bg=P["bg_topbar"]).pack(side="left", fill="x", expand=True)

        # Right side controls (packed right-to-left)
        self.btn_inspector_toggle = self._create_flat_button(
            self.nav_normal_frame,
            text="◨ Inspector",
            command=self._toggle_inspector,
            fg=P["text_secondary"],
            bg=P["bg_btn"],
            border=P["border"],
            active_border=P["border_hover"],
        )
        self.btn_inspector_toggle.pack(side="right", padx=(ui_scale.s(6), 0), ipadx=ui_scale.s(7), ipady=ui_scale.s(2))

        self.btn_settings = self._create_flat_button(
            self.nav_normal_frame,
            text="Settings",
            command=lambda: self._switch_nav("settings"),
            fg=P["text_primary"],
            bg=P["bg_btn"],
            border=P["border"],
            active_border=P["accent"],
        )
        self.btn_settings.pack(side="right", padx=(ui_scale.s(6), 0), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        self.btn_creator = self._create_flat_button(
            self.nav_normal_frame,
            text="Creator",
            command=self._toggle_creator,
            fg=P["text_primary"],
            bg=P["bg_btn"],
            border=P["border"],
            active_border=P["accent"],
        )
        self.btn_creator.pack(side="right", padx=(ui_scale.s(6), 0), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        self.btn_device = self._create_flat_button(
            self.nav_normal_frame,
            text="MiniToo ▾",
            command=self._on_device_btn_clicked,
            fg=P["accent_soft"],
            bg=P["bg_btn"],
            border=P["border"],
            active_border=P["accent"],
        )
        self.btn_device.pack(side="right", padx=(ui_scale.s(6), 0), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        # Status Pill (clickable to open DevicePanelDialog)
        self.lbl_status_pill = tk.Label(
            self.nav_normal_frame,
            text="● MiniToo · Connecting",
            font=ui_scale.mono(8, "bold"),
            fg=P["amber_text"],
            bg=P["amber_bg"],
            relief="solid",
            bd=1,
            highlightthickness=1,
            highlightbackground=P["amber_border"],
            cursor="hand2",
            padx=ui_scale.s(8),
            pady=ui_scale.s(3),
        )
        self.lbl_status_pill.pack(side="right", padx=(ui_scale.s(8), 0))
        self.lbl_status_pill.bind("<Button-1>", lambda e: self._open_device_panel())

        self.lbl_freshness = tk.Label(
            self.nav_normal_frame,
            text="Sync live",
            font=ui_scale.f_mono_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
        )
        self.lbl_freshness.pack(side="right", padx=(0, ui_scale.s(4)))

        # Keep hidden disabled manual-only reference for lifecycle policy transparency
        self.btn_auto = self._create_flat_button(
            self.nav_normal_frame,
            text="Manual only",
            command=self._toggle_autostart,
            fg=P["text_muted"],
            bg=P["bg_btn"],
        )
        if WindowsAutostart.MANUAL_LAUNCH_ONLY:
            self.btn_auto.configure(state="disabled")

        # 2. Creator Capture Header Bar (shown only in Creator Mode)
        self.nav_creator_frame = tk.Frame(self.header_frame, bg=P["bg_topbar"])

        self.btn_creator_exit = self._create_flat_button(
            self.nav_creator_frame,
            text="✕ Exit Creator (Esc)",
            command=self._exit_creator,
            fg=P["red_text"],
            bg=P["red_bg"],
            active_bg="#3A1A1E",
            active_fg=P["red_text"],
            border=P["red_border"],
            active_border=P["red"],
            font=ui_scale.f_btn_bold,
        )
        self.btn_creator_exit.pack(side="left", padx=(ui_scale.s(12), ui_scale.s(14)), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        tk.Label(
            self.nav_creator_frame,
            text="Aspect:",
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
        ).pack(side="left", padx=(0, ui_scale.s(6)))

        self.btn_c_16_9 = self._create_flat_button(
            self.nav_creator_frame,
            text="16:9",
            command=lambda: self._set_creator_aspect("16:9"),
        )
        self.btn_c_16_9.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        self.btn_c_9_16 = self._create_flat_button(
            self.nav_creator_frame,
            text="9:16 Shorts",
            command=lambda: self._set_creator_aspect("9:16"),
        )
        self.btn_c_9_16.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        tk.Label(
            self.nav_creator_frame,
            text="View:",
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
        ).pack(side="left", padx=(ui_scale.s(12), ui_scale.s(6)))

        self.creator_preset_btn_widgets: Dict[str, tk.Button] = {}
        for p_name in ["ALL", "AI", "CRYPTO", "STOCKS", "SIGNALS", "SYSTEM"]:
            b = self._create_flat_button(
                self.nav_creator_frame,
                text=p_name.title() if p_name != "AI" else "AI",
                command=lambda p=p_name: self._apply_preset_shortcut(p),
            )
            b.pack(side="left", padx=ui_scale.s(2), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))
            self.creator_preset_btn_widgets[p_name] = b

        tk.Label(
            self.nav_creator_frame,
            text="Clean Capture View",
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
        ).pack(side="right", padx=ui_scale.s(14))

    def _update_header_widgets(self):
        target = getattr(self.config, "target_device", "minitoo").lower()

        if self.creator_mode:
            self.nav_normal_frame.pack_forget()
            self.nav_creator_frame.pack(fill="x", pady=ui_scale.s(7))

            for btn, active in ((self.btn_c_16_9, self.creator_aspect == "16:9"), (self.btn_c_9_16, self.creator_aspect == "9:16")):
                btn._default_bg = P["accent_bg"] if active else P["bg_btn"]
                btn._default_border = P["accent"] if active else P["border"]
                btn.config(
                    bg=btn._default_bg,
                    fg=P["accent_soft"] if active else P["text_secondary"],
                    highlightbackground=btn._default_border,
                )

            for p_name, b in self.creator_preset_btn_widgets.items():
                is_active = (self.config.active_preset == p_name)
                b._default_bg = P["accent_bg"] if is_active else P["bg_btn"]
                b._default_border = P["accent"] if is_active else P["border"]
                b.config(
                    bg=b._default_bg,
                    fg=P["accent_soft"] if is_active else P["text_secondary"],
                    highlightbackground=b._default_border,
                )
            return

        self.nav_creator_frame.pack_forget()
        self.nav_normal_frame.pack(fill="x", padx=ui_scale.s(12), pady=ui_scale.s(7))

        self.lbl_breadcrumb.config(text=NAV_LABELS.get(self.active_nav, "Overview"))

        # Ditoo controls in top bar only when Ditoo is selected
        if target == "ditoo":
            if not self.frame_ditoo_nav.winfo_ismapped():
                self.frame_ditoo_nav.pack(side="left", padx=(ui_scale.s(14), 0))
            if self.config.ditoo_is_paused:
                self.btn_ditoo_pause.config(text="▶ Resume", fg=P["amber_text"])
            else:
                self.btn_ditoo_pause.config(text="⏸ Pause", fg=P["green_text"])
            self.btn_ditoo_rot.config(
                text="Rot: On" if self.config.ditoo_auto_rotation else "Rot: Off",
                fg=P["green_text"] if self.config.ditoo_auto_rotation else P["text_muted"],
            )
        else:
            if self.frame_ditoo_nav.winfo_ismapped():
                self.frame_ditoo_nav.pack_forget()

        dev_labels = {
            "minitoo": "MiniToo ▾",
            "ditoo": "Ditoo ▾",
            "preview": "Dual ▾",
            "dual": "Dual ▾",
            "desktop": "Desktop ▾",
            "auto": "MiniToo ▾",
        }
        self.btn_device.config(text=dev_labels.get(target, "MiniToo ▾"))

        # Freshness indicator
        last_u = getattr(self.state, "_last_update_time", 0.0)
        if last_u > 0:
            age = max(0, int(time.time() - last_u))
            self.lbl_freshness.config(text=f"Sync {age}s" if age > 0 else "Sync live")
        else:
            self.lbl_freshness.config(text="Syncing…")

        # Inspector toggle label
        insp_visible = self._should_show_inspector()
        self.btn_inspector_toggle.config(
            text="◨ Inspector" if insp_visible else "◧ Inspector",
            fg=P["accent_soft"] if insp_visible else P["text_muted"],
        )

        # Device Status Pill
        if target == "desktop":
            pill_text = "● Desktop Only"
            fg, bg, bd = P["text_secondary"], P["bg_btn"], P["border"]
        elif target == "ditoo":
            st = getattr(self.state, "ditoo_state", "OFFLINE").upper()
            if "CONNECTED" in st:
                fg, bg, bd = P["green_text"], P["green_bg"], P["green_border"]
                pill_text = "● Ditoo · Connected"
            elif "CONNECT" in st or "RECONNECT" in st:
                fg, bg, bd = P["amber_text"], P["amber_bg"], P["amber_border"]
                pill_text = f"⟳ Ditoo · {st.title()}"
            else:
                fg, bg, bd = P["red_text"], P["red_bg"], P["red_border"]
                pill_text = f"○ Ditoo · {st.title()}"
        else:
            st = getattr(self.state, "minitoo_state", "OFFLINE").upper()
            port_s = getattr(self.minitoo, "port", None) or self.config.minitoo_port or "AUTO"
            if self.state.minitoo_connected or st == "CONNECTED":
                fg, bg, bd = P["green_text"], P["green_bg"], P["green_border"]
                pill_text = f"● {port_s} · Connected"
            elif "CONNECT" in st or "RECONNECT" in st:
                fg, bg, bd = P["amber_text"], P["amber_bg"], P["amber_border"]
                pill_text = f"⟳ MiniToo · {st.title()}"
            elif "PAIR" in st or "BUSY" in st:
                fg, bg, bd = P["amber_text"], P["amber_bg"], P["amber_border"]
                pill_text = f"● MiniToo · {st.title()}"
            else:
                fg, bg, bd = P["red_text"], P["red_bg"], P["red_border"]
                pill_text = f"○ MiniToo · {st.title()}"

        self.lbl_status_pill.config(text=pill_text, fg=fg, bg=bg, highlightbackground=bd)

    # ==========================================================================
    # COLLAPSIBLE LEFT SIDEBAR
    # ==========================================================================
    def _build_sidebar(self):
        for w in self.sidebar_frame.winfo_children():
            w.destroy()

        w_px = ui_scale.sidebar_collapsed_w if self.sidebar_collapsed else ui_scale.sidebar_w
        self.sidebar_frame.configure(width=w_px)
        self.sidebar_frame.pack_propagate(False)

        nav_container = tk.Frame(self.sidebar_frame, bg=P["bg_sidebar"])
        nav_container.pack(side="top", fill="x", pady=(ui_scale.s(10), 0))

        self.sidebar_nav_rows: Dict[str, Tuple[tk.Frame, tk.Frame, tk.Button]] = {}
        for nav_id, icon, label in NAV_ITEMS:
            row = tk.Frame(nav_container, bg=P["bg_sidebar"])
            row.pack(fill="x", pady=ui_scale.s(1))

            bar = tk.Frame(row, bg=P["bg_sidebar"], width=ui_scale.s(3))
            bar.pack(side="left", fill="y")

            btn_txt = icon if self.sidebar_collapsed else f"  {icon}   {label}"
            btn = tk.Button(
                row,
                text=btn_txt,
                command=lambda n=nav_id: self._switch_nav(n),
                font=ui_scale.f_body_bold if nav_id == self.active_nav else ui_scale.f_body,
                fg=P["accent_soft"] if nav_id == self.active_nav else P["text_secondary"],
                bg=P["bg_active"] if nav_id == self.active_nav else P["bg_sidebar"],
                activeforeground=P["text_bright"],
                activebackground=P["bg_hover"],
                relief="flat",
                bd=0,
                highlightthickness=0,
                anchor="center" if self.sidebar_collapsed else "w",
                padx=ui_scale.s(4) if self.sidebar_collapsed else ui_scale.s(8),
                pady=ui_scale.s(7),
                cursor="hand2",
            )
            btn.pack(side="left", fill="x", expand=True)

            def _enter(e, nid=nav_id, b=btn):
                if self.active_nav != nid:
                    b.config(bg=P["bg_hover"], fg=P["text_primary"])

            def _leave(e, nid=nav_id, b=btn):
                if self.active_nav != nid:
                    b.config(bg=P["bg_sidebar"], fg=P["text_secondary"])

            btn.bind("<Enter>", _enter)
            btn.bind("<Leave>", _leave)
            self.sidebar_nav_rows[nav_id] = (row, bar, btn)

        # Bottom shortcuts card (expanded only)
        if not self.sidebar_collapsed:
            foot = tk.Frame(self.sidebar_frame, bg=P["bg_sidebar"])
            foot.pack(side="bottom", fill="x", padx=ui_scale.s(14), pady=ui_scale.s(12))

            tk.Frame(foot, bg=P["border"], height=1).pack(fill="x", pady=(0, ui_scale.s(10)))
            tk.Label(
                foot, text="Shortcuts", font=ui_scale.f_badge, fg=P["text_secondary"], bg=P["bg_sidebar"]
            ).pack(anchor="w", pady=(0, ui_scale.s(4)))

            for desc, key in (("Views", "1–6"), ("Settings", "Ctrl+,"), ("Fullscreen", "F11")):
                r = tk.Frame(foot, bg=P["bg_sidebar"])
                r.pack(fill="x", pady=1)
                tk.Label(r, text=desc, font=ui_scale.f_meta, fg=P["text_muted"], bg=P["bg_sidebar"]).pack(side="left")
                tk.Label(r, text=key, font=ui_scale.f_mono_meta, fg=P["text_muted"], bg=P["bg_sidebar"]).pack(side="right")

        self._update_sidebar_active()

    def _update_sidebar_active(self):
        for nav_id, (row, bar, btn) in getattr(self, "sidebar_nav_rows", {}).items():
            active = (nav_id == self.active_nav)
            bar.config(bg=P["accent"] if active else P["bg_sidebar"])
            btn.config(
                bg=P["bg_active"] if active else P["bg_sidebar"],
                fg=P["accent_soft"] if active else P["text_secondary"],
                font=ui_scale.f_body_bold if active else ui_scale.f_body,
            )

    def _toggle_sidebar(self):
        self.sidebar_collapsed = not self.sidebar_collapsed
        self.config.sidebar_collapsed = self.sidebar_collapsed
        self.config.save()
        self._build_sidebar()
        self._render_gui(force=True)

    # ==========================================================================
    # PERSISTENT RIGHT-HAND MINITOO INSPECTOR (COLLAPSIBLE)
    # ==========================================================================
    def _should_show_inspector(self) -> bool:
        if self.creator_mode:
            return False
        if self.config.target_device == "desktop":
            return False
        return not self.inspector_collapsed

    def _toggle_inspector(self):
        if self.config.target_device == "desktop":
            # In desktop-only mode, clicking Inspector opens the device selector / switches back
            self._open_device_panel()
            return
        self.inspector_collapsed = not self.inspector_collapsed
        self.config.inspector_collapsed = self.inspector_collapsed
        self.config.save()
        self._layout_shell_columns()
        self._render_gui(force=True)

    def _build_inspector(self):
        for w in self.inspector_frame.winfo_children():
            w.destroy()

        w_px = ui_scale.inspector_w
        self.inspector_frame.configure(width=w_px)
        self.inspector_frame.pack_propagate(False)

        pad = ui_scale.s(12)

        # 1. Inspector Header
        hdr = tk.Frame(self.inspector_frame, bg=P["bg_topbar"])
        hdr.pack(fill="x", padx=pad, pady=(pad, ui_scale.s(8)))

        self.lbl_insp_title = tk.Label(
            hdr, text="MiniToo Inspector", font=ui_scale.f_section_title, fg=P["text_primary"], bg=P["bg_topbar"]
        )
        self.lbl_insp_title.pack(side="left")

        btn_hide = tk.Button(
            hdr,
            text="✕",
            command=self._toggle_inspector,
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
            activeforeground=P["text_primary"],
            activebackground=P["bg_hover"],
            bd=0,
            relief="flat",
            cursor="hand2",
        )
        btn_hide.pack(side="right", padx=(ui_scale.s(6), 0))

        self.lbl_insp_live = tk.Label(
            hdr, text="● LIVE", font=ui_scale.mono(8, "bold"), fg=P["green_text"], bg=P["bg_topbar"]
        )
        self.lbl_insp_live.pack(side="right")

        # 2. True 5:4 Retro Hardware Bezel (220x176 scaled — crisp retro MiniToo LCD)
        bezel_outer = tk.Frame(
            self.inspector_frame,
            bg=P["bg_bezel"],
            highlightbackground=P["border_bezel"],
            highlightthickness=1,
            padx=ui_scale.s(8),
            pady=ui_scale.s(8),
        )
        bezel_outer.pack(fill="x", padx=pad)

        self._lcd_w = ui_scale.s(220)
        self._lcd_h = ui_scale.s(176)  # Exact 5:4 ratio matching 160x128 IPS!
        self.lbl_lcd_img = tk.Label(
            bezel_outer,
            bg="#080C14",
            width=self._lcd_w,
            height=self._lcd_h,
            bd=1,
            relief="solid",
        )
        self.lbl_lcd_img.pack(anchor="center")

        bezel_meta = tk.Frame(bezel_outer, bg=P["bg_bezel"])
        bezel_meta.pack(fill="x", pady=(ui_scale.s(6), 0))
        self.lbl_bezel_hw = tk.Label(
            bezel_meta, text="160×128 IPS", font=ui_scale.f_mono_meta, fg=P["text_muted"], bg=P["bg_bezel"]
        )
        self.lbl_bezel_hw.pack(side="left")
        self.lbl_bezel_page = tk.Label(
            bezel_meta, text="Page 1/1", font=ui_scale.f_mono_meta, fg=P["text_muted"], bg=P["bg_bezel"]
        )
        self.lbl_bezel_page.pack(side="right")

        # 3. Hardware Navigation Controls (Prev / Next / Cycle)
        ctrl_row = tk.Frame(self.inspector_frame, bg=P["bg_topbar"])
        ctrl_row.pack(fill="x", padx=pad, pady=(ui_scale.s(8), ui_scale.s(8)))

        self.btn_insp_prev = self._create_flat_button(ctrl_row, text="◀ Prev", command=lambda: self._step_minitoo(-1))
        self.btn_insp_prev.pack(side="left", fill="x", expand=True, padx=(0, ui_scale.s(3)), ipady=ui_scale.s(2))

        self.btn_insp_next = self._create_flat_button(ctrl_row, text="Next ▶", command=lambda: self._step_minitoo(1))
        self.btn_insp_next.pack(side="left", fill="x", expand=True, padx=ui_scale.s(3), ipady=ui_scale.s(2))

        self.btn_insp_cycle = self._create_flat_button(ctrl_row, text="Cycle", command=self._toggle_minitoo_cycle)
        self.btn_insp_cycle.pack(side="left", padx=(ui_scale.s(3), 0), ipadx=ui_scale.s(8), ipady=ui_scale.s(2))

        # 4. Bottom Hardware Diagnostics & One-Click Recovery Footer
        # Pack side="bottom" BEFORE the expanding page list so Fix connection is ALWAYS visible!
        foot = tk.Frame(self.inspector_frame, bg=P["bg_topbar"])
        foot.pack(side="bottom", fill="x", padx=pad, pady=(ui_scale.s(6), pad))

        tk.Frame(foot, bg=P["border"], height=1).pack(fill="x", pady=(0, ui_scale.s(8)))

        r1 = tk.Frame(foot, bg=P["bg_topbar"])
        r1.pack(fill="x", pady=1)
        tk.Label(r1, text="Transport", font=ui_scale.f_meta, fg=P["text_muted"], bg=P["bg_topbar"]).pack(side="left")
        self.lbl_insp_port = tk.Label(r1, text="SPP · AUTO", font=ui_scale.f_mono_meta, fg=P["text_primary"], bg=P["bg_topbar"])
        self.lbl_insp_port.pack(side="right")

        r2 = tk.Frame(foot, bg=P["bg_topbar"])
        r2.pack(fill="x", pady=1)
        tk.Label(r2, text="Knob / Mode", font=ui_scale.f_meta, fg=P["text_muted"], bg=P["bg_topbar"]).pack(side="left")
        self.lbl_insp_mode = tk.Label(r2, text="4Hz · Normal", font=ui_scale.f_mono_meta, fg=P["text_primary"], bg=P["bg_topbar"])
        self.lbl_insp_mode.pack(side="right")

        self.lbl_insp_feedback = tk.Label(
            foot,
            text="",
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
            anchor="w",
            wraplength=w_px - 2 * pad,
            justify="left",
        )
        self.lbl_insp_feedback.pack(fill="x", pady=(ui_scale.s(3), ui_scale.s(4)))

        btn_row = tk.Frame(foot, bg=P["bg_topbar"])
        btn_row.pack(fill="x")

        self.btn_insp_fix = self._create_flat_button(
            btn_row,
            text="Fix connection",
            command=self._on_inline_fix_connection,
            font=ui_scale.f_btn_bold,
        )
        self.btn_insp_fix.pack(side="left", fill="x", expand=True, padx=(0, ui_scale.s(4)), ipady=ui_scale.s(3))

        self.btn_insp_bt = self._create_flat_button(
            btn_row,
            text="BT",
            command=open_windows_bluetooth_settings,
        )
        self.btn_insp_bt.pack(side="left", padx=(0, ui_scale.s(4)), ipadx=ui_scale.s(7), ipady=ui_scale.s(3))

        self.btn_insp_info = self._create_flat_button(
            btn_row,
            text="Info",
            command=self._open_device_panel,
        )
        self.btn_insp_info.pack(side="left", ipadx=ui_scale.s(6), ipady=ui_scale.s(3))

        # 5. Active Display Page Quick-Selector List (scrollable, fills remaining middle height)
        tk.Label(
            self.inspector_frame,
            text="Active Display Page",
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_topbar"],
        ).pack(anchor="w", padx=pad, pady=(ui_scale.s(2), ui_scale.s(4)))

        list_wrap = tk.Frame(self.inspector_frame, bg=P["bg_topbar"])
        list_wrap.pack(fill="both", expand=True, padx=pad)

        self.insp_list_canvas = tk.Canvas(list_wrap, bg=P["bg_topbar"], highlightthickness=0, bd=0)
        self.insp_list_frame = tk.Frame(self.insp_list_canvas, bg=P["bg_topbar"])
        self.insp_list_frame.bind(
            "<Configure>",
            lambda e: self.insp_list_canvas.configure(scrollregion=self.insp_list_canvas.bbox("all")),
        )
        self.insp_list_win = self.insp_list_canvas.create_window((0, 0), window=self.insp_list_frame, anchor="nw")
        self.insp_list_canvas.bind(
            "<Configure>",
            lambda e: self.insp_list_canvas.itemconfig(self.insp_list_win, width=e.width),
        )
        self.insp_list_canvas.pack(fill="both", expand=True)
        self.insp_list_canvas.bind("<MouseWheel>", self._on_insp_mousewheel)

        self._insp_page_rows: Dict[str, Tuple[tk.Frame, tk.Label, tk.Label]] = {}

    def _on_insp_mousewheel(self, event):
        if self.insp_list_canvas.winfo_exists():
            self.insp_list_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _get_inspector_page_list(self) -> List[str]:
        active = self.config.get_active_pages()
        # Hide unconfigured remote GPU pages from the quick page selector
        if not (self.config.dgx_host or "").strip():
            active = [p for p in active if p not in ("dgx_spark", "dgx_queue")]
        return active

    def _format_page_mini_metric(self, page_id: str) -> str:
        pd = self.state.get_page(page_id)
        if not pd:
            return "…"
        if pd.is_offline:
            return "Offline" if pd.badge != "NOT CONFIGURED" else "Unset"
        if page_id == "ai_capacity":
            return f"{pd.badge} ready" if pd.badge else "Capacity"
        if page_id in ("codex", "gemini", "claude"):
            pm = pd.primary_metric
            pct = pm.remaining_pct if (pm and pm.remaining_pct is not None) else (pm.pct if pm else None)
            if pct is not None:
                return f"{int(round(pct))}% left"
            if page_id == "claude":
                return "Auth OK" if (pd.extra_metrics and pd.extra_metrics[0].value != "Not Configured") else "N/A"
            return "N/A"
        if page_id in ("btc", "eth", "sol", "doge", "pepe"):
            return pd.primary_metric.value if pd.primary_metric else "…"
        if page_id == "crypto":
            return "5 coins"
        if page_id == "local_pc":
            return f"GPU {pd.primary_metric.value}" if pd.primary_metric else "…"
        if page_id == "dgx_spark":
            return f"GPU {pd.primary_metric.value}" if pd.primary_metric else "…"
        if page_id == "dgx_queue":
            st = pd.dgx_queue_data
            if st and st.online:
                g = f"{int(round(st.gpu_util_pct))}%" if st.gpu_util_pct is not None else "N/A"
                return f"{g} · {st.queued_count}Q"
            return pd.badge or "Queue"
        if page_id in ("stocks_market_cap", "stocks_volatile"):
            if pd.stocks_data:
                top = pd.stocks_data[0]
                return f"{top.symbol} {top.change_pct:+.1f}%"
            return "Top 10"
        if page_id == "signals":
            if pd.signals_data:
                return f"{int(round(pd.signals_data[0].yes_probability * 100))}% YES"
            return "Odds"
        if page_id == "services":
            return pd.badge or "—"
        if page_id == "coding":
            return (pd.secondary_metric.value if pd.secondary_metric else "git")[:10]
        if page_id == "ai_activity":
            active_n = sum(1 for it in (pd.items_list or []) if it.get("working"))
            return f"{active_n} active" if active_n else "Idle"
        return pd.badge or ""

    def _rebuild_inspector_page_list(self, pages: List[str]):
        for w in self.insp_list_frame.winfo_children():
            w.destroy()
        self._insp_page_rows.clear()

        for p_id in pages:
            label = PAGE_LABELS.get(p_id, p_id.upper())
            row = tk.Frame(self.insp_list_frame, bg=P["bg_topbar"], cursor="hand2")
            row.pack(fill="x", pady=1)

            lbl_name = tk.Label(
                row,
                text=label,
                font=ui_scale.f_body,
                fg=P["text_secondary"],
                bg=P["bg_topbar"],
                anchor="w",
                padx=ui_scale.s(8),
                pady=ui_scale.s(4),
                cursor="hand2",
            )
            lbl_name.pack(side="left", fill="x", expand=True)

            lbl_val = tk.Label(
                row,
                text="…",
                font=ui_scale.f_mono_meta,
                fg=P["text_muted"],
                bg=P["bg_topbar"],
                anchor="e",
                padx=ui_scale.s(8),
                pady=ui_scale.s(4),
                cursor="hand2",
            )
            lbl_val.pack(side="right")

            def _click(_e, pid=p_id):
                self._send_page_to_minitoo(pid)

            def _enter(_e, pid=p_id, r=row, ln=lbl_name, lv=lbl_val):
                if self.state.minitoo_active_page != pid:
                    r.config(bg=P["bg_hover"])
                    ln.config(bg=P["bg_hover"], fg=P["text_primary"])
                    lv.config(bg=P["bg_hover"])

            def _leave(_e, pid=p_id, r=row, ln=lbl_name, lv=lbl_val):
                if self.state.minitoo_active_page != pid:
                    r.config(bg=P["bg_topbar"])
                    ln.config(bg=P["bg_topbar"], fg=P["text_secondary"])
                    lv.config(bg=P["bg_topbar"])

            for w in (row, lbl_name, lbl_val):
                w.bind("<Button-1>", _click)
                w.bind("<Enter>", _enter)
                w.bind("<Leave>", _leave)

            self._insp_page_rows[p_id] = (row, lbl_name, lbl_val)

    def _update_inspector_widgets(self):
        if not self._should_show_inspector():
            return

        target = getattr(self.config, "target_device", "minitoo").lower()
        is_ditoo = (target == "ditoo")

        if is_ditoo:
            self.lbl_insp_title.config(text="Ditoo Inspector")
            conn = self.state.ditoo_connected
            st = getattr(self.state, "ditoo_state", "OFFLINE").upper()
            if conn:
                self.lbl_insp_live.config(text="● LIVE", fg=P["green_text"])
            elif "CONNECT" in st or "RECONNECT" in st:
                self.lbl_insp_live.config(text="⟳ SYNC", fg=P["amber_text"])
            else:
                self.lbl_insp_live.config(text="○ OFFLINE", fg=P["red_text"])

            active_img = self.state.ditoo_active_frame
            if active_img is None:
                active_img = Crypto16Renderer.render_icon_frame(self.state.ditoo_active_asset or "BTC")
            scaled = active_img.resize((self._lcd_h, self._lcd_h), Image.Resampling.NEAREST)
            self._ditoo_photo = ImageTk.PhotoImage(scaled)
            self.lbl_lcd_img.config(image=self._ditoo_photo, text="")
            self.lbl_bezel_hw.config(text="16×16 Matrix")
            self.lbl_bezel_page.config(text=f"{self.state.ditoo_active_asset} · {self.state.ditoo_active_frame_type}")
            self.lbl_insp_port.config(text=f"BLE · {self.config.ditoo_mac or 'Auto-scan'}")
            self.lbl_insp_mode.config(text=f"Bright {self.config.ditoo_brightness}%")
            return

        # MiniToo / Dual Inspector
        self.lbl_insp_title.config(text="MiniToo Inspector" if target != "preview" else "Dual Inspector")
        is_conn = self.state.minitoo_connected
        st = getattr(self.state, "minitoo_state", "OFFLINE").upper()
        if is_conn:
            self.lbl_insp_live.config(text="● LIVE", fg=P["green_text"])
        elif "CONNECT" in st or "RECONNECT" in st:
            self.lbl_insp_live.config(text="⟳ SYNC", fg=P["amber_text"])
        elif "PAIR" in st or "BUSY" in st:
            self.lbl_insp_live.config(text=f"● {st[:8]}", fg=P["amber_text"])
        else:
            self.lbl_insp_live.config(text="○ OFFLINE", fg=P["red_text"])

        # True 5:4 crisp retro pixel LCD preview
        mini_img = self.minitoo._render_active_frame()
        if mini_img is not None:
            scaled = mini_img.resize((self._lcd_w, self._lcd_h), Image.Resampling.NEAREST)
            self._minitoo_photo = ImageTk.PhotoImage(scaled)
            self.lbl_lcd_img.config(image=self._minitoo_photo, text="")
        else:
            self.lbl_lcd_img.config(
                image="",
                text="Syncing frame…",
                fg=P["text_muted"],
                font=ui_scale.f_mono_meta,
                compound="center",
            )

        pages = self._get_inspector_page_list()
        active_p = self.state.minitoo_active_page
        idx = (pages.index(active_p) + 1) if active_p in pages else 1
        self.lbl_bezel_hw.config(text="160×128 IPS")
        self.lbl_bezel_page.config(text=f"Page {idx}/{max(1, len(pages))}")

        # Cycle button highlight
        if self.config.auto_cycle:
            self.btn_insp_cycle._default_bg = P["accent_bg"]
            self.btn_insp_cycle._default_border = P["accent"]
            self.btn_insp_cycle.config(text="Cycle: On", fg=P["accent_soft"], bg=P["accent_bg"], highlightbackground=P["accent"])
        else:
            self.btn_insp_cycle._default_bg = P["bg_btn"]
            self.btn_insp_cycle._default_border = P["border"]
            self.btn_insp_cycle.config(text="Cycle", fg=P["text_primary"], bg=P["bg_btn"], highlightbackground=P["border"])

        # Quick-selector page list (rebuild only if page set changed)
        pages_sig = tuple(pages)
        if pages_sig != self._last_inspector_pages_sig:
            self._last_inspector_pages_sig = pages_sig
            self._rebuild_inspector_page_list(pages)

        for p_id, (row, lbl_name, lbl_val) in self._insp_page_rows.items():
            is_act = (p_id == active_p)
            bg = P["bg_active"] if is_act else P["bg_topbar"]
            fg_n = P["accent_soft"] if is_act else P["text_secondary"]
            fg_v = P["accent_soft"] if is_act else P["text_muted"]
            row.config(bg=bg)
            lbl_name.config(bg=bg, fg=fg_n, font=ui_scale.f_body_bold if is_act else ui_scale.f_body)
            lbl_val.config(bg=bg, fg=fg_v, text=self._format_page_mini_metric(p_id))

        # Bottom telemetry
        port_s = getattr(self.minitoo, "port", None) or self.config.minitoo_port or "AUTO"
        self.lbl_insp_port.config(text=f"SPP · {port_s}" if is_conn else f"{st.title()} ({port_s})")
        mode_s = "Low Int" if getattr(self.config, "minitoo_bt_mode", "NORMAL") == "LOW_INTERFERENCE" else "Normal"
        hz_s = "Off" if not getattr(self.config, "minitoo_knob_enabled", True) else ("2.8Hz" if mode_s == "Low Int" else "4Hz")
        self.lbl_insp_mode.config(text=f"{hz_s} · {mode_s}")

        # Feedback line & Fix button styling
        if self._fix_inline_msg:
            self.lbl_insp_feedback.config(text=self._fix_inline_msg, fg=self._fix_inline_color)
        else:
            self.lbl_insp_feedback.config(text="")

        if self._fixing_inline:
            self.btn_insp_fix.config(state="disabled", text="Fixing…", bg=P["amber_bg"], fg=P["amber_text"])
        elif not is_conn:
            self.btn_insp_fix._default_bg = P["accent_btn"]
            self.btn_insp_fix._hover_bg = P["accent_btn_hover"]
            self.btn_insp_fix._default_border = P["accent"]
            self.btn_insp_fix.config(
                state="normal",
                text="Fix connection",
                bg=P["accent_btn"],
                fg="#FFFFFF",
                highlightbackground=P["accent"],
            )
        else:
            self.btn_insp_fix._default_bg = P["bg_btn"]
            self.btn_insp_fix._hover_bg = P["bg_btn_hover"]
            self.btn_insp_fix._default_border = P["border"]
            self.btn_insp_fix.config(
                state="normal",
                text="Fix connection",
                bg=P["bg_btn"],
                fg=P["text_primary"],
                highlightbackground=P["border"],
            )

    def _on_inline_fix_connection(self):
        if self._fixing_inline or not self.minitoo:
            return
        self._fixing_inline = True
        self._fix_inline_msg = "Starting recovery…"
        self._fix_inline_color = P["accent_soft"]
        self._update_inspector_widgets()

        def on_prog(msg: str):
            if not self._closing:
                try:
                    self.root.after(0, lambda m=msg: self._set_inline_fix_msg(m, P["accent_soft"]))
                except tk.TclError:
                    pass

        def worker():
            try:
                res = self.minitoo.fix_connection(progress_cb=on_prog)
            except Exception as e:
                res = {"ok": False, "summary": f"Recovery error: {e}"}
            if not self._closing:
                try:
                    self.root.after(0, lambda r=res: self._finish_inline_fix(r))
                except tk.TclError:
                    pass

        threading.Thread(target=worker, daemon=True, name="InspectorFixConnection").start()

    def _set_inline_fix_msg(self, msg: str, color: str):
        self._fix_inline_msg = msg
        self._fix_inline_color = color
        self._update_inspector_widgets()

    def _finish_inline_fix(self, res: Dict[str, Any]):
        self._fixing_inline = False
        if res.get("ok"):
            self._fix_inline_msg = f"Restored on {res.get('port', 'MiniToo')}."
            self._fix_inline_color = P["green_text"]
        else:
            self._fix_inline_msg = res.get("summary", "Could not connect.")
            self._fix_inline_color = P["amber_text"]
            if res.get("needs_bt_settings"):
                open_windows_bluetooth_settings()
        self._update_header_widgets()
        self._update_inspector_widgets()
        self._render_gui(force=True)

    # ==========================================================================
    # SHELL COLUMN LAYOUT
    # ==========================================================================
    def _layout_shell_columns(self):
        for w in (
            self.sidebar_frame,
            self.sidebar_divider,
            self.inspector_frame,
            self.inspector_divider,
            self.center_frame,
        ):
            w.pack_forget()

        if not self.creator_mode:
            self.sidebar_frame.pack(side="left", fill="y")
            self.sidebar_divider.pack(side="left", fill="y")

        if self._should_show_inspector():
            self.inspector_frame.pack(side="right", fill="y")
            self.inspector_divider.pack(side="right", fill="y")

        self.center_frame.pack(side="left", fill="both", expand=True)

        # Toggle between scrollable Canvas (data views) and inline Settings frame
        if not self.creator_mode and self.active_nav == "settings":
            self.canvas_holder.pack_forget()
            self._ensure_inline_settings_built()
            self.inline_settings_holder.pack(fill="both", expand=True)
        else:
            self.inline_settings_holder.pack_forget()
            self.canvas_holder.pack(fill="both", expand=True)

    # ==========================================================================
    # INLINE SETTINGS VIEW (OPTION B NATIVE CONTROLS)
    # ==========================================================================
    def _ensure_inline_settings_built(self):
        for w in self.inline_settings_holder.winfo_children():
            w.destroy()

        sc_canvas = tk.Canvas(self.inline_settings_holder, bg=P["bg_base"], highlightthickness=0, bd=0)
        sc_bar = tk.Scrollbar(self.inline_settings_holder, orient="vertical", command=sc_canvas.yview, width=10)
        sc_inner = tk.Frame(sc_canvas, bg=P["bg_base"])
        sc_inner.bind("<Configure>", lambda e: sc_canvas.configure(scrollregion=sc_canvas.bbox("all")))
        win_id = sc_canvas.create_window((0, 0), window=sc_inner, anchor="nw")
        sc_canvas.bind("<Configure>", lambda e: sc_canvas.itemconfig(win_id, width=e.width))
        sc_canvas.configure(yscrollcommand=sc_bar.set)
        sc_canvas.pack(side="left", fill="both", expand=True)
        sc_bar.pack(side="right", fill="y")
        sc_canvas.bind("<MouseWheel>", lambda e: sc_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        pad = ui_scale.s(16)
        body = tk.Frame(sc_inner, bg=P["bg_base"])
        body.pack(fill="both", expand=True, padx=pad, pady=pad)

        # Header row
        hdr = tk.Frame(body, bg=P["bg_base"])
        hdr.pack(fill="x", pady=(0, ui_scale.s(12)))
        tk.Label(hdr, text="Settings", font=ui_scale.f_page_title, fg=P["text_bright"], bg=P["bg_base"]).pack(side="left")
        self.lbl_inline_save_msg = tk.Label(hdr, text="", font=ui_scale.f_meta, fg=P["green_text"], bg=P["bg_base"])
        self.lbl_inline_save_msg.pack(side="right", padx=(0, ui_scale.s(10)))

        # Bound Tk variables
        self._s_port = tk.StringVar(value=self.config.minitoo_port or "AUTO")
        self._s_bt_mode = tk.StringVar(value=getattr(self.config, "minitoo_bt_mode", "NORMAL"))
        self._s_poll_rate = tk.StringVar(value=getattr(self.config, "minitoo_poll_rate", "AUTO"))
        self._s_knob = tk.BooleanVar(value=getattr(self.config, "minitoo_knob_enabled", True))
        self._s_cycle = tk.BooleanVar(value=self.config.auto_cycle)
        self._s_interval = tk.StringVar(value=str(round(self.config.rotation_interval, 1)))
        self._s_scale = tk.StringVar(value=getattr(self.config, "ui_scale", "AUTO"))
        self._s_dgx = tk.StringVar(value=self.config.dgx_host or "")
        self._s_repo = tk.StringVar(value=self.config.coding_repo_path or ".")
        self._s_ditoo_mac = tk.StringVar(value=self.config.ditoo_mac or "")
        self._s_ditoo_tickers = tk.StringVar(value=",".join(self.config.ditoo_stock_tickers))
        self._s_minitoo_pages: Dict[str, tk.BooleanVar] = {
            p: tk.BooleanVar(value=self.config.enabled_cards_minitoo.get(p, True)) for p in ALL_PAGE_IDS
        }

        def make_panel(parent, title: str) -> tk.Frame:
            box = tk.Frame(parent, bg=P["bg_panel"], highlightbackground=P["border"], highlightthickness=1)
            box.pack(fill="x", pady=(0, ui_scale.s(12)))
            ph = tk.Frame(box, bg=P["bg_panel_hdr"])
            ph.pack(fill="x")
            tk.Label(ph, text=title, font=ui_scale.f_section_title, fg=P["text_primary"], bg=P["bg_panel_hdr"]).pack(
                side="left", padx=ui_scale.s(12), pady=ui_scale.s(8)
            )
            tk.Frame(box, bg=P["border"], height=1).pack(fill="x")
            inner = tk.Frame(box, bg=P["bg_panel"])
            inner.pack(fill="x", padx=ui_scale.s(12), pady=ui_scale.s(10))
            return inner

        def add_opt_row(parent, label_txt: str, var: tk.StringVar, options: List[str]):
            r = tk.Frame(parent, bg=P["bg_panel"])
            r.pack(fill="x", pady=ui_scale.s(4))
            tk.Label(r, text=label_txt, font=ui_scale.f_body, fg=P["text_secondary"], bg=P["bg_panel"], width=22, anchor="w").pack(side="left")
            om = tk.OptionMenu(r, var, *options)
            om.config(
                bg=P["bg_input"],
                fg=P["text_primary"],
                activebackground=P["bg_hover"],
                activeforeground=P["text_bright"],
                font=ui_scale.f_mono_body,
                highlightthickness=1,
                highlightbackground=P["border"],
                bd=0,
            )
            om["menu"].config(bg=P["bg_panel"], fg=P["text_primary"], font=ui_scale.f_mono_body)
            om.pack(side="left")

        def add_entry_row(parent, label_txt: str, var: tk.StringVar, hint: str = ""):
            r = tk.Frame(parent, bg=P["bg_panel"])
            r.pack(fill="x", pady=ui_scale.s(4))
            tk.Label(r, text=label_txt, font=ui_scale.f_body, fg=P["text_secondary"], bg=P["bg_panel"], width=22, anchor="w").pack(side="left")
            ent = tk.Entry(
                r,
                textvariable=var,
                font=ui_scale.f_mono_body,
                bg=P["bg_input"],
                fg=P["text_primary"],
                insertbackground=P["accent"],
                relief="flat",
                highlightthickness=1,
                highlightbackground=P["border"],
                highlightcolor=P["accent"],
                width=28,
            )
            ent.pack(side="left", ipady=ui_scale.s(3), ipadx=ui_scale.s(5))
            if hint:
                tk.Label(r, text=hint, font=ui_scale.f_meta, fg=P["text_muted"], bg=P["bg_panel"]).pack(side="left", padx=ui_scale.s(8))

        # 1. Hardware & Bluetooth Panel
        hw = make_panel(body, "MiniToo Hardware & Bluetooth")
        ports = ["AUTO"] + [p["device"] for p in get_all_com_ports()]
        if self.config.minitoo_port and self.config.minitoo_port not in ports:
            ports.append(self.config.minitoo_port)
        add_opt_row(hw, "Serial COM port", self._s_port, ports)
        add_opt_row(hw, "Audio coexistence mode", self._s_bt_mode, ["NORMAL", "LOW_INTERFERENCE"])
        add_opt_row(hw, "Knob poll rate", self._s_poll_rate, ["AUTO", "2Hz", "3Hz", "4Hz", "5Hz"])
        add_entry_row(hw, "Auto-cycle interval (s)", self._s_interval, "Seconds per page when Auto-cycle is on")

        chk_row = tk.Frame(hw, bg=P["bg_panel"])
        chk_row.pack(fill="x", pady=(ui_scale.s(6), ui_scale.s(4)))
        tk.Checkbutton(
            chk_row, text="Enable rotary knob navigation", variable=self._s_knob,
            font=ui_scale.f_body, fg=P["text_primary"], bg=P["bg_panel"],
            selectcolor=P["bg_input"], activebackground=P["bg_panel"], activeforeground=P["text_bright"],
        ).pack(side="left", padx=(0, ui_scale.s(18)))
        tk.Checkbutton(
            chk_row, text="Auto-cycle MiniToo pages", variable=self._s_cycle,
            font=ui_scale.f_body, fg=P["text_primary"], bg=P["bg_panel"],
            selectcolor=P["bg_input"], activebackground=P["bg_panel"], activeforeground=P["text_bright"],
        ).pack(side="left")

        act_row = tk.Frame(hw, bg=P["bg_panel"])
        act_row.pack(fill="x", pady=(ui_scale.s(8), 0))
        self._create_flat_button(
            act_row, text="Fix connection", command=self._on_inline_fix_connection,
            fg="#FFFFFF", bg=P["accent_btn"], active_bg=P["accent_btn_hover"], border=P["accent"], font=ui_scale.f_btn_bold
        ).pack(side="left", padx=(0, ui_scale.s(6)), ipadx=ui_scale.s(10), ipady=ui_scale.s(3))
        self._create_flat_button(
            act_row, text="Force Channel 5", command=self._on_inline_force_ch5
        ).pack(side="left", padx=(0, ui_scale.s(6)), ipadx=ui_scale.s(8), ipady=ui_scale.s(3))
        self._create_flat_button(
            act_row, text="Bluetooth Settings", command=open_windows_bluetooth_settings
        ).pack(side="left", padx=(0, ui_scale.s(6)), ipadx=ui_scale.s(8), ipady=ui_scale.s(3))
        self._create_flat_button(
            act_row, text="Device Diagnostics", command=self._open_device_panel
        ).pack(side="left", ipadx=ui_scale.s(8), ipady=ui_scale.s(3))

        # 2. Optional Integrations Panel
        integ = make_panel(body, "Optional Integrations & Workspace")
        add_entry_row(integ, "Remote GPU SSH host", self._s_dgx, "Leave blank to hide (e.g. dgx)")
        add_entry_row(integ, "Active Git workspace", self._s_repo, "Local repository path")
        add_entry_row(integ, "Ditoo BLE MAC", self._s_ditoo_mac, "Optional; leave blank to auto-scan")
        add_entry_row(integ, "Ditoo stock tickers", self._s_ditoo_tickers, "Comma-separated")

        integ_btns = tk.Frame(integ, bg=P["bg_panel"])
        integ_btns.pack(fill="x", pady=(ui_scale.s(6), 0))
        self._create_flat_button(
            integ_btns,
            text="Claude Account Diagnostics",
            command=lambda: ClaudeAccountsDialog(self.root, self.config),
        ).pack(side="left", ipadx=ui_scale.s(10), ipady=ui_scale.s(3))

        # 3. Display & Scale Panel
        disp = make_panel(body, "Desktop Appearance & Scale")
        add_opt_row(disp, "Desktop UI scale", self._s_scale, UI_SCALE_OPTIONS)
        tk.Label(
            disp,
            text="AUTO derives scale from Windows display DPI (100%–200%). Manual-launch-only policy active.",
            font=ui_scale.f_meta,
            fg=P["text_muted"],
            bg=P["bg_panel"],
        ).pack(anchor="w", pady=(ui_scale.s(4), 0))

        # 4. MiniToo Enabled Pages Grid
        pages_p = make_panel(body, "MiniToo Display Rotation Pages")
        pg_grid = tk.Frame(pages_p, bg=P["bg_panel"])
        pg_grid.pack(fill="x")
        for idx, p_id in enumerate(ALL_PAGE_IDS):
            r_idx = idx // 3
            c_idx = idx % 3
            cb = tk.Checkbutton(
                pg_grid,
                text=PAGE_LABELS.get(p_id, p_id),
                variable=self._s_minitoo_pages[p_id],
                font=ui_scale.f_body,
                fg=P["text_primary"],
                bg=P["bg_panel"],
                selectcolor=P["bg_input"],
                activebackground=P["bg_panel"],
                activeforeground=P["text_bright"],
                anchor="w",
            )
            cb.grid(row=r_idx, column=c_idx, sticky="w", padx=ui_scale.s(8), pady=ui_scale.s(2))

        # Save bar
        save_bar = tk.Frame(body, bg=P["bg_base"])
        save_bar.pack(fill="x", pady=(ui_scale.s(4), ui_scale.s(12)))
        self._create_flat_button(
            save_bar,
            text="Save Settings",
            command=self._save_inline_settings,
            fg="#FFFFFF",
            bg=P["accent_btn"],
            active_bg=P["accent_btn_hover"],
            border=P["accent"],
            font=ui_scale.f_btn_bold,
        ).pack(side="left", ipadx=ui_scale.s(14), ipady=ui_scale.s(4))

        self._create_flat_button(
            save_bar,
            text="Advanced Modal…",
            command=self._open_settings,
        ).pack(side="right", ipadx=ui_scale.s(10), ipady=ui_scale.s(4))

        self._settings_built = True

    def _on_inline_force_ch5(self):
        ok = self.minitoo.force_channel_5() if self.minitoo else False
        if hasattr(self, "lbl_inline_save_msg"):
            self.lbl_inline_save_msg.config(
                text="Channel 5 re-entered." if ok else "MiniToo not connected.",
                fg=P["green_text"] if ok else P["amber_text"],
            )

    def _save_inline_settings(self):
        self.config.minitoo_port = self._s_port.get().strip() or "AUTO"
        self.config.minitoo_bt_mode = self._s_bt_mode.get().strip() or "NORMAL"
        self.config.minitoo_poll_rate = self._s_poll_rate.get().strip() or "AUTO"
        self.config.minitoo_knob_enabled = bool(self._s_knob.get())
        self.config.auto_cycle = bool(self._s_cycle.get())
        try:
            self.config.rotation_interval = float(self._s_interval.get())
        except ValueError:
            self.config.rotation_interval = 4.0

        scale_changed = (self._s_scale.get().strip() != self.config.ui_scale)
        self.config.ui_scale = self._s_scale.get().strip() or "AUTO"
        self.config.dgx_host = self._s_dgx.get().strip()
        self.config.coding_repo_path = self._s_repo.get().strip() or "."
        self.config.ditoo_mac = self._s_ditoo_mac.get().strip()
        self.config.ditoo_stock_tickers = [t.strip().upper() for t in self._s_ditoo_tickers.get().split(",") if t.strip()]
        self.config.enabled_cards_minitoo = {p: bool(v.get()) for p, v in self._s_minitoo_pages.items()}
        self.config.save()

        ui_scale.update_setting(self.config.ui_scale)
        self.engine.update_config(self.config)
        self.minitoo.update_config(self.config)
        self.ditoo.update_config(self.config)

        if scale_changed:
            self._build_header_widgets()
            self._build_sidebar()
            self._build_inspector()
            self._layout_shell_columns()

        self._last_inspector_pages_sig = None
        self._render_gui(force=True)
        if hasattr(self, "lbl_inline_save_msg") and self.lbl_inline_save_msg.winfo_exists():
            self.lbl_inline_save_msg.config(text="Settings saved.", fg=P["green_text"])

    # ==========================================================================
    # ACTIONS & NAVIGATION
    # ==========================================================================
    def _show_first_run(self):
        FirstRunDialog(
            self.root,
            self.config,
            on_open_dashboard=self._on_first_run_complete,
            minitoo_controller=self.minitoo,
        )

    def _on_first_run_complete(self):
        self._sync_hardware_workers()
        self._layout_shell_columns()
        self._render_gui(force=True)

    def _on_state_event(self, event_type: str, data: Any):
        if event_type in (
            "page_updated",
            "minitoo_status_changed",
            "minitoo_page_changed",
            "ditoo_status_changed",
            "ditoo_frame_updated",
            "device_target_changed",
        ):
            self._data_version += 1
            if not self._closing:
                try:
                    self.root.after_idle(self._render_gui)
                except tk.TclError:
                    pass

    def _on_window_configure(self, event):
        if event.widget == self.root:
            cur_size = (event.width, event.height)
            if self._last_win_size == cur_size:
                return
            self._last_win_size = cur_size
            if self._resize_job:
                try:
                    self.root.after_cancel(self._resize_job)
                except Exception:
                    pass
            self._resize_job = self.root.after(45, lambda: self._render_gui(force=True))

    def _on_mousewheel(self, event):
        if self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _switch_nav(self, nav_id: str):
        if nav_id not in NAV_LABELS:
            return
        self.active_nav = nav_id
        self.config.active_nav = nav_id
        self.config.save()
        self._update_sidebar_active()
        self._layout_shell_columns()
        self.canvas.yview_moveto(0.0)
        self._render_gui(force=True)

    def _on_number_shortcut(self, nav_id: str, preset: str, watch: Optional[str] = None):
        # Don't steal number keys when typing in an Entry widget
        foc = self.root.focus_get()
        if isinstance(foc, (tk.Entry, tk.Text)):
            return
        if self.creator_mode:
            self._apply_preset_shortcut(preset)
            return
        if watch:
            self.watch_tab = watch
        self._switch_nav(nav_id)

    def _apply_preset_shortcut(self, preset_name: str):
        self.config.apply_preset(preset_name)
        self.focus_section = None
        self.config.focus_section = None
        self.config.save()
        self._render_gui(force=True)

    def _send_page_to_minitoo(self, page_id: str):
        if page_id in ALL_PAGE_IDS:
            self.minitoo.push_page(page_id)
            self._data_version += 1
            self._render_gui(force=True)

    def _step_minitoo(self, delta: int):
        pages = self._get_inspector_page_list()
        if not pages:
            return
        cur = self.state.minitoo_active_page
        idx = pages.index(cur) if cur in pages else 0
        self._send_page_to_minitoo(pages[(idx + delta) % len(pages)])

    def _toggle_minitoo_cycle(self):
        self.config.auto_cycle = not self.config.auto_cycle
        self.config.save()
        self.minitoo.update_config(self.config)
        self._update_inspector_widgets()

    def _toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        try:
            self.root.attributes("-fullscreen", self.is_fullscreen)
        except Exception:
            pass
        self._render_gui(force=True)

    def _on_escape(self):
        if self.is_fullscreen:
            self.is_fullscreen = False
            try:
                self.root.attributes("-fullscreen", False)
            except Exception:
                pass
            self._render_gui(force=True)
            return
        if self.creator_mode:
            self._exit_creator()
            return

    def _open_device_panel(self):
        DevicePanelDialog(
            parent=self.root,
            state=self.state,
            config=self.config,
            minitoo_controller=self.minitoo,
            ditoo_controller=self.ditoo,
            on_update=self._refresh_device_ui,
        )

    def _refresh_device_ui(self):
        self._sync_hardware_workers()
        self._layout_shell_columns()
        self._render_gui(force=True)

    def _on_device_btn_clicked(self):
        menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=P["bg_panel"],
            fg=P["text_primary"],
            activebackground=P["bg_active"],
            activeforeground=P["accent_soft"],
            font=ui_scale.f_body,
        )
        menu.add_command(label="MiniToo (160×128 LCD)", command=lambda: self._select_device("minitoo"))
        menu.add_command(label="Ditoo (16×16 Matrix)", command=lambda: self._select_device("ditoo"))
        menu.add_command(label="Dual Preview (MiniToo + Ditoo)", command=lambda: self._select_device("preview"))
        menu.add_command(label="Desktop Only (No Hardware)", command=lambda: self._select_device("desktop"))
        try:
            rx = self.btn_device.winfo_rootx()
            ry = self.btn_device.winfo_rooty() + self.btn_device.winfo_height() + 2
            menu.tk_popup(rx, ry)
        except Exception:
            pass

    def _select_device(self, dev_name: str):
        if self.config.target_device != dev_name:
            self.config.target_device = dev_name
            if dev_name != "desktop":
                self.inspector_collapsed = False
                self.config.inspector_collapsed = False
            self.config.save()
            self._sync_hardware_workers()
            self._layout_shell_columns()
            self._render_gui(force=True)

    def _toggle_creator(self):
        self.creator_mode = not self.creator_mode
        self.config.creator_mode = self.creator_mode
        self.config.save()
        self._layout_shell_columns()
        self._render_gui(force=True)

    def _exit_creator(self):
        self.creator_mode = False
        self.config.creator_mode = False
        self.config.save()
        self._layout_shell_columns()
        self._render_gui(force=True)

    def _set_creator_aspect(self, aspect: str):
        self.creator_aspect = aspect
        self.config.creator_aspect = aspect
        self.config.save()
        self._render_gui(force=True)

    def _toggle_autostart(self):
        if WindowsAutostart.MANUAL_LAUNCH_ONLY:
            return
        new_val = not self.autostart_enabled
        if WindowsAutostart.set_enabled(new_val):
            self.autostart_enabled = new_val
            self.config.start_with_windows = new_val
            self.config.save()
        self._render_gui(force=True)

    def _on_ditoo_prev(self):
        self.ditoo.prev_asset()
        self._render_gui(force=True)

    def _on_ditoo_pause(self):
        self.ditoo.toggle_pause()
        self._render_gui(force=True)

    def _on_ditoo_next(self):
        self.ditoo.next_asset()
        self._render_gui(force=True)

    def _on_ditoo_rot(self):
        self.config.ditoo_auto_rotation = not self.config.ditoo_auto_rotation
        self.config.save()
        self._render_gui(force=True)

    def _open_settings(self):
        SettingsDialog(
            self.root,
            self.config,
            on_save_callback=self._on_settings_saved,
            minitoo=self.minitoo,
            state=self.state,
        )

    def _on_settings_saved(self, new_config: DashboardConfig):
        self.config = new_config
        self.creator_mode = getattr(new_config, "creator_mode", False)
        self.creator_aspect = getattr(new_config, "creator_aspect", "16:9")
        self.autostart_enabled = WindowsAutostart.is_enabled()
        ui_scale.update_setting(new_config.ui_scale)
        self.engine.update_config(new_config)
        self.minitoo.update_config(new_config)
        self.ditoo.update_config(new_config)
        self._build_header_widgets()
        self._build_sidebar()
        self._build_inspector()
        self._layout_shell_columns()
        self._last_inspector_pages_sig = None
        self._render_gui(force=True)

    def _sync_hardware_workers(self):
        for name, worker in (("minitoo", self.minitoo), ("ditoo", self.ditoo)):
            needed = self.config.ditoo_data_enabled() if name == "ditoo" else self.config.hardware_enabled(name)
            if needed:
                worker.start()
            elif worker._running:
                worker.stop()
                if name == "minitoo":
                    self.state.set_minitoo_status(False, "MINITOO ○ NOT SELECTED", "OFFLINE")
                else:
                    self.state.set_ditoo_status(False, "DITOO ○ NOT SELECTED", "OFFLINE")

    def _on_close(self):
        if self._closing:
            return
        self._closing = True
        from lifecycle import record_event
        record_event("closing")
        try:
            is_zoomed = (self.root.state() == "zoomed")
            self.config.window_maximized = is_zoomed
            if not is_zoomed and not self.is_fullscreen:
                self.config.window_width = self.root.winfo_width()
                self.config.window_height = self.root.winfo_height()
                wx = self.root.winfo_x()
                wy = self.root.winfo_y()
                if wx >= 0 and wy >= 0:
                    self.config.window_x = wx
                    self.config.window_y = wy
            self.config.creator_mode = self.creator_mode
            self.config.creator_aspect = self.creator_aspect
            self.config.sidebar_collapsed = self.sidebar_collapsed
            self.config.inspector_collapsed = self.inspector_collapsed
            self.config.active_nav = self.active_nav
            self.config.save()
        except Exception:
            pass

        if self._after_id:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
        self.engine._running = False
        from subproc import cancel_pending
        cancel_pending()
        self.engine.stop()
        self.minitoo.stop()
        self.ditoo.stop()
        if self._resize_job:
            try:
                self.root.after_cancel(self._resize_job)
            except tk.TclError:
                pass
        record_event("workers_stopped", workers={
            name: bool(worker._thread and worker._thread.is_alive())
            for name, worker in (("collectors", self.engine), ("minitoo", self.minitoo), ("ditoo", self.ditoo))
        })
        from lifecycle import release as release_lifecycle
        release_lifecycle()
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # ==========================================================================
    # CANVAS INTERACTION (ZERO-FLICKER TARGETS)
    # ==========================================================================
    def _register_click(self, key: str, bounds: Tuple[int, int, int, int], callback: Any):
        self.click_targets.append((key, bounds, callback))

    def _on_mouse_move(self, event):
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        hit: Optional[str] = None
        for key, (x1, y1, x2, y2), _cb in self.click_targets:
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                hit = key
                break
        self.canvas.config(cursor="hand2" if hit else "")
        if hit != self.hovered_key:
            self.hovered_key = hit
            self._render_gui(force=True)

    def _on_mouse_leave(self, _event):
        if self.hovered_key is not None:
            self.hovered_key = None
            self.canvas.config(cursor="")
            self._render_gui(force=True)

    def _on_mouse_click(self, event):
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        for _key, (x1, y1, x2, y2), cb in self.click_targets:
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                cb()
                return

    # ==========================================================================
    # MAIN RENDER LOOP (DIRTY-CHECKED FOR ZERO FLICKER)
    # ==========================================================================
    def _schedule_next_refresh(self):
        if self._after_id:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
        self._after_id = self.root.after(1000, self._render_gui)

    def _render_gui(self, force: bool = False):
        if self._closing or not self.root.winfo_exists():
            return

        if self.config.first_run_completed:
            self._sync_hardware_workers()

        self._update_header_widgets()
        self._update_inspector_widgets()

        if not self.creator_mode and self.active_nav == "settings":
            self._schedule_next_refresh()
            return

        if not self.canvas.winfo_exists():
            return

        cur_w = self.canvas.winfo_width()
        if cur_w < ui_scale.s(360):
            total_w = max(ui_scale.min_window_w, self.root.winfo_width())
            side_w = 0 if self.creator_mode else (ui_scale.sidebar_collapsed_w if self.sidebar_collapsed else ui_scale.sidebar_w)
            insp_w = ui_scale.inspector_w if self._should_show_inspector() else 0
            cur_w = max(ui_scale.s(420), total_w - side_w - insp_w - ui_scale.s(14))

        sig = (
            self.active_nav,
            self.watch_tab,
            cur_w,
            self.hovered_key,
            self.state.minitoo_active_page,
            self._data_version,
            self.config.stock_mode,
            self.creator_mode,
            self.creator_aspect,
            self.config.active_preset,
            self.config.target_device,
            self.config.dgx_host,
        )

        if not force and sig == self._last_canvas_sig:
            self._schedule_next_refresh()
            return
        self._last_canvas_sig = sig

        self.canvas.delete("all")
        self.click_targets.clear()
        self.card_bounds.clear()
        self.stock_mode_bounds.clear()

        if self.creator_mode:
            end_y = self._draw_creator_capture_canvas(cur_w)
        elif self.active_nav == "overview":
            end_y = self._draw_overview_canvas(cur_w)
        elif self.active_nav == "ai":
            end_y = self._draw_ai_page_canvas(cur_w)
        elif self.active_nav == "markets":
            end_y = self._draw_markets_page_canvas(cur_w)
        elif self.active_nav == "system":
            end_y = self._draw_system_page_canvas(cur_w)
        elif self.active_nav == "creator":
            end_y = self._draw_creator_studio_canvas(cur_w)
        else:
            end_y = self._draw_overview_canvas(cur_w)

        view_h = max(self.canvas.winfo_height(), ui_scale.s(540))
        content_h = max(view_h, end_y + ui_scale.s(20))
        self.canvas.configure(scrollregion=(0, 0, cur_w, content_h))

        # Show vertical scrollbar only when content actually overflows viewport
        if end_y + ui_scale.s(12) > view_h:
            if not self.canvas_vscroll.winfo_ismapped():
                self.canvas_vscroll.pack(side="right", fill="y")
        else:
            if self.canvas_vscroll.winfo_ismapped():
                self.canvas_vscroll.pack_forget()

        self._schedule_next_refresh()

    # ==========================================================================
    # SHARED DRAWING PRIMITIVES (OPTION B GRAPHITE + HAIRLINE + SMOOTH BARS)
    # ==========================================================================
    def _draw_panel_box(self, x1: int, y1: int, x2: int, y2: int, title: str, right_text: str = "", right_color: str = P["text_muted"]) -> int:
        """Draw an Option B panel with crisp 1px border and #13171E header bar. Returns body_y."""
        hdr_h = ui_scale.s(34)
        self.canvas.create_rectangle(x1, y1, x2, y2, fill=P["bg_panel"], outline=P["border"], width=1)
        self.canvas.create_rectangle(x1 + 1, y1 + 1, x2 - 1, y1 + hdr_h, fill=P["bg_panel_hdr"], outline="")
        self.canvas.create_line(x1, y1 + hdr_h, x2, y1 + hdr_h, fill=P["border"], width=1)
        self.canvas.create_text(
            x1 + ui_scale.s(14), y1 + hdr_h // 2,
            text=title, font=ui_scale.f_section_title, fill=P["text_primary"], anchor="w",
        )
        if right_text:
            self.canvas.create_text(
                x2 - ui_scale.s(14), y1 + hdr_h // 2,
                text=right_text, font=ui_scale.f_mono_meta, fill=right_color, anchor="e",
            )
        return y1 + hdr_h

    def _draw_progress_bar(self, x: int, y: int, width: int, height: int, pct: Optional[float], fill_color: str):
        """Draw a slim modern progress bar (no retro neon blocks on desktop)."""
        self.canvas.create_rectangle(x, y, x + width, y + height, fill=P["track_bg"], outline="")
        if pct is not None:
            clamped = max(0.0, min(100.0, float(pct)))
            fw = int(round((clamped / 100.0) * width))
            if fw > 0:
                self.canvas.create_rectangle(x, y, x + fw, y + height, fill=fill_color, outline="")

    def _draw_sparkline(self, x1: int, y1: int, x2: int, y2: int, points: List[float], color: str):
        if not points or len(points) < 2:
            # Subtle flat placeholder line while loading
            mid = (y1 + y2) // 2
            self.canvas.create_line(x1, mid, x2, mid, fill=P["border"], width=1)
            return
        mn, mx = min(points), max(points)
        span = (mx - mn) if mx != mn else 1.0
        n = len(points)
        coords: List[float] = []
        for i, v in enumerate(points):
            px = x1 + i * ((x2 - x1) / (n - 1))
            py = y2 - ((v - mn) / span) * (y2 - y1)
            coords.extend([px, py])
        self.canvas.create_line(*coords, fill=color, width=max(1, ui_scale.s(2)), smooth=False)

    def _get_authority_meta(self, page: Optional[PageData]) -> Tuple[str, str]:
        if page is None:
            return ("Syncing", P["text_muted"])
        if page.badge == "NOT CONFIGURED":
            return ("Optional", P["text_muted"])
        if page.is_offline:
            return ("Offline", P["red_text"])
        auths = set()
        for m in (page.primary_metric, page.secondary_metric):
            if m and m.authority:
                auths.add(m.authority.upper())
        for v in (page.metrics_provenance or {}).values():
            if v:
                auths.add(str(v).upper())
        if any("STALE" in a for a in auths):
            return ("Stale", P["amber_text"])
        if any("AUTHORITATIVE" in a or "CALCULATED" in a for a in auths) or page.stocks_data or page.signals_data or page.sparkline_data or page.items_list:
            return ("Live", P["green_text"])
        if any("UNAVAILABLE" in a for a in auths):
            return ("N/A", P["text_muted"])
        return ("Live", P["green_text"])

    def _draw_pill_badge(self, x_right: int, y_center: int, text: str, fg: str, bg: str, border: str):
        pad_x = ui_scale.s(7)
        h = ui_scale.s(18)
        est_w = max(ui_scale.s(42), len(text) * ui_scale.s(6) + pad_x * 2)
        x1 = x_right - est_w
        y1 = y_center - h // 2
        self.canvas.create_rectangle(x1, y1, x_right, y1 + h, fill=bg, outline=border, width=1)
        self.canvas.create_text((x1 + x_right) // 2, y_center, text=text, font=ui_scale.f_badge, fill=fg, anchor="center")

    # ==========================================================================
    # VIEW 1: OVERVIEW (FAITHFUL OPTION B DENSE DEVELOPER WORKSPACE)
    # ==========================================================================
    def _draw_overview_canvas(self, cur_w: int) -> int:
        pad = ui_scale.s(14)
        gap = ui_scale.s(12)
        avail_w = max(ui_scale.s(360), cur_w - 2 * pad)
        y = pad

        # --- 1. COMPACT 4-CARD KPI RIBBON ---
        y = self._draw_kpi_ribbon(pad, y, avail_w, gap)
        y += gap

        # --- 2. TRADINGVIEW-STYLE TABBED MARKETS WATCHLIST ---
        y = self._draw_watchlist_panel(pad, y, avail_w, max_rows=5)
        y += gap

        # --- 3. BOTTOM 2-COLUMN SPLIT: AI PROVIDERS + WORKSTATION/AGENTS ---
        two_col = avail_w >= ui_scale.s(660)
        if two_col:
            col_w = (avail_w - gap) // 2
            y_left = self._draw_ai_summary_panel(pad, y, col_w)
            y_right = self._draw_workstation_summary_panel(pad + col_w + gap, y, avail_w - col_w - gap)
            y = max(y_left, y_right)
        else:
            y = self._draw_ai_summary_panel(pad, y, avail_w)
            y += gap
            y = self._draw_workstation_summary_panel(pad, y, avail_w)

        return y

    def _draw_kpi_ribbon(self, x_start: int, y_start: int, avail_w: int, gap: int) -> int:
        codex_pd = self.state.get_page("codex")
        gemini_pd = self.state.get_page("gemini")
        pc_pd = self.state.get_page("local_pc")
        btc_pd = self.state.get_page("btc")

        # Codex KPI
        c_pm = codex_pd.primary_metric if codex_pd else None
        c_sm = codex_pd.secondary_metric if codex_pd else None
        c_pct = c_pm.remaining_pct if (c_pm and c_pm.remaining_pct is not None) else (c_pm.pct if c_pm else None)
        c_wk = c_sm.remaining_pct if (c_sm and c_sm.remaining_pct is not None) else (c_sm.pct if c_sm else None)
        c_auth, c_auth_c = self._get_authority_meta(codex_pd)
        c_val = f"{int(c_pct)}%" if c_pct is not None else "N/A"
        c_unit = "left" if c_pct is not None else ""
        c_reset = (c_pm.reset or "").replace("RESET", "").strip() if c_pm else ""
        c_sub = f"Week {int(c_wk)}%" + (f" · {c_reset}" if c_reset and c_reset != "N/A" else "") if c_wk is not None else "5h / Weekly quota"

        # Gemini KPI
        g_pm = gemini_pd.primary_metric if gemini_pd else None
        g_sm = gemini_pd.secondary_metric if gemini_pd else None
        g_pct = g_pm.remaining_pct if (g_pm and g_pm.remaining_pct is not None) else (g_pm.pct if g_pm else None)
        g_fl = g_sm.remaining_pct if (g_sm and g_sm.remaining_pct is not None) else (g_sm.pct if g_sm else None)
        g_auth, g_auth_c = self._get_authority_meta(gemini_pd)
        g_val = f"{int(g_pct)}%" if g_pct is not None else "N/A"
        g_unit = "left" if g_pct is not None else ""
        g_reset = (g_pm.reset or "").replace("RESET", "").strip() if g_pm else ""
        g_sub = f"Flash {int(g_fl)}%" + (f" · {g_reset}" if g_reset and g_reset != "N/A" else "") if g_fl is not None else "Pro / Flash quota"

        # Local PC GPU KPI
        pc_pm = pc_pd.primary_metric if pc_pd else None
        pc_sm = pc_pd.secondary_metric if pc_pd else None
        pc_em = (pc_pd.extra_metrics[0] if (pc_pd and pc_pd.extra_metrics) else None)
        gpu_name = (pc_pd.footer_left if (pc_pd and pc_pd.footer_left) else "Local GPU")[:16]
        gpu_temp = (pc_pm.reset or "").replace("TEMP", "").strip() if pc_pm else ""
        pc_val = pc_pm.value if pc_pm else "…"
        pc_sub = f"CPU {pc_em.value if pc_em else '—'} · RAM {pc_sm.value if pc_sm else '—'}"

        # BTC Spot KPI
        btc_val = btc_pd.primary_metric.value if (btc_pd and btc_pd.primary_metric) else "…"
        btc_chg = btc_pd.sparkline_change if btc_pd else ""
        btc_chg_c = P["green_text"] if not btc_chg.startswith("-") else P["red_text"]
        btc_hi = btc_pd.sparkline_high if btc_pd else ""
        btc_lo = btc_pd.sparkline_low if btc_pd else ""
        btc_sub = f"24h {btc_lo}–{btc_hi}" if (btc_hi and btc_lo) else "CoinGecko spot"

        kpis = [
            ("codex", "Codex 5h", c_auth, c_auth_c, c_val, c_unit, c_sub),
            ("gemini", "Gemini Pro", g_auth, g_auth_c, g_val, g_unit, g_sub),
            ("local_pc", gpu_name, gpu_temp or "Live", P["text_secondary"], pc_val, "GPU", pc_sub),
            ("btc", "BTC Spot", btc_chg or "Live", btc_chg_c if btc_chg else P["text_muted"], btc_val, "", btc_sub),
        ]

        cols = 4 if avail_w >= ui_scale.s(640) else 2
        card_w = (avail_w - (cols - 1) * gap) // cols
        card_h = ui_scale.s(82)

        for idx, (pid, label, right_t, right_c, main_val, unit, sub_txt) in enumerate(kpis):
            col = idx % cols
            row = idx // cols
            cx1 = x_start + col * (card_w + gap)
            cy1 = y_start + row * (card_h + gap)
            cx2 = cx1 + card_w
            cy2 = cy1 + card_h

            key = f"kpi_{pid}"
            is_act = (self.state.minitoo_active_page == pid)
            is_hov = (self.hovered_key == key)
            outline = P["accent"] if is_act else (P["border_hover"] if is_hov else P["border"])
            fill = P["bg_active"] if is_act else (P["bg_hover"] if is_hov else P["bg_panel"])

            self.canvas.create_rectangle(cx1, cy1, cx2, cy2, fill=fill, outline=outline, width=1)
            self.canvas.create_text(
                cx1 + ui_scale.s(12), cy1 + ui_scale.s(16),
                text=label, font=ui_scale.f_meta, fill=P["text_secondary"], anchor="w",
            )
            self.canvas.create_text(
                cx2 - ui_scale.s(12), cy1 + ui_scale.s(16),
                text=right_t[:12], font=ui_scale.f_mono_meta, fill=right_c, anchor="e",
            )

            # Primary mono numeral + optional quiet unit
            val_item = self.canvas.create_text(
                cx1 + ui_scale.s(12), cy1 + ui_scale.s(43),
                text=main_val, font=ui_scale.f_primary_metric, fill=P["text_bright"], anchor="w",
            )
            if unit:
                vb = self.canvas.bbox(val_item)
                ux = (vb[2] + ui_scale.s(5)) if vb else (cx1 + ui_scale.s(72))
                self.canvas.create_text(
                    ux, cy1 + ui_scale.s(46),
                    text=unit, font=ui_scale.f_meta, fill=P["text_muted"], anchor="w",
                )

            self.canvas.create_text(
                cx1 + ui_scale.s(12), cy2 - ui_scale.s(14),
                text=sub_txt[:28], font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w",
            )

            self.card_bounds[pid] = (cx1, cy1, cx2, cy2)
            self._register_click(key, (cx1, cy1, cx2, cy2), lambda p=pid: self._send_page_to_minitoo(p))

        rows = (len(kpis) + cols - 1) // cols
        return y_start + rows * card_h + (rows - 1) * gap

    def _draw_watchlist_panel(self, x1: int, y1: int, avail_w: int, max_rows: int = 5, fixed_tab: Optional[str] = None) -> int:
        tab = fixed_tab or self.watch_tab
        x2 = x1 + avail_w
        hdr_h = ui_scale.s(36)
        row_h = ui_scale.s(38)

        # Gather rows for selected tab
        rows_data: List[Dict[str, Any]] = []
        footer_note = ""

        if tab == "crypto":
            coin_names = {
                "btc": ("BTC", "Bitcoin"),
                "eth": ("ETH", "Ethereum"),
                "sol": ("SOL", "Solana"),
                "doge": ("DOGE", "Dogecoin"),
                "pepe": ("PEPE", "Pepe"),
            }
            for cid in ("btc", "eth", "sol", "doge", "pepe"):
                pd = self.state.get_page(cid)
                sym, full = coin_names[cid]
                if pd:
                    price = pd.primary_metric.value if pd.primary_metric else "—"
                    chg = pd.sparkline_change or ""
                    up = not chg.startswith("-")
                    hi, lo = pd.sparkline_high or "", pd.sparkline_low or ""
                    extra = f"{lo} – {hi}" if (hi and lo) else "Spot 24h"
                    pts = pd.sparkline_data or []
                else:
                    price, chg, up, extra, pts = "Syncing…", "", True, "CoinGecko", []
                rows_data.append({
                    "pid": cid, "sym": sym, "name": full, "pts": pts,
                    "price": price, "chg": chg, "up": up, "extra": extra,
                })
        elif tab == "stocks":
            mode = getattr(self.config, "stock_mode", "market_cap")
            pid = "stocks_volatile" if mode == "volatile" else "stocks_market_cap"
            pd = self.state.get_page(pid)
            quotes = (pd.stocks_data or [])[:max_rows] if pd else []
            for q in quotes:
                pts = q.sparkline or []
                if not pts:
                    from market_provider import synthesize_sparkline
                    pts = synthesize_sparkline(q.price, q.change_pct)
                m_st = (q.market_state or "CLOSED").upper()
                st_lbl = "Open" if ("REG" in m_st or "OPEN" in m_st) else ("Post" if "POST" in m_st else ("Pre" if "PRE" in m_st else "Closed"))
                extra = f"Vol {q.volatility_pct:.1f}% · {st_lbl}" if mode == "volatile" else f"Cap {q.formatted_market_cap} · {st_lbl}"
                rows_data.append({
                    "pid": pid,
                    "sym": q.symbol,
                    "name": (q.name or q.symbol)[:24],
                    "pts": pts,
                    "price": f"${q.price:,.2f}",
                    "chg": f"{q.change_pct:+.2f}%" if abs(q.change_pct) < 10 else f"{q.change_pct:+.1f}%",
                    "up": q.change_pct >= 0,
                    "extra": extra,
                })
            if not rows_data:
                rows_data.append({"pid": pid, "sym": "…", "name": "Syncing US equities…", "pts": [], "price": "—", "chg": "", "up": True, "extra": "Yahoo Finance"})
        else:
            pd = self.state.get_page("signals")
            sigs = (pd.signals_data or [])[:max_rows] if pd else []
            for s in sigs:
                prob = int(round(s.yes_probability * 100))
                rows_data.append({
                    "pid": "signals",
                    "sym": f"{prob}%",
                    "name": s.question[:48] + ("…" if len(s.question) > 48 else ""),
                    "pts": [],
                    "price": f"Vol {s.formatted_volume}",
                    "chg": f"{s.change_24h_pts:+.1f} pts",
                    "up": s.change_24h_pts >= 0,
                    "extra": s.category.title(),
                })
            if not rows_data:
                rows_data.append({"pid": "signals", "sym": "…", "name": "Syncing Polymarket odds…", "pts": [], "price": "—", "chg": "", "up": True, "extra": "Polymarket"})
            footer_note = "Market-implied probabilities (read-only) · Not asserted news fact · polymarket.com"

        foot_h = ui_scale.s(26) if footer_note else 0
        total_h = hdr_h + len(rows_data) * row_h + foot_h
        y2 = y1 + total_h

        # Panel frame + header
        self.canvas.create_rectangle(x1, y1, x2, y2, fill=P["bg_panel"], outline=P["border"], width=1)
        self.canvas.create_rectangle(x1 + 1, y1 + 1, x2 - 1, y1 + hdr_h, fill=P["bg_panel_hdr"], outline="")
        self.canvas.create_line(x1, y1 + hdr_h, x2, y1 + hdr_h, fill=P["border"], width=1)

        title_str = {
            "crypto": "Crypto Spot (24h)" if fixed_tab else "Markets Watchlist",
            "stocks": "US Equities" if fixed_tab else "Markets Watchlist",
            "signals": "Polymarket Signals" if fixed_tab else "Markets Watchlist",
        }[tab]
        t_item = self.canvas.create_text(
            x1 + ui_scale.s(14), y1 + hdr_h // 2,
            text=title_str, font=ui_scale.f_section_title, fill=P["text_primary"], anchor="w",
        )
        tb = self.canvas.bbox(t_item)
        tx = (tb[2] + ui_scale.s(14)) if tb else (x1 + ui_scale.s(150))

        # Tab pills (Overview unified watchlist)
        if not fixed_tab:
            tabs = [("crypto", "Crypto (5)"), ("stocks", "US Equities (10)"), ("signals", "Polymarket")]
            for tk_id, tk_lbl in tabs:
                active = (self.watch_tab == tk_id)
                tw = ui_scale.s(len(tk_lbl) * 6 + 18)
                ty1 = y1 + ui_scale.s(7)
                ty2 = y1 + hdr_h - ui_scale.s(7)
                fill_t = P["accent_bg"] if active else (P["bg_hover"] if self.hovered_key == f"wtab_{tk_id}" else "")
                fg_t = P["accent_soft"] if active else P["text_secondary"]
                if fill_t:
                    self.canvas.create_rectangle(tx, ty1, tx + tw, ty2, fill=fill_t, outline="")
                self.canvas.create_text(tx + tw // 2, (ty1 + ty2) // 2, text=tk_lbl, font=ui_scale.f_meta, fill=fg_t, anchor="center")
                self._register_click(f"wtab_{tk_id}", (tx, ty1, tx + tw, ty2), lambda k=tk_id: self._set_watch_tab(k))
                tx += tw + ui_scale.s(4)

        # Market Cap / Volatile sub-toggle whenever stocks are shown
        if tab == "stocks":
            mode = getattr(self.config, "stock_mode", "market_cap")
            for mk, ml in (("market_cap", "Cap"), ("volatile", "Volatile")):
                act = (mode == mk)
                mw = ui_scale.s(len(ml) * 6 + 16)
                ty1 = y1 + ui_scale.s(7)
                ty2 = y1 + hdr_h - ui_scale.s(7)
                self.canvas.create_rectangle(
                    tx, ty1, tx + mw, ty2,
                    fill=P["accent_bg"] if act else P["bg_btn"],
                    outline=P["accent"] if act else P["border"],
                )
                self.canvas.create_text(
                    tx + mw // 2, (ty1 + ty2) // 2,
                    text=ml, font=ui_scale.f_meta,
                    fill=P["accent_soft"] if act else P["text_secondary"], anchor="center",
                )
                self.stock_mode_bounds[mk] = (tx, ty1, tx + mw, ty2)
                self._register_click(f"smode_{mk}", (tx, ty1, tx + mw, ty2), lambda m=mk: self._set_stock_mode(m))
                tx += mw + ui_scale.s(4)

        if (x2 - tx) >= ui_scale.s(190):
            self.canvas.create_text(
                x2 - ui_scale.s(14), y1 + hdr_h // 2,
                text="Click row to send to MiniToo",
                font=ui_scale.f_meta, fill=P["text_muted"], anchor="e",
            )

        # Watchlist rows
        ry = y1 + hdr_h
        show_extra = avail_w >= ui_scale.s(640)
        show_spark = (tab != "signals") and avail_w >= ui_scale.s(480)

        for idx, r in enumerate(rows_data):
            rkey = f"wrow_{tab}_{idx}_{r['pid']}"
            is_act = (r["pid"] == self.state.minitoo_active_page and tab == "crypto")
            is_hov = (self.hovered_key == rkey)
            if is_act:
                self.canvas.create_rectangle(x1 + 1, ry, x2 - 1, ry + row_h, fill=P["bg_active"], outline="")
            elif is_hov:
                self.canvas.create_rectangle(x1 + 1, ry, x2 - 1, ry + row_h, fill=P["bg_hover"], outline="")

            if idx > 0:
                self.canvas.create_line(x1 + 1, ry, x2 - 1, ry, fill=P["border_subtle"], width=1)

            mid_y = ry + row_h // 2
            sym_c = P["accent_soft"] if tab == "signals" else P["text_bright"]
            self.canvas.create_text(x1 + ui_scale.s(14), mid_y, text=r["sym"], font=ui_scale.f_secondary_metric, fill=sym_c, anchor="w")

            name_x = x1 + ui_scale.s(74)
            # Compute right-aligned columns cleanly so text never collides
            extra_w = ui_scale.s(154) if show_extra else 0
            chg_w = ui_scale.s(76)
            price_w = ui_scale.s(98)
            spark_w = ui_scale.s(84) if show_spark else 0

            right_cursor = x2 - ui_scale.s(14)
            if show_extra:
                self.canvas.create_text(right_cursor, mid_y, text=r["extra"][:20], font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="e")
                right_cursor -= extra_w

            chg_c = P["green_text"] if r["up"] else P["red_text"]
            self.canvas.create_text(right_cursor, mid_y, text=r["chg"], font=ui_scale.mono(9, "bold"), fill=chg_c, anchor="e")
            right_cursor -= chg_w

            self.canvas.create_text(right_cursor, mid_y, text=r["price"], font=ui_scale.mono(9, "bold"), fill=P["text_primary"], anchor="e")
            right_cursor -= price_w

            if show_spark:
                sx2 = right_cursor - ui_scale.s(10)
                sx1 = sx2 - spark_w
                self._draw_sparkline(sx1, ry + ui_scale.s(9), sx2, ry + row_h - ui_scale.s(9), r["pts"], P["green"] if r["up"] else P["red"])
                name_max_x = sx1 - ui_scale.s(12)
            else:
                name_max_x = right_cursor - ui_scale.s(12)

            max_chars = max(10, int((name_max_x - name_x) / max(5, ui_scale.s(6))))
            nm = r["name"]
            if len(nm) > max_chars:
                nm = nm[: max_chars - 1] + "…"
            self.canvas.create_text(name_x, mid_y, text=nm, font=ui_scale.f_body, fill=P["text_secondary"], anchor="w")

            self._register_click(rkey, (x1, ry, x2, ry + row_h), lambda p=r["pid"]: self._send_page_to_minitoo(p))
            ry += row_h

        if footer_note:
            self.canvas.create_line(x1 + 1, ry, x2 - 1, ry, fill=P["border_subtle"], width=1)
            self.canvas.create_text(
                x1 + ui_scale.s(14), ry + foot_h // 2,
                text=footer_note, font=ui_scale.f_meta, fill=P["text_muted"], anchor="w",
            )

        return y2

    def _set_watch_tab(self, tab: str):
        self.watch_tab = tab
        self._render_gui(force=True)

    def _set_stock_mode(self, mode: str):
        self.config.stock_mode = mode
        self.config.save()
        self._render_gui(force=True)

    def _draw_ai_summary_panel(self, x1: int, y1: int, w: int) -> int:
        x2 = x1 + w
        row_h = ui_scale.s(54)
        hdr_h = ui_scale.s(34)
        y2 = y1 + hdr_h + 3 * row_h

        body_y = self._draw_panel_box(x1, y1, x2, y2, "AI Providers & Quotas", "Remaining %")

        providers_spec = [
            ("codex", "OpenAI Codex", P["green"]),
            ("gemini", "Google Gemini", P["accent"]),
            ("claude", "Anthropic Claude", P["text_muted"]),
        ]

        ry = body_y
        for idx, (pid, name, bar_col) in enumerate(providers_spec):
            pd = self.state.get_page(pid)
            rkey = f"ai_row_{pid}"
            is_act = (self.state.minitoo_active_page == pid)
            is_hov = (self.hovered_key == rkey)
            if is_act:
                self.canvas.create_rectangle(x1 + 1, ry, x2 - 1, ry + row_h, fill=P["bg_active"], outline="")
            elif is_hov:
                self.canvas.create_rectangle(x1 + 1, ry, x2 - 1, ry + row_h, fill=P["bg_hover"], outline="")
            if idx > 0:
                self.canvas.create_line(x1 + 1, ry, x2 - 1, ry, fill=P["border_subtle"], width=1)

            self.canvas.create_text(x1 + ui_scale.s(14), ry + ui_scale.s(18), text=name, font=ui_scale.f_body_bold, fill=P["text_primary"], anchor="w")

            if pid == "claude":
                acc = pd.extra_metrics[0].value if (pd and pd.extra_metrics) else "Not configured"
                plan = pd.extra_metrics[1].value if (pd and pd.extra_metrics and len(pd.extra_metrics) > 1) else "Claude"
                sub = f"{plan} · {acc}"
                self.canvas.create_text(x1 + ui_scale.s(14), ry + ui_scale.s(36), text=sub[:30], font=ui_scale.f_meta, fill=P["text_muted"], anchor="w")
                if w >= ui_scale.s(330):
                    auth_ok = acc != "Not configured" and acc != "Not Configured"
                    self._draw_pill_badge(
                        x2 - ui_scale.s(88), ry + row_h // 2,
                        "Auth OK" if auth_ok else "Unset",
                        P["text_secondary"], P["bg_btn"], P["border"],
                    )
                self.canvas.create_text(x2 - ui_scale.s(14), ry + row_h // 2, text="Quota N/A", font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="e")
            else:
                pm = pd.primary_metric if pd else None
                sm = pd.secondary_metric if pd else None
                p_pct = pm.remaining_pct if (pm and pm.remaining_pct is not None) else (pm.pct if pm else None)
                s_pct = sm.remaining_pct if (sm and sm.remaining_pct is not None) else (sm.pct if sm else None)
                reset_s = (pm.reset or "").replace("RESET", "").strip() if pm else ""
                sub = f"Resets {reset_s}" if (reset_s and reset_s != "N/A") else (pd.source_info[:26] if (pd and pd.source_info) else "Syncing…")
                self.canvas.create_text(x1 + ui_scale.s(14), ry + ui_scale.s(36), text=sub[:28], font=ui_scale.f_meta, fill=P["text_muted"], anchor="w")

                # Slim middle progress bar
                if w >= ui_scale.s(320):
                    bar_w = ui_scale.s(88)
                    bar_x = x2 - ui_scale.s(82) - bar_w
                    fill_c = P["red"] if (p_pct is not None and p_pct < 15) else (P["amber"] if (p_pct is not None and p_pct < 30) else bar_col)
                    self._draw_progress_bar(bar_x, ry + row_h // 2 - ui_scale.s(3), bar_w, ui_scale.s(6), p_pct, fill_c)

                p_txt = f"{int(p_pct)}%" if p_pct is not None else "N/A"
                p_col = P["green_text"] if (p_pct is not None and p_pct >= 30) else (P["amber_text"] if (p_pct is not None and p_pct >= 15) else (P["red_text"] if p_pct is not None else P["text_muted"]))
                s_lbl = "Fl" if pid == "gemini" else "Wk"
                s_txt = f"{s_lbl} {int(s_pct)}%" if s_pct is not None else "—"
                self.canvas.create_text(x2 - ui_scale.s(14), ry + ui_scale.s(18), text=p_txt, font=ui_scale.f_secondary_metric, fill=p_col, anchor="e")
                self.canvas.create_text(x2 - ui_scale.s(14), ry + ui_scale.s(36), text=s_txt, font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="e")

            self._register_click(rkey, (x1, ry, x2, ry + row_h), lambda p=pid: self._send_page_to_minitoo(p))
            ry += row_h

        return y2

    def _draw_workstation_summary_panel(self, x1: int, y1: int, w: int) -> int:
        x2 = x1 + w
        pc_pd = self.state.get_page("local_pc")
        cod_pd = self.state.get_page("coding")
        act_pd = self.state.get_page("ai_activity")
        dgx_pd = self.state.get_page("dgx_spark")
        dgx_configured = bool((self.config.dgx_host or "").strip())

        repo = cod_pd.primary_metric.value if (cod_pd and cod_pd.primary_metric) else "Workspace"
        branch = cod_pd.secondary_metric.value if (cod_pd and cod_pd.secondary_metric) else "—"
        git_hdr = f"{repo[:16]} · {branch[:10]}"

        pc_pm = pc_pd.primary_metric if pc_pd else None
        pc_sm = pc_pd.secondary_metric if pc_pd else None
        pc_em = (pc_pd.extra_metrics[0] if (pc_pd and pc_pd.extra_metrics) else None)
        gpu_n = (pc_pd.footer_left if (pc_pd and pc_pd.footer_left) else "GPU")[:14]
        temp_s = (pc_pm.reset or "").replace("TEMP", "").strip() if pc_pm else ""

        rows: List[Tuple[str, str, str, str]] = [
            ("local_pc", "GPU / Temp", f"{gpu_n} · {pc_pm.value if pc_pm else '—'}" + (f" · {temp_s}" if temp_s else ""), P["text_primary"]),
            ("local_pc", "CPU / RAM", f"CPU {pc_em.value if pc_em else '—'} · RAM {pc_sm.value if pc_sm else '—'}", P["text_primary"]),
        ]

        # Local AI agents (top 2–3)
        agents = (act_pd.items_list or [])[:2] if act_pd else []
        if agents:
            for ag in agents:
                wk = ag.get("working", False)
                el = ag.get("elapsed", "")
                st_txt = f"Working ({el.lower()})" if (wk and el) else ("Working" if wk else "Idle")
                rows.append(("ai_activity", ag.get("name", "Agent"), st_txt, P["green_text"] if wk else P["text_muted"]))
        else:
            rows.append(("ai_activity", "AI Agents", "Idle", P["text_muted"]))

        # Show Remote GPU ONLY when configured (hide unconfigured integrations on Overview)
        if dgx_configured:
            if dgx_pd and not dgx_pd.is_offline and dgx_pd.primary_metric:
                rows.append(("dgx_spark", f"Remote ({self.config.dgx_host})", f"GPU {dgx_pd.primary_metric.value}", P["green_text"]))
            else:
                rows.append(("dgx_spark", f"Remote ({self.config.dgx_host})", "Offline", P["amber_text"]))
        else:
            git_st = cod_pd.secondary_metric.reset if (cod_pd and cod_pd.secondary_metric and cod_pd.secondary_metric.reset) else "Clean"
            rows.append(("coding", "Git status", git_st, P["green_text"] if "CLEAN" in git_st.upper() else P["amber_text"]))

        row_h = ui_scale.s(32)
        hdr_h = ui_scale.s(34)
        y2 = y1 + hdr_h + len(rows) * row_h

        body_y = self._draw_panel_box(x1, y1, x2, y2, "Workstation & Agents", git_hdr, P["green_text"])

        ry = body_y
        for idx, (pid, lbl, val, val_col) in enumerate(rows):
            rkey = f"ws_row_{idx}_{pid}"
            if self.hovered_key == rkey:
                self.canvas.create_rectangle(x1 + 1, ry, x2 - 1, ry + row_h, fill=P["bg_hover"], outline="")
            if idx > 0:
                self.canvas.create_line(x1 + 1, ry, x2 - 1, ry, fill=P["border_subtle"], width=1)
            mid_y = ry + row_h // 2
            self.canvas.create_text(x1 + ui_scale.s(14), mid_y, text=lbl, font=ui_scale.f_body, fill=P["text_secondary"], anchor="w")
            self.canvas.create_text(x2 - ui_scale.s(14), mid_y, text=val[:28], font=ui_scale.f_mono_body, fill=val_col, anchor="e")
            self._register_click(rkey, (x1, ry, x2, ry + row_h), lambda p=pid: self._send_page_to_minitoo(p))
            ry += row_h

        return y2

    # ==========================================================================
    # VIEW 2: DEDICATED AI USAGE PAGE
    # ==========================================================================
    def _draw_ai_page_canvas(self, cur_w: int) -> int:
        pad = ui_scale.s(14)
        gap = ui_scale.s(12)
        avail_w = max(ui_scale.s(360), cur_w - 2 * pad)
        y = pad

        cols = 3 if avail_w >= ui_scale.s(760) else (2 if avail_w >= ui_scale.s(500) else 1)
        card_w = (avail_w - (cols - 1) * gap) // cols
        card_h = ui_scale.s(210)

        ai_specs = [
            ("codex", "OpenAI Codex", P["green"]),
            ("gemini", "Google Gemini", P["accent"]),
            ("claude", "Anthropic Claude", "#F58C3C"),
        ]

        for idx, (pid, title, accent_c) in enumerate(ai_specs):
            col = idx % cols
            row = idx // cols
            cx1 = pad + col * (card_w + gap)
            cy1 = y + row * (card_h + gap)
            cx2 = cx1 + card_w
            cy2 = cy1 + card_h

            pd = self.state.get_page(pid)
            auth_t, auth_c = self._get_authority_meta(pd)
            pm = pd.primary_metric if pd else None
            sm = pd.secondary_metric if pd else None
            p_pct = pm.remaining_pct if (pm and pm.remaining_pct is not None) else (pm.pct if pm else None)
            s_pct = sm.remaining_pct if (sm and sm.remaining_pct is not None) else (sm.pct if sm else None)

            if pid == "claude" and p_pct is None and s_pct is None:
                auth_t, auth_c = "Diagnostics", P["amber_text"]
                body_y = self._draw_panel_box(cx1, cy1, cx2, cy2, title, auth_t, auth_c)
                acc = pd.extra_metrics[0].value if (pd and pd.extra_metrics) else "Not configured"
                plan = pd.extra_metrics[1].value if (pd and pd.extra_metrics and len(pd.extra_metrics) > 1) else "N/A"
                auth_m = pd.extra_metrics[2].value if (pd and pd.extra_metrics and len(pd.extra_metrics) > 2) else "N/A"
                fields = [
                    ("Account", acc),
                    ("Plan", plan),
                    ("Auth", auth_m),
                    ("Quota %", "Unavailable (Sign in)"),
                ]
                fy = body_y + ui_scale.s(16)
                for fk, fv in fields:
                    self.canvas.create_text(cx1 + ui_scale.s(14), fy, text=fk, font=ui_scale.f_meta, fill=P["text_muted"], anchor="w")
                    self.canvas.create_text(cx2 - ui_scale.s(14), fy, text=fv[:26], font=ui_scale.f_mono_meta, fill=P["text_primary"] if fk != "Quota %" else P["amber_text"], anchor="e")
                    fy += ui_scale.s(24)

                bx1, by1, bx2, by2 = cx1 + ui_scale.s(14), cy2 - ui_scale.s(36), cx2 - ui_scale.s(14), cy2 - ui_scale.s(12)
                self.canvas.create_rectangle(bx1, by1, bx2, by2, fill=P["bg_btn"], outline=P["border"])
                self.canvas.create_text((bx1 + bx2) // 2, (by1 + by2) // 2, text="Open Account Diagnostics & Sign In", font=ui_scale.f_meta, fill=P["accent_soft"])
                self._register_click("claude_diag_btn", (bx1, by1, bx2, by2), self._open_ai_accounts_dialog)
            else:
                body_y = self._draw_panel_box(cx1, cy1, cx2, cy2, title, auth_t, auth_c)
                p_lbl = pm.label if pm else "Primary Window"
                s_lbl = sm.label if sm else "Secondary Window"

                self.canvas.create_text(cx1 + ui_scale.s(14), body_y + ui_scale.s(18), text=p_lbl.title(), font=ui_scale.f_meta, fill=P["text_secondary"], anchor="w")
                self.canvas.create_text(cx2 - ui_scale.s(14), body_y + ui_scale.s(18), text=f"{int(round(p_pct))}% left" if p_pct is not None else "N/A", font=ui_scale.f_secondary_metric, fill=P["green_text"] if p_pct is not None else P["text_muted"], anchor="e")
                self._draw_progress_bar(cx1 + ui_scale.s(14), body_y + ui_scale.s(30), card_w - ui_scale.s(28), ui_scale.s(6), p_pct, accent_c)
                self.canvas.create_text(cx1 + ui_scale.s(14), body_y + ui_scale.s(46), text=(pm.reset or "Reset N/A") if pm else "Syncing…", font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w")

                self.canvas.create_text(cx1 + ui_scale.s(14), body_y + ui_scale.s(76), text=s_lbl.title(), font=ui_scale.f_meta, fill=P["text_secondary"], anchor="w")
                self.canvas.create_text(cx2 - ui_scale.s(14), body_y + ui_scale.s(76), text=f"{int(round(s_pct))}% left" if s_pct is not None else "N/A", font=ui_scale.f_secondary_metric, fill=P["text_primary"] if s_pct is not None else P["text_muted"], anchor="e")
                self._draw_progress_bar(cx1 + ui_scale.s(14), body_y + ui_scale.s(88), card_w - ui_scale.s(28), ui_scale.s(6), s_pct, accent_c)
                self.canvas.create_text(cx1 + ui_scale.s(14), body_y + ui_scale.s(104), text=(sm.reset or "Reset N/A") if sm else "", font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w")

                src = (pd.source_info if (pd and pd.source_info) else "Local auth")[:34]
                self.canvas.create_text(cx1 + ui_scale.s(14), cy2 - ui_scale.s(14), text=src, font=ui_scale.f_meta, fill=P["text_muted"], anchor="w")
                self._register_click(f"ai_card_{pid}", (cx1, cy1, cx2, cy2), lambda p=pid: self._send_page_to_minitoo(p))

        rows = (len(ai_specs) + cols - 1) // cols
        y += rows * card_h + (rows - 1) * gap + gap

        # Consolidated Unified AI Capacity Account Table
        y = self._draw_unified_ai_capacity_table(pad, y, avail_w) + gap

        # Local AI Agent Activity Panel
        act_pd = self.state.get_page("ai_activity")
        items = (act_pd.items_list or []) if act_pd else []
        row_h = ui_scale.s(36)
        panel_h = ui_scale.s(34) + max(1, len(items)) * row_h
        body_y = self._draw_panel_box(pad, y, pad + avail_w, y + panel_h, "Local AI Agent Activity", "Process monitor")
        if not items:
            self.canvas.create_text(pad + ui_scale.s(14), body_y + row_h // 2, text="No active local agent processes detected.", font=ui_scale.f_body, fill=P["text_muted"], anchor="w")
        else:
            ry = body_y
            for idx, it in enumerate(items):
                if idx > 0:
                    self.canvas.create_line(pad + 1, ry, pad + avail_w - 1, ry, fill=P["border_subtle"])
                wk = it.get("working", False)
                el = it.get("elapsed", "")
                self.canvas.create_oval(pad + ui_scale.s(14), ry + row_h // 2 - 3, pad + ui_scale.s(20), ry + row_h // 2 + 3, fill=P["green"] if wk else P["text_dim"], outline="")
                self.canvas.create_text(pad + ui_scale.s(28), ry + row_h // 2, text=it.get("name", "Agent"), font=ui_scale.f_body_bold, fill=P["text_primary"], anchor="w")
                st_str = f"Working · {el}" if (wk and el) else ("Working" if wk else "Idle")
                self.canvas.create_text(pad + avail_w - ui_scale.s(14), ry + row_h // 2, text=st_str, font=ui_scale.f_mono_meta, fill=P["green_text"] if wk else P["text_muted"], anchor="e")
                ry += row_h
        return y + panel_h

    def _open_ai_accounts_dialog(self):
        def _on_changed():
            if hasattr(self, "data_engine") and self.data_engine:
                self.data_engine._last_collected.pop("claude", None)
                self.data_engine._last_collected.pop("ai_capacity", None)
            self._render_gui(force=True)
        ClaudeAccountsDialog(self.root, self.config, on_profiles_changed=_on_changed)

    def _toggle_minitoo_account(self, account_key: str):
        hidden = list(getattr(self.config, "ai_capacity_hidden_accounts", []) or [])
        if account_key in hidden:
            hidden.remove(account_key)
        else:
            hidden.append(account_key)
        self.config.ai_capacity_hidden_accounts = hidden
        self.config.save()
        if hasattr(self, "data_engine") and self.data_engine:
            self.data_engine._last_collected.pop("ai_capacity", None)
        self._render_gui(force=True)

    def _draw_unified_ai_capacity_table(self, x1: int, y1: int, width: int) -> int:
        """Consolidated Unified AI Capacity table on the AI Usage desktop page."""
        x2 = x1 + width
        cap_pd = self.state.get_page("ai_capacity")
        accounts = (cap_pd.unified_accounts or []) if cap_pd else []

        hdr_h = ui_scale.s(26)
        row_h = ui_scale.s(40)
        foot_h = ui_scale.s(36)
        panel_h = ui_scale.s(34) + hdr_h + max(1, len(accounts)) * row_h + foot_h

        badge_t = f"{cap_pd.badge} available · {cap_pd.footer_left}" if cap_pd else "Syncing…"
        badge_c = P["green_text"] if (cap_pd and cap_pd.badge_color == "green") else P["text_muted"]
        body_y = self._draw_panel_box(x1, y1, x2, y1 + panel_h, "Unified AI Capacity (Deduplicated Accounts)", badge_t, badge_c)

        # Column positions (proportional to width)
        c_prov = x1 + ui_scale.s(14)
        c_plan = x1 + int(width * 0.25)
        c_5h = x1 + int(width * 0.45)
        c_wk = x1 + int(width * 0.62)
        c_fresh = x1 + int(width * 0.78)
        c_mini = x2 - ui_scale.s(14)

        # Column Header Row
        self.canvas.create_rectangle(x1 + 1, body_y, x2 - 1, body_y + hdr_h, fill=P["bg_topbar"], outline="")
        hy = body_y + hdr_h // 2
        self.canvas.create_text(c_prov, hy, text="PROVIDER / ACCOUNT", font=ui_scale.f_badge, fill=P["text_muted"], anchor="w")
        self.canvas.create_text(c_plan, hy, text="ACTIVE · PLAN", font=ui_scale.f_badge, fill=P["text_muted"], anchor="w")
        self.canvas.create_text(c_5h, hy, text="5H LEFT · RESET", font=ui_scale.f_badge, fill=P["text_muted"], anchor="w")
        self.canvas.create_text(c_wk, hy, text="WEEKLY · RESET", font=ui_scale.f_badge, fill=P["text_muted"], anchor="w")
        self.canvas.create_text(c_fresh, hy, text="FRESHNESS · AUTH", font=ui_scale.f_badge, fill=P["text_muted"], anchor="w")
        self.canvas.create_text(c_mini, hy, text="MINITOO", font=ui_scale.f_badge, fill=P["text_muted"], anchor="e")

        ry = body_y + hdr_h
        if not accounts:
            self.canvas.create_text(c_prov, ry + row_h // 2, text="Collecting authorized accounts…", font=ui_scale.f_body, fill=P["text_muted"], anchor="w")
            ry += row_h
        else:
            for idx, acc in enumerate(accounts):
                rkey = f"aicap_row_{idx}"
                if idx > 0:
                    self.canvas.create_line(x1 + 1, ry, x2 - 1, ry, fill=P["border_subtle"])
                if self.hovered_key == rkey:
                    self.canvas.create_rectangle(x1 + 1, ry, x2 - 1, ry + row_h, fill=P["bg_hover"], outline="")

                mid = ry + row_h // 2
                # Provider & Nickname + masked id
                prov_col = P["green_text"] if acc.provider == "CODEX" else (P["accent_soft"] if acc.provider == "GEMINI" else "#F58C3C")
                self.canvas.create_text(c_prov, ry + ui_scale.s(13), text=f"{acc.nickname}", font=ui_scale.f_body_bold, fill=prov_col, anchor="w")
                self.canvas.create_text(c_prov, ry + ui_scale.s(28), text=f"{acc.provider} · {acc.account_identity_masked[:20]}", font=ui_scale.f_meta, fill=P["text_muted"], anchor="w")

                # Active + Plan
                act_tag = "● ACTIVE" if acc.is_active else "○ PROFILE"
                self.canvas.create_text(c_plan, ry + ui_scale.s(13), text=acc.plan[:18], font=ui_scale.f_body, fill=P["text_primary"], anchor="w")
                self.canvas.create_text(c_plan, ry + ui_scale.s(28), text=f"{act_tag}" + (f" ({acc.source_host})" if acc.source_host != "local" else ""), font=ui_scale.f_meta, fill=P["green_text"] if acc.is_active else P["text_muted"], anchor="w")

                # 5H remaining + reset
                if acc.five_hour_remaining_pct is not None:
                    p5 = int(round(acc.five_hour_remaining_pct))
                    c5 = P["red_text"] if p5 < 15 else (P["amber_text"] if p5 < 30 else P["green_text"])
                    s5 = f"{p5}% left"
                else:
                    s5, c5 = "N/A", P["text_muted"]
                self.canvas.create_text(c_5h, ry + ui_scale.s(13), text=s5, font=ui_scale.f_mono_body, fill=c5, anchor="w")
                self.canvas.create_text(c_5h, ry + ui_scale.s(28), text=f"Reset {acc.five_hour_reset or '--:--'}", font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w")

                # Weekly remaining + reset
                if acc.weekly_remaining_pct is not None:
                    pw = int(round(acc.weekly_remaining_pct))
                    cw = P["red_text"] if pw < 15 else (P["amber_text"] if pw < 30 else P["accent_soft"])
                    sw = f"{pw}% left"
                else:
                    sw, cw = "N/A", P["text_muted"]
                self.canvas.create_text(c_wk, ry + ui_scale.s(13), text=sw, font=ui_scale.f_mono_body, fill=cw, anchor="w")
                self.canvas.create_text(c_wk, ry + ui_scale.s(28), text=f"Reset {acc.weekly_reset or '--:--'}", font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w")

                # Freshness & Auth status
                st_c = P["green_text"] if acc.freshness == "LIVE" else (P["amber_text"] if acc.auth_status in ("AUTH EXPIRED", "ENV OVERRIDE") else P["text_muted"])
                self.canvas.create_text(c_fresh, ry + ui_scale.s(13), text=acc.freshness, font=ui_scale.f_mono_meta, fill=st_c, anchor="w")
                self.canvas.create_text(c_fresh, ry + ui_scale.s(28), text=acc.auth_status[:16], font=ui_scale.f_meta, fill=st_c, anchor="w")

                # MiniToo selection toggle pill
                sel = acc.selected_for_minitoo
                pill_txt = "✓ ON" if sel else "OFF"
                pill_c = P["green_text"] if sel else P["text_muted"]
                self.canvas.create_text(c_mini, mid, text=pill_txt, font=ui_scale.f_mono_meta, fill=pill_c, anchor="e")
                self._register_click(rkey, (x1 + 4, ry, x2 - 4, ry + row_h), lambda k=acc.account_key: self._toggle_minitoo_account(k))
                ry += row_h

        # Footer action bar inside table
        self.canvas.create_line(x1 + 1, ry, x2 - 1, ry, fill=P["border_subtle"])
        by1, by2 = ry + ui_scale.s(6), ry + foot_h - ui_scale.s(6)
        bx = x1 + ui_scale.s(14)

        b1_w = ui_scale.s(138)
        self.canvas.create_rectangle(bx, by1, bx + b1_w, by2, fill=P["accent_btn"], outline=P["accent"])
        self.canvas.create_text(bx + b1_w // 2, (by1 + by2) // 2, text="+ Add / Manage Account", font=ui_scale.f_meta, fill="#FFFFFF")
        self._register_click("aicap_add_acct", (bx, by1, bx + b1_w, by2), self._open_ai_accounts_dialog)

        bx2 = bx + b1_w + ui_scale.s(8)
        b2_w = ui_scale.s(154)
        self.canvas.create_rectangle(bx2, by1, bx2 + b2_w, by2, fill=P["bg_btn"], outline=P["border"])
        self.canvas.create_text(bx2 + b2_w // 2, (by1 + by2) // 2, text="Show AI Capacity on MiniToo", font=ui_scale.f_meta, fill=P["accent_soft"])
        self._register_click("aicap_send_mini", (bx2, by1, bx2 + b2_w, by2), lambda: self._send_page_to_minitoo("ai_capacity"))

        return y1 + panel_h

    # ==========================================================================
    # VIEW 3: DEDICATED MARKETS PAGE
    # ==========================================================================
    def _draw_markets_page_canvas(self, cur_w: int) -> int:
        pad = ui_scale.s(14)
        gap = ui_scale.s(12)
        avail_w = max(ui_scale.s(360), cur_w - 2 * pad)
        y = pad

        y = self._draw_watchlist_panel(pad, y, avail_w, max_rows=5, fixed_tab="crypto")
        y += gap
        y = self._draw_watchlist_panel(pad, y, avail_w, max_rows=10, fixed_tab="stocks")
        y += gap
        y = self._draw_watchlist_panel(pad, y, avail_w, max_rows=5, fixed_tab="signals")
        return y

    # ==========================================================================
    # VIEW 4: DEDICATED SYSTEM PAGE
    # ==========================================================================
    def _draw_system_page_canvas(self, cur_w: int) -> int:
        pad = ui_scale.s(14)
        gap = ui_scale.s(12)
        avail_w = max(ui_scale.s(360), cur_w - 2 * pad)
        y = pad

        two_col = avail_w >= ui_scale.s(640)
        col_w = (avail_w - gap) // 2 if two_col else avail_w
        card_h = ui_scale.s(210)

        # 1. Local Workstation Card
        pc_pd = self.state.get_page("local_pc")
        body_y = self._draw_panel_box(pad, y, pad + col_w, y + card_h, "Local Workstation", "Live" if pc_pd else "Syncing", P["green_text"] if pc_pd else P["text_muted"])
        pc_pm = pc_pd.primary_metric if pc_pd else None
        pc_sm = pc_pd.secondary_metric if pc_pd else None
        pc_em = (pc_pd.extra_metrics[0] if (pc_pd and pc_pd.extra_metrics) else None)

        metrics = [
            (f"GPU ({pc_pd.footer_left if (pc_pd and pc_pd.footer_left) else 'NVIDIA'})", pc_pm.value if pc_pm else "N/A", pc_pm.pct if pc_pm else None, P["accent"]),
            ("Memory (RAM)", pc_sm.value if pc_sm else "N/A", pc_sm.pct if pc_sm else None, P["green"]),
            ("CPU", pc_em.value if pc_em else "N/A", pc_em.pct if pc_em else None, P["green"]),
        ]
        my = body_y + ui_scale.s(18)
        for ml, mv, mpct, mcol in metrics:
            self.canvas.create_text(pad + ui_scale.s(14), my, text=ml[:24], font=ui_scale.f_meta, fill=P["text_secondary"], anchor="w")
            self.canvas.create_text(pad + col_w - ui_scale.s(14), my, text=mv, font=ui_scale.f_secondary_metric, fill=P["text_bright"], anchor="e")
            self._draw_progress_bar(pad + ui_scale.s(14), my + ui_scale.s(12), col_w - ui_scale.s(28), ui_scale.s(6), mpct, mcol)
            my += ui_scale.s(46)
        self._register_click("sys_local_pc", (pad, y, pad + col_w, y + card_h), lambda: self._send_page_to_minitoo("local_pc"))

        # 2. Remote GPU Node Card (Live if configured; Clean Optional Empty State if not)
        rx1 = (pad + col_w + gap) if two_col else pad
        ry1 = y if two_col else (y + card_h + gap)
        rx2 = rx1 + (avail_w - col_w - gap if two_col else avail_w)
        dgx_host = (self.config.dgx_host or "").strip()
        dgx_pd = self.state.get_page("dgx_spark")

        if not dgx_host:
            b_y = self._draw_panel_box(rx1, ry1, rx2, ry1 + card_h, "Remote GPU Node", "Optional", P["text_muted"])
            self.canvas.create_text(
                rx1 + ui_scale.s(14), b_y + ui_scale.s(26),
                text="Not configured", font=ui_scale.f_body_bold, fill=P["text_primary"], anchor="w",
            )
            self.canvas.create_text(
                rx1 + ui_scale.s(14), b_y + ui_scale.s(52),
                text="Connect an optional SSH GPU host (e.g., NVIDIA DGX Spark)\nin Settings to monitor remote GPU load, memory, and temp.",
                font=ui_scale.f_body, fill=P["text_muted"], anchor="nw",
            )
            bx1, by1, bx2, by2 = rx1 + ui_scale.s(14), ry1 + card_h - ui_scale.s(44), rx1 + ui_scale.s(190), ry1 + card_h - ui_scale.s(16)
            self.canvas.create_rectangle(bx1, by1, bx2, by2, fill=P["bg_btn"], outline=P["border"])
            self.canvas.create_text((bx1 + bx2) // 2, (by1 + by2) // 2, text="Configure in Settings →", font=ui_scale.f_meta, fill=P["accent_soft"])
            self._register_click("cfg_remote_gpu", (bx1, by1, bx2, by2), lambda: self._switch_nav("settings"))
        else:
            st_lbl = "Online" if (dgx_pd and not dgx_pd.is_offline) else "Offline"
            st_c = P["green_text"] if st_lbl == "Online" else P["amber_text"]
            b_y = self._draw_panel_box(rx1, ry1, rx2, ry1 + card_h, f"Remote GPU · {dgx_host}", st_lbl, st_c)
            if dgx_pd and not dgx_pd.is_offline:
                d_pm = dgx_pd.primary_metric
                d_sm = dgx_pd.secondary_metric
                self.canvas.create_text(rx1 + ui_scale.s(14), b_y + ui_scale.s(22), text="Remote GPU Load", font=ui_scale.f_meta, fill=P["text_secondary"], anchor="w")
                self.canvas.create_text(rx2 - ui_scale.s(14), b_y + ui_scale.s(22), text=d_pm.value if d_pm else "N/A", font=ui_scale.f_secondary_metric, fill=P["green_text"], anchor="e")
                self._draw_progress_bar(rx1 + ui_scale.s(14), b_y + ui_scale.s(36), (rx2 - rx1) - ui_scale.s(28), ui_scale.s(6), d_pm.pct if d_pm else None, P["green"])
                if d_pm and d_pm.reset:
                    self.canvas.create_text(rx1 + ui_scale.s(14), b_y + ui_scale.s(54), text=d_pm.reset, font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w")
                if d_sm:
                    self.canvas.create_text(rx1 + ui_scale.s(14), b_y + ui_scale.s(86), text="Memory", font=ui_scale.f_meta, fill=P["text_secondary"], anchor="w")
                    self.canvas.create_text(rx2 - ui_scale.s(14), b_y + ui_scale.s(86), text=d_sm.value, font=ui_scale.f_secondary_metric, fill=P["text_primary"], anchor="e")
                    self._draw_progress_bar(rx1 + ui_scale.s(14), b_y + ui_scale.s(100), (rx2 - rx1) - ui_scale.s(28), ui_scale.s(6), d_sm.pct, P["accent"])
            else:
                last_seen = dgx_pd.offline_sub if dgx_pd else "Unreachable"
                self.canvas.create_text(rx1 + ui_scale.s(14), b_y + ui_scale.s(34), text=f"ssh://{dgx_host} offline", font=ui_scale.f_body_bold, fill=P["amber_text"], anchor="w")
                self.canvas.create_text(rx1 + ui_scale.s(14), b_y + ui_scale.s(58), text=f"Last seen: {last_seen}", font=ui_scale.f_mono_meta, fill=P["text_muted"], anchor="w")
            self._register_click("sys_dgx", (rx1, ry1, rx2, ry1 + card_h), lambda: self._send_page_to_minitoo("dgx_spark"))

        y = (ry1 + card_h) + gap

        # 2b. Optional DGX Compute Queue Panel (only shown when remote compute node is configured)
        if dgx_host:
            q_pd = self.state.get_page("dgx_queue")
            q_st = q_pd.dgx_queue_data if q_pd else None
            q_h = ui_scale.s(126)
            q_badge = ("Online" if (q_st and q_st.online) else "Offline") if q_pd else "Syncing…"
            q_bc = P["green_text"] if q_badge == "Online" else P["amber_text"]
            qb_y = self._draw_panel_box(pad, y, pad + avail_w, y + q_h, f"DGX Compute Queue · {dgx_host}", q_badge, q_bc)
            if q_st and q_st.online:
                g_txt = f"{int(round(q_st.gpu_util_pct))}%" if q_st.gpu_util_pct is not None else "N/A"
                t_txt = f"{q_st.gpu_temp_c}°C" if q_st.gpu_temp_c is not None else "N/A"
                m_txt = f"{int(round(q_st.mem_util_pct))}% MEM" if q_st.mem_util_pct is not None else "MEM N/A"
                run_txt = q_st.running_job_label or "IDLE"
                prog_txt = f"{int(round(q_st.running_job_progress_pct))}%" if q_st.running_job_progress_pct is not None else ("ACTIVE" if q_st.running_job_label else "—")
                q_txt = f"{q_st.queued_count} {'job' if q_st.queued_count == 1 else 'jobs'}"
                nxt_txt = q_st.next_queued_label or "None"

                self.canvas.create_text(pad + ui_scale.s(14), qb_y + ui_scale.s(20), text=f"GPU {g_txt} · {t_txt} · {m_txt}", font=ui_scale.f_secondary_metric, fill=P["green_text"], anchor="w")
                self.canvas.create_text(pad + avail_w - ui_scale.s(14), qb_y + ui_scale.s(20), text=f"Queue: {q_txt} · Next: {nxt_txt[:22]}", font=ui_scale.f_mono_body, fill=P["amber_text"] if q_st.queued_count > 0 else P["text_secondary"], anchor="e")

                self.canvas.create_text(pad + ui_scale.s(14), qb_y + ui_scale.s(50), text=f"Running: {run_txt}", font=ui_scale.f_body_bold, fill=P["text_primary"], anchor="w")
                self.canvas.create_text(pad + avail_w - ui_scale.s(14), qb_y + ui_scale.s(50), text=prog_txt, font=ui_scale.f_mono_body, fill=P["green_text"] if q_st.running_job_label else P["text_muted"], anchor="e")
                self._draw_progress_bar(pad + ui_scale.s(14), qb_y + ui_scale.s(68), avail_w - ui_scale.s(28), ui_scale.s(6), q_st.running_job_progress_pct if q_st.running_job_progress_pct is not None else (0.0 if not q_st.running_job_label else None), P["green"])
            else:
                self.canvas.create_text(pad + ui_scale.s(14), qb_y + ui_scale.s(36), text=f"Waiting for dgx-queue telemetry from ssh://{dgx_host}…", font=ui_scale.f_body, fill=P["text_muted"], anchor="w")
            self._register_click("sys_dgx_queue", (pad, y, pad + avail_w, y + q_h), lambda: self._send_page_to_minitoo("dgx_queue"))
            y += q_h + gap

        # 3. Services & Git Workspace Bottom Row
        srv_pd = self.state.get_page("services")
        cod_pd = self.state.get_page("coding")
        srv_items = (srv_pd.items_list or []) if srv_pd else []
        srv_h = max(ui_scale.s(156), ui_scale.s(34) + max(1, len(srv_items)) * ui_scale.s(30))

        b_srv = self._draw_panel_box(pad, y, pad + col_w, y + srv_h, "Local Services Health", srv_pd.badge if srv_pd else "—", P["text_secondary"])
        sy = b_srv
        for idx, it in enumerate(srv_items):
            if idx > 0:
                self.canvas.create_line(pad + 1, sy, pad + col_w - 1, sy, fill=P["border_subtle"])
            on = it.get("online", False)
            self.canvas.create_oval(pad + ui_scale.s(14), sy + ui_scale.s(12), pad + ui_scale.s(20), sy + ui_scale.s(18), fill=P["green"] if on else P["text_dim"], outline="")
            self.canvas.create_text(pad + ui_scale.s(28), sy + ui_scale.s(15), text=it.get("name", "Service"), font=ui_scale.f_body, fill=P["text_primary"], anchor="w")
            self.canvas.create_text(pad + col_w - ui_scale.s(14), sy + ui_scale.s(15), text="Online" if on else "Off", font=ui_scale.f_mono_meta, fill=P["green_text"] if on else P["text_muted"], anchor="e")
            sy += ui_scale.s(30)
        self._register_click("sys_services", (pad, y, pad + col_w, y + srv_h), lambda: self._send_page_to_minitoo("services"))

        cx1 = (pad + col_w + gap) if two_col else pad
        cy1 = y if two_col else (y + srv_h + gap)
        cx2 = cx1 + (avail_w - col_w - gap if two_col else avail_w)
        b_cod = self._draw_panel_box(cx1, cy1, cx2, cy1 + srv_h, "Active Git Workspace", cod_pd.badge if cod_pd else "—", P["green_text"] if (cod_pd and cod_pd.badge == "CLEAN") else P["amber_text"])
        repo_v = cod_pd.primary_metric.value if (cod_pd and cod_pd.primary_metric) else "—"
        branch_v = cod_pd.secondary_metric.value if (cod_pd and cod_pd.secondary_metric) else "—"
        state_v = cod_pd.secondary_metric.reset if (cod_pd and cod_pd.secondary_metric and cod_pd.secondary_metric.reset) else "—"
        model_v = cod_pd.extra_metrics[0].value if (cod_pd and cod_pd.extra_metrics) else "N/A"
        cy = b_cod + ui_scale.s(18)
        for k, v in (("Repository", repo_v), ("Branch", branch_v), ("Working tree", state_v), ("Active model", model_v)):
            self.canvas.create_text(cx1 + ui_scale.s(14), cy, text=k, font=ui_scale.f_meta, fill=P["text_muted"], anchor="w")
            self.canvas.create_text(cx2 - ui_scale.s(14), cy, text=str(v)[:24], font=ui_scale.f_mono_body, fill=P["text_primary"], anchor="e")
            cy += ui_scale.s(26)
        self._register_click("sys_coding", (cx1, cy1, cx2, cy1 + srv_h), lambda: self._send_page_to_minitoo("coding"))

        return cy1 + srv_h

    # ==========================================================================
    # VIEW 5: CREATOR STUDIO LAUNCHER & DISTRACTION-FREE CAPTURE VIEW
    # ==========================================================================
    def _draw_creator_studio_canvas(self, cur_w: int) -> int:
        pad = ui_scale.s(14)
        avail_w = max(ui_scale.s(360), cur_w - 2 * pad)
        y = pad
        h = ui_scale.s(180)
        b_y = self._draw_panel_box(pad, y, pad + avail_w, y + h, "Creator Capture Studio", "OBS / YouTube Shorts / X")

        self.canvas.create_text(
            pad + ui_scale.s(14), b_y + ui_scale.s(24),
            text="Launch distraction-free 16:9 widescreen or 9:16 vertical layouts stripped of sidebar chrome.\nPress Esc anytime to return to the workspace.",
            font=ui_scale.f_body, fill=P["text_secondary"], anchor="nw",
        )

        bx = pad + ui_scale.s(14)
        by1, by2 = b_y + ui_scale.s(82), b_y + ui_scale.s(114)
        for key, lbl, aspect, primary in (
            ("launch_16_9", "Launch 16:9 Widescreen", "16:9", True),
            ("launch_9_16", "Launch 9:16 Vertical Shorts", "9:16", False),
        ):
            bw = ui_scale.s(190)
            fill = P["accent_btn"] if primary else P["bg_btn"]
            out = P["accent"] if primary else P["border"]
            fg = "#FFFFFF" if primary else P["text_primary"]
            self.canvas.create_rectangle(bx, by1, bx + bw, by2, fill=fill, outline=out)
            self.canvas.create_text(bx + bw // 2, (by1 + by2) // 2, text=lbl, font=ui_scale.f_btn_bold if primary else ui_scale.f_btn, fill=fg)
            self._register_click(key, (bx, by1, bx + bw, by2), lambda a=aspect: self._enter_creator_with_aspect(a))
            bx += bw + ui_scale.s(10)

        return y + h

    def _enter_creator_with_aspect(self, aspect: str):
        self.creator_aspect = aspect
        self.config.creator_aspect = aspect
        self.creator_mode = True
        self.config.creator_mode = True
        self.config.save()
        self._layout_shell_columns()
        self._render_gui(force=True)

    def _draw_creator_capture_canvas(self, cur_w: int) -> int:
        if self.creator_aspect == "9:16":
            col_w = min(ui_scale.s(480), cur_w - ui_scale.s(28))
            x1 = max(ui_scale.s(14), (cur_w - col_w) // 2)
            y = ui_scale.s(14)
            preset = self.config.active_preset
            if preset == PRESET_AI:
                y = self._draw_ai_summary_panel(x1, y, col_w)
            elif preset == PRESET_STOCKS:
                y = self._draw_watchlist_panel(x1, y, col_w, max_rows=6, fixed_tab="stocks")
            elif preset == PRESET_SIGNALS:
                y = self._draw_watchlist_panel(x1, y, col_w, max_rows=4, fixed_tab="signals")
            elif preset == PRESET_SYSTEM:
                y = self._draw_workstation_summary_panel(x1, y, col_w)
            else:
                y = self._draw_kpi_ribbon(x1, y, col_w, ui_scale.s(10))
                y += ui_scale.s(10)
                y = self._draw_watchlist_panel(x1, y, col_w, max_rows=5, fixed_tab="crypto")
            return y
        return self._draw_overview_canvas(cur_w)


def main():
    if "--minimized" in sys.argv:
        return
    setup_logging()
    from lifecycle import initialize, release, focus_existing_instance, show_error_dialog

    app = None
    try:
        if not initialize():
            if focus_existing_instance("AI Desk Dashboard", timeout=0.6):
                _log_startup("Single-instance check: brought existing AI Desk Dashboard window to front.")
                return
            _log_startup("Single-instance lock held by another process with no visible window.")
            show_error_dialog(
                "AI Desk Dashboard — Already Running",
                "Another instance of AI Desk Dashboard is already running in the background "
                "and holds the application lock, but no visible window was found.\n\n"
                "Open Task Manager, end any existing 'AI Desk Dashboard.exe' process, and launch again.\n\n"
                f"Startup log:\n{get_log_path()}",
            )
            return

        _log_startup("Single-instance lock acquired; creating Tkinter window.")
        root = tk.Tk()
        app = DesktopDashboardApp(root)
        _log_startup("Window initialized cleanly; entering mainloop.")
        root.mainloop()
        _log_startup("Mainloop exited cleanly.")
    except SystemExit:
        raise
    except Exception as exc:
        import traceback
        log_file = get_log_path()
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                f.write(f"[{ts}] FATAL STARTUP/RUNTIME ERROR:\n")
                traceback.print_exc(file=f)
        except Exception:
            pass
        release()
        show_error_dialog(
            "AI Desk Dashboard — Startup Error",
            f"AI Desk Dashboard encountered an error and could not open:\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            f"Full error details were written to:\n{log_file}",
        )
        sys.exit(1)
    finally:
        if app is not None and not app._closing:
            app._on_close()
        release()


if __name__ == "__main__":
    main()
