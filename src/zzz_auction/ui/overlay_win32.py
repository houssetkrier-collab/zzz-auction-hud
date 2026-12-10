"""Win32 overlay helpers: DPI awareness, click-through, and anti-capture display affinity."""

from __future__ import annotations

import ctypes
import sys

try:
    import win32con  # type: ignore
    import win32gui  # type: ignore
except ImportError:
    win32con = None
    win32gui = None

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def enable_dpi_awareness() -> None:
    """Prevent Windows display scaling from misaligning screen capture coordinates."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _resolve_top_hwnd(tk_window) -> int:
    wid = int(tk_window.winfo_id())
    if win32gui is None:
        return wid
    parent = win32gui.GetParent(wid)
    return parent if parent else wid


def set_click_through(tk_window, enabled: bool) -> bool:
    """Toggle WS_EX_TRANSPARENT so clicks pass straight through the HUD to the game."""
    if sys.platform != "win32" or win32gui is None or win32con is None:
        return False
    try:
        tk_window.update_idletasks()
        hwnd = _resolve_top_hwnd(tk_window)
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        ex_style |= win32con.WS_EX_LAYERED
        if enabled:
            ex_style |= win32con.WS_EX_TRANSPARENT
        else:
            ex_style &= ~win32con.WS_EX_TRANSPARENT
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex_style)
        return True
    except Exception:
        return False


def set_exclude_from_capture(tk_window, enabled: bool) -> bool:
    """Hide HUD from screen captures/recordings (WDA_EXCLUDEFROMCAPTURE, Win10 2004+).

    Ensures pressing F9 never accidentally captures the HUD itself even when placed over the board.
    """
    if sys.platform != "win32":
        return False
    try:
        tk_window.update_idletasks()
        hwnd = _resolve_top_hwnd(tk_window)
        affinity = WDA_EXCLUDEFROMCAPTURE if enabled else WDA_NONE
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, affinity))
    except Exception:
        return False
