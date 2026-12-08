"""Offline regressions for collection demand, radio gating and process lifetime."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch
from unittest.mock import AsyncMock

import psutil
import pytest

from config import DashboardConfig, ALL_PAGE_IDS, ALL_SECTIONS
from engine import DataEngine, DashboardState, DitooController, WindowsAutostart


def disabled_config():
    cfg = DashboardConfig(target_device="desktop")
    cfg.enabled_sections = {s: False for s in ALL_SECTIONS}
    cfg.enabled_cards = {p: False for p in ALL_PAGE_IDS}
    cfg.enabled_cards_minitoo = {p: False for p in ALL_PAGE_IDS}
    return cfg


def test_disabled_cards_never_start_collectors():
    cfg = disabled_config()
    state = DashboardState(cfg)
    worker = DataEngine(state, cfg)
    with patch("engine.collect_page") as collect:
        worker.start()
        time.sleep(.3)
        worker.stop()
    collect.assert_not_called()
    assert not worker._thread.is_alive()
    assert cfg.get_active_pages() == []


def test_visible_demand_and_live_disable():
    cfg = disabled_config()
    cfg.enabled_sections["ai_usage"] = True
    cfg.enabled_cards["codex"] = True
    state = DashboardState(cfg)
    worker = DataEngine(state, cfg)
    assert worker.required_pages() == ["codex"]
    cfg.enabled_cards["codex"] = False
    assert worker.required_pages() == []
    worker._running = True
    with patch("engine.collect_page") as collect:
        worker._collect_one("codex")
    collect.assert_not_called()


def test_focus_and_hardware_demand_are_independent():
    cfg = DashboardConfig(target_device="minitoo", focus_section="ai_usage")
    state = DashboardState(cfg, initial_page="btc")
    worker = DataEngine(state, cfg)
    assert "local_pc" not in worker.required_pages()
    assert "btc" not in worker.required_pages()
    state.set_minitoo_status(True, "connected", "CONNECTED")
    assert "btc" in worker.required_pages()
    cfg.enabled_cards_minitoo["btc"] = False
    assert "btc" not in worker.required_pages()


@pytest.mark.parametrize("target,mini,ditoo", [
    ("desktop", False, False), ("minitoo", True, False),
    ("ditoo", False, True), ("dual", True, True), ("preview", False, False)])
def test_only_selected_radio_is_enabled(target, mini, ditoo):
    cfg = DashboardConfig(target_device=target)
    assert cfg.hardware_enabled("minitoo") is mini
    assert cfg.hardware_enabled("ditoo") is ditoo


def test_disabled_ditoo_does_not_fetch_market_data():
    cfg = DashboardConfig(target_device="minitoo")
    controller = DitooController(DashboardState(cfg), cfg)
    controller._running = True
    with patch.object(controller._crypto_collector, "get_all_assets") as crypto:
        controller._poll_market_data()
    crypto.assert_not_called()


def test_manual_policy_cannot_enable_startup():
    assert not WindowsAutostart.is_enabled()
    assert not WindowsAutostart.set_enabled(True)


def test_ditoo_shutdown_disconnects_and_finishes_thread():
    cfg = DashboardConfig(target_device="ditoo")
    controller = DitooController(DashboardState(cfg), cfg)
    controller.device.connect_ble = AsyncMock(return_value=False)
    controller.device.disconnect = AsyncMock()
    with patch.object(controller, "_poll_market_data"):
        controller.start()
        time.sleep(.2)
        controller.stop()
    assert not controller._thread.is_alive()
    assert controller.device.disconnect.await_count >= 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job semantics")
def test_exit_reaps_a_grandchild(tmp_path):
    marker = tmp_path / "child.json"
    root = Path(__file__).resolve().parents[1]
    code = "\n".join([
        "import lifecycle,subprocess,sys,time,json,pathlib",
        "assert lifecycle.initialize()",
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])",
        f"pathlib.Path({str(marker)!r}).write_text(json.dumps(p.pid))",
        "time.sleep(1)",
    ])
    process = subprocess.Popen([sys.executable, "-c", code], cwd=root)
    try:
        process.wait(timeout=12)
        assert process.returncode == 0
        pid = json.loads(marker.read_text())
        for _ in range(30):
            if not psutil.pid_exists(pid):
                break
            time.sleep(.1)
        assert not psutil.pid_exists(pid), "Dashboard-owned child survived its parent"
    finally:
        if process.poll() is None:
            process.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mutex semantics")
def test_mutex_release_allows_immediate_reopen():
    root = Path(__file__).resolve().parents[1]
    code = "\n".join([
        "import lifecycle",
        "assert lifecycle.initialize()",
        "assert not lifecycle.initialize()",
        "lifecycle.release()",
        "assert lifecycle.initialize()",
        "lifecycle.release()",
    ])
    res = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=10)
    assert res.returncode == 0, f"stderr={res.stderr}"


def test_default_caches_resolve_in_app_data_dir_not_cwd(tmp_path, monkeypatch):
    app_dir = tmp_path / "isolated_data"
    cwd_dir = tmp_path / "readonly_cwd"
    cwd_dir.mkdir()
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(app_dir))
    monkeypatch.chdir(cwd_dir)

    from collectors import DgxSparkCollector, MultiCryptoCollector, ServicesCollector
    from market_provider import YahooFinanceMarketDataProvider
    from signals_provider import PolymarketSignalsProvider

    for obj in (
        DgxSparkCollector(),
        MultiCryptoCollector(),
        ServicesCollector(),
        YahooFinanceMarketDataProvider(),
        PolymarketSignalsProvider(),
    ):
        assert Path(obj.cache_file).parent == app_dir
        assert not str(obj.cache_file).startswith(str(cwd_dir))

