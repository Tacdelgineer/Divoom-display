#!/usr/bin/env python3
"""
Shared Data Engine & MiniToo Controller for AI Desk Dashboard.
Coordinates:
1. DashboardState - Thread-safe state container holding PageData for all 9 cards.
2. DataEngine - Background collector scheduler honoring per-source refresh rates.
3. MiniTooController - Long-running Bluetooth SPP link with exponential auto-reconnect,
   frame change detection, and physical knob/button navigation.
4. WindowsAutostart - Clean Windows Registry autostart management.
"""
from __future__ import annotations

import io
import os
import sys
import time
import winreg
import threading
import asyncio
from typing import Optional, Dict, List, Callable, Any, Tuple
from PIL import Image

try:
    import serial
except ImportError:
    serial = None

from models import PageData, MetricItem, Alert
from dashboard import collect_page, PAGE_KEYS
from renderer import render_dashboard_page
from backends import MiniTooDisplay, get_display_backend
from inputs import MiniTooInputAdapter, InputEvent
from config import DashboardConfig, ALL_PAGE_IDS
from detector import (
    detect_minitoo_port,
    detect_minitoo_connection_state,
    diagnose_minitoo_bluetooth,
    check_bluetooth_radio_enabled,
    get_all_com_ports,
)

from src.devices.ditoo import DitooDevice, DEFAULT_DITOO_BLE_MAC
from src.renderers.ditoo_16 import Crypto16Renderer, Stock16Renderer, format_abbreviated_price, format_delta_pct
from collectors import MultiCryptoCollector
from market_provider import get_market_data_provider

# Standard 3x3 Card Grid Order
PAGE_ORDER = list(ALL_PAGE_IDS)

# Per-source suggested refresh intervals (seconds)
REFRESH_INTERVALS = {
    "local_pc": 2.0,
    "ai_activity": 2.0,
    "dgx_spark": 3.0,
    "dgx_queue": 10.0,
    "services": 10.0,
    "coding": 10.0,
    "btc": 30.0,
    "ai_capacity": 30.0,
    "codex": 30.0,
    "gemini": 30.0,
    "claude": 30.0,
}


# ==============================================================================
# 1. WINDOWS AUTOSTART HELPER
# ==============================================================================
class WindowsAutostart:
    """Manages Windows startup via HKCU Run registry key."""

    REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
    APP_NAME = "AiDeskDashboard"
    MANUAL_LAUNCH_ONLY = True

    @classmethod
    def is_enabled(cls) -> bool:
        if cls.MANUAL_LAUNCH_ONLY:
            return False
        if sys.platform != "win32":
            return False
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.REG_PATH, 0, winreg.KEY_READ)
            try:
                winreg.QueryValueEx(key, cls.APP_NAME)
                return True
            except FileNotFoundError:
                return False
            finally:
                winreg.CloseKey(key)
        except Exception:
            return False

    @classmethod
    def set_enabled(cls, enable: bool) -> bool:
        # This installation is explicitly manual-only. Preserve existing Run
        # values and use Windows' disabled flag instead of deleting entries.
        if cls.MANUAL_LAUNCH_ONLY:
            if enable or sys.platform != "win32":
                return False
            try:
                path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
                    winreg.SetValueEx(key, cls.APP_NAME, 0, winreg.REG_BINARY,
                                      bytes([3, 0, 0, 0]) + bytes(8))
                return True
            except OSError:
                return False
        if sys.platform != "win32":
            return False
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.REG_PATH, 0, winreg.KEY_SET_VALUE)
            try:
                if enable:
                    # Check if running as packaged executable
                    if getattr(sys, "frozen", False):
                        cmd = f'"{sys.executable}" --minimized'
                    else:
                        script_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "dashboard_app.py"))
                        python_exe = sys.executable
                        pythonw_exe = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
                        launcher = pythonw_exe if os.path.exists(pythonw_exe) else python_exe
                        cmd = f'"{launcher}" "{script_path}" --minimized'
                    winreg.SetValueEx(key, cls.APP_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, cls.APP_NAME)
                    except FileNotFoundError:
                        pass
                return True
            finally:
                winreg.CloseKey(key)
        except Exception as e:
            print(f"[AUTOSTART] Error updating registry: {e}")
            return False


# ==============================================================================
# 2. THREAD-SAFE DASHBOARD STATE CONTAINER
# ==============================================================================
class DashboardState:
    """
    Unified state container shared between Desktop UI and MiniToo hardware.
    Maintains normalized PageData for all cards and active display routing.
    """

    def __init__(self, config: Optional[DashboardConfig] = None, initial_page: Optional[str] = None):
        self._lock = threading.RLock()
        self.config = config or DashboardConfig.load()
        init_p = initial_page or self.config.last_selected_page
        if init_p not in ALL_PAGE_IDS:
            init_p = "btc"
        self._pages: Dict[str, PageData] = {}
        self._minitoo_active_page: str = init_p
        self._minitoo_connected: bool = False
        self._minitoo_status_text: str = "MINITOO ○ CONNECTING..."
        self._minitoo_state: str = "CONNECTING"
        self._minitoo_last_seen: float = 0.0
        self._minitoo_rssi: str = "SPP Link (Direct)"

        # Ditoo 16x16 State
        self._ditoo_connected: bool = False
        self._ditoo_status_text: str = "DITOO ○ DISCONNECTED"
        self._ditoo_state: str = "OFFLINE"
        self._ditoo_last_seen: float = 0.0
        self._ditoo_rssi: str = "BLE GATT (~-64 dBm)"
        self._ditoo_active_asset: str = "BTC"
        self._ditoo_active_frame_type: str = "LOGO"
        self._ditoo_active_frame: Optional[Image.Image] = None
        self._ditoo_last_market_update: float = 0.0

        # Alert Queue Architecture (Milestone 15)
        self._alerts: List[Alert] = []

        self._last_update_time: float = 0.0
        self._listeners: List[Callable[[str, Any], None]] = []

    def add_listener(self, callback: Callable[[str, Any], None]):
        with self._lock:
            self._listeners.append(callback)

    def _notify(self, event_type: str, data: Any = None):
        for cb in list(self._listeners):
            try:
                cb(event_type, data)
            except Exception as e:
                print(f"[STATE] Error in listener callback: {e}")

    def update_page(self, page_id: str, data: PageData):
        with self._lock:
            self._pages[page_id] = data
            self._last_update_time = time.time()
        self._notify("page_updated", page_id)

    def get_page(self, page_id: str) -> Optional[PageData]:
        with self._lock:
            return self._pages.get(page_id)

    def get_all_pages(self) -> Dict[str, PageData]:
        with self._lock:
            return dict(self._pages)

    @property
    def target_device(self) -> str:
        with self._lock:
            return self.config.target_device

    @target_device.setter
    def target_device(self, dev: str):
        changed = False
        with self._lock:
            if self.config.target_device != dev:
                self.config.target_device = dev
                changed = True
        if changed:
            self.config.save()
            self._notify("device_target_changed", dev)

    @property
    def minitoo_active_page(self) -> str:
        with self._lock:
            return self._minitoo_active_page

    @minitoo_active_page.setter
    def minitoo_active_page(self, page_id: str):
        changed = False
        with self._lock:
            if self._minitoo_active_page != page_id:
                self._minitoo_active_page = page_id
                self.config.last_selected_page = page_id
                changed = True
        if changed:
            self.config.save()
            self._notify("minitoo_page_changed", page_id)

    @property
    def minitoo_connected(self) -> bool:
        with self._lock:
            return self._minitoo_connected

    @property
    def minitoo_status_text(self) -> str:
        with self._lock:
            return self._minitoo_status_text

    @property
    def minitoo_state(self) -> str:
        with self._lock:
            return self._minitoo_state

    @property
    def minitoo_last_seen(self) -> float:
        with self._lock:
            return self._minitoo_last_seen

    @property
    def minitoo_rssi(self) -> str:
        with self._lock:
            return self._minitoo_rssi

    def set_minitoo_status(self, connected: bool, status_text: str, state_badge: Optional[str] = None):
        with self._lock:
            self._minitoo_connected = connected
            self._minitoo_status_text = status_text
            if state_badge:
                self._minitoo_state = state_badge
            elif connected:
                self._minitoo_state = "CONNECTED"
                self._minitoo_last_seen = time.time()
            elif "RECONNECTING" in status_text.upper():
                self._minitoo_state = "RECONNECTING"
            elif "BLUETOOTH OFF" in status_text.upper():
                self._minitoo_state = "BLUETOOTH OFF"
            elif "PORT BUSY" in status_text.upper():
                self._minitoo_state = "PORT BUSY"
            elif "PAIRING" in status_text.upper():
                self._minitoo_state = "PAIRING REQUIRED"
            elif "NOT FOUND" in status_text.upper():
                self._minitoo_state = "NOT FOUND"
            elif "OFFLINE" in status_text.upper():
                self._minitoo_state = "OFFLINE"
            else:
                self._minitoo_state = "CONNECTING"
            if connected:
                self._minitoo_last_seen = time.time()
        self._notify("minitoo_status_changed", (connected, status_text))

    @property
    def ditoo_connected(self) -> bool:
        with self._lock:
            return self._ditoo_connected

    @property
    def ditoo_status_text(self) -> str:
        with self._lock:
            return self._ditoo_status_text

    @property
    def ditoo_state(self) -> str:
        with self._lock:
            return self._ditoo_state

    @property
    def ditoo_last_seen(self) -> float:
        with self._lock:
            return self._ditoo_last_seen

    @property
    def ditoo_rssi(self) -> str:
        with self._lock:
            return self._ditoo_rssi

    @property
    def ditoo_active_asset(self) -> str:
        with self._lock:
            return self._ditoo_active_asset

    @property
    def ditoo_active_frame_type(self) -> str:
        with self._lock:
            return self._ditoo_active_frame_type

    @property
    def ditoo_active_frame(self) -> Optional[Image.Image]:
        with self._lock:
            return self._ditoo_active_frame

    @property
    def ditoo_last_market_update(self) -> float:
        with self._lock:
            return self._ditoo_last_market_update

    def set_ditoo_status(self, connected: bool, status_text: str, state_badge: Optional[str] = None):
        with self._lock:
            self._ditoo_connected = connected
            self._ditoo_status_text = status_text
            if state_badge:
                self._ditoo_state = state_badge
            elif connected:
                self._ditoo_state = "CONNECTED"
                self._ditoo_last_seen = time.time()
            elif "RECONNECTING" in status_text.upper():
                self._ditoo_state = "RECONNECTING"
            elif "NOT FOUND" in status_text.upper():
                self._ditoo_state = "NOT FOUND"
            elif "OFFLINE" in status_text.upper():
                self._ditoo_state = "OFFLINE"
            else:
                self._ditoo_state = "CONNECTING"
            if connected:
                self._ditoo_last_seen = time.time()
        self._notify("ditoo_status_changed", (connected, status_text))

    def set_ditoo_frame(self, asset: str, frame_type: str, img: Image.Image, market_update_time: Optional[float] = None):
        with self._lock:
            self._ditoo_active_asset = asset
            self._ditoo_active_frame_type = frame_type
            self._ditoo_active_frame = img
            if market_update_time:
                self._ditoo_last_market_update = market_update_time
        self._notify("ditoo_frame_updated", (asset, frame_type, img))

    def add_alert(self, alert: Alert):
        with self._lock:
            self._alerts.append(alert)
            if len(self._alerts) > 20:
                self._alerts.pop(0)
        self._notify("alert_added", alert)

    def get_alerts(self) -> List[Alert]:
        with self._lock:
            return list(self._alerts)

    def get_recent_alerts(self, limit: int = 5) -> List[Alert]:
        with self._lock:
            return list(self._alerts[-limit:])




# ==============================================================================
# 3. BACKGROUND DATA COLLECTOR SCHEDULER
# ==============================================================================
class DataEngine:
    """
    Background worker that schedules collectors at their respective refresh rates
    and updates DashboardState without blocking the UI.
    """

    def __init__(self, state: DashboardState, config: Optional[DashboardConfig] = None):
        self.state = state
        self.config = config or state.config
        self.repo_path = self.config.coding_repo_path
        self.dgx_host = self.config.dgx_host
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_collected: Dict[str, float] = {}
        self._stop_event = threading.Event()
        self._last_demand = None

    def update_config(self, config: DashboardConfig):
        self.config = config
        self.repo_path = config.coding_repo_path
        self.dgx_host = config.dgx_host

    def start(self):
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True, name="DataEngine")
        self._thread.start()

    def stop(self):
        self._running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=7.0)

    def _collect_one(self, page_id: str):
        if not self._running or page_id not in self.required_pages():
            return
        try:
            from lifecycle import record_event
            record_event("collector", page=page_id)
            data = collect_page(page_id, repo_path=self.repo_path, dgx_host=self.dgx_host)
            self.state.update_page(page_id, data)
        except Exception as e:
            # Component fails independently
            print(f"[DATA] Error collecting '{page_id}': {e}", file=sys.stderr)

    def required_pages(self):
        pages = set(self.config.get_desktop_pages())
        if ((self.config.hardware_enabled("minitoo") and self.state.minitoo_connected)
                or self.config.target_device == "preview"):
            active = self.config.get_active_pages()
            page = self.state.minitoo_active_page
            if page in active:
                pages.add(page)
        return [p for p in self.config.page_order if p in pages]

    def _run(self):
        while self._running:
            now = time.time()
            demand = self.required_pages()
            if demand != self._last_demand:
                from lifecycle import record_event
                record_event("demand", pages=demand)
                self._last_demand = demand
            for p_id in demand:
                if not self._running:
                    break
                interval = REFRESH_INTERVALS.get(p_id, 10.0)
                last = self._last_collected.get(p_id, 0.0)
                if now - last >= interval:
                    self._collect_one(p_id)
                    self._last_collected[p_id] = time.time()
            self._stop_event.wait(0.2)


# ==============================================================================
# 4. LONG-RUNNING MINITOO CONTROLLER WITH RECOVERY
# ==============================================================================
class MiniTooController:
    """
    Manages long-running connection to Divoom MiniToo:
    - Auto-detection and auto-recovery on disconnect with exponential backoff (1s, 2s, 5s, 10s max).
    - Ensures device remains in proven Custom/DIY Channel 5.
    - Low-interference Bluetooth coexistence mode (~2.5 Hz knob polling, relaxed health checks).
    - Normal mode (~4 Hz knob polling, 60s health checks).
    - Caches transmitted frame to eliminate redundant Bluetooth transfers (no periodic heartbeat).
    - Collects real-time traffic diagnostics (writes/min, reads/min, frames/min, KB/min, reconnects).
    - Responds immediately to desktop card clicks and hardware rotary controls.
    """

    BACKOFF_STEPS = [2.0, 3.0, 5.0, 8.0, 10.0, 15.0]

    def __init__(self, state: DashboardState, config: Optional[DashboardConfig] = None):
        self.state = state
        self.config = config or state.config
        self.port: Optional[str] = None
        self.display = MiniTooDisplay(port=None)
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._force_push = False
        self._adapter: Optional[MiniTooInputAdapter] = None
        self._last_sent_bytes: Optional[bytes] = None
        self._last_cycle_time: float = time.time()
        self._last_user_interaction: float = time.time()

        # Thread synchronization & single-owner serial recovery state
        self._serial_lock = threading.RLock()
        self._conn_lock = self._serial_lock  # backwards-compatible alias
        self._recovery_lock = threading.Lock()
        self._wake_event = threading.Event()
        self._fixing_event = threading.Event()
        self._run_parked = threading.Event()
        self._run_parked.set()
        self._reconnect_requested = False
        self.last_diagnosis: Optional[Dict[str, Any]] = None

        # Diagnostics & Error Tracking
        self.reconnect_count: int = 0
        self.last_error: Optional[str] = None
        self.last_error_time: float = 0.0

    def get_diagnostics(self) -> Dict[str, Any]:
        """Collect real-time diagnostics from display transport and input adapter."""
        disp_rates = self.display.get_rolling_rates()
        poll_diag = self._adapter.get_poll_diagnostics() if self._adapter else {
            "knob_polls_per_sec": 0,
            "channel_checks_per_min": 0,
            "knob_polls_total": 0,
            "channel_checks_total": 0,
            "poll_interval": 0.25,
            "knob_enabled": getattr(self.config, "minitoo_knob_enabled", True),
        }

        mode = getattr(self.config, "minitoo_bt_mode", "NORMAL")
        status_str = "CONNECTED" if self.state.minitoo_connected else "DISCONNECTED"

        return {
            "status": status_str,
            "port": self.port or self.config.minitoo_port,
            "mode": mode,
            "knob_enabled": poll_diag["knob_enabled"],
            "poll_rate_setting": getattr(self.config, "minitoo_poll_rate", "AUTO"),
            "poll_interval_sec": poll_diag["poll_interval"],
            "knob_polls_per_sec": poll_diag["knob_polls_per_sec"],
            "channel_checks_per_min": poll_diag["channel_checks_per_min"],
            "writes_per_min": disp_rates["writes_per_min"],
            "reads_per_min": disp_rates["reads_per_min"],
            "frames_per_min": disp_rates["frames_per_min"],
            "bytes_per_min": disp_rates["bytes_per_min"],
            "kb_per_min": disp_rates["kb_per_min"],
            "frames_sent_total": disp_rates["frames_sent_total"],
            "bytes_sent_total": disp_rates["bytes_sent_total"],
            "reconnect_count": self.reconnect_count,
            "last_error": self.last_error or "None",
            "last_error_time": self.last_error_time,
        }

    def format_diagnostics_report(self) -> str:
        """Generate human-readable diagnostics report suitable for clipboard copying."""
        d = self.get_diagnostics()
        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        return (
            f"=== MINITOO BLUETOOTH TRANSPORT DIAGNOSTICS ===\n"
            f"Timestamp:             {now_str}\n"
            f"Connection Status:     {d['status']} on {d['port']}\n"
            f"Transport Mode:        {d['mode']}\n"
            f"Knob Navigation:       {'ENABLED' if d['knob_enabled'] else 'DISABLED'}\n"
            f"Knob Poll Rate Config: {d['poll_rate_setting']} ({d['poll_interval_sec']}s interval)\n"
            f"\n"
            f"--- Real-Time Rolling Rates (Last 60s) ---\n"
            f"SPP Writes / min:      {d['writes_per_min']}\n"
            f"SPP Reads / min:       {d['reads_per_min']}\n"
            f"Frames Transmitted /m: {d['frames_per_min']}\n"
            f"Bytes Transmitted /m:  {d['bytes_per_min']} B/min ({d['kb_per_min']} KB/min)\n"
            f"Knob Polls / sec:      {d['knob_polls_per_sec']:.1f} Hz\n"
            f"Channel Checks / min:  {d['channel_checks_per_min']}\n"
            f"\n"
            f"--- Session Totals & Health ---\n"
            f"Total Frames Sent:     {d['frames_sent_total']}\n"
            f"Total Bytes Sent:      {d['bytes_sent_total']} bytes\n"
            f"Device Reconnects:     {d['reconnect_count']}\n"
            f"Last Reported Error:   {d['last_error']}\n"
            f"================================================\n"
        )

    def test_display(self) -> bool:
        """Push a fresh test frame immediately."""
        self._force_push = True
        self._wake_event.set()
        return True

    def release_connection(self) -> bool:
        """Thread-safely close and release any held serial handle. Returns True if a handle was open."""
        had_open = False
        with self._serial_lock:
            if self._adapter is not None:
                had_open = bool(self._adapter.ser and getattr(self._adapter.ser, "is_open", False))
                try:
                    self._adapter.close()
                except Exception:
                    pass
                self._adapter = None
        return had_open

    def trigger_reconnect(self):
        """Request a clean reconnect cycle on the controller thread (never rips handle out mid-write)."""
        self._reconnect_requested = True
        self._wake_event.set()

    def force_channel_5(self) -> bool:
        """Thread-safely re-enter Custom/DIY Channel 5 under the serial owner lock."""
        with self._serial_lock:
            if not self._adapter or not self._adapter.ser or not self._adapter.ser.is_open:
                return False
            try:
                ok = self._adapter.set_channel(5)
                if ok:
                    self._force_push = True
                    self._wake_event.set()
                return ok
            except Exception as e:
                self.last_error = str(e)
                self.last_error_time = time.time()
                return False

    def probe_for_setup(self) -> Tuple[str, Optional[str]]:
        """
        Safely check MiniToo availability for the First-Run Wizard without racing
        with the background controller thread.
        """
        with self._serial_lock:
            if self._adapter and self._adapter.ser and self._adapter.ser.is_open and self.port:
                return ("FOUND", self.port)

        if not self._recovery_lock.acquire(blocking=False):
            return ("RECONNECTING", self.port)
        self._fixing_event.set()
        self._wake_event.set()
        try:
            self._run_parked.wait(timeout=3.0)
            with self._serial_lock:
                if self._adapter and self._adapter.ser and self._adapter.ser.is_open and self.port:
                    return ("FOUND", self.port)
                diag = diagnose_minitoo_bluetooth(self.config.minitoo_port)
                self.last_diagnosis = diag
                st = diag["status"]
                if st == "FOUND" and diag.get("port"):
                    return ("FOUND", diag["port"])
                if st == "BLUETOOTH_OFF":
                    return ("BLUETOOTH OFF", None)
                if st in ("BLE_ONLY_PAIRED", "PAIRING_REQUIRED"):
                    return ("PAIRING REQUIRED", None)
                if st == "PORT_BUSY":
                    return ("PORT BUSY", diag.get("busy_port"))
                return ("NOT FOUND", None)
        finally:
            self._fixing_event.clear()
            self._wake_event.set()
            self._recovery_lock.release()

    def _persist_detected_port(self, detected_port: str) -> None:
        """Update stale hardcoded COM port in config when a new valid port is discovered."""
        cur = (self.config.minitoo_port or "AUTO").strip().upper()
        if cur != "AUTO" and cur != detected_port.upper():
            print(f"[MINITOO] Updating stale COM port {cur} -> {detected_port}")
            self.config.minitoo_port = detected_port
            self.config.save()

    def _sleep_interruptible(self, seconds: float) -> None:
        """Sleep up to `seconds`, waking immediately on stop/reconnect/fix."""
        deadline = time.time() + seconds
        while self._running and not self._fixing_event.is_set():
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            if self._wake_event.wait(timeout=min(remaining, 0.25)):
                self._wake_event.clear()
                break

    def _diagnose_keep_open(self) -> Dict[str, Any]:
        """Call diagnose_minitoo_bluetooth requesting an open handle when supported."""
        try:
            return diagnose_minitoo_bluetooth(self.config.minitoo_port, keep_open=True)
        except TypeError:
            # Backwards compatibility when unit tests monkeypatch a 1-arg mock
            return diagnose_minitoo_bluetooth(self.config.minitoo_port)

    @staticmethod
    def _close_stray_handle(ser: Any) -> None:
        if ser is not None:
            try:
                if getattr(ser, "is_open", False):
                    ser.close()
            except Exception:
                pass

    def fix_connection(self, progress_cb: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """
        Guided one-click recovery workflow for the physical MiniToo (strictly serialized):
        1. Acquire exclusive recovery lock & wait for background thread to park.
        2. Check whether Windows Bluetooth is enabled.
        3. Release any stale serial handles (with RFCOMM teardown settle if a handle was open).
        4. Rediscover the MiniToo and keep the verified outgoing SPP handle open.
        5. Reinitialize Channel 5 and resend the currently selected dashboard page.
        6. Verify live communication before reporting success.
        """
        def _progress(msg: str) -> None:
            if progress_cb:
                try:
                    progress_cb(msg)
                except Exception:
                    pass

        if not self._recovery_lock.acquire(blocking=False):
            return {
                "ok": False,
                "status": "IN_PROGRESS",
                "port": self.port,
                "summary": "Connection recovery is already running.",
                "instructions": "Wait a moment for the active recovery attempt to finish.",
                "needs_bt_settings": False,
            }

        self._fixing_event.set()
        self._wake_event.set()
        try:
            # Ensure background loop is parked so no concurrent probe/I/O touches COM ports
            self._run_parked.wait(timeout=3.5)

            # 1. Check Bluetooth radio
            _progress("Checking Windows Bluetooth status...")
            bt_on, bt_detail = check_bluetooth_radio_enabled()
            if bt_on is False:
                self.release_connection()
                self.state.set_minitoo_status(False, "MINITOO ○ BLUETOOTH OFF", "BLUETOOTH OFF")
                res = {
                    "ok": False,
                    "status": "BLUETOOTH_OFF",
                    "port": None,
                    "summary": bt_detail,
                    "instructions": (
                        "1. Turn Bluetooth ON in Windows Settings.\n"
                        "2. Ensure your MiniToo is powered on.\n"
                        "3. Click Fix connection again."
                    ),
                    "needs_bt_settings": True,
                }
                self.last_diagnosis = res
                self.last_error = res["summary"]
                self.last_error_time = time.time()
                return res

            with self._serial_lock:
                # 2. Release stale serial handles cleanly
                _progress("Releasing stale serial connections...")
                had_open = self.release_connection()
                if had_open:
                    time.sleep(0.45)

                # 3. Rediscover MiniToo and verify outgoing SPP COM port (keeping handle open)
                _progress("Scanning for MiniToo Bluetooth SPP COM port...")
                diag = self._diagnose_keep_open()
                self.last_diagnosis = diag

                if diag["status"] != "FOUND" or not diag.get("port"):
                    self._close_stray_handle(diag.get("open_serial"))
                    st = diag["status"]
                    if st == "BLUETOOTH_OFF":
                        badge, text = "BLUETOOTH OFF", "MINITOO ○ BLUETOOTH OFF"
                    elif st in ("BLE_ONLY_PAIRED", "PAIRING_REQUIRED"):
                        badge, text = "PAIRING REQUIRED", "MINITOO ○ PAIRING REQUIRED (Bluetooth Settings)"
                    elif st == "PORT_BUSY":
                        badge, text = "PORT BUSY", f"MINITOO ○ PORT BUSY ({diag.get('busy_port')})"
                    else:
                        badge, text = "NOT FOUND", "MINITOO ○ NOT FOUND"
                    self.state.set_minitoo_status(False, text, badge)
                    self.last_error = diag.get("summary") or st
                    self.last_error_time = time.time()
                    return {
                        "ok": False,
                        "status": st,
                        "port": None,
                        "summary": diag.get("summary", "MiniToo not found."),
                        "instructions": diag.get("instructions", ""),
                        "needs_bt_settings": bool(diag.get("needs_bt_settings", False)),
                    }

                detected_port = diag["port"]
                open_ser = diag.get("open_serial")
                self._persist_detected_port(detected_port)

                # 4. Reconnect & reinitialize communication (reusing verified open_ser)
                _progress(f"Connecting to {detected_port} and initializing Channel 5...")
                self.port = detected_port
                self.display.port = detected_port
                self.state.set_minitoo_status(False, f"MINITOO ○ CONNECTING ({detected_port})...", "CONNECTING")
                try:
                    adapter = MiniTooInputAdapter(
                        port=detected_port,
                        display=self.display,
                        knob_enabled=getattr(self.config, "minitoo_knob_enabled", True),
                        poll_rate=getattr(self.config, "minitoo_poll_rate", "AUTO"),
                        bt_mode=getattr(self.config, "minitoo_bt_mode", "NORMAL"),
                        existing_ser=open_ser,
                    )
                except Exception as e:
                    self._close_stray_handle(open_ser)
                    adapter = None
                    self.last_error = str(e)
                    self.last_error_time = time.time()

                if not adapter or not adapter.ser or not adapter.ser.is_open:
                    if adapter and adapter.last_error:
                        self.last_error = adapter.last_error
                        self.last_error_time = time.time()
                    self.state.set_minitoo_status(False, f"MINITOO ○ RECONNECTING ({detected_port})", "RECONNECTING")
                    return {
                        "ok": False,
                        "status": "CONNECT_FAILED",
                        "port": detected_port,
                        "summary": f"Found {detected_port}, but SPP handshake failed.",
                        "instructions": (
                            "1. Confirm MiniToo is powered on and not connected to your phone.\n"
                            "2. Wait 2 seconds and click Fix connection again."
                        ),
                        "needs_bt_settings": False,
                    }

                self._adapter = adapter
                self._last_sent_bytes = None
                self._force_push = True
                self._reconnect_requested = False

                # Preserve currently selected dashboard page
                active_pages = self.config.get_active_pages()
                page_id = self.state.minitoo_active_page
                if active_pages and page_id not in active_pages:
                    page_id = active_pages[0]
                    self.state.minitoo_active_page = page_id

                # Collect active page on demand if not yet cached
                if self.state.get_page(page_id) is None:
                    _progress(f"Loading '{page_id.upper()}' dashboard data...")
                    try:
                        data = collect_page(
                            page_id,
                            repo_path=self.config.coding_repo_path,
                            dgx_host=self.config.dgx_host,
                        )
                        self.state.update_page(page_id, data)
                    except Exception as e:
                        print(f"[MINITOO] On-demand page collection failed for {page_id}: {e}")

                # 5. Resend currently selected dashboard page
                _progress(f"Sending '{page_id.upper()}' page to MiniToo...")
                img = self._render_active_frame()
                frame_ok = True
                if img is not None:
                    frame_ok = self.display.show(img, ser=adapter.ser)
                    if frame_ok:
                        self._last_sent_bytes = img.tobytes()
                        self._force_push = False

                # 6. Verify live SPP communication after transfer
                _progress("Verifying live MiniToo response...")
                verified = frame_ok and adapter.verify_connection(timeout=0.7)

                if not verified:
                    self.release_connection()
                    self.last_error = "Frame transfer or SPP verification failed"
                    self.last_error_time = time.time()
                    self.state.set_minitoo_status(False, "MINITOO ○ DISCONNECTED", "OFFLINE")
                    return {
                        "ok": False,
                        "status": "VERIFY_FAILED",
                        "port": detected_port,
                        "summary": f"Opened {detected_port}, but MiniToo did not confirm the dashboard frame.",
                        "instructions": (
                            "1. Check if MiniToo is still powered on and disconnected from your phone.\n"
                            "2. Click Fix connection again."
                        ),
                        "needs_bt_settings": False,
                    }

                self.reconnect_count += 1
                self.last_error = None
                self.config.last_successful_device = "minitoo"
                self.config.save()
                self.state.set_minitoo_status(True, f"MINITOO ● CONNECTED ({detected_port})", "CONNECTED")

                return {
                    "ok": True,
                    "status": "CONNECTED",
                    "port": detected_port,
                    "page": page_id,
                    "summary": f"Connected on {detected_port} and restored '{page_id.upper()}' dashboard.",
                    "instructions": "",
                    "needs_bt_settings": False,
                }
        finally:
            self._fixing_event.clear()
            self._wake_event.set()
            self._recovery_lock.release()

    def update_config(self, config: DashboardConfig):
        port_changed = (config.minitoo_port != self.config.minitoo_port)
        self.config = config
        active_pages = self.config.get_active_pages()
        if active_pages and self.state.minitoo_active_page not in active_pages:
            self.push_page(active_pages[0])
        else:
            self._force_push = True

        with self._conn_lock:
            if self._adapter:
                self._adapter.knob_enabled = getattr(self.config, "minitoo_knob_enabled", True)
                self._adapter.set_poll_rate(
                    getattr(self.config, "minitoo_poll_rate", "AUTO"),
                    getattr(self.config, "minitoo_bt_mode", "NORMAL"),
                )

        if port_changed:
            self._reconnect_requested = True
        self._wake_event.set()

    def start(self):
        if self._running:
            return
        self._running = True
        self._wake_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="MiniTooController")
        self._thread.start()

    def stop(self):
        self._running = False
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self.release_connection()
        self._run_parked.set()

    def push_page(self, page_id: str):
        """Immediately switch MiniToo to a requested page (e.g. from Desktop Card click)."""
        self.state.minitoo_active_page = page_id
        self._last_user_interaction = time.time()
        self._force_push = True

    def _render_active_frame(self) -> Optional[Image.Image]:
        p_id = self.state.minitoo_active_page
        if p_id not in self.config.get_active_pages():
            return None
        data = self.state.get_page(p_id)
        if not data:
            return None  # The demand-driven scheduler owns all collection.
        active_pages = self.config.get_active_pages()
        idx = active_pages.index(p_id) + 1 if p_id in active_pages else 1
        return render_dashboard_page(data, page_num=idx, total_pages=len(active_pages))

    def _run(self):
        backoff_idx = 0
        last_bt_enabled: Optional[bool] = None
        last_port_set: Optional[Tuple[str, ...]] = None

        try:
            while self._running:
                # Yield cleanly while an interactive Fix Connection / setup probe is running
                if self._fixing_event.is_set():
                    self._run_parked.set()
                    time.sleep(0.08)
                    continue

                # Check if desktop-only mode is selected
                if not self.config.hardware_enabled("minitoo"):
                    self.release_connection()
                    self.state.set_minitoo_status(False, "MINITOO ○ NOT SELECTED", "OFFLINE")
                    self._run_parked.set()
                    self._sleep_interruptible(1.5)
                    continue

                # Handle deferred reconnect requests cleanly on the owner thread
                if self._reconnect_requested:
                    self._reconnect_requested = False
                    had_open = self.release_connection()
                    self.state.set_minitoo_status(False, "MINITOO ○ RECONNECTING", "RECONNECTING")
                    if had_open:
                        self._run_parked.set()
                        self._sleep_interruptible(0.45)
                        if self._fixing_event.is_set() or not self._running:
                            continue

                # Check if fix_connection() already established a live adapter
                already_connected = False
                with self._serial_lock:
                    if self._adapter and self._adapter.ser and self._adapter.ser.is_open:
                        already_connected = True

                if not already_connected:
                    self._run_parked.clear()
                    # Track Bluetooth & COM port changes to reset backoff immediately
                    try:
                        cur_ports = tuple(sorted(p["device"] for p in get_all_com_ports()))
                        if last_port_set is not None and cur_ports != last_port_set:
                            backoff_idx = 0
                        last_port_set = cur_ports
                    except Exception:
                        pass

                    if self._fixing_event.is_set() or not self._running:
                        self._run_parked.set()
                        continue

                    # 1. Port Detection & Resolution (under exclusive serial lock)
                    from lifecycle import record_event
                    record_event("minitoo_discovery")
                    with self._serial_lock:
                        if self._fixing_event.is_set() or not self._running:
                            self._run_parked.set()
                            continue
                        diag = self._diagnose_keep_open()
                        self.last_diagnosis = diag

                        bt_now = diag.get("bluetooth_enabled")
                        if last_bt_enabled is False and bt_now is True:
                            backoff_idx = 0
                        last_bt_enabled = bt_now

                        st = diag["status"]
                        detected_port = diag.get("port")
                        open_ser = diag.get("open_serial")

                        if st != "FOUND" or not detected_port:
                            self._close_stray_handle(open_ser)
                            delay = self.BACKOFF_STEPS[min(backoff_idx, len(self.BACKOFF_STEPS) - 1)]
                            backoff_idx += 1
                            if st == "BLUETOOTH_OFF":
                                self.state.set_minitoo_status(False, "MINITOO ○ BLUETOOTH OFF", "BLUETOOTH OFF")
                            elif st in ("BLE_ONLY_PAIRED", "PAIRING_REQUIRED"):
                                self.state.set_minitoo_status(
                                    False,
                                    "MINITOO ○ PAIRING REQUIRED (Bluetooth Settings)",
                                    "PAIRING REQUIRED",
                                )
                            elif st == "PORT_BUSY":
                                self.state.set_minitoo_status(
                                    False,
                                    f"MINITOO ○ PORT BUSY ({diag.get('busy_port')})",
                                    "PORT BUSY",
                                )
                            else:
                                self.state.set_minitoo_status(False, "MINITOO ○ NOT FOUND", "NOT FOUND")
                            adapter_open = False
                        else:
                            if self._fixing_event.is_set() or not self._running:
                                self._close_stray_handle(open_ser)
                                self._run_parked.set()
                                continue

                            self._persist_detected_port(detected_port)
                            self.port = detected_port
                            self.display.port = detected_port

                            # 2. Connection Phase (reusing verified open_ser — zero close/reopen race)
                            self.state.set_minitoo_status(False, f"MINITOO ○ CONNECTING ({self.port})...", "CONNECTING")
                            try:
                                self._adapter = MiniTooInputAdapter(
                                    port=self.port,
                                    display=self.display,
                                    knob_enabled=getattr(self.config, "minitoo_knob_enabled", True),
                                    poll_rate=getattr(self.config, "minitoo_poll_rate", "AUTO"),
                                    bt_mode=getattr(self.config, "minitoo_bt_mode", "NORMAL"),
                                    existing_ser=open_ser,
                                )
                            except Exception as e:
                                self._close_stray_handle(open_ser)
                                self._adapter = None
                                self.last_error = str(e)
                                self.last_error_time = time.time()

                            adapter_open = bool(self._adapter and self._adapter.ser and self._adapter.ser.is_open)
                            if not adapter_open and self._adapter and self._adapter.last_error:
                                self.last_error = self._adapter.last_error
                                self.last_error_time = time.time()
                            delay = self.BACKOFF_STEPS[min(backoff_idx, len(self.BACKOFF_STEPS) - 1)]

                    if not adapter_open:
                        if st == "FOUND":
                            self.state.set_minitoo_status(False, f"MINITOO ○ RECONNECTING ({int(delay)}s)", "RECONNECTING")
                            backoff_idx += 1
                        self._run_parked.set()
                        self._sleep_interruptible(delay)
                        continue

                    # Connection Succeeded!
                    backoff_idx = 0
                    self.reconnect_count += 1
                    self.last_error = None
                    self.state.set_minitoo_status(True, f"MINITOO ● CONNECTED ({self.port})", "CONNECTED")
                    self.config.last_successful_device = "minitoo"
                    self.config.save()
                    self._last_sent_bytes = None
                    self._force_push = True

                    # Preserve current active dashboard page across reconnects
                    active_pages = self.config.get_active_pages()
                    if self.state.minitoo_active_page in active_pages:
                        pass
                    elif self.config.last_selected_page in active_pages:
                        self.state.minitoo_active_page = self.config.last_selected_page
                    elif active_pages:
                        self.state.minitoo_active_page = active_pages[0]

                # 3. Connected Operational Loop
                backoff_idx = 0
                last_channel_check = time.time()
                last_frame_sent_time = 0.0
                self._last_cycle_time = time.time()

                try:
                    while self._running and not self._fixing_event.is_set() and not self._reconnect_requested:
                        if not self.config.hardware_enabled("minitoo"):
                            self.release_connection()
                            break

                        self._run_parked.clear()
                        now = time.time()
                        active_pages = self.config.get_active_pages()

                        with self._serial_lock:
                            adapter = self._adapter
                            if not adapter or not adapter.ser or not adapter.ser.is_open:
                                break

                            # Channel drift check: 60s in NORMAL, 120s in LOW_INTERFERENCE
                            channel_check_interval = 120.0 if getattr(self.config, "minitoo_bt_mode", "NORMAL") == "LOW_INTERFERENCE" else 60.0
                            if now - last_channel_check >= channel_check_interval:
                                last_channel_check = now
                                ch = adapter.query_channel()
                                if ch is not None and ch != 5:
                                    print(f"[MINITOO] Channel drift detected (current: {ch}). Re-entering Custom/DIY Channel 5...")
                                    adapter.set_channel(5)
                                    self._force_push = True

                            # Auto-cycle check
                            if self.config.auto_cycle and len(active_pages) > 1:
                                if now - self._last_cycle_time >= self.config.rotation_interval and now - self._last_user_interaction >= 8.0:
                                    cur_p = self.state.minitoo_active_page
                                    cur_idx = active_pages.index(cur_p) if cur_p in active_pages else 0
                                    next_p = active_pages[(cur_idx + 1) % len(active_pages)]
                                    self.state.minitoo_active_page = next_p
                                    self._last_cycle_time = now
                                    self._force_push = True

                            # Check physical controls (Knob / Volume buttons)
                            event = adapter.poll_event()
                            if event == InputEvent.NEXT_PAGE and active_pages:
                                cur_p = self.state.minitoo_active_page
                                cur_idx = active_pages.index(cur_p) if cur_p in active_pages else 0
                                next_p = active_pages[(cur_idx + 1) % len(active_pages)]
                                print(f"[MINITOO] Hardware NEXT -> {next_p.upper()}")
                                self.state.minitoo_active_page = next_p
                                self._last_user_interaction = now
                                self._force_push = True

                            elif event == InputEvent.PREV_PAGE and active_pages:
                                cur_p = self.state.minitoo_active_page
                                cur_idx = active_pages.index(cur_p) if cur_p in active_pages else 0
                                prev_p = active_pages[(cur_idx - 1) % len(active_pages)]
                                print(f"[MINITOO] Hardware PREV -> {prev_p.upper()}")
                                self.state.minitoo_active_page = prev_p
                                self._last_user_interaction = now
                                self._force_push = True

                            # Render and transmit frame if needed
                            is_low_int = (getattr(self.config, "minitoo_bt_mode", "NORMAL") == "LOW_INTERFERENCE")
                            throttle_min = 3.0 if is_low_int else 0.5
                            can_send = self._force_push or (now - last_frame_sent_time >= throttle_min)

                            if can_send:
                                img = self._render_active_frame()
                                if img:
                                    frame_bytes = img.tobytes()
                                    if self._force_push or frame_bytes != self._last_sent_bytes:
                                        ok = self.display.show(img, ser=adapter.ser)
                                        if ok:
                                            self._last_sent_bytes = frame_bytes
                                            self._force_push = False
                                            last_frame_sent_time = now
                                            print(f"[MINITOO] Frame updated -> {self.state.minitoo_active_page.upper()}", flush=True)
                                        else:
                                            raise serial.SerialException("Display stream failed")

                        self._run_parked.set()
                        time.sleep(0.08)

                except Exception as e:
                    self.last_error = str(e)
                    self.last_error_time = time.time()
                    print(f"[MINITOO] Disconnect detected: {e}")
                    self.release_connection()
                    self.state.set_minitoo_status(False, "MINITOO ○ RECONNECTING", "RECONNECTING")
                    self._run_parked.set()
                    self._sleep_interruptible(0.5)
        finally:
            self._run_parked.set()



# ==============================================================================
# 5. LONG-RUNNING DITOO CONTROLLER WITH BLE AUTO-RECOVERY & ASSET ROTATION
# ==============================================================================
class DitooController:
    """
    Manages long-running BLE connection and animation rotation for Divoom Ditoo 16x16:
    - Auto-detects and connects to DitooPro-Light over BLE (remembered MAC or scan).
    - Auto-reconnects with backoff if Ditoo is powered off or moves out of range.
    - Independent market data polling (crypto & stocks) with resilient caching.
    - Rotates through enabled Crypto coins and configured Stock tickers:
        1. Ticker / Logo (1s)
        2. USD Price (2s)
        3. 24h Change % with direction indicator (2s)
    - Updates DashboardState with the exact 16x16 pixel frame for sharp GUI live preview.
    - Pause / Resume, Next / Previous navigation, and Brightness control.
    """

    def __init__(self, state: DashboardState, config: Optional[DashboardConfig] = None):
        self.state = state
        self.config = config or state.config
        self.device = DitooDevice(ble_address=self.config.ditoo_mac)
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

        # Market data providers & caches
        self._crypto_collector = MultiCryptoCollector()
        self._market_provider = get_market_data_provider()
        self._crypto_data: Dict[str, Any] = {}
        self._stock_data: Dict[str, Any] = {}
        self._last_market_update_time: float = 0.0

        # Animation & rotation state
        self._asset_index: int = 0
        self._frame_step: int = 0  # 0: Logo, 1: Price, 2: Change
        self._step_start_time: float = time.time()
        self._force_push: bool = True
        self._last_brightness: int = self.config.ditoo_brightness
        self._last_sent_bytes: Optional[bytes] = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True, name="DitooController")
        self._thread.start()

    def stop(self):
        self._running = False
        if self._loop and self._loop.is_running():
            async def shutdown():
                tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
                for task in tasks:
                    task.cancel()
                await self.device.disconnect()
            future = asyncio.run_coroutine_threadsafe(shutdown(), self._loop)
            try:
                future.result(timeout=3.0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def update_config(self, config: DashboardConfig):
        mac_changed = (config.ditoo_mac != self.config.ditoo_mac)
        self.config = config
        self.device.ble_address = config.ditoo_mac
        if config.ditoo_brightness != self._last_brightness:
            self._force_push = True
        if mac_changed and self.device.is_connected:
            if self._loop:
                asyncio.run_coroutine_threadsafe(self.device.disconnect(), self._loop)

    def next_asset(self):
        """Advance to next asset immediately."""
        assets = self._get_active_assets()
        if assets:
            self._asset_index = (self._asset_index + 1) % len(assets)
        self._frame_step = 0
        self._step_start_time = time.time()
        self._force_push = True

    def prev_asset(self):
        """Go to previous asset immediately."""
        assets = self._get_active_assets()
        if assets:
            self._asset_index = (self._asset_index - 1) % len(assets)
        self._frame_step = 0
        self._step_start_time = time.time()
        self._force_push = True

    def toggle_pause(self):
        """Toggle pause state."""
        self.config.ditoo_is_paused = not self.config.ditoo_is_paused
        self.config.save()
        self._step_start_time = time.time()

    def set_brightness(self, val: int):
        """Set screen brightness (0-100)."""
        self.config.ditoo_brightness = max(0, min(100, int(val)))
        self.config.save()
        self._force_push = True

    def _get_active_assets(self) -> List[Tuple[str, str]]:
        assets: List[Tuple[str, str]] = []
        if self.config.ditoo_enabled_crypto_page:
            for c in self.config.ditoo_enabled_cryptos:
                assets.append(("crypto", c.upper()))
        if self.config.ditoo_enabled_stock_page:
            for s in self.config.ditoo_stock_tickers:
                assets.append(("stock", s.upper()))
        return assets

    def _poll_market_data(self):
        """Fetch market data from existing providers without blanking on error."""
        if not self._running or not self.config.ditoo_data_enabled():
            return
        # 1. Crypto
        try:
            c_assets = self._crypto_collector.get_all_assets() if self.config.ditoo_enabled_crypto_page and self.config.ditoo_enabled_cryptos else {}
            if c_assets:
                self._crypto_data.update(c_assets)
                self._last_market_update_time = time.time()
        except Exception as e:
            print(f"[DITOO DATA] Crypto poll error: {e}")

        # 2. Stocks
        try:
            tickers = self.config.ditoo_stock_tickers
            if tickers and self._running and self.config.ditoo_data_enabled() and self.config.ditoo_enabled_stock_page:
                s_quotes = self._market_provider.get_quotes_for_symbols(tickers)
                if s_quotes:
                    self._stock_data.update(s_quotes)
                    self._last_market_update_time = time.time()
        except Exception as e:
            print(f"[DITOO DATA] Stock poll error: {e}")

    def _render_current_frame(self, asset_type: str, symbol: str) -> Tuple[Image.Image, str, float]:
        """Render the 16x16 frame for current step and return (Image, frame_type, dwell_seconds)."""
        dwell = 2.0
        frame_type = "LOGO"

        if asset_type == "crypto":
            asset_obj = self._crypto_data.get(symbol.lower())
            price = asset_obj.price if asset_obj else 0.0
            change_pct = asset_obj.change_24h_pct if asset_obj else 0.0

            if self._frame_step == 0:
                img = Crypto16Renderer.render_icon_frame(symbol)
                frame_type = "ICON"
                dwell = self.config.ditoo_frame_logo_dwell
            elif self._frame_step == 1:
                img = Crypto16Renderer.render_price_frame(symbol, price)
                frame_type = "PRICE"
                dwell = self.config.ditoo_frame_price_dwell
            else:
                img = Crypto16Renderer.render_change_frame(change_pct)
                frame_type = "CHANGE"
                dwell = self.config.ditoo_frame_change_dwell

        else:
            stock_obj = self._stock_data.get(symbol.upper())
            price = stock_obj.price if stock_obj else 0.0
            change_pct = stock_obj.change_pct if stock_obj else 0.0

            if self._frame_step == 0:
                img = Stock16Renderer.render_symbol_frame(symbol)
                frame_type = "TICKER"
                dwell = self.config.ditoo_frame_logo_dwell
            elif self._frame_step == 1:
                img = Stock16Renderer.render_price_frame(symbol, price)
                frame_type = "PRICE"
                dwell = self.config.ditoo_frame_price_dwell
            else:
                img = Stock16Renderer.render_change_frame(change_pct)
                frame_type = "CHANGE"
                dwell = self.config.ditoo_frame_change_dwell

        return img, frame_type, dwell

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main_async_loop())
        except asyncio.CancelledError:
            pass
        finally:
            pending = asyncio.all_tasks(self._loop)
            for task in pending:
                task.cancel()
            if pending:
                self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self._loop.run_until_complete(self.device.disconnect())
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            self._loop.run_until_complete(self._loop.shutdown_default_executor())
            self._loop.close()

    async def _main_async_loop(self):
        # Initial market data poll
        self._poll_market_data()

        # Run concurrent background tasks
        data_task = asyncio.create_task(self._market_data_loop())
        display_task = asyncio.create_task(self._display_loop())

        await asyncio.gather(data_task, display_task)

    async def _market_data_loop(self):
        """Independent market data refresh loop (every 35 seconds)."""
        while self._running:
            try:
                await asyncio.sleep(35.0)
                if not self._running:
                    break
                await asyncio.to_thread(self._poll_market_data)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[DITOO DATA] Error in market data loop: {e}")
                await asyncio.sleep(5.0)

    async def _display_loop(self):
        """Main connection management, frame rotation, and hardware stream loop."""
        reconnect_delay = 3.0

        while self._running:
            # Check if desktop-only mode is selected
            if not self.config.hardware_enabled("ditoo"):
                if self.device.is_connected:
                    await self.device.disconnect()
                self.state.set_ditoo_status(False, "DITOO ○ NOT SELECTED", "OFFLINE")
                await self._advance_preview_frame()
                await asyncio.sleep(1.0)
                continue

            # 1. Connection Phase
            if not self.device.is_connected:
                self.state.set_ditoo_status(False, "DITOO ○ CONNECTING...", "CONNECTING")
                try:
                    from lifecycle import record_event
                    record_event("ditoo_connect")
                    ok = await self.device.connect_ble(timeout=5.0)
                    if ok:
                        self.state.set_ditoo_status(True, f"DITOO ● CONNECTED ({self.device.ble_address})", "CONNECTED")
                        self.config.last_successful_device = "ditoo"
                        self.config.save()
                        # Sync brightness
                        await self.device.set_brightness(self.config.ditoo_brightness)
                        self._last_brightness = self.config.ditoo_brightness
                        self._force_push = True
                    else:
                        self.state.set_ditoo_status(False, "DITOO ○ RECONNECTING (3s)", "RECONNECTING")
                        # Even if BLE is disconnected, generate preview frames
                        await self._advance_preview_frame()
                        await asyncio.sleep(reconnect_delay)
                        continue
                except Exception as ce:
                    print(f"[DITOO] Connection attempt error: {ce}")
                    self.state.set_ditoo_status(False, "DITOO ○ RECONNECTING (3s)", "RECONNECTING")
                    await self._advance_preview_frame()
                    await asyncio.sleep(reconnect_delay)
                    continue


            # 2. Operational Connected Loop
            try:
                active_assets = self._get_active_assets()
                if not active_assets:
                    await asyncio.sleep(0.5)
                    continue

                if self._asset_index >= len(active_assets):
                    self._asset_index = 0

                asset_type, symbol = active_assets[self._asset_index]
                now = time.time()

                # Render current frame
                img, frame_type, dwell = self._render_current_frame(asset_type, symbol)
                frame_bytes = img.tobytes()

                # Push to hardware if changed or forced
                if self._force_push or frame_bytes != self._last_sent_bytes:
                    sent_ok = await self.device.show_frame(img)
                    if sent_ok:
                        self._last_sent_bytes = frame_bytes
                        self._force_push = False
                        # Update state for Desktop GUI Live Preview
                        self.state.set_ditoo_frame(symbol, frame_type, img, self._last_market_update_time)
                    else:
                        raise RuntimeError("BLE frame transmission failed")

                # Handle brightness change
                if self.config.ditoo_brightness != self._last_brightness:
                    await self.device.set_brightness(self.config.ditoo_brightness)
                    self._last_brightness = self.config.ditoo_brightness

                # Check dwell timer for step progression
                if not self.config.ditoo_is_paused and self.config.ditoo_auto_rotation:
                    if now - self._step_start_time >= dwell:
                        self._frame_step = (self._frame_step + 1) % 3
                        self._step_start_time = now
                        if self._frame_step == 0:
                            # Advance to next asset
                            self._asset_index = (self._asset_index + 1) % len(active_assets)
                        self._force_push = True

                await asyncio.sleep(0.08)

            except Exception as e:
                print(f"[DITOO] Disconnection or transmission failure: {e}")
                await self.device.disconnect()
                self.state.set_ditoo_status(False, "DITOO ○ DISCONNECTED")
                await asyncio.sleep(1.0)

    async def _advance_preview_frame(self):
        """Keep GUI preview animated even when physical device is offline."""
        try:
            active_assets = self._get_active_assets()
            if not active_assets:
                return
            if self._asset_index >= len(active_assets):
                self._asset_index = 0
            asset_type, symbol = active_assets[self._asset_index]
            now = time.time()
            img, frame_type, dwell = self._render_current_frame(asset_type, symbol)
            self.state.set_ditoo_frame(symbol, frame_type, img, self._last_market_update_time)
            if not self.config.ditoo_is_paused and self.config.ditoo_auto_rotation:
                if now - self._step_start_time >= dwell:
                    self._frame_step = (self._frame_step + 1) % 3
                    self._step_start_time = now
                    if self._frame_step == 0:
                        self._asset_index = (self._asset_index + 1) % len(active_assets)
        except Exception:
            pass
