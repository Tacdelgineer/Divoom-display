#!/usr/bin/env python3
"""
Centralized UI Scale, Option B Design Tokens, and High-DPI Management for AI Desk Dashboard.
Provides:
- Per-Monitor-V2 DPI awareness initialization for Windows.
- System DPI discovery and fallback logic.
- Configurable scale settings: AUTO, 100%, 125%, 150%, 175%, 200%.
- Option B (Linear + TradingView) dark graphite color tokens and Segoe UI / monospace typography.
"""
from __future__ import annotations

import sys
from typing import Tuple, List

UI_SCALE_OPTIONS: List[str] = ["AUTO", "100%", "125%", "150%", "175%", "200%"]

# ==============================================================================
# OPTION B DESIGN TOKENS — MODERN INFORMATION-DENSE DEVELOPER DASHBOARD
# ==============================================================================
UI_FONT_SANS = "Segoe UI"
UI_FONT_MONO = "Consolas"

PALETTE = {
    "bg_base": "#0B0D10",
    "bg_sidebar": "#0D1015",
    "bg_topbar": "#0E1116",
    "bg_panel": "#101318",
    "bg_panel_hdr": "#13171E",
    "bg_hover": "#151A22",
    "bg_active": "#162235",
    "bg_input": "#0C0F14",
    "bg_bezel": "#161B24",
    "bg_btn": "#151921",
    "bg_btn_hover": "#1B212C",
    "border": "#1E242F",
    "border_subtle": "#181D26",
    "border_hover": "#334155",
    "border_bezel": "#273040",
    "text_primary": "#E8ECF2",
    "text_bright": "#F8FAFC",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "text_dim": "#475569",
    "accent": "#3B82F6",
    "accent_btn": "#2563EB",
    "accent_btn_hover": "#1D4ED8",
    "accent_soft": "#93C5FD",
    "accent_bg": "#1D2D49",
    "green": "#22C55E",
    "green_text": "#4ADE80",
    "green_bg": "#102218",
    "green_border": "#1B3D2A",
    "red": "#EF4444",
    "red_text": "#F87171",
    "red_bg": "#271316",
    "red_border": "#4D2126",
    "amber": "#F59E0B",
    "amber_text": "#FBBF24",
    "amber_bg": "#231B10",
    "amber_border": "#473317",
    "track_bg": "#1D232E",
}

_DPI_INITIALIZED = False


def enable_high_dpi_awareness() -> bool:
    """
    Enable High-DPI awareness on Windows before creating the Tk GUI root.
    Prefers Per-Monitor-V2 awareness (Windows 10 1703+), falling back to
    Per-Monitor-V1 (Windows 8.1+) or System-DPI (Windows Vista+).
    Safe no-op on non-Windows platforms.
    """
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return True

    _DPI_INITIALIZED = True
    try:
        import ctypes
        try:
            res = ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            if res:
                return True
        except Exception:
            pass

        try:
            res = ctypes.windll.shcore.SetProcessDpiAwareness(2)
            if res == 0:
                return True
        except Exception:
            pass

        try:
            ctypes.windll.user32.SetProcessDPIAware()
            return True
        except Exception:
            pass
    except Exception:
        pass
    return False


def get_system_dpi_scale() -> float:
    """
    Query the operating system's current display scaling ratio.
    Returns 1.0 for 96 DPI (100%), 1.25 for 120 DPI (125%), 1.5 for 144 DPI (150%), etc.
    """
    if sys.platform != "win32":
        return 1.0

    try:
        import ctypes
        try:
            dpi = ctypes.windll.user32.GetDpiForSystem()
            if dpi and dpi > 0:
                return round(dpi / 96.0, 2)
        except Exception:
            pass

        try:
            hdc = ctypes.windll.user32.GetDC(0)
            if hdc:
                LOGPIXELSX = 88
                dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, LOGPIXELSX)
                ctypes.windll.user32.ReleaseDC(0, hdc)
                if dpi and dpi > 0:
                    return round(dpi / 96.0, 2)
        except Exception:
            pass
    except Exception:
        pass
    return 1.0


class UiScale:
    """
    Centralized design token and scaling engine for desktop rendering.
    Uses Segoe UI for desktop chrome and Consolas strictly for tabular numeric data.
    """

    def __init__(self, scale_setting: str = "AUTO"):
        self.scale_setting = scale_setting if scale_setting in UI_SCALE_OPTIONS else "AUTO"
        self.system_scale = get_system_dpi_scale()
        self.factor = self._resolve_factor()

    def _resolve_factor(self) -> float:
        if self.scale_setting == "100%":
            return 1.0
        elif self.scale_setting == "125%":
            return 1.25
        elif self.scale_setting == "150%":
            return 1.50
        elif self.scale_setting == "175%":
            return 1.75
        elif self.scale_setting == "200%":
            return 2.00
        else:
            return max(1.0, min(2.0, self.system_scale))

    def update_setting(self, new_setting: str) -> None:
        self.scale_setting = new_setting if new_setting in UI_SCALE_OPTIONS else "AUTO"
        self.system_scale = get_system_dpi_scale()
        self.factor = self._resolve_factor()

    def s(self, px: int) -> int:
        """Scale an integer pixel value by the current scale factor."""
        if px == 0:
            return 0
        val = int(round(px * self.factor))
        return max(1, val) if px > 0 else val

    # Typography helpers (pixel-negative sizes on Tk avoid double-scaling under DPI awareness,
    # while positive point sizes remain compatible with existing Tk dialogs; we use scaled points)
    def font(self, size: int, weight: str = "normal", family: str = UI_FONT_SANS) -> Tuple[str, int, str]:
        """Produce a scaled Tkinter font descriptor."""
        scaled_size = max(7, int(round(size * self.factor)))
        return (family, scaled_size, weight)

    def sans(self, size: int, weight: str = "normal") -> Tuple[str, int, str]:
        return self.font(size, weight, UI_FONT_SANS)

    def mono(self, size: int, weight: str = "normal") -> Tuple[str, int, str]:
        return self.font(size, weight, UI_FONT_MONO)

    # Semantic Typography Tokens
    @property
    def f_app_title(self) -> Tuple[str, int, str]:
        return self.sans(10, "bold")

    @property
    def f_page_title(self) -> Tuple[str, int, str]:
        return self.sans(13, "bold")

    @property
    def f_section_title(self) -> Tuple[str, int, str]:
        return self.sans(10, "bold")

    @property
    def f_card_title(self) -> Tuple[str, int, str]:
        return self.sans(10, "bold")

    @property
    def f_primary_metric(self) -> Tuple[str, int, str]:
        return self.mono(15, "bold")

    @property
    def f_primary_metric_focus(self) -> Tuple[str, int, str]:
        return self.mono(22, "bold")

    @property
    def f_secondary_metric(self) -> Tuple[str, int, str]:
        return self.mono(10, "bold")

    @property
    def f_mono_body(self) -> Tuple[str, int, str]:
        return self.mono(9, "normal")

    @property
    def f_mono_meta(self) -> Tuple[str, int, str]:
        return self.mono(8, "normal")

    @property
    def f_badge(self) -> Tuple[str, int, str]:
        return self.sans(8, "bold")

    @property
    def f_body(self) -> Tuple[str, int, str]:
        return self.sans(9, "normal")

    @property
    def f_body_bold(self) -> Tuple[str, int, str]:
        return self.sans(9, "bold")

    @property
    def f_meta(self) -> Tuple[str, int, str]:
        return self.sans(8, "normal")

    @property
    def f_btn(self) -> Tuple[str, int, str]:
        return self.sans(9, "normal")

    @property
    def f_btn_bold(self) -> Tuple[str, int, str]:
        return self.sans(9, "bold")

    # Layout tokens (keep grid_margin/gap/card_min_w/card_max_w stable for responsive tests)
    @property
    def default_window_w(self) -> int:
        return self.s(1320)

    @property
    def default_window_h(self) -> int:
        return self.s(800)

    @property
    def min_window_w(self) -> int:
        return self.s(760)

    @property
    def min_window_h(self) -> int:
        return self.s(580)

    @property
    def header_height(self) -> int:
        return self.s(46)

    @property
    def sidebar_w(self) -> int:
        return self.s(176)

    @property
    def sidebar_collapsed_w(self) -> int:
        return self.s(50)

    @property
    def inspector_w(self) -> int:
        return self.s(278)

    @property
    def footer_height(self) -> int:
        return self.s(26)

    @property
    def grid_margin(self) -> int:
        return self.s(14)

    @property
    def gap(self) -> int:
        return self.s(10)

    @property
    def card_min_w(self) -> int:
        return self.s(260)

    @property
    def card_max_w(self) -> int:
        return self.s(420)

    @property
    def card_h(self) -> int:
        return self.s(150)

    @property
    def focus_card_h(self) -> int:
        return self.s(205)

    @property
    def btn_h(self) -> int:
        return self.s(28)


# Default global instance
ui_scale = UiScale("AUTO")
