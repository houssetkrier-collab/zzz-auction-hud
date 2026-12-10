"""Pure-ctypes 64-bit Win32 SendInput foreground click driver with fail-safe checks."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import time
from typing import Sequence, Tuple

try:
    import win32gui  # type: ignore
except ImportError:
    win32gui = None


INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


def get_cursor_pos() -> Tuple[int, int]:
    if sys.platform != "win32":
        return 0, 0
    pt = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def is_target_foreground(window_keywords: Sequence[str]) -> bool:
    """Return True only when the active foreground window matches the game title."""
    if sys.platform != "win32" or win32gui is None:
        return False
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return False
        title = (win32gui.GetWindowText(hwnd) or "").lower()
        return any(k.lower() in title for k in window_keywords)
    except Exception:
        return False


def send_left_click(abs_x: int, abs_y: int, hold_ms: int = 35) -> bool:
    """Send a single normalized absolute-coordinate left click via Win32 SendInput."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    vx = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
    vy = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
    vw = max(1, int(user32.GetSystemMetrics(78)))  # SM_CXVIRTUALSCREEN
    vh = max(1, int(user32.GetSystemMetrics(79)))  # SM_CYVIRTUALSCREEN

    nx = int(round(((abs_x - vx) * 65535) / max(1, vw - 1)))
    ny = int(round(((abs_y - vy) * 65535) / max(1, vh - 1)))
    flags_move = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

    def _emit(flags: int) -> None:
        inp = _INPUT(type=INPUT_MOUSE)
        inp.mi = _MOUSEINPUT(dx=nx, dy=ny, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    _emit(flags_move)
    time.sleep(0.015)
    _emit(flags_move | MOUSEEVENTF_LEFTDOWN)
    time.sleep(max(0.01, hold_ms / 1000.0))
    _emit(flags_move | MOUSEEVENTF_LEFTUP)
    return True
