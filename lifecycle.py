"""Dashboard-only Windows lifetime boundary; never attaches to other apps."""
from __future__ import annotations

import atexit
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes

_handles = []
_mutex_handle = None
_kernel32 = None

MUTEX_NAME = r"Local\AiDeskDashboard.ManualOnly"


def record_event(event, **details):
    """Optional local verification log, enabled only by the test launcher."""
    path = os.environ.get("AI_DESK_LIFECYCLE_REPORT")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(dict(event=event, pid=os.getpid(),
                                             time=time.time(), **details)) + "\n")
        except OSError:
            pass


def release():
    """Explicitly release the single-instance mutex so rapid reopen succeeds cleanly."""
    global _mutex_handle
    if sys.platform != "win32":
        return
    handle = _mutex_handle
    if handle:
        _mutex_handle = None
        try:
            kernel = _kernel32 or ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(handle)
        except Exception:
            pass


def focus_existing_instance(window_title: str = "AI Desk Dashboard", timeout: float = 0.6) -> bool:
    """Find an existing visible/minimized dashboard window in another process and restore it."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
    except Exception:
        return False

    current_pid = os.getpid()
    deadline = time.monotonic() + max(0.0, timeout)

    while True:
        found = []

        def _enum_cb(hwnd, _lparam):
            if not user32.IsWindow(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value != window_title:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == current_pid:
                return True
            if user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                found.append(hwnd)
                return False
            return True

        try:
            user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        except Exception:
            return False

        if found:
            hwnd = found[0]
            try:
                SW_RESTORE = 9
                SW_SHOW = 5
                user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            return True

        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def show_error_dialog(title: str, message: str) -> None:
    """Display a visible native Windows error dialog on startup failure."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AI_DESK_NO_GUI_ERROR"):
        return
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
        MB_ICONERROR = 0x00000010
        MB_TOPMOST = 0x00040000
        user32.MessageBoxW(None, message, title, MB_ICONERROR | MB_TOPMOST)
    except Exception:
        pass


def initialize():
    """Allow one visible app and kill only its descendants when it exits/crashes.

    The job handle is deliberately retained until Windows closes process handles.
    It is not inherited by children, so an orphan cannot keep the job alive.
    """
    global _mutex_handle, _kernel32
    if sys.platform != "win32":
        return True
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32 = kernel
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    mutex = kernel.CreateMutexW(None, False, MUTEX_NAME)
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        kernel.CloseHandle(mutex)
        return False
    _mutex_handle = mutex
    atexit.register(release)

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in
                    ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                     "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                               ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        raise ctypes.WinError(error)
    if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        # If an external launcher already placed us in a non-nested job (ERROR_ACCESS_DENIED=5),
        # continue running instead of aborting startup.
        if error == 5:
            record_event("started", child_cleanup="windows_job_skipped_access_denied")
            return True
        raise ctypes.WinError(error)
    _handles.append(job)
    record_event("started", child_cleanup="windows_job")
    return True
