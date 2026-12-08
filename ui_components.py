#!/usr/bin/env python3
"""
UI Components for AI Desk Dashboard:
1. FirstRunDialog - Initial setup & system service detection screen.
2. ClaudeAccountsDialog - Multi-account inspector & diagnostic modal.
3. SettingsDialog - Lightweight modal for section ordering, card ordering,
   presets, Claude profiles, port selection, rotation interval, and auto-cycle.
Styled strictly in the dark retro/pixel dashboard aesthetic.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Optional, Dict, List, Any

from config import (
    DashboardConfig,
    ALL_PAGE_IDS,
    PAGE_LABELS,
    ALL_SECTIONS,
    SECTION_TITLES,
    DEFAULT_SECTION_CARDS,
    ALL_PRESETS,
    PRESET_ALL,
    PRESET_AI,
    PRESET_CRYPTO,
    PRESET_STOCKS,
    PRESET_MARKETS,
    PRESET_SYSTEM,
)
from detector import detect_minitoo_port, get_all_com_ports, detect_minitoo_connection_state, open_windows_bluetooth_settings
from subproc import check_output_hidden, run_hidden

from ui_scale import ui_scale, UI_SCALE_OPTIONS, PALETTE, UI_FONT_SANS, UI_FONT_MONO
import claude_usage

# Option B Design System (Dark Graphite + Single Ice Blue Accent)
C_BG = PALETTE["bg_base"]
C_PANEL_BG = PALETTE["bg_panel"]
C_PANEL_HDR = PALETTE["bg_panel_hdr"]
C_BORDER = PALETTE["border"]
C_HOVER = PALETTE["border_hover"]
C_CYAN = PALETTE["accent"]
C_ACCENT_SOFT = PALETTE["accent_soft"]
C_ACCENT_BTN = PALETTE["accent_btn"]
C_GREEN = PALETTE["green_text"]
C_AMBER = PALETTE["amber_text"]
C_RED = PALETTE["red_text"]
C_CORAL = PALETTE["accent_soft"]
C_GOLD = PALETTE["text_primary"]
C_PURPLE = PALETTE["accent_soft"]
C_TEXT_WHITE = PALETTE["text_primary"]
C_TEXT_MUTED = PALETTE["text_secondary"]
C_TEXT_DIM = PALETTE["text_muted"]


# ==============================================================================
# 1. FIRST-RUN DEVICE SETUP WIZARD (MILESTONE 15)
# ==============================================================================
class FirstRunDialog(tk.Toplevel):
    """
    First-run device onboarding wizard (Milestone 15).
    Guides new users through selecting and connecting a supported physical display
    (MiniToo Bluetooth Classic / SPP, Ditoo Bluetooth LE, Dual, or Desktop-Only).
    Truthful Bluetooth behavior: explicitly prompts for Windows pairing when required
    and never hangs startup when hardware is absent.
    """

    def __init__(
        self,
        parent: tk.Tk,
        config: DashboardConfig,
        on_open_dashboard: Callable[[], None],
        minitoo_controller: Optional[Any] = None,
    ):
        super().__init__(parent)
        self.config = config
        self.on_open_dashboard = on_open_dashboard
        self.minitoo_controller = minitoo_controller
        self._alive = True

        self.title("AI Desk Dashboard — First-Run Setup")
        self.geometry("500x580")
        self.resizable(False, False)
        self.configure(bg=C_BG)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        self.update_idletasks()
        px = parent.winfo_x() + (parent.winfo_width() - 500) // 2
        py = parent.winfo_y() + (parent.winfo_height() - 580) // 2
        self.geometry(f"+{max(40, px)}+{max(30, py)}")

        self.container = tk.Frame(self, bg=C_BG)
        self.container.pack(fill="both", expand=True)

        self._show_screen_1()

    def _on_cancel(self):
        self._alive = False
        self.destroy()

    def _probe_minitoo_safe(self):
        if self.minitoo_controller is not None and hasattr(self.minitoo_controller, "probe_for_setup"):
            return self.minitoo_controller.probe_for_setup()
        return detect_minitoo_connection_state(self.config.minitoo_port)

    def _clear_container(self):
        for w in self.container.winfo_children():
            w.destroy()

    def _show_screen_1(self):
        """Screen 1: Choose Your Display."""
        self._clear_container()

        h_frame = tk.Frame(self.container, bg=C_BG)
        h_frame.pack(fill="x", padx=24, pady=(24, 12))

        tk.Label(
            h_frame,
            text="AI Desk Dashboard",
            font=(UI_FONT_SANS, 14, "bold"),
            fg=C_TEXT_WHITE,
            bg=C_BG,
        ).pack(anchor="w")

        tk.Label(
            h_frame,
            text="Choose how you want to run your dashboard",
            font=(UI_FONT_SANS, 9),
            fg=C_TEXT_MUTED,
            bg=C_BG,
        ).pack(anchor="w", pady=(3, 0))

        content = tk.Frame(self.container, bg=C_BG)
        content.pack(fill="both", expand=True, padx=24, pady=8)

        # 1. MiniToo Card
        self._create_display_option_card(
            content,
            title="MiniToo",
            subtitle="Bluetooth Classic / SPP (160x128 16-bit color LCD)",
            detail="Divoom MiniToo with hardware rotary knob & live AI quotas",
            color=C_CYAN,
            action=lambda: self._select_minitoo_flow(),
        )

        # 2. Ditoo Card
        self._create_display_option_card(
            content,
            title="Ditoo",
            subtitle="Bluetooth LE (16x16 Pixel Matrix)",
            detail="Divoom Ditoo / Ditoo-Pro retro pixel speaker display",
            color=C_PURPLE,
            action=lambda: self._select_ditoo_flow(),
        )

        # 3. Desktop Only Card
        self._create_display_option_card(
            content,
            title="No physical display",
            subtitle="Desktop dashboard only (Monitor Command Center)",
            detail="Full high-DPI desktop experience with no hardware required",
            color=C_GREEN,
            action=lambda: self._select_desktop_only(),
        )

        # 4. Auto Detect Card
        self._create_display_option_card(
            content,
            title="Detect automatically",
            subtitle="Scan for paired MiniToo and BLE Ditoo displays",
            detail="Automatically discovers available hardware and configures mode",
            color=C_AMBER,
            action=lambda: self._select_auto_detect(),
        )

    def _create_display_option_card(self, parent: tk.Widget, title: str, subtitle: str, detail: str, color: str, action: Callable[[], None]):
        card = tk.Frame(parent, bg=C_PANEL_BG, highlightbackground=C_BORDER, highlightthickness=1, cursor="hand2")
        card.pack(fill="x", pady=6)

        def on_enter(e):
            card.config(highlightbackground=color, bg="#131B2A")
        def on_leave(e):
            card.config(highlightbackground=C_BORDER, bg=C_PANEL_BG)

        card.bind("<Enter>", on_enter)
        card.bind("<Leave>", on_leave)
        card.bind("<Button-1>", lambda e: action())

        inner = tk.Frame(card, bg=C_PANEL_BG)
        inner.pack(fill="x", padx=16, pady=10)
        inner.bind("<Button-1>", lambda e: action())
        inner.bind("<Enter>", on_enter)
        inner.bind("<Leave>", on_leave)

        top_row = tk.Frame(inner, bg=C_PANEL_BG)
        top_row.pack(fill="x")
        top_row.bind("<Button-1>", lambda e: action())

        lbl_t = tk.Label(top_row, text=title, font=(UI_FONT_SANS, 11, "bold"), fg=C_TEXT_WHITE, bg=C_PANEL_BG)
        lbl_t.pack(side="left")
        lbl_t.bind("<Button-1>", lambda e: action())

        lbl_sub = tk.Label(inner, text=subtitle, font=(UI_FONT_SANS, 9), fg=C_ACCENT_SOFT, bg=C_PANEL_BG, anchor="w")
        lbl_sub.pack(fill="x", pady=(2, 0))
        lbl_sub.bind("<Button-1>", lambda e: action())

        lbl_det = tk.Label(inner, text=detail, font=(UI_FONT_SANS, 8), fg=C_TEXT_DIM, bg=C_PANEL_BG, anchor="w")
        lbl_det.pack(fill="x", pady=(2, 0))
        lbl_det.bind("<Button-1>", lambda e: action())

    def _select_minitoo_flow(self):
        """Screen 2: MiniToo Pairing & Connection Details."""
        self._clear_container()

        h_frame = tk.Frame(self.container, bg=C_BG)
        h_frame.pack(fill="x", padx=24, pady=(20, 10))

        tk.Label(h_frame, text="CONNECT MINITOO", font=("Consolas", 14, "bold"), fg=C_CYAN, bg=C_BG).pack(anchor="w")
        tk.Label(h_frame, text="Bluetooth Classic / SPP Serial Protocol", font=("Consolas", 9), fg=C_TEXT_DIM, bg=C_BG).pack(anchor="w", pady=(2, 0))

        panel = tk.Frame(self.container, bg=C_PANEL_BG, highlightbackground=C_BORDER, highlightthickness=1)
        panel.pack(fill="both", expand=True, padx=24, pady=10)

        lbl_probing = tk.Label(panel, text="SCANNING SERIAL PORTS...", font=("Consolas", 10, "bold"), fg=C_AMBER, bg=C_PANEL_BG)
        lbl_probing.pack(padx=16, pady=(16, 8), anchor="w")

        info_box = tk.Label(panel, text="", font=("Consolas", 9), fg=C_TEXT_WHITE, bg=C_PANEL_BG, justify="left", wraplength=440)
        info_box.pack(padx=16, pady=4, fill="x")

        btn_box = tk.Frame(self.container, bg=C_BG)
        btn_box.pack(fill="x", padx=24, pady=(10, 20))

        def run_probe():
            lbl_probing.config(text="Scanning serial ports...", fg=C_AMBER)
            info_box.config(text="Checking Windows Bluetooth radio and outgoing MiniToo SPP ports...")
            for w in btn_box.winfo_children():
                w.destroy()

            def worker():
                conn_state, port = self._probe_minitoo_safe()
                if self._alive:
                    try:
                        self.after(0, lambda: render_result(conn_state, port))
                    except tk.TclError:
                        pass

            threading.Thread(target=worker, daemon=True, name="FirstRunMiniTooProbe").start()

        def render_result(conn_state, port):
            if not self._alive or not btn_box.winfo_exists():
                return
            for w in btn_box.winfo_children():
                w.destroy()

            if conn_state == "FOUND" and port:
                lbl_probing.config(text=f"● MiniToo verified on {port}", fg=C_GREEN)
                info_box.config(
                    text=f"Detected Divoom MiniToo SPP endpoint ({port}).\n"
                         f"Paired in Windows and ready for live dashboard streaming."
                )
                self.config.target_device = "minitoo"
                self.config.minitoo_port = port
                self.config.last_successful_device = "minitoo"

                btn_conn = tk.Button(
                    btn_box,
                    text="Connect & Open Dashboard",
                    font=(UI_FONT_SANS, 10, "bold"),
                    bg=C_ACCENT_BTN,
                    fg="#FFFFFF",
                    activebackground=PALETTE["accent_btn_hover"],
                    activeforeground="#FFFFFF",
                    bd=0,
                    relief="flat",
                    cursor="hand2",
                    padx=14,
                    pady=8,
                    command=self._finish,
                )
                btn_conn.pack(fill="x", pady=4)

                btn_rescan = tk.Button(
                    btn_box,
                    text="Rescan",
                    font=(UI_FONT_SANS, 9),
                    bg=PALETTE["bg_btn"],
                    fg=C_TEXT_WHITE,
                    bd=1,
                    relief="solid",
                    cursor="hand2",
                    command=run_probe,
                )
                btn_rescan.pack(fill="x", pady=2)

            else:
                lbl_probing.config(text="○ Bluetooth Classic pairing required", fg=C_AMBER)
                info_box.config(
                    text="Pair MiniToo as Bluetooth Classic in Windows first.\n\n"
                         "1. Open Windows Bluetooth Settings.\n"
                         "2. Click Add device → Bluetooth.\n"
                         "3. Pair 'Divoom MiniToo-Audio' (not just MiniToo-App).\n"
                         "4. Click Rescan below."
                )

                btn_win = tk.Button(
                    btn_box,
                    text="Open Windows Bluetooth Settings",
                    font=(UI_FONT_SANS, 10, "bold"),
                    bg=C_ACCENT_BTN,
                    fg="#FFFFFF",
                    activebackground=PALETTE["accent_btn_hover"],
                    activeforeground="#FFFFFF",
                    bd=0,
                    relief="flat",
                    cursor="hand2",
                    padx=14,
                    pady=8,
                    command=open_windows_bluetooth_settings,
                )
                btn_win.pack(fill="x", pady=4)

                btn_rescan = tk.Button(
                    btn_box,
                    text="Rescan",
                    font=(UI_FONT_SANS, 9, "bold"),
                    bg=PALETTE["bg_btn"],
                    fg=C_ACCENT_SOFT,
                    bd=1,
                    relief="solid",
                    cursor="hand2",
                    command=run_probe,
                )
                btn_rescan.pack(fill="x", pady=2)

                btn_desktop = tk.Button(
                    btn_box,
                    text="Continue in Desktop-Only Mode",
                    font=(UI_FONT_SANS, 9),
                    bg=C_PANEL_BG,
                    fg=C_TEXT_MUTED,
                    bd=1,
                    relief="solid",
                    cursor="hand2",
                    command=self._select_desktop_only,
                )
                btn_desktop.pack(fill="x", pady=2)

            btn_back = tk.Button(
                btn_box,
                text="← Back to Display Options",
                font=(UI_FONT_SANS, 9),
                bg=C_BG,
                fg=C_TEXT_DIM,
                bd=0,
                cursor="hand2",
                command=self._show_screen_1,
            )
            btn_back.pack(pady=4)

        self.after(100, run_probe)

    def _select_ditoo_flow(self):
        """Screen 2: Ditoo BLE Connection Details."""
        self._clear_container()

        h_frame = tk.Frame(self.container, bg=C_BG)
        h_frame.pack(fill="x", padx=24, pady=(20, 10))

        tk.Label(h_frame, text="CONNECT DITOO", font=("Consolas", 14, "bold"), fg=C_PURPLE, bg=C_BG).pack(anchor="w")
        tk.Label(h_frame, text="Bluetooth Low Energy (BLE) 16x16 Pixel Matrix", font=("Consolas", 9), fg=C_TEXT_DIM, bg=C_BG).pack(anchor="w", pady=(2, 0))

        panel = tk.Frame(self.container, bg=C_PANEL_BG, highlightbackground=C_BORDER, highlightthickness=1)
        panel.pack(fill="both", expand=True, padx=24, pady=10)

        tk.Label(
            panel,
            text="DITOO BLUETOOTH LE DISCOVERY",
            font=("Consolas", 10, "bold"),
            fg=C_PURPLE,
            bg=C_PANEL_BG,
        ).pack(padx=16, pady=(16, 8), anchor="w")

        info_text = (
            f"Configured Ditoo MAC Address: {self.config.ditoo_mac}\n\n"
            "Ditoo connects directly using Windows Bluetooth LE GATT protocol. "
            "No virtual serial COM port is required.\n\n"
            "• Ensure Ditoo is powered ON.\n"
            "• Ensure Bluetooth is enabled in Windows.\n"
            "• AI Desk Dashboard will automatically pair and rotate 16x16 Crypto & Stocks."
        )
        tk.Label(panel, text=info_text, font=("Consolas", 9), fg=C_TEXT_WHITE, bg=C_PANEL_BG, justify="left", wraplength=440).pack(padx=16, pady=4, fill="x")

        btn_box = tk.Frame(self.container, bg=C_BG)
        btn_box.pack(fill="x", padx=24, pady=(10, 20))

        def connect_ditoo():
            self.config.target_device = "ditoo"
            self.config.last_successful_device = "ditoo"
            self._finish()

        tk.Button(
            btn_box,
            text="[ CONNECT & OPEN DASHBOARD ]",
            font=("Consolas", 10, "bold"),
            bg="#221333",
            fg=C_PURPLE,
            activebackground="#3B2058",
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=14,
            pady=8,
            command=connect_ditoo,
        ).pack(fill="x", pady=4)

        tk.Button(
            btn_box,
            text="[ OPEN WINDOWS BLUETOOTH SETTINGS ]",
            font=("Consolas", 9),
            bg="#111622",
            fg=C_AMBER,
            bd=1,
            relief="solid",
            cursor="hand2",
            command=open_windows_bluetooth_settings,
        ).pack(fill="x", pady=2)

        tk.Button(
            btn_box,
            text="[ CONTINUE IN DESKTOP-ONLY MODE ]",
            font=("Consolas", 9),
            bg="#111622",
            fg=C_TEXT_MUTED,
            bd=1,
            relief="solid",
            cursor="hand2",
            command=self._select_desktop_only,
        ).pack(fill="x", pady=2)

        tk.Button(
            btn_box,
            text="← Back to Display Options",
            font=("Consolas", 9),
            bg=C_BG,
            fg=C_TEXT_DIM,
            bd=0,
            cursor="hand2",
            command=self._show_screen_1,
        ).pack(pady=4)

    def _select_auto_detect(self):
        """Screen 2: Automatic Discovery Flow."""
        self._clear_container()

        h_frame = tk.Frame(self.container, bg=C_BG)
        h_frame.pack(fill="x", padx=24, pady=(20, 10))

        tk.Label(h_frame, text="AUTOMATIC HARDWARE DISCOVERY", font=("Consolas", 14, "bold"), fg=C_AMBER, bg=C_BG).pack(anchor="w")
        tk.Label(h_frame, text="Scanning for connected desk displays...", font=("Consolas", 9), fg=C_TEXT_DIM, bg=C_BG).pack(anchor="w", pady=(2, 0))

        panel = tk.Frame(self.container, bg=C_PANEL_BG, highlightbackground=C_BORDER, highlightthickness=1)
        panel.pack(fill="both", expand=True, padx=24, pady=10)

        lbl_res = tk.Label(panel, text="SCANNING...", font=("Consolas", 10, "bold"), fg=C_AMBER, bg=C_PANEL_BG)
        lbl_res.pack(padx=16, pady=(16, 8), anchor="w")

        info_box = tk.Label(panel, text="Probing SPP COM ports and Bluetooth peripherals...", font=("Consolas", 9), fg=C_TEXT_WHITE, bg=C_PANEL_BG, justify="left", wraplength=440)
        info_box.pack(padx=16, pady=4, fill="x")

        btn_box = tk.Frame(self.container, bg=C_BG)
        btn_box.pack(fill="x", padx=24, pady=(10, 20))

        def run_auto():
            def worker():
                conn_state, port = self._probe_minitoo_safe()
                if self._alive:
                    try:
                        self.after(0, lambda: render_auto(conn_state, port))
                    except tk.TclError:
                        pass

            threading.Thread(target=worker, daemon=True, name="FirstRunAutoProbe").start()

        def render_auto(conn_state, port):
            if not self._alive or not btn_box.winfo_exists():
                return
            minitoo_found = (conn_state == "FOUND" and port)

            for w in btn_box.winfo_children():
                w.destroy()

            if minitoo_found:
                lbl_res.config(text=f"● Found MiniToo ({port})", fg=C_GREEN)
                info_box.config(
                    text=f"Found paired Divoom MiniToo on {port}.\n"
                         f"Dashboard will connect to MiniToo and stream live telemetry."
                )
                self.config.target_device = "minitoo"
                self.config.minitoo_port = port
                self.config.last_successful_device = "minitoo"
            else:
                lbl_res.config(text="○ No physical display detected", fg=C_AMBER)
                info_box.config(
                    text="No MiniToo or Ditoo display is currently paired to Windows.\n\n"
                         "AI Desk Dashboard will start in Desktop-Only mode.\n"
                         "You can connect hardware anytime from the top bar."
                )
                self.config.target_device = "desktop"

            tk.Button(
                btn_box,
                text="Open Dashboard",
                font=(UI_FONT_SANS, 10, "bold"),
                bg=C_ACCENT_BTN,
                fg="#FFFFFF",
                activebackground=PALETTE["accent_btn_hover"],
                activeforeground="#FFFFFF",
                bd=0,
                relief="flat",
                cursor="hand2",
                padx=14,
                pady=8,
                command=self._finish,
            ).pack(fill="x", pady=4)

            if not minitoo_found:
                tk.Button(
                    btn_box,
                    text="Open Windows Bluetooth Settings",
                    font=(UI_FONT_SANS, 9),
                    bg=PALETTE["bg_btn"],
                    fg=C_TEXT_WHITE,
                    bd=1,
                    relief="solid",
                    cursor="hand2",
                    command=open_windows_bluetooth_settings,
                ).pack(fill="x", pady=2)

            tk.Button(
                btn_box,
                text="← Back to Display Options",
                font=(UI_FONT_SANS, 9),
                bg=C_BG,
                fg=C_TEXT_DIM,
                bd=0,
                cursor="hand2",
                command=self._show_screen_1,
            ).pack(pady=4)

        self.after(100, run_auto)

    def _select_desktop_only(self):
        """Configure desktop-only mode immediately."""
        self.config.target_device = "desktop"
        self._finish()

    def _finish(self):
        self.config.first_run_completed = True
        self.config.save()
        self.destroy()
        if self.on_open_dashboard:
            self.on_open_dashboard()


# ==============================================================================
# 1B. COMPACT DEVICE STATUS & HARDWARE PANEL (MILESTONE 15)
# ==============================================================================
class DevicePanelDialog(tk.Toplevel):
    """
    Compact Device Status and Management panel.
    Opened by clicking the Device Status Pill in the navigation header.
    Shows Device, Transport, Status (CONNECTED, CONNECTING, RECONNECTING,
    PAIRING REQUIRED, BLUETOOTH OFF, PORT BUSY, NOT FOUND, OFFLINE),
    Last Seen, RSSI, prominent Fix Connection recovery workflow, and actions:
    Reconnect, Forget Device, Diagnostics, Bluetooth Settings.
    """

    def __init__(
        self,
        parent: tk.Tk,
        state: Any,
        config: DashboardConfig,
        minitoo_controller: Any,
        ditoo_controller: Any,
        on_update: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.state = state
        self.config = config
        self.minitoo = minitoo_controller
        self.ditoo = ditoo_controller
        self.on_update = on_update
        self._alive = True
        self._fixing = False
        self._row_labels: Dict[str, tk.Label] = {}

        self.title("Device Status & Hardware")
        self.resizable(False, True)
        self.configure(bg=C_BG)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._refresh_status_rows()
        self._fit_window(parent)
        self._schedule_refresh()

    def _fit_window(self, parent: tk.Tk):
        self.update_idletasks()
        w = max(470, self.winfo_reqwidth())
        h = max(480, min(self.winfo_reqheight() + 8, max(540, parent.winfo_screenheight() - 80)))
        px = parent.winfo_x() + (parent.winfo_width() - w) // 2
        py = parent.winfo_y() + (parent.winfo_height() - h) // 2
        self.geometry(f"{w}x{h}+{max(40, px)}+{max(30, py)}")

    def _on_close(self):
        self._alive = False
        self.destroy()

    def _build_ui(self):
        h_frame = tk.Frame(self, bg=C_BG)
        h_frame.pack(fill="x", padx=20, pady=(16, 8))

        tk.Label(
            h_frame,
            text="Device Status & Hardware",
            font=(UI_FONT_SANS, 12, "bold"),
            fg=C_TEXT_WHITE,
            bg=C_BG,
        ).pack(anchor="w")

        tk.Label(
            h_frame,
            text="Real-time link diagnostics and one-click Bluetooth recovery",
            font=(UI_FONT_SANS, 8),
            fg=C_TEXT_DIM,
            bg=C_BG,
        ).pack(anchor="w", pady=(2, 0))

        # Status Table Panel
        tbl = tk.Frame(self, bg=C_PANEL_BG, highlightbackground=C_BORDER, highlightthickness=1)
        tbl.pack(fill="x", padx=20, pady=6)

        row_defs = ["Device", "Transport", "Status", "Last Seen", "Signal / RSSI"]
        for idx, label in enumerate(row_defs):
            rf = tk.Frame(tbl, bg=C_PANEL_BG)
            rf.pack(fill="x", padx=16, pady=7)

            tk.Label(
                rf,
                text=label,
                font=("Consolas", 9, "bold"),
                fg=C_TEXT_DIM,
                bg=C_PANEL_BG,
                width=14,
                anchor="w",
            ).pack(side="left")

            val_lbl = tk.Label(
                rf,
                text="...",
                font=("Consolas", 9, "bold"),
                fg=C_TEXT_WHITE,
                bg=C_PANEL_BG,
                anchor="e",
            )
            val_lbl.pack(side="right")
            self._row_labels[label] = val_lbl

            if idx < len(row_defs) - 1:
                tk.Frame(tbl, bg=C_BORDER, height=1).pack(fill="x", padx=12)

        # Inline Recovery Status / Guidance Banner
        self.recovery_frame = tk.Frame(
            self,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
        )
        self.recovery_frame.pack(fill="x", padx=20, pady=(4, 6))

        self.lbl_recovery_title = tk.Label(
            self.recovery_frame,
            text="Click Fix connection to check Bluetooth, rediscover MiniToo, and restore display.",
            font=(UI_FONT_SANS, 9, "bold"),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
            justify="left",
            anchor="w",
            wraplength=415,
        )
        self.lbl_recovery_title.pack(fill="x", padx=12, pady=(8, 4))

        self.lbl_recovery_detail = tk.Label(
            self.recovery_frame,
            text="",
            font=(UI_FONT_SANS, 8),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
            justify="left",
            anchor="w",
            wraplength=415,
        )
        self.lbl_recovery_detail.pack(fill="x", padx=12, pady=(0, 8))

        # Action Buttons
        btn_box = tk.Frame(self, bg=C_BG)
        btn_box.pack(fill="x", padx=20, pady=(4, 16))

        target = getattr(self.config, "target_device", "auto")
        if target in ("minitoo", "auto", "dual") and self.minitoo is not None:
            self.btn_fix = tk.Button(
                btn_box,
                text="Fix connection",
                font=(UI_FONT_SANS, 10, "bold"),
                bg=C_ACCENT_BTN,
                fg="#FFFFFF",
                activebackground=PALETTE["accent_btn_hover"],
                activeforeground="#FFFFFF",
                bd=0,
                relief="flat",
                cursor="hand2",
                padx=12,
                pady=8,
                command=self._on_fix_connection,
            )
            self.btn_fix.pack(fill="x", pady=(0, 6))
        else:
            self.btn_fix = None

        row1 = tk.Frame(btn_box, bg=C_BG)
        row1.pack(fill="x", pady=2)

        tk.Button(
            row1,
            text="Reconnect",
            font=(UI_FONT_SANS, 9, "bold"),
            bg=PALETTE["bg_btn"],
            fg=C_TEXT_WHITE,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=10,
            pady=6,
            command=self._on_reconnect,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            row1,
            text="Desktop only",
            font=(UI_FONT_SANS, 9),
            bg=PALETTE["bg_btn"],
            fg=C_TEXT_MUTED,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=10,
            pady=6,
            command=self._on_forget_device,
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        row2 = tk.Frame(btn_box, bg=C_BG)
        row2.pack(fill="x", pady=2)

        tk.Button(
            row2,
            text="Diagnostics",
            font=(UI_FONT_SANS, 9),
            bg=PALETTE["bg_btn"],
            fg=C_ACCENT_SOFT,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=10,
            pady=6,
            command=self._on_diagnostics,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            row2,
            text="Bluetooth settings",
            font=(UI_FONT_SANS, 9),
            bg=PALETTE["bg_btn"],
            fg=C_TEXT_WHITE,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=10,
            pady=6,
            command=open_windows_bluetooth_settings,
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        tk.Button(
            btn_box,
            text="Close",
            font=(UI_FONT_SANS, 9),
            bg=C_BG,
            fg=C_TEXT_DIM,
            bd=1,
            relief="solid",
            cursor="hand2",
            pady=5,
            command=self._on_close,
        ).pack(fill="x", pady=(4, 0))

        # Populate initial guidance if controller already has a diagnosis
        if self.minitoo is not None and not getattr(self.state, "minitoo_connected", False):
            last_diag = getattr(self.minitoo, "last_diagnosis", None)
            if last_diag and last_diag.get("summary"):
                self.lbl_recovery_title.config(text=last_diag["summary"], fg=C_AMBER)
                if last_diag.get("instructions"):
                    self.lbl_recovery_detail.config(text=last_diag["instructions"], fg=C_TEXT_WHITE)

    def _refresh_status_rows(self):
        if not self._alive:
            return
        target = getattr(self.config, "target_device", "auto")
        if target in ("minitoo", "auto"):
            dev_name = "Divoom MiniToo (160x128 LCD)"
            active_port = getattr(self.minitoo, "port", None) if self.minitoo else None
            shown_port = active_port or self.config.minitoo_port or "AUTO"
            transport_str = f"Bluetooth Classic SPP ({shown_port})"
            status_code = getattr(self.state, "minitoo_state", "OFFLINE")
            last_seen_t = getattr(self.state, "minitoo_last_seen", 0.0)
            signal_str = getattr(self.state, "minitoo_rssi", "SPP Direct Link")
        elif target == "ditoo":
            dev_name = "Divoom Ditoo (16x16 Pixel Matrix)"
            transport_str = f"Bluetooth Low Energy ({self.config.ditoo_mac})"
            status_code = getattr(self.state, "ditoo_state", "OFFLINE")
            last_seen_t = getattr(self.state, "ditoo_last_seen", 0.0)
            signal_str = getattr(self.state, "ditoo_rssi", "BLE GATT (~-64 dBm)")
        elif target == "desktop":
            dev_name = "Desktop Command Center"
            transport_str = "Monitor Framebuffer (Direct)"
            status_code = "OFFLINE"
            last_seen_t = time.time()
            signal_str = "Localhost"
        else:
            dev_name = "Dual Display (MiniToo + Ditoo)"
            transport_str = "SPP Serial + BLE GATT"
            status_code = "CONNECTED" if (self.state.minitoo_connected and self.state.ditoo_connected) else "RECONNECTING"
            last_seen_t = max(getattr(self.state, "minitoo_last_seen", 0.0), getattr(self.state, "ditoo_last_seen", 0.0))
            signal_str = "Dual Multi-Link"

        if last_seen_t > 0:
            diff = max(0, int(time.time() - last_seen_t))
            last_seen_str = "Just now" if diff < 5 else f"{diff}s ago"
        else:
            last_seen_str = "Never (Offline)"

        status_colors = {
            "CONNECTED": C_GREEN,
            "CONNECTING": C_AMBER,
            "RECONNECTING": C_AMBER,
            "PAIRING REQUIRED": C_CORAL,
            "BLUETOOTH OFF": C_RED,
            "PORT BUSY": C_AMBER,
            "NOT FOUND": C_RED,
            "OFFLINE": C_TEXT_DIM,
        }
        status_c = status_colors.get(status_code, C_TEXT_MUTED)

        updates = [
            ("Device", dev_name, C_TEXT_WHITE),
            ("Transport", transport_str, C_CYAN),
            ("Status", status_code, status_c),
            ("Last Seen", last_seen_str, C_TEXT_MUTED),
            ("Signal / RSSI", signal_str, C_GREEN if status_code == "CONNECTED" else C_TEXT_DIM),
        ]
        for key, val, color in updates:
            lbl = self._row_labels.get(key)
            if lbl is not None:
                lbl.config(text=val, fg=color)

    def _schedule_refresh(self):
        if self._alive:
            try:
                self._refresh_status_rows()
                self.after(1000, self._schedule_refresh)
            except tk.TclError:
                self._alive = False

    def _on_fix_connection(self):
        if self._fixing or not self.minitoo or not hasattr(self.minitoo, "fix_connection"):
            return
        self._fixing = True
        if self.btn_fix is not None:
            self.btn_fix.config(state="disabled", text="Fixing connection...", fg="#FFFFFF", bg=PALETTE["amber_border"])
        self.recovery_frame.config(highlightbackground=C_CYAN)
        self.lbl_recovery_title.config(text="Starting automated recovery...", fg=C_CYAN)
        self.lbl_recovery_detail.config(text="", fg=C_TEXT_WHITE)

        def on_progress(msg: str):
            if not self._alive:
                return
            try:
                self.after(0, lambda m=msg: self._ui_progress(m))
            except tk.TclError:
                pass

        def worker():
            try:
                result = self.minitoo.fix_connection(progress_cb=on_progress)
            except Exception as e:
                result = {
                    "ok": False,
                    "status": "ERROR",
                    "summary": f"Recovery error: {e}",
                    "instructions": "Try clicking [ FIX CONNECTION ] again or check Windows Bluetooth Settings.",
                    "needs_bt_settings": False,
                }
            if self._alive:
                try:
                    self.after(0, lambda r=result: self._ui_fix_complete(r))
                except tk.TclError:
                    pass

        threading.Thread(target=worker, daemon=True, name="MiniTooFixConnection").start()

    def _ui_progress(self, msg: str):
        if not self._alive:
            return
        self.lbl_recovery_title.config(text=msg, fg=C_CYAN)
        self._refresh_status_rows()

    def _ui_fix_complete(self, result: Dict[str, Any]):
        if not self._alive:
            return
        self._fixing = False
        if self.btn_fix is not None:
            self.btn_fix.config(state="normal", text="Fix connection", fg="#FFFFFF", bg=C_ACCENT_BTN)

        if result.get("ok"):
            self.recovery_frame.config(highlightbackground=C_GREEN)
            self.lbl_recovery_title.config(text=f"● {result.get('summary', 'MiniToo connected!')}", fg=C_GREEN)
            self.lbl_recovery_detail.config(text="Verified live SPP response and restored active dashboard page.", fg=C_TEXT_MUTED)
        else:
            self.recovery_frame.config(highlightbackground=C_CORAL)
            self.lbl_recovery_title.config(text=f"○ {result.get('summary', 'Unable to connect.')}", fg=C_CORAL)
            detail = result.get("instructions", "")
            if result.get("needs_bt_settings"):
                opened = open_windows_bluetooth_settings()
                if opened:
                    detail = (detail + "\n\n(Opened Windows Bluetooth Settings.)").strip()
            self.lbl_recovery_detail.config(text=detail, fg=C_TEXT_WHITE)

        self._refresh_status_rows()
        if self.master is not None:
            self._fit_window(self.master)
        if self.on_update:
            self.on_update()

    def _on_reconnect(self):
        if hasattr(self.minitoo, "trigger_reconnect"):
            self.minitoo.trigger_reconnect()
        self._on_close()
        if self.on_update:
            self.on_update()

    def _on_forget_device(self):
        self.config.target_device = "desktop"
        self.config.last_successful_device = None
        self.config.save()
        self._on_close()
        if self.on_update:
            self.on_update()

    def _on_diagnostics(self):
        self._on_close()
        report = ""
        if hasattr(self.minitoo, "format_diagnostics_report"):
            report = self.minitoo.format_diagnostics_report()
        d_win = tk.Toplevel(self.master)
        d_win.title("Bluetooth & Transport Diagnostics")
        d_win.geometry("560x420")
        d_win.configure(bg=C_BG)
        txt = tk.Text(d_win, bg=C_PANEL_BG, fg=C_CYAN, font=("Consolas", 9), relief="solid", bd=1)
        txt.pack(fill="both", expand=True, padx=16, pady=16)
        txt.insert("1.0", report or "No diagnostics currently recorded.")
        txt.config(state="disabled")


# ==============================================================================
# 2. CLAUDE MULTI-ACCOUNT DIAGNOSTICS MODAL

# ==============================================================================
class ClaudeAccountsDialog(tk.Toplevel):
    """
    Multi-account AI profile manager & diagnostics modal.
    - Fixes clipped Secondary Account Setup via scrollable viewport.
    - Discovers existing isolated Claude/Codex profiles.
    - Provides interactive Add Account + Native CLI Login + Windows Credential Isolation check.
    - Exposes active account, plan, auth status, and environment variable precedence.
    """

    def __init__(self, parent: tk.Tk, config: DashboardConfig, on_profiles_changed: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self.config = config
        self.on_profiles_changed = on_profiles_changed

        self.title("AI Account Diagnostics & Isolated Profiles")
        self.geometry("640x680")
        self.minsize(560, 520)
        self.resizable(True, True)
        self.configure(bg=C_BG)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        px = parent.winfo_x() + max(0, (parent.winfo_width() - 640) // 2)
        py = parent.winfo_y() + max(0, (parent.winfo_height() - 680) // 2)
        self.geometry(f"+{max(40, px)}+{max(24, py)}")

        self._build_ui()

    def _build_ui(self):
        h_frame = tk.Frame(self, bg=C_BG)
        h_frame.pack(fill="x", padx=16, pady=(14, 6))

        tk.Label(
            h_frame,
            text="AI ACCOUNT DIAGNOSTICS & PROFILES",
            font=("Consolas", 12, "bold"),
            fg=C_CORAL,
            bg=C_BG,
        ).pack(anchor="w")

        tk.Label(
            h_frame,
            text="ISOLATED NATIVE AUTH · CREDENTIAL ISOLATION · ENV PRECEDENCE",
            font=("Consolas", 8),
            fg=C_TEXT_DIM,
            bg=C_BG,
        ).pack(anchor="w", pady=(2, 0))

        # Scrollable main body so no section is ever clipped at any DPI
        body_outer = tk.Frame(self, bg=C_BG)
        body_outer.pack(fill="both", expand=True, padx=16, pady=(4, 4))

        self._scroll_canvas = tk.Canvas(body_outer, bg=C_BG, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(body_outer, orient="vertical", command=self._scroll_canvas.yview)
        self._scroll_frame = tk.Frame(self._scroll_canvas, bg=C_BG)

        self._scroll_frame.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.configure(scrollregion=self._scroll_canvas.bbox("all")),
        )
        self._win_id = self._scroll_canvas.create_window((0, 0), window=self._scroll_frame, anchor="nw")
        self._scroll_canvas.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.itemconfigure(self._win_id, width=e.width),
        )
        self._scroll_canvas.configure(yscrollcommand=scrollbar.set)

        self._scroll_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_wheel(event):
            if self._scroll_canvas.winfo_exists():
                self._scroll_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self._scroll_canvas.bind_all("<MouseWheel>", _on_wheel)
        self.bind("<Destroy>", lambda _e: self._scroll_canvas.unbind_all("<MouseWheel>"))

        self._populate_body()

        # Footer buttons
        foot = tk.Frame(self, bg=C_BG)
        foot.pack(fill="x", padx=16, pady=(6, 14))
        tk.Button(
            foot,
            text="[ REFRESH ]",
            font=("Consolas", 9, "bold"),
            bg="#161F2E",
            fg=C_CYAN,
            bd=1,
            relief="solid",
            cursor="hand2",
            pady=6,
            padx=12,
            command=self._refresh_dialog,
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            foot,
            text="[ CLOSE ]",
            font=("Consolas", 9, "bold"),
            bg="#161F2E",
            fg=C_TEXT_WHITE,
            bd=1,
            relief="solid",
            cursor="hand2",
            pady=6,
            command=self.destroy,
        ).pack(side="right", fill="x", expand=True)

    def _refresh_dialog(self):
        for w in self._scroll_frame.winfo_children():
            w.destroy()
        self._populate_body()
        if self.on_profiles_changed:
            try:
                self.on_profiles_changed()
            except Exception:
                pass

    def _populate_body(self):
        container = self._scroll_frame
        dgx_host = (getattr(self.config, "dgx_host", "") or "").strip()

        # 1. Active Claude Account Box
        sec1 = tk.LabelFrame(
            container,
            text=" ACTIVE CLAUDE PROFILE ",
            font=("Consolas", 8, "bold"),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=10,
            pady=6,
        )
        sec1.pack(fill="x", pady=6)

        raw = claude_usage.read_claude_usage(dgx_host=dgx_host)
        fh_rem = raw.get("five_hour_remaining_pct")
        wk_rem = raw.get("week_remaining_pct")
        fh_str = f"{int(round(fh_rem))}% LEFT (Reset {raw.get('five_hour_reset_str', 'N/A')})" if fh_rem is not None else "N/A (Run 'claude auth login')"
        wk_str = f"{int(round(wk_rem))}% LEFT (Reset {raw.get('week_reset_str', 'N/A')})" if wk_rem is not None else "N/A"

        fields = [
            ("ACCOUNT:", raw.get("masked_account", "Not Configured"), C_TEXT_WHITE),
            ("PLAN:", raw.get("plan_tier", "Claude Pro"), C_CORAL),
            ("AUTH TYPE:", raw.get("auth_type", "Subscription (OAuth)"), C_CYAN),
            ("5H QUOTA:", fh_str, C_GREEN if fh_rem is not None else C_AMBER),
            ("WEEK QUOTA:", wk_str, C_GREEN if wk_rem is not None else C_TEXT_MUTED),
            ("SOURCE:", raw.get("source_description", "~/.claude.json"), C_TEXT_MUTED),
            ("AUTHORITY:", raw.get("authority", "UNAVAILABLE"), C_GREEN if raw.get("is_live") else (C_AMBER if raw.get("is_stale") else C_TEXT_MUTED)),
        ]

        for label, val, color in fields:
            row = tk.Frame(sec1, bg=C_PANEL_BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=label, font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=12, anchor="w").pack(side="left")
            tk.Label(row, text=str(val), font=("Consolas", 8, "bold"), fg=color, bg=C_PANEL_BG, anchor="w").pack(side="left", fill="x", expand=True)

        # Quick Re-authenticate Primary button
        reauth_row = tk.Frame(sec1, bg=C_PANEL_BG)
        reauth_row.pack(fill="x", pady=(6, 2))
        tk.Button(
            reauth_row,
            text="[ Sign In / Refresh Primary Claude ]",
            font=("Consolas", 8, "bold"),
            bg="#161F2E",
            fg=C_CYAN,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=8,
            pady=3,
            command=lambda: self._do_native_login("claude", os.path.expanduser("~/.claude")),
        ).pack(side="left")

        # 2. Configured & Discovered Isolated Profiles
        sec_prof = tk.LabelFrame(
            container,
            text=" CONFIGURED ISOLATED PROFILES ",
            font=("Consolas", 8, "bold"),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=10,
            pady=6,
        )
        sec_prof.pack(fill="x", pady=6)

        for idx, p_cfg in enumerate(self.config.claude_profiles):
            cdir = p_cfg.get("config_dir", "")
            lbl = p_cfg.get("user_label", f"Claude {idx + 1}")
            prof = claude_usage.read_claude_account_profile(config_dir=cdir, user_label=lbl, profile_id=p_cfg.get("id", f"c{idx}"), is_active=(idx == 0))
            iso = claude_usage.verify_profile_isolation(cdir, "claude") if idx > 0 else {"isolated": True, "reason": "Primary profile"}

            pr = tk.Frame(sec_prof, bg=C_PANEL_BG)
            pr.pack(fill="x", pady=2)
            st_c = C_GREEN if prof.usage_available else (C_AMBER if prof.status_text == "AUTH EXPIRED" else C_TEXT_MUTED)
            q_txt = f"{int(round(prof.five_hour_remaining_pct))}% 5H" if prof.five_hour_remaining_pct is not None else prof.status_text
            iso_tag = " [PRIMARY]" if idx == 0 else (" [ISOLATED]" if iso.get("isolated") else " [CHECK DIR]")
            tk.Label(
                pr,
                text=f"CLAUDE · {lbl}{iso_tag}",
                font=("Consolas", 8, "bold"),
                fg=C_TEXT_WHITE,
                bg=C_PANEL_BG,
                anchor="w",
            ).pack(side="left")
            tk.Label(
                pr,
                text=f"{prof.account_identity_masked} · {q_txt}",
                font=("Consolas", 8),
                fg=st_c,
                bg=C_PANEL_BG,
                anchor="e",
            ).pack(side="right")

        for idx, p_cfg in enumerate(getattr(self.config, "codex_profiles", []) or []):
            cdir = p_cfg.get("config_dir", "")
            lbl = p_cfg.get("user_label", f"Codex {idx + 1}")
            has_auth = os.path.exists(os.path.join(os.path.expanduser(cdir), "auth.json"))
            pr = tk.Frame(sec_prof, bg=C_PANEL_BG)
            pr.pack(fill="x", pady=2)
            tk.Label(
                pr,
                text=f"CODEX  · {lbl} {'[PRIMARY]' if idx == 0 else '[ISOLATED]'}",
                font=("Consolas", 8, "bold"),
                fg=C_TEXT_WHITE,
                bg=C_PANEL_BG,
                anchor="w",
            ).pack(side="left")
            tk.Label(
                pr,
                text="AUTHENTICATED" if has_auth else "NOT CONFIGURED",
                font=("Consolas", 8),
                fg=C_GREEN if has_auth else C_TEXT_MUTED,
                bg=C_PANEL_BG,
                anchor="e",
            ).pack(side="right")

        # 3. Interactive Add Account Workflow (Isolated Native Auth)
        sec_add = tk.LabelFrame(
            container,
            text=" ADD ISOLATED ACCOUNT (NATIVE AUTH) ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=10,
            pady=8,
        )
        sec_add.pack(fill="x", pady=6)

        self._add_provider_var = tk.StringVar(value="claude")
        self._add_label_var = tk.StringVar(value="Claude 2")
        self._add_dir_var = tk.StringVar(value=os.path.expanduser("~/.claude-secondary"))
        self._add_status_var = tk.StringVar(value="Isolated directory keeps primary session untouched. Never auto-switches accounts.")

        def _on_prov_change(*_a):
            p = self._add_provider_var.get()
            if p == "claude":
                self._add_label_var.set("Claude 2")
                self._add_dir_var.set(os.path.expanduser("~/.claude-secondary"))
            else:
                self._add_label_var.set("Codex 2")
                self._add_dir_var.set(os.path.expanduser("~/.codex-secondary"))

        r_p = tk.Frame(sec_add, bg=C_PANEL_BG)
        r_p.pack(fill="x", pady=2)
        tk.Label(r_p, text="PROVIDER:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=12, anchor="w").pack(side="left")
        for pv, pl in (("claude", "Claude Code (CLAUDE_CONFIG_DIR)"), ("codex", "Codex CLI (CODEX_HOME)")):
            tk.Radiobutton(
                r_p,
                text=pl,
                variable=self._add_provider_var,
                value=pv,
                command=_on_prov_change,
                font=("Consolas", 8),
                fg=C_TEXT_WHITE,
                bg=C_PANEL_BG,
                selectcolor="#161F2E",
                activebackground=C_PANEL_BG,
                activeforeground=C_CYAN,
            ).pack(side="left", padx=(0, 8))

        r_l = tk.Frame(sec_add, bg=C_PANEL_BG)
        r_l.pack(fill="x", pady=2)
        tk.Label(r_l, text="NICKNAME:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=12, anchor="w").pack(side="left")
        tk.Entry(r_l, textvariable=self._add_label_var, font=("Consolas", 8), bg="#0B111C", fg=C_TEXT_WHITE, insertbackground=C_CYAN, relief="solid", bd=1).pack(side="left", fill="x", expand=True)

        r_d = tk.Frame(sec_add, bg=C_PANEL_BG)
        r_d.pack(fill="x", pady=2)
        tk.Label(r_d, text="CONFIG DIR:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=12, anchor="w").pack(side="left")
        tk.Entry(r_d, textvariable=self._add_dir_var, font=("Consolas", 8), bg="#0B111C", fg=C_TEXT_WHITE, insertbackground=C_CYAN, relief="solid", bd=1).pack(side="left", fill="x", expand=True)

        r_btn = tk.Frame(sec_add, bg=C_PANEL_BG)
        r_btn.pack(fill="x", pady=(6, 4))
        tk.Button(
            r_btn,
            text="[ Verify Isolation ]",
            font=("Consolas", 8, "bold"),
            bg="#161F2E",
            fg=C_TEXT_WHITE,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=8,
            pady=3,
            command=self._do_verify_isolation,
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            r_btn,
            text="[ Add Profile & Launch Native Sign-In ]",
            font=("Consolas", 8, "bold"),
            bg="#16324A",
            fg=C_GREEN,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=10,
            pady=3,
            command=self._do_add_and_login,
        ).pack(side="left")

        self._lbl_add_status = tk.Label(
            sec_add,
            textvariable=self._add_status_var,
            font=("Consolas", 7),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
            wraplength=560,
            justify="left",
            anchor="w",
        )
        self._lbl_add_status.pack(fill="x", pady=(2, 0))

        # 4. Environment Variables & Precedence
        sec2 = tk.LabelFrame(
            container,
            text=" ENVIRONMENT VARIABLES & OVERRIDES ",
            font=("Consolas", 8, "bold"),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=10,
            pady=6,
        )
        sec2.pack(fill="x", pady=6)

        diag = raw.get("env_diagnostics", {})
        vars_map = diag.get("variables", {})

        for var_name, state in vars_map.items():
            row = tk.Frame(sec2, bg=C_PANEL_BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=var_name, font=("Consolas", 7), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=28, anchor="w").pack(side="left")
            color = C_AMBER if state == "PRESENT" else C_TEXT_DIM
            tk.Label(row, text=state, font=("Consolas", 7, "bold"), fg=color, bg=C_PANEL_BG, anchor="e").pack(side="right")

        prec_row = tk.Frame(sec2, bg=C_PANEL_BG)
        prec_row.pack(fill="x", pady=(4, 0))
        tk.Label(prec_row, text="PRECEDENCE:", font=("Consolas", 7, "bold"), fg=C_CYAN, bg=C_PANEL_BG, width=14, anchor="w").pack(side="left")
        tk.Label(prec_row, text=diag.get("precedence", "LOCAL_SUBSCRIPTION"), font=("Consolas", 7), fg=C_TEXT_WHITE, bg=C_PANEL_BG).pack(side="left")

        # 5. Secondary Account Setup Reference (unclipped, wrapped cleanly)
        sec3 = tk.LabelFrame(
            container,
            text=" SECONDARY ACCOUNT SETUP (MANUAL POWERSHELL) ",
            font=("Consolas", 8, "bold"),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=10,
            pady=8,
        )
        sec3.pack(fill="x", pady=6)

        desc = (
            "To add an isolated second account without modifying your primary session:\n"
            "1. Run in PowerShell:\n"
            '   $env:CLAUDE_CONFIG_DIR="$HOME\\.claude-secondary"\n'
            "   claude auth login\n"
            "2. For a secondary Codex account:\n"
            '   $env:CODEX_HOME="$HOME\\.codex-secondary"\n'
            "   codex login\n"
            "3. Click [ REFRESH ] above — AI Desk Dashboard reads the isolated profile automatically."
        )
        tk.Label(
            sec3,
            text=desc,
            font=("Consolas", 8),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
            justify="left",
            anchor="w",
            wraplength=560,
        ).pack(fill="x")

    def _do_verify_isolation(self):
        prov = self._add_provider_var.get()
        cdir = self._add_dir_var.get().strip()
        res = claude_usage.verify_profile_isolation(cdir, provider=prov)
        self._add_status_var.set(("✓ " if res["isolated"] else "⚠ ") + res["reason"])
        self._lbl_add_status.config(fg=C_GREEN if res["isolated"] else C_AMBER)

    def _do_native_login(self, prov: str, cdir: str):
        ok, msg = claude_usage.launch_native_profile_login(prov, cdir)
        self._add_status_var.set(("✓ " if ok else "⚠ ") + msg)
        self._lbl_add_status.config(fg=C_GREEN if ok else C_AMBER)

    def _do_add_and_login(self):
        prov = self._add_provider_var.get().strip().lower()
        nick = self._add_label_var.get().strip() or ("Claude 2" if prov == "claude" else "Codex 2")
        cdir = os.path.abspath(os.path.expanduser(self._add_dir_var.get().strip()))

        iso = claude_usage.verify_profile_isolation(cdir, provider=prov)
        if not iso["isolated"]:
            self._add_status_var.set("⚠ " + iso["reason"])
            self._lbl_add_status.config(fg=C_AMBER)
            return

        target_list = self.config.claude_profiles if prov == "claude" else self.config.codex_profiles
        norm_cdir = os.path.normcase(cdir)
        existing = next((p for p in target_list if os.path.normcase(os.path.abspath(os.path.expanduser(p.get("config_dir", "")))) == norm_cdir), None)
        if existing:
            existing["user_label"] = nick
        else:
            slug = os.path.basename(cdir).lstrip(".").replace("claude-", "").replace("codex-", "") or f"acct_{len(target_list)+1}"
            target_list.append({"id": slug, "user_label": nick, "config_dir": cdir})
        self.config.save()

        ok, msg = claude_usage.launch_native_profile_login(prov, cdir)
        self._add_status_var.set(("✓ Profile saved. " if ok else "⚠ Profile saved, but: ") + msg)
        self._lbl_add_status.config(fg=C_GREEN if ok else C_AMBER)
        if self.on_profiles_changed:
            try:
                self.on_profiles_changed()
            except Exception:
                pass


# ==============================================================================
# 3. COMPREHENSIVE SETTINGS DIALOG (SECTIONS, CARDS, PRESETS, ROTATION)
# ==============================================================================
# ==============================================================================
# 3. REDESIGNED TABBED SETTINGS DIALOG (GENERAL, DASHBOARD, MINITOO, INTEGRATIONS, ADVANCED)
# ==============================================================================
class SettingsDialog(tk.Toplevel):
    """
    Redesigned Tabbed / Left-Navigation Settings Modal:
    - GENERAL: Autostart, Launch minimized, Default preset, Desktop refresh rate, Theme
    - DASHBOARD: Hierarchical sections (AI USAGE, CRYPTO, STOCKS, SYSTEM), individual cards,
      separate Desktop vs MiniToo visibility toggles, clear reorder buttons beside items
    - MINITOO: Connection status, COM port, NORMAL vs LOW INTERFERENCE mode, Auto-cycle,
      Rotation interval, Knob navigation & poll rate, Live diagnostics & Copy Diagnostics
    - INTEGRATIONS: Claude account profiles & diagnostics, DGX host, Workspace path, Stocks provider, Ditoo
    - ADVANCED: Protocol internals, Diagnostic output, Channel 5 re-entry, Reset to defaults
    """

    TAB_GENERAL = "GENERAL"
    TAB_DASHBOARD = "DASHBOARD"
    TAB_MINITOO = "MINITOO"
    TAB_INTEGRATIONS = "INTEGRATIONS"
    TAB_ADVANCED = "ADVANCED"

    ALL_TABS = [TAB_GENERAL, TAB_DASHBOARD, TAB_MINITOO, TAB_INTEGRATIONS, TAB_ADVANCED]

    def __init__(
        self,
        parent: tk.Tk,
        config: DashboardConfig,
        on_save_callback: Optional[Callable[[DashboardConfig], None]] = None,
        minitoo: Optional[Any] = None,
        state: Optional[Any] = None,
    ):
        super().__init__(parent)
        self.config = config
        self.on_save_callback = on_save_callback
        self.minitoo = minitoo
        self.state = state

        self.title("AI Desk Dashboard — Configuration")
        sw = min(ui_scale.s(900), max(640, parent.winfo_screenwidth() - 40))
        sh = min(ui_scale.s(660), max(500, parent.winfo_screenheight() - 60))
        self.geometry(f"{sw}x{sh}")
        self.minsize(min(ui_scale.s(740), sw), min(ui_scale.s(520), sh))
        self.configure(bg=C_BG)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        px = parent.winfo_x() + (parent.winfo_width() - sw) // 2
        py = parent.winfo_y() + (parent.winfo_height() - sh) // 2
        self.geometry(f"+{max(20, px)}+{max(20, py)}")

        # Working state copies
        self.working_sections_order = list(self.config.sections_order)
        self.working_enabled_sections: Dict[str, tk.BooleanVar] = {
            s: tk.BooleanVar(value=self.config.enabled_sections.get(s, True)) for s in ALL_SECTIONS
        }
        self.working_section_cards: Dict[str, List[str]] = {
            s: list(self.config.section_cards.get(s, DEFAULT_SECTION_CARDS[s])) for s in ALL_SECTIONS
        }
        self.working_enabled_cards: Dict[str, tk.BooleanVar] = {
            c: tk.BooleanVar(value=self.config.enabled_cards.get(c, True)) for c in ALL_PAGE_IDS
        }
        self.working_enabled_cards_minitoo: Dict[str, tk.BooleanVar] = {
            c: tk.BooleanVar(value=self.config.enabled_cards_minitoo.get(c, True)) for c in ALL_PAGE_IDS
        }

        # General Tab Variables
        self.var_autostart = tk.BooleanVar(value=False)
        self.var_minimized = tk.BooleanVar(value=self.config.launch_minimized)
        self.var_default_preset = tk.StringVar(value=self.config.default_preset or PRESET_ALL)
        self.var_refresh_mode = tk.StringVar(value=self.config.desktop_refresh_mode or "standard")
        self.var_ui_scale = tk.StringVar(value=getattr(self.config, "ui_scale", "AUTO"))

        # MiniToo Tab Variables
        self.var_minitoo_port = tk.StringVar(value=self.config.minitoo_port or "AUTO")
        self.var_bt_mode = tk.StringVar(value=getattr(self.config, "minitoo_bt_mode", "NORMAL"))
        self.var_autocycle = tk.BooleanVar(value=self.config.auto_cycle)
        self.var_rotation = tk.StringVar(value=str(round(self.config.rotation_interval, 1)))
        self.var_knob_enabled = tk.BooleanVar(value=getattr(self.config, "minitoo_knob_enabled", True))
        self.var_poll_rate = tk.StringVar(value=getattr(self.config, "minitoo_poll_rate", "AUTO"))

        # Integrations Tab Variables
        self.var_dgx = tk.StringVar(value=self.config.dgx_host or "")
        self.var_repo = tk.StringVar(value=self.config.coding_repo_path or ".")
        self.var_target_device = tk.StringVar(
            value="Ditoo 16x16 (BLE)" if getattr(self.config, "target_device", "minitoo") == "ditoo" else "MiniToo (160x128)"
        )
        self.var_ditoo_mac = tk.StringVar(value=getattr(self.config, "ditoo_mac", ""))
        self.var_ditoo_tickers = tk.StringVar(value=",".join(getattr(self.config, "ditoo_stock_tickers", ["NVDA", "TSLA", "AAPL", "MSFT", "META"])))

        # Active tab & frames container
        self.active_tab = self.TAB_DASHBOARD
        self.nav_buttons: Dict[str, tk.Button] = {}
        self.tab_frames: Dict[str, tk.Frame] = {}

        self._diag_status_labels: Dict[str, tk.Label] = {}
        self._poll_active = True

        self._build_shell()
        self._switch_tab(self.TAB_DASHBOARD)
        self._schedule_diagnostics_refresh()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_close(self):
        self._poll_active = False
        self.destroy()

    def _build_shell(self):
        # 1. Header Bar
        h_frame = tk.Frame(self, bg=C_BG)
        h_frame.pack(fill="x", padx=16, pady=(12, 8))

        tk.Label(
            h_frame,
            text="AI DESK DASHBOARD — CONFIGURATION",
            font=("Consolas", 12, "bold"),
            fg=C_CYAN,
            bg=C_BG,
        ).pack(side="left")

        # Top preset indicator
        self.lbl_top_preset = tk.Label(
            h_frame,
            text=f"ACTIVE PRESET: [ {self.config.active_preset} ]",
            font=("Consolas", 8, "bold"),
            fg=C_AMBER,
            bg="#1B2232",
            padx=8,
            pady=3,
            bd=1,
            relief="solid",
        )
        self.lbl_top_preset.pack(side="right")

        # 2. Main Horizontal Container (Left Navigation + Right Content)
        main_box = tk.Frame(self, bg=C_BG)
        main_box.pack(fill="both", expand=True, padx=14, pady=4)

        # Left Navigation Sidebar
        nav_col = tk.Frame(main_box, bg="#0D121D", width=145, highlightthickness=1, highlightbackground=C_BORDER)
        nav_col.pack(side="left", fill="y", padx=(0, 10))
        nav_col.pack_propagate(False)

        tk.Label(
            nav_col,
            text="SETTINGS",
            font=("Consolas", 8, "bold"),
            fg=C_TEXT_DIM,
            bg="#0D121D",
            pady=8,
        ).pack(anchor="w", padx=12)

        tab_icons = {
            self.TAB_GENERAL: "⚙ GENERAL",
            self.TAB_DASHBOARD: "📊 DASHBOARD",
            self.TAB_MINITOO: "🖥 MINITOO",
            self.TAB_INTEGRATIONS: "🔌 INTEGRATIONS",
            self.TAB_ADVANCED: "🛠 ADVANCED",
        }

        for tab_id in self.ALL_TABS:
            btn = tk.Button(
                nav_col,
                text=tab_icons[tab_id],
                font=("Consolas", 8, "bold"),
                anchor="w",
                padx=10,
                pady=7,
                bd=1,
                relief="solid",
                cursor="hand2",
                command=lambda t=tab_id: self._switch_tab(t),
            )
            btn.pack(fill="x", padx=6, pady=3)
            self.nav_buttons[tab_id] = btn

        # Right Content View Area
        self.content_area = tk.Frame(main_box, bg=C_BG)
        self.content_area.pack(side="right", fill="both", expand=True)

        # Initialize tab frames
        self._build_general_tab()
        self._build_dashboard_tab()
        self._build_minitoo_tab()
        self._build_integrations_tab()
        self._build_advanced_tab()

        # 3. Bottom Action Buttons Bar
        b_frame = tk.Frame(self, bg=C_BG)
        b_frame.pack(fill="x", padx=16, pady=(10, 14))

        tk.Button(
            b_frame,
            text="CANCEL",
            font=("Consolas", 9, "bold"),
            bg="#161F2E",
            fg=C_TEXT_MUTED,
            bd=1,
            relief="solid",
            width=14,
            pady=4,
            cursor="hand2",
            command=self._on_close,
        ).pack(side="left")

        tk.Button(
            b_frame,
            text="SAVE CONFIG",
            font=("Consolas", 9, "bold"),
            bg="#102E24",
            fg=C_GREEN,
            bd=1,
            relief="solid",
            width=16,
            pady=4,
            cursor="hand2",
            command=self._save_and_close,
        ).pack(side="right")

    def _switch_tab(self, tab_id: str):
        self.active_tab = tab_id
        for t, btn in self.nav_buttons.items():
            if t == tab_id:
                btn.config(bg="#0B2538", fg=C_CYAN, highlightbackground=C_CYAN)
            else:
                btn.config(bg="#101622", fg=C_TEXT_MUTED, highlightbackground=C_BORDER)

        for t, frame in self.tab_frames.items():
            if t == tab_id:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        if tab_id == self.TAB_MINITOO:
            self._update_diagnostics_display()

    # ==========================================================================
    # TAB 1: GENERAL
    # ==========================================================================
    def _build_general_tab(self):
        frame = tk.Frame(self.content_area, bg=C_BG)
        self.tab_frames[self.TAB_GENERAL] = frame

        # Startup Box
        s_box = tk.LabelFrame(
            frame,
            text=" STARTUP & WINDOW ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=14,
            pady=10,
        )
        s_box.pack(fill="x", pady=(0, 10))

        tk.Checkbutton(
            s_box,
            text="MANUAL LAUNCH ONLY (Windows startup disabled)",
            variable=self.var_autostart,
            state="disabled",
            font=("Consolas", 8),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
            selectcolor="#0D121D",
            activebackground=C_PANEL_BG,
        ).pack(anchor="w", pady=3)

        tk.Checkbutton(
            s_box,
            text="LAUNCH MINIMIZED (Silent Tray / Taskbar)",
            variable=self.var_minimized,
            font=("Consolas", 8),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
            selectcolor="#0D121D",
            activebackground=C_PANEL_BG,
        ).pack(anchor="w", pady=3)

        # Default Preset Box
        p_box = tk.LabelFrame(
            frame,
            text=" DEFAULT PRESET ON STARTUP ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=14,
            pady=10,
        )
        p_box.pack(fill="x", pady=6)

        p_row = tk.Frame(p_box, bg=C_PANEL_BG)
        p_row.pack(fill="x", pady=2)
        tk.Label(p_row, text="INITIAL PRESET:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=16, anchor="w").pack(side="left")
        om_preset = tk.OptionMenu(p_row, self.var_default_preset, *ALL_PRESETS)
        om_preset.config(bg="#0D121D", fg=C_GOLD, font=("Consolas", 8, "bold"), highlightthickness=1, highlightbackground=C_BORDER)
        om_preset["menu"].config(bg="#0D121D", fg=C_TEXT_WHITE, font=("Consolas", 8))
        om_preset.pack(side="left", padx=4)

        tk.Label(
            p_box,
            text="Select which content view activates when the app opens.",
            font=("Consolas", 7),
            fg=C_TEXT_DIM,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=(6, 0))

        # Refresh Behavior Box
        r_box = tk.LabelFrame(
            frame,
            text=" TELEMETRY REFRESH BEHAVIOR ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=14,
            pady=10,
        )
        r_box.pack(fill="x", pady=6)

        r_row = tk.Frame(r_box, bg=C_PANEL_BG)
        r_row.pack(fill="x", pady=2)
        tk.Label(r_row, text="CADENCE MODE:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=16, anchor="w").pack(side="left")
        om_ref = tk.OptionMenu(r_row, self.var_refresh_mode, "standard", "relaxed", "low_resource")
        om_ref.config(bg="#0D121D", fg=C_GREEN, font=("Consolas", 8, "bold"), highlightthickness=1, highlightbackground=C_BORDER)
        om_ref["menu"].config(bg="#0D121D", fg=C_TEXT_WHITE, font=("Consolas", 8))
        om_ref.pack(side="left", padx=4)

        tk.Label(
            r_box,
            text="standard: live 2-10s refresh | relaxed: 5-20s | low_resource: 10-30s",
            font=("Consolas", 7),
            fg=C_TEXT_DIM,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=(6, 0))

        # Theme & Window Position Box
        t_box = tk.LabelFrame(
            frame,
            text=" THEME & APPEARANCE ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=14,
            pady=10,
        )
        t_box.pack(fill="x", pady=6)

        scale_row = tk.Frame(t_box, bg=C_PANEL_BG)
        scale_row.pack(fill="x", pady=(2, 4))
        tk.Label(scale_row, text="DESKTOP UI SCALE:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=18, anchor="w").pack(side="left")
        om_scale = tk.OptionMenu(scale_row, self.var_ui_scale, *UI_SCALE_OPTIONS)
        om_scale.config(bg="#0D121D", fg=C_CYAN, font=("Consolas", 8, "bold"), highlightthickness=1, highlightbackground=C_BORDER)
        om_scale["menu"].config(bg="#0D121D", fg=C_TEXT_WHITE, font=("Consolas", 8))
        om_scale.pack(side="left", padx=4)

        tk.Label(
            t_box,
            text="AUTO derives from Windows display scaling (100%–200%). Scales fonts, cards, and hit targets.",
            font=("Consolas", 7),
            fg=C_TEXT_DIM,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=(0, 6))

        tk.Label(
            t_box,
            text="ACTIVE THEME: Dark Retro Cyberpunk (Default)",
            font=("Consolas", 8, "bold"),
            fg=C_GREEN,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=2)

        def _reset_win_pos():
            self.config.window_x = 100
            self.config.window_y = 100
            self.config.window_width = ui_scale.default_window_w
            self.config.window_height = ui_scale.default_window_h
            self.config.window_maximized = False
            self.master.geometry(f"{ui_scale.default_window_w}x{ui_scale.default_window_h}+100+100")

        tk.Button(
            t_box,
            text="[ RESET WINDOW SIZE & POSITION ]",
            font=("Consolas", 8),
            bg="#161F2E",
            fg=C_TEXT_WHITE,
            bd=1,
            relief="solid",
            command=_reset_win_pos,
        ).pack(anchor="w", pady=(6, 2))

    # ==========================================================================
    # TAB 2: DASHBOARD (SECTIONS, CARDS, DESKTOP VS MINITOO VISIBILITY)
    # ==========================================================================
    def _build_dashboard_tab(self):
        frame = tk.Frame(self.content_area, bg=C_BG)
        self.tab_frames[self.TAB_DASHBOARD] = frame

        # Top presets bar
        p_frame = tk.Frame(frame, bg="#0D121D", highlightthickness=1, highlightbackground=C_BORDER, padx=8, pady=5)
        p_frame.pack(fill="x", pady=(0, 6))

        tk.Label(p_frame, text="APPLY PRESET:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg="#0D121D").pack(side="left", padx=(0, 6))
        for p_name in ALL_PRESETS:
            btn = tk.Button(
                p_frame,
                text=p_name,
                font=("Consolas", 7, "bold"),
                bg="#121A28",
                fg=C_TEXT_WHITE,
                bd=1,
                relief="solid",
                padx=6,
                command=lambda name=p_name: self._apply_preset_to_working_state(name),
            )
            btn.pack(side="left", padx=2)

        # Instructions Header
        hdr_row = tk.Frame(frame, bg=C_BG)
        hdr_row.pack(fill="x", pady=2)
        tk.Label(
            hdr_row,
            text="SECTIONS & CARDS ORDER / VISIBILITY",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_BG,
        ).pack(side="left")
        tk.Label(
            hdr_row,
            text="Configure Desktop vs MiniToo separately per card.",
            font=("Consolas", 7),
            fg=C_TEXT_DIM,
            bg=C_BG,
        ).pack(side="right")

        # Scrollable Canvas Container for Sections and Cards
        self.sec_cards_container = tk.Frame(frame, bg=C_BG)
        self.sec_cards_container.pack(fill="both", expand=True)

        self.sec_canvas = tk.Canvas(self.sec_cards_container, bg=C_BG, highlightthickness=0)
        self.sec_scrollbar = tk.Scrollbar(self.sec_cards_container, orient="vertical", command=self.sec_canvas.yview)
        self.sec_scroll_frame = tk.Frame(self.sec_canvas, bg=C_BG)

        self.sec_scroll_frame.bind(
            "<Configure>",
            lambda e: self.sec_canvas.configure(scrollregion=self.sec_canvas.bbox("all")),
        )
        self.sec_canvas_window = self.sec_canvas.create_window((0, 0), window=self.sec_scroll_frame, anchor="nw")
        self.sec_canvas.configure(yscrollcommand=self.sec_scrollbar.set)

        self.sec_canvas.pack(side="left", fill="both", expand=True)
        self.sec_scrollbar.pack(side="right", fill="y")

        self.sec_canvas.bind_all("<MouseWheel>", self._on_sec_mousewheel)
        self.sec_canvas.bind("<Configure>", lambda e: self.sec_canvas.itemconfig(self.sec_canvas_window, width=e.width))

        self._refresh_dashboard_sections_view()

    def _on_sec_mousewheel(self, event):
        if self.active_tab == self.TAB_DASHBOARD and self.sec_canvas.winfo_exists():
            self.sec_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _refresh_dashboard_sections_view(self):
        for widget in self.sec_scroll_frame.winfo_children():
            widget.destroy()

        brand_colors = {
            "crypto": C_GOLD,
            "ai_usage": C_CORAL,
            "stocks": C_CYAN,
            "system": C_GREEN,
        }

        for s_idx, sec_id in enumerate(self.working_sections_order):
            sec_title = SECTION_TITLES.get(sec_id, sec_id.upper())
            sec_color = brand_colors.get(sec_id, C_TEXT_WHITE)

            # Section Box
            s_box = tk.LabelFrame(
                self.sec_scroll_frame,
                text=f" ─── {sec_title} ─── ",
                font=("Consolas", 8, "bold"),
                fg=sec_color,
                bg=C_PANEL_BG,
                highlightbackground=C_BORDER,
                highlightthickness=1,
                bd=0,
                padx=8,
                pady=6,
            )
            s_box.pack(fill="x", pady=4, padx=2)

            # Section Header Row (Enable Checkbox + Arrow Buttons)
            s_hdr = tk.Frame(s_box, bg=C_PANEL_BG)
            s_hdr.pack(fill="x", pady=(0, 4))

            cb_sec = tk.Checkbutton(
                s_hdr,
                text="SECTION ENABLED",
                variable=self.working_enabled_sections[sec_id],
                font=("Consolas", 8, "bold"),
                fg=C_TEXT_WHITE,
                bg=C_PANEL_BG,
                selectcolor="#0D121D",
                activebackground=C_PANEL_BG,
            )
            cb_sec.pack(side="left")

            # Section Reorder Arrow Buttons
            btn_up = tk.Button(
                s_hdr,
                text="▲",
                font=("Consolas", 7, "bold"),
                bg="#161F2E",
                fg=C_TEXT_WHITE,
                bd=1,
                relief="solid",
                width=3,
                command=lambda idx=s_idx: self._move_section(idx, -1),
            )
            btn_up.pack(side="right", padx=1)
            btn_down = tk.Button(
                s_hdr,
                text="▼",
                font=("Consolas", 7, "bold"),
                bg="#161F2E",
                fg=C_TEXT_WHITE,
                bd=1,
                relief="solid",
                width=3,
                command=lambda idx=s_idx: self._move_section(idx, 1),
            )
            btn_down.pack(side="right", padx=1)

            # Column Headers for Cards
            c_hdr = tk.Frame(s_box, bg="#0D121D", padx=6, pady=2)
            c_hdr.pack(fill="x", pady=(2, 4))
            tk.Label(c_hdr, text="CARD NAME", font=("Consolas", 7, "bold"), fg=C_TEXT_DIM, bg="#0D121D", width=22, anchor="w").pack(side="left")
            tk.Label(c_hdr, text="DESKTOP", font=("Consolas", 7, "bold"), fg=C_TEXT_DIM, bg="#0D121D", width=10, anchor="center").pack(side="left")
            tk.Label(c_hdr, text="MINITOO", font=("Consolas", 7, "bold"), fg=C_TEXT_DIM, bg="#0D121D", width=10, anchor="center").pack(side="left")
            tk.Label(c_hdr, text="ORDER", font=("Consolas", 7, "bold"), fg=C_TEXT_DIM, bg="#0D121D", width=8, anchor="e").pack(side="right")

            # Cards List in this Section
            cards = self.working_section_cards.get(sec_id, [])
            for c_idx, card_id in enumerate(cards):
                card_label = PAGE_LABELS.get(card_id, card_id.upper())
                c_row = tk.Frame(s_box, bg=C_PANEL_BG, padx=4, pady=2)
                c_row.pack(fill="x", pady=1)

                # Card Name
                tk.Label(
                    c_row,
                    text=f"• {card_label}",
                    font=("Consolas", 8),
                    fg=C_TEXT_WHITE,
                    bg=C_PANEL_BG,
                    width=22,
                    anchor="w",
                ).pack(side="left")

                # Desktop Visibility Checkbox
                if card_id not in self.working_enabled_cards:
                    self.working_enabled_cards[card_id] = tk.BooleanVar(value=True)
                cb_desk = tk.Checkbutton(
                    c_row,
                    text="Show",
                    variable=self.working_enabled_cards[card_id],
                    font=("Consolas", 7),
                    fg=C_GREEN,
                    bg=C_PANEL_BG,
                    selectcolor="#0D121D",
                    activebackground=C_PANEL_BG,
                    width=8,
                )
                cb_desk.pack(side="left", padx=4)

                # MiniToo Visibility Checkbox
                if card_id not in self.working_enabled_cards_minitoo:
                    self.working_enabled_cards_minitoo[card_id] = tk.BooleanVar(value=True)
                cb_mini = tk.Checkbutton(
                    c_row,
                    text="Show",
                    variable=self.working_enabled_cards_minitoo[card_id],
                    font=("Consolas", 7),
                    fg=C_CYAN,
                    bg=C_PANEL_BG,
                    selectcolor="#0D121D",
                    activebackground=C_PANEL_BG,
                    width=8,
                )
                cb_mini.pack(side="left", padx=4)

                # Card Order Arrow Buttons
                c_btn_down = tk.Button(
                    c_row,
                    text="▼",
                    font=("Consolas", 6, "bold"),
                    bg="#161F2E",
                    fg=C_TEXT_WHITE,
                    bd=1,
                    relief="solid",
                    width=2,
                    command=lambda sid=sec_id, idx=c_idx: self._move_card(sid, idx, 1),
                )
                c_btn_down.pack(side="right", padx=1)

                c_btn_up = tk.Button(
                    c_row,
                    text="▲",
                    font=("Consolas", 6, "bold"),
                    bg="#161F2E",
                    fg=C_TEXT_WHITE,
                    bd=1,
                    relief="solid",
                    width=2,
                    command=lambda sid=sec_id, idx=c_idx: self._move_card(sid, idx, -1),
                )
                c_btn_up.pack(side="right", padx=1)

    def _move_section(self, idx: int, delta: int):
        new_idx = idx + delta
        if 0 <= new_idx < len(self.working_sections_order):
            self.working_sections_order[idx], self.working_sections_order[new_idx] = (
                self.working_sections_order[new_idx],
                self.working_sections_order[idx],
            )
            self._refresh_dashboard_sections_view()

    def _move_card(self, sec_id: str, idx: int, delta: int):
        cards = self.working_section_cards.get(sec_id, [])
        new_idx = idx + delta
        if 0 <= new_idx < len(cards):
            cards[idx], cards[new_idx] = cards[new_idx], cards[idx]
            self._refresh_dashboard_sections_view()

    def _apply_preset_to_working_state(self, preset_name: str):
        self.config.apply_preset(preset_name)
        for s in ALL_SECTIONS:
            self.working_enabled_sections[s].set(self.config.enabled_sections[s])
        for c in ALL_PAGE_IDS:
            self.working_enabled_cards[c].set(self.config.enabled_cards[c])
        self.lbl_top_preset.config(text=f"ACTIVE PRESET: [ {self.config.active_preset} ]")
        self._refresh_dashboard_sections_view()

    # ==========================================================================
    # TAB 3: MINITOO (DEVICE, DISPLAY, CONTROLS, DIAGNOSTICS & ACTIONS)
    # ==========================================================================
    def _build_minitoo_tab(self):
        frame = tk.Frame(self.content_area, bg=C_BG)
        self.tab_frames[self.TAB_MINITOO] = frame

        # 1. Device Box
        dev_box = tk.LabelFrame(
            frame,
            text=" DEVICE & HARDWARE LINK ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        dev_box.pack(fill="x", pady=(0, 6))

        # Status row
        d_row1 = tk.Frame(dev_box, bg=C_PANEL_BG)
        d_row1.pack(fill="x", pady=2)
        tk.Label(d_row1, text="DEVICE STATUS:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=15, anchor="w").pack(side="left")
        self.lbl_mini_status = tk.Label(d_row1, text="CONNECTING...", font=("Consolas", 8, "bold"), fg=C_AMBER, bg="#1B2232", padx=6)
        self.lbl_mini_status.pack(side="left")

        # Port row
        d_row2 = tk.Frame(dev_box, bg=C_PANEL_BG)
        d_row2.pack(fill="x", pady=2)
        tk.Label(d_row2, text="PORT (COM):", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=15, anchor="w").pack(side="left")
        available_ports = ["AUTO"] + [p["device"] for p in get_all_com_ports()]
        if self.config.minitoo_port not in available_ports:
            available_ports.append(self.config.minitoo_port)
        om_port = tk.OptionMenu(d_row2, self.var_minitoo_port, *available_ports)
        om_port.config(bg="#0D121D", fg=C_CYAN, font=("Consolas", 8, "bold"), highlightthickness=1, highlightbackground=C_BORDER)
        om_port["menu"].config(bg="#0D121D", fg=C_TEXT_WHITE, font=("Consolas", 8))
        om_port.pack(side="left", padx=2)

        # Mode row
        d_row3 = tk.Frame(dev_box, bg=C_PANEL_BG)
        d_row3.pack(fill="x", pady=2)
        tk.Label(d_row3, text="TRANSPORT MODE:", font=("Consolas", 8, "bold"), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=15, anchor="w").pack(side="left")
        om_mode = tk.OptionMenu(d_row3, self.var_bt_mode, "NORMAL", "LOW_INTERFERENCE")
        om_mode.config(bg="#0D121D", fg=C_GOLD, font=("Consolas", 8, "bold"), highlightthickness=1, highlightbackground=C_BORDER)
        om_mode["menu"].config(bg="#0D121D", fg=C_TEXT_WHITE, font=("Consolas", 8))
        om_mode.pack(side="left", padx=2)

        tk.Label(
            dev_box,
            text="LOW INTERFERENCE reduces knob queries & Channel 5 checks to prevent Bluetooth audio stutter.",
            font=("Consolas", 7),
            fg=C_TEXT_DIM,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=(4, 0))

        # 2. Display & Rotation Box
        rot_box = tk.LabelFrame(
            frame,
            text=" DISPLAY ROTATION ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        rot_box.pack(fill="x", pady=6)

        r_sub1 = tk.Frame(rot_box, bg=C_PANEL_BG)
        r_sub1.pack(fill="x", pady=2)
        tk.Checkbutton(
            r_sub1,
            text="AUTO CYCLE PAGES",
            variable=self.var_autocycle,
            font=("Consolas", 8, "bold"),
            fg=C_GREEN,
            bg=C_PANEL_BG,
            selectcolor="#0D121D",
            activebackground=C_PANEL_BG,
        ).pack(side="left")

        tk.Label(r_sub1, text="ROTATION DWELL:", font=("Consolas", 8), fg=C_TEXT_MUTED, bg=C_PANEL_BG).pack(side="left", padx=(20, 4))
        ent_dwell = tk.Entry(r_sub1, textvariable=self.var_rotation, width=5, font=("Consolas", 8), bg="#0D121D", fg=C_TEXT_WHITE)
        ent_dwell.pack(side="left")
        tk.Label(r_sub1, text="sec", font=("Consolas", 8), fg=C_TEXT_DIM, bg=C_PANEL_BG).pack(side="left", padx=2)

        # 3. Hardware Controls Box
        ctrl_box = tk.LabelFrame(
            frame,
            text=" PHYSICAL CONTROLS (ROTARY KNOB / BUTTONS) ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        ctrl_box.pack(fill="x", pady=6)

        c_sub1 = tk.Frame(ctrl_box, bg=C_PANEL_BG)
        c_sub1.pack(fill="x", pady=2)
        tk.Checkbutton(
            c_sub1,
            text="KNOB NAVIGATION (Turns = Next/Prev Page)",
            variable=self.var_knob_enabled,
            font=("Consolas", 8),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
            selectcolor="#0D121D",
            activebackground=C_PANEL_BG,
        ).pack(side="left")

        tk.Label(c_sub1, text="POLL RATE:", font=("Consolas", 8), fg=C_TEXT_MUTED, bg=C_PANEL_BG).pack(side="left", padx=(16, 4))
        om_poll = tk.OptionMenu(c_sub1, self.var_poll_rate, "AUTO", "2Hz", "3Hz", "4Hz", "5Hz")
        om_poll.config(bg="#0D121D", fg=C_GOLD, font=("Consolas", 8), highlightthickness=1, highlightbackground=C_BORDER)
        om_poll["menu"].config(bg="#0D121D", fg=C_TEXT_WHITE, font=("Consolas", 8))
        om_poll.pack(side="left")

        # 4. Live Telemetry & Diagnostics Box
        diag_box = tk.LabelFrame(
            frame,
            text=" LIVE BLUETOOTH TRAFFIC & DIAGNOSTICS ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=6,
        )
        diag_box.pack(fill="x", pady=6)

        d_grid = tk.Frame(diag_box, bg=C_PANEL_BG)
        d_grid.pack(fill="x")

        # Left Column: Rates
        col1 = tk.Frame(d_grid, bg=C_PANEL_BG)
        col1.pack(side="left", fill="both", expand=True)

        self._diag_status_labels["frames_min"] = self._create_diag_row(col1, "Frames / min:", "0")
        self._diag_status_labels["traffic_min"] = self._create_diag_row(col1, "Traffic Rate:", "0.0 KB/min")
        self._diag_status_labels["writes_min"] = self._create_diag_row(col1, "SPP Writes / min:", "0")

        # Right Column: Controls & Health
        col2 = tk.Frame(d_grid, bg=C_PANEL_BG)
        col2.pack(side="right", fill="both", expand=True)

        self._diag_status_labels["knob_polls"] = self._create_diag_row(col2, "Knob Polls / sec:", "0.0 Hz")
        self._diag_status_labels["reconnects"] = self._create_diag_row(col2, "Reconnects:", "0")
        self._diag_status_labels["last_error"] = self._create_diag_row(col2, "Last Error:", "None")

        # Action Buttons Row
        btn_bar = tk.Frame(frame, bg=C_BG)
        btn_bar.pack(fill="x", pady=(8, 2))

        tk.Button(
            btn_bar,
            text="[ 🔄 TEST DISPLAY ]",
            font=("Consolas", 8, "bold"),
            bg="#102538",
            fg=C_CYAN,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=8,
            pady=3,
            command=self._do_test_display,
        ).pack(side="left", padx=2)

        tk.Button(
            btn_bar,
            text="[ 🔌 RECONNECT ]",
            font=("Consolas", 8, "bold"),
            bg="#2A1E10",
            fg=C_AMBER,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=8,
            pady=3,
            command=self._do_reconnect,
        ).pack(side="left", padx=4)

        tk.Button(
            btn_bar,
            text="[ 📋 COPY DIAGNOSTICS ]",
            font=("Consolas", 8, "bold"),
            bg="#161F2E",
            fg=C_GREEN,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=8,
            pady=3,
            command=self._do_copy_diagnostics,
        ).pack(side="right", padx=2)

        self.lbl_copy_msg = tk.Label(btn_bar, text="", font=("Consolas", 7), fg=C_GREEN, bg=C_BG)
        self.lbl_copy_msg.pack(side="right", padx=4)

    def _create_diag_row(self, parent: tk.Widget, label_text: str, default_val: str) -> tk.Label:
        row = tk.Frame(parent, bg=C_PANEL_BG)
        row.pack(fill="x", pady=1)
        tk.Label(row, text=label_text, font=("Consolas", 7), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=18, anchor="w").pack(side="left")
        lbl = tk.Label(row, text=default_val, font=("Consolas", 7, "bold"), fg=C_TEXT_WHITE, bg=C_PANEL_BG, anchor="w")
        lbl.pack(side="left")
        return lbl

    def _do_test_display(self):
        if self.minitoo and hasattr(self.minitoo, "test_display"):
            self.minitoo.test_display()
            self.lbl_copy_msg.config(text="Test frame dispatched!", fg=C_CYAN)
        else:
            self.lbl_copy_msg.config(text="Hardware link unavailable", fg=C_AMBER)

    def _do_reconnect(self):
        if self.minitoo and hasattr(self.minitoo, "trigger_reconnect"):
            self.minitoo.trigger_reconnect()
            self.lbl_copy_msg.config(text="Reconnect cycle triggered", fg=C_AMBER)

    def _do_copy_diagnostics(self):
        if self.minitoo and hasattr(self.minitoo, "format_diagnostics_report"):
            report = self.minitoo.format_diagnostics_report()
        else:
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")
            report = (
                f"=== MINITOO BLUETOOTH TRANSPORT DIAGNOSTICS ===\n"
                f"Timestamp:             {now_str}\n"
                f"Connection Status:     {self.config.minitoo_port}\n"
                f"Transport Mode:        {self.var_bt_mode.get()}\n"
                f"Knob Navigation:       {'ENABLED' if self.var_knob_enabled.get() else 'DISABLED'}\n"
                f"================================================\n"
            )
        try:
            self.clipboard_clear()
            self.clipboard_append(report)
            self.lbl_copy_msg.config(text="Copied to clipboard!", fg=C_GREEN)
        except Exception as e:
            self.lbl_copy_msg.config(text=f"Copy error: {e}", fg=C_RED)

    def _update_diagnostics_display(self):
        if not self._poll_active:
            return
        if self.minitoo and hasattr(self.minitoo, "get_diagnostics"):
            d = self.minitoo.get_diagnostics()
            st_text = d.get("status", "DISCONNECTED")
            st_col = C_GREEN if st_text == "CONNECTED" else C_AMBER
            self.lbl_mini_status.config(text=f"{st_text} ({d.get('port', 'AUTO')})", fg=st_col)

            if "frames_min" in self._diag_status_labels:
                self._diag_status_labels["frames_min"].config(text=str(d.get("frames_per_min", 0)))
                self._diag_status_labels["traffic_min"].config(text=f"{d.get('kb_per_min', 0.0)} KB/min")
                self._diag_status_labels["writes_min"].config(text=str(d.get("writes_per_min", 0)))
                self._diag_status_labels["knob_polls"].config(text=f"{d.get('knob_polls_per_sec', 0.0):.1f} Hz")
                self._diag_status_labels["reconnects"].config(text=str(d.get("reconnect_count", 0)))
                err = d.get("last_error") or "None"
                self._diag_status_labels["last_error"].config(text=err if len(err) < 25 else err[:22] + "...")
        elif self.state:
            conn = self.state.minitoo_connected
            self.lbl_mini_status.config(text="CONNECTED" if conn else "DISCONNECTED", fg=C_GREEN if conn else C_AMBER)

    def _schedule_diagnostics_refresh(self):
        if self._poll_active:
            self._update_diagnostics_display()
            self.after(1000, self._schedule_diagnostics_refresh)

    # ==========================================================================
    # TAB 4: INTEGRATIONS (CLAUDE, DGX, GIT, STOCKS, DITOO)
    # ==========================================================================
    def _build_integrations_tab(self):
        frame = tk.Frame(self.content_area, bg=C_BG)
        self.tab_frames[self.TAB_INTEGRATIONS] = frame

        # Claude Multi-Account
        c_box = tk.LabelFrame(
            frame,
            text=" ANTHROPIC CLAUDE CODE INTEGRATION ",
            font=("Consolas", 8, "bold"),
            fg=C_CORAL,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        c_box.pack(fill="x", pady=(0, 6))

        tk.Label(
            c_box,
            text="Multi-account isolation supported via distinct CLAUDE_CONFIG_DIR environments.",
            font=("Consolas", 7),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=(0, 4))

        tk.Button(
            c_box,
            text="[ OPEN CLAUDE ACCOUNTS & DIAGNOSTICS ]",
            font=("Consolas", 8, "bold"),
            bg="#2A1A14",
            fg=C_CORAL,
            bd=1,
            relief="solid",
            cursor="hand2",
            padx=8,
            pady=3,
            command=self._show_claude_diagnostics,
        ).pack(anchor="w", pady=2)

        # DGX Spark & Workspace
        s_box = tk.LabelFrame(
            frame,
            text=" DGX SPARK & ACTIVE REPOSITORY ",
            font=("Consolas", 8, "bold"),
            fg=C_GREEN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        s_box.pack(fill="x", pady=6)

        dgx_row = tk.Frame(s_box, bg=C_PANEL_BG)
        dgx_row.pack(fill="x", pady=2)
        tk.Label(dgx_row, text="DGX HOST / IP:", font=("Consolas", 8), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=16, anchor="w").pack(side="left")
        tk.Entry(dgx_row, textvariable=self.var_dgx, font=("Consolas", 8), bg="#0D121D", fg=C_TEXT_WHITE, width=18).pack(side="left")

        repo_row = tk.Frame(s_box, bg=C_PANEL_BG)
        repo_row.pack(fill="x", pady=2)
        tk.Label(repo_row, text="WORKSPACE PATH:", font=("Consolas", 8), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=16, anchor="w").pack(side="left")
        tk.Entry(repo_row, textvariable=self.var_repo, font=("Consolas", 8), bg="#0D121D", fg=C_TEXT_WHITE, width=32).pack(side="left")

        # Market & Ditoo
        m_box = tk.LabelFrame(
            frame,
            text=" STOCKS & DITOO 16x16 INTEGRATION ",
            font=("Consolas", 8, "bold"),
            fg=C_GOLD,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        m_box.pack(fill="x", pady=6)

        tk.Label(
            m_box,
            text="Market Data Provider: YahooFinance (Free quotes & intraday volatility)",
            font=("Consolas", 7),
            fg=C_TEXT_MUTED,
            bg=C_PANEL_BG,
        ).pack(anchor="w", pady=2)

        d_row = tk.Frame(m_box, bg=C_PANEL_BG)
        d_row.pack(fill="x", pady=2)
        tk.Label(d_row, text="DITOO TICKERS:", font=("Consolas", 8), fg=C_TEXT_MUTED, bg=C_PANEL_BG, width=16, anchor="w").pack(side="left")
        tk.Entry(d_row, textvariable=self.var_ditoo_tickers, font=("Consolas", 8), bg="#0D121D", fg=C_TEXT_WHITE, width=32).pack(side="left")

    def _show_claude_diagnostics(self):
        ClaudeAccountsDialog(self, self.config)

    # ==========================================================================
    # TAB 5: ADVANCED (PROTOCOL, LOGS, RE-ENTRY & RESET)
    # ==========================================================================
    def _build_advanced_tab(self):
        frame = tk.Frame(self.content_area, bg=C_BG)
        self.tab_frames[self.TAB_ADVANCED] = frame

        # Architecture & Specs
        a_box = tk.LabelFrame(
            frame,
            text=" PROTOCOL ARCHITECTURE & BLUETOOTH COEXISTENCE ",
            font=("Consolas", 8, "bold"),
            fg=C_CYAN,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        a_box.pack(fill="x", pady=(0, 6))

        spec_text = (
            "• Transport: Bluetooth Classic SPP (RFCOMM) at 115200 baud\n"
            "• Display Resolution: 160x128 pixels (IPS LCD, Custom Channel 5)\n"
            "• Frame Diffing: Transmits only when frame payload hash changes\n"
            "• Bluetooth Coexistence: LOW INTERFERENCE mode caps polling to ~2.5Hz\n"
            "  and extends Channel 5 check interval to 120s to prevent A2DP speaker dropouts."
        )
        tk.Label(
            a_box,
            text=spec_text,
            font=("Consolas", 7),
            fg=C_TEXT_WHITE,
            bg=C_PANEL_BG,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=2)

        # Maintenance Tools
        m_box = tk.LabelFrame(
            frame,
            text=" MAINTENANCE ACTIONS ",
            font=("Consolas", 8, "bold"),
            fg=C_AMBER,
            bg=C_PANEL_BG,
            highlightbackground=C_BORDER,
            highlightthickness=1,
            bd=0,
            padx=12,
            pady=8,
        )
        m_box.pack(fill="x", pady=6)

        m_row = tk.Frame(m_box, bg=C_PANEL_BG)
        m_row.pack(fill="x", pady=2)

        def _force_ch5():
            if self.minitoo and hasattr(self.minitoo, "force_channel_5"):
                ok = self.minitoo.force_channel_5()
                if ok:
                    self.lbl_adv_msg.config(text="Channel 5 re-entered successfully", fg=C_GREEN)
                else:
                    self.lbl_adv_msg.config(text="Device not connected", fg=C_AMBER)
            else:
                self.lbl_adv_msg.config(text="Device not connected", fg=C_AMBER)

        tk.Button(
            m_row,
            text="[ FORCE CHANNEL 5 RE-ENTRY ]",
            font=("Consolas", 8),
            bg="#161F2E",
            fg=C_CYAN,
            bd=1,
            relief="solid",
            command=_force_ch5,
        ).pack(side="left", padx=2)

        def _reset_defaults():
            self.working_sections_order = list(ALL_SECTIONS)
            self.working_enabled_sections = {s: tk.BooleanVar(value=True) for s in ALL_SECTIONS}
            self.working_section_cards = {s: list(DEFAULT_SECTION_CARDS[s]) for s in ALL_SECTIONS}
            self.working_enabled_cards = {c: tk.BooleanVar(value=True) for c in ALL_PAGE_IDS}
            self.working_enabled_cards_minitoo = {c: tk.BooleanVar(value=True) for c in ALL_PAGE_IDS}
            self.var_minitoo_port.set("AUTO")
            self.var_bt_mode.set("NORMAL")
            self.var_poll_rate.set("AUTO")
            self.var_rotation.set("4.0")
            self.var_autocycle.set(False)
            self._refresh_dashboard_sections_view()
            self.lbl_adv_msg.config(text="All settings restored to defaults", fg=C_GREEN)

        tk.Button(
            m_row,
            text="[ RESET TO DEFAULTS ]",
            font=("Consolas", 8),
            bg="#2A1616",
            fg=C_RED,
            bd=1,
            relief="solid",
            command=_reset_defaults,
        ).pack(side="left", padx=8)

        self.lbl_adv_msg = tk.Label(m_box, text="", font=("Consolas", 7), fg=C_GREEN, bg=C_PANEL_BG)
        self.lbl_adv_msg.pack(anchor="w", pady=(4, 0))

    # ==========================================================================
    # SAVE & PERSISTENCE
    # ==========================================================================
    def _save_and_close(self):
        self._poll_active = False

        # Sections and cards
        self.config.sections_order = list(self.working_sections_order)
        self.config.enabled_sections = {s: self.working_enabled_sections[s].get() for s in ALL_SECTIONS}
        self.config.section_cards = {s: list(self.working_section_cards[s]) for s in ALL_SECTIONS}
        self.config.enabled_cards = {c: self.working_enabled_cards[c].get() for c in ALL_PAGE_IDS}
        self.config.enabled_cards_minitoo = {c: self.working_enabled_cards_minitoo[c].get() for c in ALL_PAGE_IDS}

        # Keep enabled_pages in sync with enabled_cards
        self.config.enabled_pages = [c for c in ALL_PAGE_IDS if self.config.enabled_cards.get(c, True)]

        # General
        self.config.start_with_windows = False
        self.config.launch_minimized = self.var_minimized.get()
        self.config.default_preset = self.var_default_preset.get().strip() or PRESET_ALL
        self.config.desktop_refresh_mode = self.var_refresh_mode.get().strip() or "standard"
        self.config.ui_scale = self.var_ui_scale.get().strip() or "AUTO"
        ui_scale.update_setting(self.config.ui_scale)

        # MiniToo
        self.config.minitoo_port = self.var_minitoo_port.get().strip() or "AUTO"
        self.config.minitoo_bt_mode = self.var_bt_mode.get().strip() or "NORMAL"
        self.config.auto_cycle = self.var_autocycle.get()
        try:
            self.config.rotation_interval = float(self.var_rotation.get())
        except ValueError:
            self.config.rotation_interval = 4.0
        self.config.minitoo_knob_enabled = self.var_knob_enabled.get()
        self.config.minitoo_poll_rate = self.var_poll_rate.get().strip() or "AUTO"

        # Integrations
        self.config.dgx_host = self.var_dgx.get().strip()
        self.config.coding_repo_path = self.var_repo.get().strip() or "."
        raw_tickers = self.var_ditoo_tickers.get()
        self.config.ditoo_stock_tickers = [t.strip().upper() for t in raw_tickers.split(",") if t.strip()]

        self.config.save()
        self.destroy()

        if self.on_save_callback:
            self.on_save_callback(self.config)

