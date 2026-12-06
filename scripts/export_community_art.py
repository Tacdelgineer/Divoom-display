#!/usr/bin/env python3
"""
Export 3 Tacdel-branded Divoom Community Gallery creations from the existing
AI Desk Dashboard renderer using 100% synthetic sample data (zero private usage,
zero account identifiers, zero real financial data).

Outputs to: community_exports/
  - 01_tacdel_ai_quota_hud/   (Recommended first upload)
  - 02_tacdel_market_ticker/
  - 03_tacdel_dev_rig_telemetry/
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from models import PageData, MetricItem, StockQuote
from renderer import render_dashboard_page, get_fonts


def _apply_tacdel_footer(img: Image.Image) -> Image.Image:
    """Stamp a subtle, crisp 'TACDEL' signature onto the bottom-right footer."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    fonts = get_fonts()
    # Clean dark pill on bottom-right covering the page counter cleanly
    draw.rectangle([80, 109, 126, 126], fill=(11, 15, 25))
    draw.text((86, 113), "TACDEL", font=fonts["badge"], fill=(0, 229, 255))
    return out


def _to_minitoo_160x128(img_128: Image.Image) -> Image.Image:
    """Center a 128x128 dashboard frame on the MiniToo's native 160x128 LCD canvas."""
    canvas = Image.new("RGB", (160, 128), (10, 14, 23))
    canvas.paste(img_128.convert("RGB"), (16, 0))
    draw = ImageDraw.Draw(canvas)
    # Subtle retro side accent rails
    draw.line([(14, 6), (14, 121)], fill=(25, 45, 70))
    draw.line([(145, 6), (145, 121)], fill=(25, 45, 70))
    return canvas


def _save_creation(out_dir: Path, slug: str, frames_128: List[Image.Image], duration_ms: int = 1800) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    branded = [_apply_tacdel_footer(f) for f in frames_128]

    # 1. Animated 128x128 GIF (MiniToo / 128px gallery)
    gif_128 = out_dir / f"{slug}_128x128.gif"
    branded[0].save(
        gif_128,
        save_all=True,
        append_images=branded[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
    )

    # 2. Animated 64x64 GIF (Pixoo-64 / 64px gallery)
    frames_64 = [f.resize((64, 64), Image.Resampling.LANCZOS) for f in branded]
    gif_64 = out_dir / f"{slug}_64x64.gif"
    frames_64[0].save(
        gif_64,
        save_all=True,
        append_images=frames_64[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
    )

    # 3. Static 160x128 PNG (Native MiniToo screen)
    png_160 = out_dir / f"{slug}_160x128.png"
    _to_minitoo_160x128(branded[0]).save(png_160)

    # 4. Static 128x128 PNG (First frame)
    png_128 = out_dir / f"{slug}_128x128.png"
    branded[0].save(png_128)

    # 5. Upscaled 3x contact sheet preview for human review
    scale = 3
    pad = 16
    w = len(branded) * (128 * scale) + (len(branded) + 1) * pad
    h = 128 * scale + 2 * pad
    sheet = Image.new("RGB", (w, h), (8, 11, 18))
    for i, f in enumerate(branded):
        up = f.resize((128 * scale, 128 * scale), Image.Resampling.NEAREST)
        sheet.paste(up, (pad + i * (128 * scale + pad), pad))
    sheet_path = out_dir / f"{slug}_preview_sheet.png"
    sheet.save(sheet_path)

    return {
        "gif_128": str(gif_128),
        "gif_64": str(gif_64),
        "png_160": str(png_160),
        "png_128": str(png_128),
        "preview": str(sheet_path),
    }


def build_creation_1_ai_quota_hud() -> List[Image.Image]:
    """Creation 1: Tacdel AI Quota HUD (100% synthetic sample data)."""
    claude_page = PageData(
        page_id="claude",
        title="CLAUDE",
        badge="SAMPLE",
        badge_color="green",
        primary_metric=MetricItem(label="5H LEFT", value="78% LEFT", pct=78.0, reset="3H 20M", remaining_pct=78.0),
        secondary_metric=MetricItem(label="WEEK LEFT", value="84% LEFT", pct=84.0, reset="4D", remaining_pct=84.0),
        footer_left="AI DESK",
    )
    codex_page = PageData(
        page_id="codex",
        title="CODEX",
        badge="SAMPLE",
        badge_color="green",
        primary_metric=MetricItem(label="5H LEFT", value="64% LEFT", pct=64.0, reset="2H 45M", remaining_pct=64.0),
        secondary_metric=MetricItem(label="WEEK LEFT", value="72% LEFT", pct=72.0, reset="5D", remaining_pct=72.0),
        footer_left="AI DESK",
    )
    gemini_page = PageData(
        page_id="gemini",
        title="GEMINI",
        badge="SAMPLE",
        badge_color="blue",
        primary_metric=MetricItem(label="PRO LEFT", value="92% LEFT", pct=92.0, reset="18H", remaining_pct=92.0),
        secondary_metric=MetricItem(label="FLASH LEFT", value="96% LEFT", pct=96.0, reset="18H", remaining_pct=96.0),
        footer_left="AI DESK",
    )
    return [
        render_dashboard_page(claude_page, page_num=1, total_pages=3),
        render_dashboard_page(codex_page, page_num=2, total_pages=3),
        render_dashboard_page(gemini_page, page_num=3, total_pages=3),
    ]


def build_creation_2_market_ticker() -> List[Image.Image]:
    """Creation 2: Tacdel Market Ticker (BTC, ETH, US Stocks — synthetic sample data)."""
    btc_page = PageData(
        page_id="btc",
        title="BITCOIN",
        badge="DEMO",
        badge_color="amber",
        primary_metric=MetricItem(label="BTC/USD", value="$98,420", pct=74.0, reset="+3.4%"),
        sparkline_data=[95100, 95400, 95900, 95600, 96300, 96800, 97400, 97200, 97900, 98420],
        sparkline_change="+3.4%",
        sparkline_high="$98.9K",
        sparkline_low="$94.8K",
        footer_left="24H TREND",
    )
    eth_page = PageData(
        page_id="eth",
        title="ETHEREUM",
        badge="DEMO",
        badge_color="blue",
        primary_metric=MetricItem(label="ETH/USD", value="$3,410", pct=66.0, reset="+2.1%"),
        sparkline_data=[3320, 3335, 3310, 3340, 3360, 3355, 3380, 3395, 3402, 3410],
        sparkline_change="+2.1%",
        sparkline_high="$3.45K",
        sparkline_low="$3.29K",
        footer_left="24H TREND",
    )
    stocks_page = PageData(
        page_id="stocks_market_cap",
        title="US STOCKS",
        badge="DEMO",
        badge_color="blue",
        stocks_data=[
            StockQuote(symbol="NVDA", name="NVIDIA", price=142.50, change_pct=2.8, market_cap=3.48e12),
            StockQuote(symbol="AAPL", name="Apple", price=228.10, change_pct=1.2, market_cap=3.45e12),
            StockQuote(symbol="MSFT", name="Microsoft", price=435.20, change_pct=0.9, market_cap=3.23e12),
            StockQuote(symbol="AMZN", name="Amazon", price=214.80, change_pct=1.7, market_cap=2.26e12),
            StockQuote(symbol="META", name="Meta", price=592.30, change_pct=1.5, market_cap=1.49e12),
        ],
        footer_left="MARKET HUD",
    )
    return [
        render_dashboard_page(btc_page, page_num=1, total_pages=3),
        render_dashboard_page(eth_page, page_num=2, total_pages=3),
        render_dashboard_page(stocks_page, page_num=3, total_pages=3),
    ]


def build_creation_3_dev_rig_telemetry() -> List[Image.Image]:
    """Creation 3: Tacdel Dev Rig Telemetry (Local PC + AI GPU Node — synthetic sample data)."""
    pc_page = PageData(
        page_id="local_pc",
        title="LOCAL PC",
        badge="DEMO",
        badge_color="blue",
        primary_metric=MetricItem(label="GPU", value="62%", pct=62.0, reset="58C"),
        secondary_metric=MetricItem(label="RAM", value="48%", pct=48.0, reset="31/64G"),
        extra_metrics=[MetricItem(label="CPU", value="34%", pct=34.0)],
        footer_left="DEV RIG",
    )
    gpu_node_page = PageData(
        page_id="dgx_spark",
        title="AI RIG",
        badge="ONLINE",
        badge_color="green",
        primary_metric=MetricItem(label="GPU LOAD", value="84%", pct=84.0, reset="52C"),
        secondary_metric=MetricItem(label="UNIFIED MEM", value="42/128G", pct=33.0, reset="33%"),
        footer_left="LOCAL LLM",
    )
    return [
        render_dashboard_page(pc_page, page_num=1, total_pages=2),
        render_dashboard_page(gpu_node_page, page_num=2, total_pages=2),
    ]


def main() -> None:
    base = ROOT / "community_exports"
    results = {
        "01_tacdel_ai_quota_hud": _save_creation(
            base / "01_tacdel_ai_quota_hud", "tacdel_ai_quota_hud", build_creation_1_ai_quota_hud()
        ),
        "02_tacdel_market_ticker": _save_creation(
            base / "02_tacdel_market_ticker", "tacdel_market_ticker", build_creation_2_market_ticker()
        ),
        "03_tacdel_dev_rig_telemetry": _save_creation(
            base / "03_tacdel_dev_rig_telemetry", "tacdel_dev_rig_telemetry", build_creation_3_dev_rig_telemetry()
        ),
    }
    for name, paths in results.items():
        print(f"[EXPORT] {name}:")
        for k, v in paths.items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
