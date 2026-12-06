#!/usr/bin/env python3
"""
Capture an authentic screenshot of the real running Tkinter AI Desk Dashboard
with the central Physical MiniToo Device Preview Hero using clean demo data
(zero private emails, tokens, or personal hostnames).
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

tmp_dir = tempfile.mkdtemp(prefix="aidesk_shot_")
os.environ["AI_DESK_DATA_DIR"] = tmp_dir

import ctypes
import tkinter as tk
from PIL import Image

from config import DashboardConfig
from models import PageData, MetricItem, StockQuote
import dashboard_app


def main():
    cfg = DashboardConfig(
        target_device="minitoo",
        minitoo_port="COM14",
        last_selected_page="gemini",
        first_run_completed=True,
        ui_scale="100%",
        window_width=1380,
        window_height=880,
        window_x=80,
        window_y=50,
    )
    cfg.apply_preset("ALL")
    cfg.save()

    # Prevent screenshot helper from touching live hardware or network
    dashboard_app.DataEngine.start = lambda self: None
    dashboard_app.MiniTooController.start = lambda self: None
    dashboard_app.DitooController.start = lambda self: None

    root = tk.Tk()
    app = dashboard_app.DesktopDashboardApp(root)

    app.minitoo.port = "COM5"
    app.state.set_minitoo_status(True, "MINITOO ● CONNECTED (COM5)", "CONNECTED")

    # Populate clean, truthful demo pages (zero personal identifiers)
    demo_pages = [
        PageData(
            page_id="codex", title="CODEX", badge="LIVE", badge_color="green",
            primary_metric=MetricItem("5H LEFT", "82% LEFT", pct=82.0, reset="3H 10M", authority="AUTHORITATIVE", remaining_pct=82.0),
            secondary_metric=MetricItem("WEEK LEFT", "74% LEFT", pct=74.0, reset="4D", authority="AUTHORITATIVE", remaining_pct=74.0),
            footer_left="OPENAI CODEX", source_info="Codex Auth API (Live)",
        ),
        PageData(
            page_id="gemini", title="GEMINI", badge="ACTIVE", badge_color="blue",
            primary_metric=MetricItem("PRO LEFT", "92% LEFT", pct=92.0, reset="18H", authority="AUTHORITATIVE", remaining_pct=92.0),
            secondary_metric=MetricItem("FLASH LEFT", "96% LEFT", pct=96.0, reset="18H", authority="AUTHORITATIVE", remaining_pct=96.0),
            footer_left="ANTIGRAVITY", source_info="Antigravity /usage (Live)",
        ),
        PageData(
            page_id="claude", title="CLAUDE", badge="READY", badge_color="amber",
            primary_metric=MetricItem("5H LEFT", "N/A", pct=None, authority="UNAVAILABLE"),
            secondary_metric=MetricItem("WEEK LEFT", "N/A", pct=None, authority="UNAVAILABLE"),
            footer_left="PRO · OAUTH", source_info="Local Profile Diagnostics (Quota N/A)",
        ),
        PageData(
            page_id="btc", title="BITCOIN", badge="+3.4%", badge_color="green",
            primary_metric=MetricItem("BTC/USD", "$98,420", pct=74.0, reset="+3.4%", authority="AUTHORITATIVE"),
            sparkline_data=[95100, 95400, 95900, 95600, 96300, 96800, 97400, 97200, 97900, 98420],
            sparkline_change="+3.4%", sparkline_high="$98.9K", sparkline_low="$94.8K",
            footer_left="COINGECKO", source_info="CoinGecko Public API (Live)",
        ),
        PageData(
            page_id="eth", title="ETHEREUM", badge="+2.1%", badge_color="green",
            primary_metric=MetricItem("ETH/USD", "$3,410", pct=66.0, reset="+2.1%", authority="AUTHORITATIVE"),
            sparkline_data=[3320, 3335, 3310, 3340, 3360, 3355, 3380, 3395, 3402, 3410],
            sparkline_change="+2.1%", sparkline_high="$3.45K", sparkline_low="$3.29K",
            footer_left="COINGECKO", source_info="CoinGecko Public API (Live)",
        ),
        PageData(
            page_id="sol", title="SOLANA", badge="+4.8%", badge_color="green",
            primary_metric=MetricItem("SOL/USD", "$218.40", pct=80.0, reset="+4.8%", authority="AUTHORITATIVE"),
            sparkline_data=[206, 208, 209, 211, 210, 213, 215, 214, 217, 218.4],
            sparkline_change="+4.8%", sparkline_high="$221", sparkline_low="$205",
            footer_left="COINGECKO", source_info="CoinGecko Public API (Live)",
        ),
        PageData(
            page_id="doge", title="DOGECOIN", badge="+1.9%", badge_color="green",
            primary_metric=MetricItem("DOGE/USD", "$0.3820", pct=58.0, reset="+1.9%", authority="AUTHORITATIVE"),
            sparkline_data=[0.371, 0.374, 0.372, 0.376, 0.378, 0.377, 0.380, 0.381, 0.382],
            sparkline_change="+1.9%", sparkline_high="$0.39", sparkline_low="$0.37",
            footer_left="COINGECKO", source_info="CoinGecko Public API (Live)",
        ),
        PageData(
            page_id="pepe", title="PEPE", badge="-0.6%", badge_color="red",
            primary_metric=MetricItem("PEPE/USD", "$0.0000182", pct=44.0, reset="-0.6%", authority="AUTHORITATIVE"),
            sparkline_data=[185, 184, 186, 183, 184, 182, 181, 183, 182],
            sparkline_change="-0.6%", sparkline_high="$19u", sparkline_low="$18u",
            footer_left="COINGECKO", source_info="CoinGecko Public API (Live)",
        ),
        PageData(
            page_id="local_pc", title="LOCAL PC", badge="ONLINE", badge_color="green",
            primary_metric=MetricItem("GPU", "62%", pct=62.0, reset="58C", authority="AUTHORITATIVE"),
            secondary_metric=MetricItem("RAM", "48%", pct=48.0, reset="31/64G", authority="AUTHORITATIVE"),
            extra_metrics=[MetricItem("CPU", "34%", pct=34.0, authority="AUTHORITATIVE")],
            footer_left="NVIDIA-SMI", source_info="nvidia-smi + psutil (Live)",
        ),
        PageData(
            page_id="dgx_spark", title="AI GPU NODE", badge="ONLINE", badge_color="green",
            primary_metric=MetricItem("GPU LOAD", "84%", pct=84.0, reset="52C", authority="AUTHORITATIVE"),
            secondary_metric=MetricItem("UNIFIED MEM", "42/128G", pct=33.0, reset="33%", authority="AUTHORITATIVE"),
            footer_left="SSH NODE", source_info="SSH Telemetry (Optional)",
        ),
        PageData(
            page_id="services", title="SERVICES", badge="3/3 UP", badge_color="green",
            items_list=[
                {"name": "Local LLM", "status": "UP", "ok": True},
                {"name": "SSH Node", "status": "UP", "ok": True},
                {"name": "API Gateway", "status": "UP", "ok": True},
            ],
            footer_left="TCP PROBE", source_info="TCP Socket Probes",
        ),
        PageData(
            page_id="coding", title="CODING", badge="CLEAN", badge_color="green",
            primary_metric=MetricItem("BRANCH", "main", authority="CALCULATED"),
            secondary_metric=MetricItem("REPO", "Divoom-display", authority="CALCULATED"),
            footer_left="GIT STATUS", source_info="Local Git Workspace",
        ),
        PageData(
            page_id="ai_activity", title="AI ACTIVITY", badge="2 ACTIVE", badge_color="blue",
            items_list=[
                {"name": "Codex CLI", "status": "ACTIVE", "ok": True},
                {"name": "Gemini", "status": "ACTIVE", "ok": True},
                {"name": "Claude Code", "status": "IDLE", "ok": False},
            ],
            footer_left="PROCESSES", source_info="Local Process Table",
        ),
    ]
    for p in demo_pages:
        app.state.update_page(p.page_id, p)

    app.state.minitoo_active_page = "gemini"
    app._render_gui()
    root.lift()
    root.attributes("-topmost", True)
    root.update_idletasks()
    root.update()

    def _capture_hwnd(hwnd: int, w: int, h: int) -> Image.Image:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hdc_win = user32.GetWindowDC(hwnd)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
        gdi32.SelectObject(hdc_mem, hbmp)
        # PW_RENDERFULLCONTENT = 2
        user32.PrintWindow(hwnd, hdc_mem, 2)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)
        img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hwnd, hdc_win)
        return img

    def _grab():
        root.update()
        hwnd = root.winfo_id()
        # Get outer frame HWND on Windows
        parent_hwnd = ctypes.windll.user32.GetParent(hwnd) or hwnd
        w = root.winfo_width()
        h = root.winfo_height()
        out_path = ROOT / "assets" / "screenshots" / "desktop-hero-device-preview.png"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img = _capture_hwnd(parent_hwnd, w, h)
        img.save(out_path)
        print(f"Saved real UI screenshot -> {out_path} ({img.size[0]}x{img.size[1]})")
        app._on_close()

    root.after(450, _grab)
    root.mainloop()


if __name__ == "__main__":
    main()
