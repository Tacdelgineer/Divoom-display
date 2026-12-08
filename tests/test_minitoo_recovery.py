#!/usr/bin/env python3
"""
Tests for Divoom MiniToo Bluetooth diagnostics, one-click Fix Connection,
verified SPP handshake, COM port change recovery, and disconnect/reconnect backoff.
"""
from __future__ import annotations

import types
import time
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

import detector
import engine
import inputs
from config import DashboardConfig
from models import PageData


def _fake_port(device: str, description: str, hwid: str):
    return types.SimpleNamespace(
        device=device,
        description=description,
        hwid=hwid,
        manufacturer="Microsoft",
    )


def _valid_ch5_reply() -> bytes:
    """Build a valid Divoom SPP 0xBD 0x13 response indicating Channel 5."""
    return inputs.frame_spp(0xBD, bytes([0x13, 0x01, 0x05]))


class _FakeSerial:
    """In-memory serial port double for testing verified SPP handshakes and disconnects."""

    def __init__(self, respond: bool = True, fail_after_writes: int | None = None):
        self.is_open = True
        self.respond = respond
        self.fail_after_writes = fail_after_writes
        self.writes: list[bytes] = []
        self._rx = bytearray()

    @property
    def in_waiting(self) -> int:
        return len(self._rx)

    def write(self, data: bytes) -> int:
        if not self.is_open:
            raise inputs.serial.SerialException("Port closed")
        self.writes.append(data)
        if self.fail_after_writes is not None and len(self.writes) > self.fail_after_writes:
            raise inputs.serial.SerialException("Bluetooth link lost")
        if self.respond:
            # Parse command byte from frame
            if len(data) >= 4 and data[0] == 0x01:
                cmd = data[3]
                if cmd == 0xBD:
                    self._rx.extend(_valid_ch5_reply())
                elif cmd == 0x09:
                    self._rx.extend(inputs.frame_spp(0x09, bytes([8])))
                elif cmd == 0x8B:
                    self._rx.extend(inputs.frame_spp(0x8B, bytes([0x01])))
        return len(data)

    def flush(self):
        pass

    def read(self, n: int = 1) -> bytes:
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def close(self):
        self.is_open = False


# ==============================================================================
# 1. DETECTOR & WINDOWS BLUETOOTH DIAGNOSTICS TESTS
# ==============================================================================

def test_incoming_vs_outgoing_bt_port_classification():
    incoming = r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000\A&2D6DB6AA&0&000000000000_00000000"
    outgoing = r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_VID&000105D6_PID&000A\A&24C9D853&0&AABBCCDDEEFF_C00000000"
    assert detector.is_incoming_bt_port(incoming) is True
    assert detector.is_outgoing_bt_port(incoming) is False
    assert detector.is_incoming_bt_port(outgoing) is False
    assert detector.is_outgoing_bt_port(outgoing) is True


def test_diagnose_bluetooth_off():
    with patch.object(detector, "check_bluetooth_radio_enabled", return_value=(False, "Bluetooth radio disabled")):
        diag = detector.diagnose_minitoo_bluetooth("COM13")
    assert diag["status"] == "BLUETOOTH_OFF"
    assert diag["needs_bt_settings"] is True
    assert diag["port"] is None


def test_diagnose_ble_only_paired_missing_classic_spp():
    ports = [
        _fake_port("COM4", "Standard Serial over Bluetooth link (COM4)",
                   r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000\A&2D6DB6AA&0&000000000000_00000000"),
    ]
    bt_devs = [
        {
            "mac": "AA:BB:CC:DD:EE:FF",
            "mac_plain": "AABBCCDDEEFF",
            "name": "Divoom MiniToo-Audio",
            "authenticated": False,
            "connected": True,
            "remembered": False,
        }
    ]
    with patch.object(detector, "check_bluetooth_radio_enabled", return_value=(True, "Active")), \
         patch.object(detector, "get_bluetooth_classic_devices", return_value=bt_devs), \
         patch.object(detector.serial.tools.list_ports, "comports", return_value=ports):
        diag = detector.diagnose_minitoo_bluetooth("COM13")

    assert diag["status"] == "BLE_ONLY_PAIRED"
    assert diag["ble_only_detected"] is True
    assert diag["needs_bt_settings"] is True
    assert "Divoom MiniToo-Audio" in diag["instructions"]


def test_diagnose_changed_com_port_rediscovery():
    """Stale COM13 is gone, new COM14 outgoing SPP port responds -> returns COM14."""
    ports = [
        _fake_port("COM4", "Standard Serial over Bluetooth link (COM4)",
                   r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000\A&2D6DB6AA&0&000000000000_00000000"),
        _fake_port("COM14", "Standard Serial over Bluetooth link (COM14)",
                   r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_VID&000105D6_PID&000A\A&24C9D853&0&AABBCCDDEEFF_C00000000"),
    ]

    def fake_probe(port_name, timeout=0.6):
        return (True, None) if port_name == "COM14" else (False, "NO_RESPONSE")

    with patch.object(detector, "check_bluetooth_radio_enabled", return_value=(True, "Active")), \
         patch.object(detector, "get_bluetooth_classic_devices", return_value=[]), \
         patch.object(detector.serial.tools.list_ports, "comports", return_value=ports), \
         patch.object(detector, "probe_divoom_device_detailed", side_effect=fake_probe):
        diag = detector.diagnose_minitoo_bluetooth("COM13")

    assert diag["status"] == "FOUND"
    assert diag["port"] == "COM14"
    assert diag["preferred_port_exists"] is False


def test_diagnose_port_busy_detected():
    ports = [
        _fake_port("COM14", "Standard Serial over Bluetooth link (COM14)",
                   r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_VID&000105D6_PID&000A\A&24C9D853&0&AABBCCDDEEFF_C00000000"),
    ]
    with patch.object(detector, "check_bluetooth_radio_enabled", return_value=(True, "Active")), \
         patch.object(detector, "get_bluetooth_classic_devices", return_value=[]), \
         patch.object(detector.serial.tools.list_ports, "comports", return_value=ports), \
         patch.object(detector, "probe_divoom_device_detailed", return_value=(False, "PORT_BUSY")):
        diag = detector.diagnose_minitoo_bluetooth("COM14")

    assert diag["status"] == "PORT_BUSY"
    assert diag["busy_port"] == "COM14"
    assert "locked" in diag["summary"].lower()


# ==============================================================================
# 2. INPUT ADAPTER VERIFIED HANDSHAKE & SILENT DISCONNECT TESTS
# ==============================================================================

def test_input_adapter_rejects_unresponsive_port():
    """Opening a COM port without a valid Divoom SPP reply must NOT report connected."""
    silent_ser = _FakeSerial(respond=False)
    with patch.object(inputs.serial, "Serial", return_value=silent_ser), \
         patch.object(inputs.time, "sleep", return_value=None):
        adapter = inputs.MiniTooInputAdapter(port="COM14")

    assert adapter.ser is None
    assert silent_ser.is_open is False


def test_input_adapter_detects_silent_disconnect():
    """After max_consecutive_misses silent polls, adapter raises SerialException."""
    live_ser = _FakeSerial(respond=True)
    with patch.object(inputs.serial, "Serial", return_value=live_ser), \
         patch.object(inputs.time, "sleep", return_value=None):
        adapter = inputs.MiniTooInputAdapter(port="COM14")
        assert adapter.ser is not None

        # Simulate MiniToo going silent (e.g. Bluetooth off or phone takeover)
        live_ser.respond = False
        adapter.max_consecutive_misses = 3
        with pytest.raises(inputs.serial.SerialException):
            for _ in range(4):
                adapter.query_vol()


# ==============================================================================
# 3. CONTROLLER FIX CONNECTION & AUTO-RECOVERY TESTS
# ==============================================================================

def test_fix_connection_updates_stale_port_resends_page_and_verifies(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(tmp_path))
    cfg = DashboardConfig(target_device="minitoo", minitoo_port="COM13", last_selected_page="gemini")
    cfg.save()
    state = engine.DashboardState(config=cfg, initial_page="gemini")
    state.update_page("gemini", PageData(page_id="gemini", title="GEMINI", badge="LIVE"))

    ctrl = engine.MiniTooController(state=state, config=cfg)
    fake_ser = _FakeSerial(respond=True)
    progress_steps: list[str] = []

    with patch.object(engine, "check_bluetooth_radio_enabled", return_value=(True, "Active")), \
         patch.object(engine, "diagnose_minitoo_bluetooth", return_value={
             "bluetooth_enabled": True,
             "status": "FOUND",
             "port": "COM14",
             "summary": "Verified on COM14",
             "instructions": "",
             "needs_bt_settings": False,
         }), \
         patch.object(inputs.serial, "Serial", return_value=fake_ser), \
         patch.object(engine, "render_dashboard_page", return_value=Image.new("RGB", (160, 128), (0, 0, 0))), \
         patch.object(ctrl.display, "show", return_value=True) as mock_show, \
         patch.object(inputs.time, "sleep", return_value=None), \
         patch.object(engine.time, "sleep", return_value=None):
        res = ctrl.fix_connection(progress_cb=progress_steps.append)

    assert res["ok"] is True
    assert res["port"] == "COM14"
    assert res["page"] == "gemini"
    assert cfg.minitoo_port == "COM14"
    assert state.minitoo_connected is True
    assert state.minitoo_state == "CONNECTED"
    assert mock_show.called
    assert len(progress_steps) >= 4
    ctrl.release_connection()


def test_fix_connection_reports_bluetooth_off_without_false_success(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(tmp_path))
    cfg = DashboardConfig(target_device="minitoo", minitoo_port="COM13")
    state = engine.DashboardState(config=cfg)
    ctrl = engine.MiniTooController(state=state, config=cfg)

    with patch.object(engine, "check_bluetooth_radio_enabled", return_value=(False, "Bluetooth is off")):
        res = ctrl.fix_connection()

    assert res["ok"] is False
    assert res["status"] == "BLUETOOTH_OFF"
    assert res["needs_bt_settings"] is True
    assert state.minitoo_connected is False
    assert state.minitoo_state == "BLUETOOTH OFF"


def test_auto_recovery_handles_bluetooth_off_then_on_and_port_change(tmp_path, monkeypatch):
    """
    Simulate:
    1. Bluetooth OFF -> controller sets BLUETOOTH OFF.
    2. Bluetooth ON + COM14 appears -> controller resets backoff, connects, pushes active page.
    3. Temporary disconnect -> controller releases handle and reconnects cleanly.
    """
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(tmp_path))
    cfg = DashboardConfig(target_device="minitoo", minitoo_port="COM13", last_selected_page="btc")
    state = engine.DashboardState(config=cfg, initial_page="btc")
    state.update_page("btc", PageData(page_id="btc", title="BTC", badge="LIVE"))

    ctrl = engine.MiniTooController(state=state, config=cfg)
    ctrl.BACKOFF_STEPS = [0.05, 0.05]

    diag_seq = iter([
        {"bluetooth_enabled": False, "status": "BLUETOOTH_OFF", "port": None, "summary": "BT off"},
        {"bluetooth_enabled": True, "status": "FOUND", "port": "COM14", "summary": "Found COM14"},
        {"bluetooth_enabled": True, "status": "FOUND", "port": "COM14", "summary": "Found COM14"},
    ])
    last_diag = {"bluetooth_enabled": True, "status": "FOUND", "port": "COM14", "summary": "Found COM14"}

    def next_diag(_pref):
        nonlocal last_diag
        try:
            last_diag = next(diag_seq)
        except StopIteration:
            pass
        return last_diag

    with patch.object(engine, "diagnose_minitoo_bluetooth", side_effect=next_diag), \
         patch.object(engine, "get_all_com_ports", return_value=[{"device": "COM14"}]), \
         patch.object(inputs.serial, "Serial", side_effect=lambda *a, **kw: _FakeSerial(respond=True)), \
         patch.object(engine, "render_dashboard_page", return_value=Image.new("RGB", (160, 128), (0, 0, 0))), \
         patch.object(ctrl.display, "show", return_value=True):
        ctrl.start()
        deadline = time.time() + 4.0
        while time.time() < deadline and not state.minitoo_connected:
            time.sleep(0.05)

        assert state.minitoo_connected is True
        assert ctrl.port == "COM14"
        assert cfg.minitoo_port == "COM14"

        # Now trigger a disconnect (simulating BT drop) and verify clean re-connection
        prev_reconnects = ctrl.reconnect_count
        ctrl.trigger_reconnect()
        deadline = time.time() + 4.0
        while time.time() < deadline and ctrl.reconnect_count <= prev_reconnects:
            time.sleep(0.05)

        assert ctrl.reconnect_count > prev_reconnects
        assert state.minitoo_connected is True
        ctrl.stop()


def test_fix_connection_serializes_concurrent_calls(tmp_path, monkeypatch):
    """Overlapping fix_connection() calls must never probe COM ports concurrently."""
    import threading
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(tmp_path))
    cfg = DashboardConfig(target_device="minitoo", minitoo_port="COM5")
    state = engine.DashboardState(config=cfg)
    ctrl = engine.MiniTooController(state=state, config=cfg)

    entered = threading.Event()
    release = threading.Event()

    def slow_bt_check():
        entered.set()
        release.wait(timeout=2.0)
        return (False, "Bluetooth off")

    results = {}

    def first_call():
        results["first"] = ctrl.fix_connection()

    with patch.object(engine, "check_bluetooth_radio_enabled", side_effect=slow_bt_check):
        t = threading.Thread(target=first_call)
        t.start()
        assert entered.wait(timeout=1.5)
        second = ctrl.fix_connection()
        release.set()
        t.join(timeout=2.0)

    assert second["ok"] is False
    assert second["status"] == "IN_PROGRESS"
    assert results["first"]["status"] == "BLUETOOTH_OFF"


def test_keep_open_reuses_probed_serial_handle_without_reopen(tmp_path, monkeypatch):
    """Verified probe handle is adopted directly by MiniTooInputAdapter without close->reopen."""
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(tmp_path))
    cfg = DashboardConfig(target_device="minitoo", minitoo_port="COM5", last_selected_page="codex")
    state = engine.DashboardState(config=cfg, initial_page="codex")
    state.update_page("codex", PageData(page_id="codex", title="CODEX", badge="LIVE"))
    ctrl = engine.MiniTooController(state=state, config=cfg)

    probed_ser = _FakeSerial(respond=True)
    with patch.object(engine, "check_bluetooth_radio_enabled", return_value=(True, "Active")), \
         patch.object(engine, "diagnose_minitoo_bluetooth", return_value={
             "bluetooth_enabled": True,
             "status": "FOUND",
             "port": "COM5",
             "open_serial": probed_ser,
             "summary": "Verified on COM5",
             "instructions": "",
             "needs_bt_settings": False,
         }), \
         patch.object(inputs.serial, "Serial", side_effect=AssertionError("Should NOT reopen serial port!")), \
         patch.object(engine, "render_dashboard_page", return_value=Image.new("RGB", (160, 128), (0, 0, 0))), \
         patch.object(ctrl.display, "show", return_value=True), \
         patch.object(inputs.time, "sleep", return_value=None), \
         patch.object(engine.time, "sleep", return_value=None):
        res = ctrl.fix_connection()

    assert res["ok"] is True
    assert ctrl._adapter is not None
    assert ctrl._adapter.ser is probed_ser
    assert ctrl.probe_for_setup() == ("FOUND", "COM5")
    assert ctrl.force_channel_5() is True
    ctrl.release_connection()
    assert probed_ser.is_open is False


def test_fresh_install_hides_unconfigured_remote_gpu_and_personal_services(tmp_path):
    """Fresh installs must not probe SSH 'dgx' or personal homelab services by default."""
    from collectors import DgxSparkCollector, ServicesCollector
    cfg = DashboardConfig()
    assert cfg.dgx_host == ""
    assert cfg.ditoo_mac == ""

    dgx_page = DgxSparkCollector(host=cfg.dgx_host).collect()
    assert dgx_page.badge == "NOT CONFIGURED"
    assert dgx_page.is_offline is True

    cache = tmp_path / "srv.json"
    srv_page = ServicesCollector(dgx_host=cfg.dgx_host, cache_file=str(cache)).collect()
    names = [it["name"].upper() for it in (srv_page.items_list or [])]
    for personal in ("FORGE3D", "HERMES", "COMFY", "DGX"):
        assert all(personal not in n for n in names)
