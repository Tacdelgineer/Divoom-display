#!/usr/bin/env python3
"""
Hardware Detection, Bluetooth Diagnostics & Verification for Divoom MiniToo.
Enumerates serial/Bluetooth SPP ports on Windows, checks Bluetooth radio and
Classic vs BLE pairing state via Win32 BluetoothAPIs, prioritizes outgoing
Bluetooth SPP ports (ignoring incoming 000000000000 ports), and safely probes
using read-only SPP frames (0xBD 0x13 Display Channel query).
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple


try:
    import serial
    import serial.tools.list_ports
except ImportError:
    serial = None

from inputs import frame_spp, extract_packets


def is_incoming_bt_port(hwid: str) -> bool:
    """Return True if HWID represents a Windows Incoming Bluetooth COM port (unbound)."""
    upper = (hwid or "").upper()
    return "BTHENUM" in upper and "000000000000_00000000" in upper


def is_outgoing_bt_port(hwid: str) -> bool:
    """Return True if HWID represents an Outgoing Bluetooth Classic SPP COM port."""
    upper = (hwid or "").upper()
    return "BTHENUM" in upper and "{00001101-" in upper and not is_incoming_bt_port(upper)


def check_bluetooth_radio_enabled() -> Tuple[Optional[bool], str]:
    """
    Check whether at least one Windows Bluetooth radio is present and enabled.
    Returns (True, detail) if enabled, (False, detail) if disabled/absent,
    or (None, detail) if platform/API cannot be queried.
    """
    if sys.platform != "win32":
        return (None, "Bluetooth radio check unavailable on this OS")

    try:
        from ctypes import wintypes

        bt = ctypes.WinDLL("BluetoothAPIs.dll")
        bt.BluetoothFindFirstRadio.restype = wintypes.HANDLE
        bt.BluetoothFindRadioClose.argtypes = [wintypes.HANDLE]
        bt.BluetoothIsConnectable.argtypes = [wintypes.HANDLE]
        bt.BluetoothIsConnectable.restype = wintypes.BOOL

        kernel32 = ctypes.WinDLL("kernel32.dll")
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD)]

        params = BLUETOOTH_FIND_RADIO_PARAMS(dwSize=ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wintypes.HANDLE()
        h_find = bt.BluetoothFindFirstRadio(ctypes.byref(params), ctypes.byref(h_radio))
        if not h_find:
            return (False, "Windows Bluetooth is turned off or no active Bluetooth adapter was found.")

        try:
            bt.BluetoothFindRadioClose(h_find)
        finally:
            if h_radio.value:
                kernel32.CloseHandle(h_radio)
        return (True, "Windows Bluetooth radio is active.")
    except Exception as e:
        return (None, f"Could not query Bluetooth radio: {e}")


def get_bluetooth_classic_devices() -> List[Dict[str, Any]]:
    """
    Query Windows Bluetooth Classic (BR/EDR) devices via BluetoothAPIs.dll.
    Returns list of dicts: {mac, name, authenticated, connected, remembered}.
    """
    if sys.platform != "win32":
        return []

    try:
        from ctypes import wintypes

        bt = ctypes.WinDLL("BluetoothAPIs.dll")
        bt.BluetoothFindFirstRadio.restype = wintypes.HANDLE
        bt.BluetoothFindRadioClose.argtypes = [wintypes.HANDLE]
        bt.BluetoothFindFirstDevice.restype = wintypes.HANDLE
        bt.BluetoothFindNextDevice.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        bt.BluetoothFindNextDevice.restype = wintypes.BOOL
        bt.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]

        kernel32 = ctypes.WinDLL("kernel32.dll")
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        class SYSTEMTIME(ctypes.Structure):
            _fields_ = [
                ("wYear", wintypes.WORD), ("wMonth", wintypes.WORD),
                ("wDayOfWeek", wintypes.WORD), ("wDay", wintypes.WORD),
                ("wHour", wintypes.WORD), ("wMinute", wintypes.WORD),
                ("wSecond", wintypes.WORD), ("wMilliseconds", wintypes.WORD),
            ]

        class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD)]

        class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("fReturnAuthenticated", wintypes.BOOL),
                ("fReturnRemembered", wintypes.BOOL),
                ("fReturnUnknown", wintypes.BOOL),
                ("fReturnConnected", wintypes.BOOL),
                ("fIssueInquiry", wintypes.BOOL),
                ("cTimeoutMultiplier", ctypes.c_ubyte),
                ("hRadio", wintypes.HANDLE),
            ]

        class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("Address", ctypes.c_uint64),
                ("ulClassofDevice", wintypes.ULONG),
                ("fConnected", wintypes.BOOL),
                ("fRemembered", wintypes.BOOL),
                ("fAuthenticated", wintypes.BOOL),
                ("stLastSeen", SYSTEMTIME),
                ("stLastUsed", SYSTEMTIME),
                ("szName", ctypes.c_wchar * 248),
            ]

        p_radio = BLUETOOTH_FIND_RADIO_PARAMS(dwSize=ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wintypes.HANDLE()
        h_find_r = bt.BluetoothFindFirstRadio(ctypes.byref(p_radio), ctypes.byref(h_radio))
        if not h_find_r:
            return []
        bt.BluetoothFindRadioClose(h_find_r)

        devices: List[Dict[str, Any]] = []
        try:
            params = BLUETOOTH_DEVICE_SEARCH_PARAMS(
                dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS),
                fReturnAuthenticated=True,
                fReturnRemembered=True,
                fReturnUnknown=False,
                fReturnConnected=True,
                fIssueInquiry=False,
                cTimeoutMultiplier=1,
                hRadio=h_radio,
            )
            info = BLUETOOTH_DEVICE_INFO(dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_INFO))
            h_find = bt.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(info))
            if h_find:
                try:
                    while True:
                        mac = ":".join(
                            f"{(info.Address >> (8 * i)) & 0xFF:02X}"
                            for i in reversed(range(6))
                        )
                        devices.append({
                            "mac": mac,
                            "mac_plain": mac.replace(":", ""),
                            "name": info.szName or "",
                            "authenticated": bool(info.fAuthenticated),
                            "connected": bool(info.fConnected),
                            "remembered": bool(info.fRemembered),
                        })
                        if not bt.BluetoothFindNextDevice(h_find, ctypes.byref(info)):
                            break
                finally:
                    bt.BluetoothFindDeviceClose(h_find)
        finally:
            if h_radio.value:
                kernel32.CloseHandle(h_radio)
        return devices
    except Exception:
        return []


def get_all_com_ports() -> List[Dict[str, str]]:
    """Return all available COM ports with device info."""
    if serial is None:
        return []
    ports = []
    for p in serial.tools.list_ports.comports():
        hwid = p.hwid or ""
        ports.append({
            "device": p.device,
            "description": p.description or "",
            "hwid": hwid,
            "manufacturer": p.manufacturer or "",
            "is_outgoing_bt": is_outgoing_bt_port(hwid),
            "is_incoming_bt": is_incoming_bt_port(hwid),
        })
    return ports


def _classify_serial_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "access is denied" in low or "permissionerror" in low or "in use" in low:
        return "PORT_BUSY"
    if "cannot find the file" in low or "filenotfounderror" in low or "does not exist" in low:
        return "PORT_MISSING"
    if "semaphore timeout" in low or "121" in low or "timed out" in low:
        return "CONNECT_TIMEOUT"
    return msg


def probe_and_open_divoom_device(
    port_name: str,
    timeout: float = 0.6,
    busy_retries: int = 1,
    busy_retry_delay: float = 0.45,
) -> Tuple[bool, Optional[str], Optional[Any]]:
    """
    Safely probe a serial port using the read-only 0xBD 0x13 (Display Channel query).
    On success, returns (True, None, open_serial_handle) so the caller can reuse the
    verified RFCOMM connection without closing and immediately reopening COMx.
    On failure, always closes any opened handle and returns (False, reason, None).
    """
    if serial is None:
        return (False, "PYSERIAL_MISSING", None)

    attempts = max(1, 1 + int(busy_retries))
    last_err: Optional[str] = None
    for attempt in range(attempts):
        ser = None
        keep = False
        try:
            ser = serial.Serial(port_name, 115200, timeout=min(0.15, timeout), write_timeout=0.5)
            time.sleep(0.12)
            if ser.in_waiting:
                ser.read(ser.in_waiting)

            # Send safe read-only channel query: 0xBD 0x13
            ser.write(frame_spp(0xBD, bytes([0x13])))
            ser.flush()

            t0 = time.time()
            buf = bytearray()
            while time.time() - t0 < timeout:
                if ser.in_waiting:
                    buf.extend(ser.read(ser.in_waiting))
                    pkts = extract_packets(bytes(buf))
                    for cmd, _body in pkts:
                        if cmd in (0xBD, 0x09, 0x13, 0x04):
                            keep = True
                            return (True, None, ser)
                time.sleep(0.01)

            last_err = "NO_RESPONSE"
            break
        except Exception as e:
            err = _classify_serial_error(e)
            last_err = err
            if err == "PORT_BUSY" and attempt + 1 < attempts:
                time.sleep(busy_retry_delay)
                continue
            break
        finally:
            if ser is not None and not keep:
                try:
                    ser.close()
                except Exception:
                    pass

    return (False, last_err or "NO_RESPONSE", None)


def probe_divoom_device_detailed(port_name: str, timeout: float = 0.6) -> Tuple[bool, Optional[str]]:
    """
    Safely probe a serial port using the read-only 0xBD 0x13 (Display Channel query).
    Returns (True, None) if a valid Divoom SPP response is received,
    or (False, error_code_or_reason) otherwise. Always closes the serial handle.
    """
    ok, err, ser = probe_and_open_divoom_device(port_name, timeout=timeout)
    if ser is not None:
        try:
            ser.close()
        except Exception:
            pass
    return (ok, err)


def probe_divoom_device(port_name: str, timeout: float = 0.6) -> bool:
    """
    Safely probe a serial port using the read-only 0xBD 0x13 (Display Channel query).
    Returns True if a valid Divoom SPP response is received.
    """
    ok, _ = probe_divoom_device_detailed(port_name, timeout=timeout)
    return ok


_DEFAULT_PROBE_FN = probe_divoom_device
_DEFAULT_PROBE_DETAILED_FN = probe_divoom_device_detailed


def _score_com_ports(
    all_ports: List[Any],
    known_minitoo_macs: Optional[List[str]] = None,
) -> List[Tuple[int, str, str]]:
    """
    Score COM ports as MiniToo candidates.
    Incoming BT COM ports (000000000000_00000000) are strongly deprioritized
    because they cannot initiate outgoing RFCOMM connections.
    Returns descending list of (score, device, hwid).
    """
    macs = [m.upper().replace(":", "") for m in (known_minitoo_macs or []) if m]
    scored: List[Tuple[int, str, str]] = []
    for p in all_ports:
        score = 0
        desc = (getattr(p, "description", "") or "").lower()
        hwid = (getattr(p, "hwid", "") or "").upper()
        dev = getattr(p, "device", "")

        if is_incoming_bt_port(hwid):
            score = 5
        else:
            if "minitoo" in desc or "divoom" in desc:
                score += 100
            if "05D6" in hwid or any(m in hwid for m in macs):
                score += 90
            if is_outgoing_bt_port(hwid):
                score += 70
            elif "BTHENUM" in hwid:
                score += 50
            else:
                score += 10

        scored.append((score, dev, hwid))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def detect_minitoo_port(preferred_port: Optional[str] = "AUTO") -> Optional[str]:
    """
    Auto-detect and verify the Divoom MiniToo Bluetooth Classic SPP COM port.

    Logic:
    1. Enumerate currently present COM ports.
    2. If a specific valid COM port is preferred (not 'AUTO') and present, probe it first.
       If it responds with a valid Divoom SPP frame, return it.
    3. Score remaining ports (prioritizing outgoing BT SPP ports and Divoom VID/MAC,
       skipping unbound incoming BT ports).
    4. Probe candidates in descending score order and return the first verified port.
    """
    if serial is None:
        return None

    all_ports = list(serial.tools.list_ports.comports())
    present_names = {p.device.upper() for p in all_ports}

    # Step 1: Check explicitly requested port if not AUTO and currently present
    probed: set[str] = set()
    if preferred_port and preferred_port.upper() != "AUTO":
        p_name = preferred_port.strip().upper()
        if p_name in present_names:
            probed.add(p_name)
            if probe_divoom_device(p_name):
                return p_name

    # Collect known MiniToo MACs from Windows Classic BT list if available
    bt_devs = get_bluetooth_classic_devices()
    minitoo_macs = [
        d["mac_plain"]
        for d in bt_devs
        if "minitoo" in d.get("name", "").lower() or "divoom" in d.get("name", "").lower()
    ]

    scored = _score_com_ports(all_ports, known_minitoo_macs=minitoo_macs)

    # Step 2: Probe outgoing Bluetooth SPP / Divoom candidates
    for score, dev, _hwid in scored:
        if score >= 50 and dev.upper() not in probed:
            probed.add(dev.upper())
            if probe_divoom_device(dev):
                return dev

    return None


def diagnose_minitoo_bluetooth(
    preferred_port: Optional[str] = "AUTO",
    keep_open: bool = False,
) -> Dict[str, Any]:
    """
    Run a complete, truthful diagnosis of Windows Bluetooth, Classic vs BLE pairing,
    and outgoing SPP COM ports for the Divoom MiniToo.
    Never reports FOUND unless a physical MiniToo actually responds to an SPP query.
    When keep_open=True, returns the verified open serial handle under result['open_serial']
    so callers can reuse it without triggering a Windows RFCOMM close->reopen race.
    """
    result: Dict[str, Any] = {
        "bluetooth_enabled": None,
        "status": "NOT_FOUND",
        "port": None,
        "open_serial": None,
        "preferred_port": preferred_port or "AUTO",
        "preferred_port_exists": False,
        "candidate_ports": [],
        "incoming_bt_ports": [],
        "classic_paired": False,
        "classic_connected": False,
        "ble_only_detected": False,
        "busy_port": None,
        "probe_errors": {},
        "summary": "",
        "instructions": "",
        "needs_bt_settings": False,
    }

    # 1. Check Bluetooth radio
    bt_on, bt_detail = check_bluetooth_radio_enabled()
    result["bluetooth_enabled"] = bt_on
    if bt_on is False:
        result["status"] = "BLUETOOTH_OFF"
        result["summary"] = "Windows Bluetooth is turned off (or no active Bluetooth adapter)."
        result["instructions"] = (
            "1. Turn Bluetooth ON in Windows Settings.\n"
            "2. Ensure your MiniToo is powered on.\n"
            "3. Click [ FIX CONNECTION ] again."
        )
        result["needs_bt_settings"] = True
        return result

    if serial is None:
        result["status"] = "NOT_FOUND"
        result["summary"] = "pyserial is not installed."
        return result

    # 2. Inspect Classic Bluetooth devices
    bt_devs = get_bluetooth_classic_devices()
    minitoo_bt = [
        d for d in bt_devs
        if "minitoo" in d.get("name", "").lower() or "divoom" in d.get("name", "").lower()
    ]
    minitoo_macs = [d["mac_plain"] for d in minitoo_bt]
    classic_paired = any(d.get("authenticated") or d.get("remembered") for d in minitoo_bt)
    classic_connected = any(d.get("connected") for d in minitoo_bt)
    ble_only = any(
        (not d.get("authenticated") and not d.get("remembered"))
        for d in minitoo_bt
    ) and not classic_paired

    result["classic_paired"] = classic_paired
    result["classic_connected"] = classic_connected
    result["ble_only_detected"] = ble_only

    # 3. Inspect COM ports
    all_ports = list(serial.tools.list_ports.comports())
    present_names = {p.device.upper() for p in all_ports}
    pref = (preferred_port or "AUTO").strip().upper()
    result["preferred_port_exists"] = (pref != "AUTO" and pref in present_names)

    scored = _score_com_ports(all_ports, known_minitoo_macs=minitoo_macs)
    outgoing_candidates = [dev for score, dev, _ in scored if score >= 50]
    incoming_ports = [dev for score, dev, _ in scored if score == 5]
    result["candidate_ports"] = outgoing_candidates
    result["incoming_bt_ports"] = incoming_ports

    # 4. Probe preferred port first if present, then outgoing BT SPP candidates
    probe_order: List[str] = []
    if pref != "AUTO" and pref in present_names:
        probe_order.append(pref)
    for dev in outgoing_candidates:
        if dev.upper() not in {p.upper() for p in probe_order}:
            probe_order.append(dev)

    busy_port: Optional[str] = None
    timeout_ports: List[str] = []

    for dev in probe_order:
        open_ser = None
        if probe_divoom_device is not _DEFAULT_PROBE_FN:
            ok = bool(probe_divoom_device(dev))
            err = None if ok else "NO_RESPONSE"
        elif probe_divoom_device_detailed is not _DEFAULT_PROBE_DETAILED_FN:
            ok, err = probe_divoom_device_detailed(dev, timeout=0.6)
        elif keep_open:
            ok, err, open_ser = probe_and_open_divoom_device(dev, timeout=0.6)
        else:
            ok, err = probe_divoom_device_detailed(dev, timeout=0.6)
        if ok:
            result["status"] = "FOUND"
            result["port"] = dev
            result["open_serial"] = open_ser
            result["summary"] = f"Verified Divoom MiniToo SPP link on {dev}."
            return result
        result["probe_errors"][dev] = err or "NO_RESPONSE"
        if err == "PORT_BUSY" and busy_port is None:
            busy_port = dev
        elif err in ("CONNECT_TIMEOUT", "NO_RESPONSE"):
            timeout_ports.append(dev)

    # 5. Classify the exact failure reason
    if busy_port:
        result["status"] = "PORT_BUSY"
        result["busy_port"] = busy_port
        result["summary"] = f"{busy_port} is locked by another process (Access is denied)."
        result["instructions"] = (
            f"1. Close any other AI Desk Dashboard instance or terminal using {busy_port}.\n"
            "2. Click [ FIX CONNECTION ] again."
        )
        return result

    if ble_only and not outgoing_candidates:
        result["status"] = "BLE_ONLY_PAIRED"
        result["summary"] = (
            "Only MiniToo BLE (Divoom MiniToo-App) is paired — Classic SPP COM port is missing."
        )
        result["instructions"] = (
            "MiniToo requires Bluetooth Classic pairing to create its SPP COM port:\n"
            "1. Disconnect MiniToo Bluetooth audio from your phone (if connected).\n"
            "2. In Windows Bluetooth Settings, click 'Add device' → 'Bluetooth'.\n"
            "3. Pair 'Divoom MiniToo-Audio' (not just 'Divoom MiniToo-App').\n"
            "4. Return here and click [ FIX CONNECTION ]."
        )
        result["needs_bt_settings"] = True
        return result

    if outgoing_candidates and timeout_ports:
        ports_str = ", ".join(timeout_ports)
        result["status"] = "DEVICE_UNREACHABLE"
        result["summary"] = (
            f"Found Bluetooth COM port ({ports_str}), but MiniToo did not answer SPP handshake."
        )
        result["instructions"] = (
            "1. Confirm MiniToo is powered ON and within range.\n"
            "2. If MiniToo is connected to your phone, disconnect it on the phone first.\n"
            "3. Wait 2 seconds, then click [ FIX CONNECTION ]."
        )
        return result

    if not outgoing_candidates and (incoming_ports or bt_on):
        result["status"] = "PAIRING_REQUIRED"
        stale_note = f" Saved port {pref} no longer exists." if (pref != "AUTO" and not result["preferred_port_exists"]) else ""
        result["summary"] = (
            f"No outgoing MiniToo Bluetooth SPP COM port found.{stale_note}"
        )
        result["instructions"] = (
            "1. Disconnect MiniToo from your phone's Bluetooth if currently connected.\n"
            "2. In Windows Bluetooth Settings, click 'Add device' → 'Bluetooth'.\n"
            "3. Pair 'Divoom MiniToo-Audio' so Windows creates an outgoing SPP COM port.\n"
            "4. Return here and click [ FIX CONNECTION ]."
        )
        result["needs_bt_settings"] = True
        return result

    result["status"] = "NOT_FOUND"
    result["summary"] = "No MiniToo serial or Bluetooth SPP port detected."
    result["instructions"] = (
        "1. Turn on Bluetooth and power on your Divoom MiniToo.\n"
        "2. Pair 'Divoom MiniToo-Audio' in Windows Bluetooth Settings.\n"
        "3. Click [ FIX CONNECTION ]."
    )
    result["needs_bt_settings"] = True
    return result


def open_windows_bluetooth_settings() -> bool:
    """Launch Windows Bluetooth Settings screen directly without flashing a console."""
    try:
        if sys.platform == "win32":
            os.startfile("ms-settings:bluetooth")
            return True
        return False
    except Exception:
        return False


def detect_minitoo_connection_state(preferred_port: Optional[str] = "AUTO") -> Tuple[str, Optional[str]]:
    """
    Evaluate MiniToo hardware connection state:
    Returns (status, port_or_detail):
    - ("FOUND", port): device verified via SPP handshake
    - ("BLUETOOTH OFF", None): Windows Bluetooth radio is off/unavailable
    - ("PAIRING REQUIRED", None): Bluetooth active, but no MiniToo Classic SPP port paired
    - ("NOT FOUND", None): No serial or Bluetooth devices available / device unreachable
    """
    diag = diagnose_minitoo_bluetooth(preferred_port)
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


