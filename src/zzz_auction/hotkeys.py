"""Configurable Windows global hotkeys with live conflict detection (config/hud_config.json)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import sys
import threading
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple


WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008

VK_MAP: Dict[str, int] = {
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{chr(c): c for c in range(ord("a"), ord("z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
}

DEFAULT_HOTKEYS: Dict[str, str] = {
    "toggle_visible": "f7",
    "click_through": "f8",
    "capture_now": "f9",
    "calibrate_roi": "f10",
    "emergency_stop": "f11",
}


def parse_hotkey_spec(spec: str) -> Optional[Tuple[int, int]]:
    """Parse string like 'f8' or 'ctrl+alt+p' into (modifiers, vk_code)."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key_token = parts[-1]
    for m in parts[:-1]:
        if m in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif m == "alt":
            mods |= MOD_ALT
        elif m == "shift":
            mods |= MOD_SHIFT
        elif m in ("win", "super"):
            mods |= MOD_WIN
    vk = VK_MAP.get(key_token)
    if vk is None:
        return None
    return mods, vk


def load_hotkey_config(config_path: Path) -> Dict[str, str]:
    merged = dict(DEFAULT_HOTKEYS)
    if config_path.exists():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            for k, v in raw.get("hotkeys", {}).items():
                if k in merged and isinstance(v, str) and parse_hotkey_spec(v) is not None:
                    merged[k] = v.strip().lower()
        except Exception:
            pass
    return merged


class GlobalHotkeyManager:
    """Registers Windows global hotkeys and reports any OS-level hotkey conflicts."""

    def __init__(self) -> None:
        self._callbacks: Dict[int, Callable[[], None]] = {}
        self._specs: Dict[int, Tuple[str, int, int]] = {}
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._running = False
        self._ready = threading.Event()
        self.registration_status: Dict[str, bool] = {}

    def register(self, hotkey_id: int, action_name: str, spec: str, callback: Callable[[], None]) -> bool:
        parsed = parse_hotkey_spec(spec)
        if parsed is None:
            self.registration_status[action_name] = False
            return False
        mods, vk = parsed
        self._specs[hotkey_id] = (action_name, mods, vk)
        self._callbacks[hotkey_id] = callback
        return True

    def start(self) -> Dict[str, bool]:
        if sys.platform != "win32" or self._running:
            return dict(self.registration_status)
        self._running = True
        self._ready.clear()
        self._thread = threading.Thread(target=self._loop, name="zzz-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return dict(self.registration_status)

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if sys.platform == "win32" and self._thread_id is not None:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        registered_ids = []
        for hid, (action_name, mods, vk) in self._specs.items():
            ok = bool(user32.RegisterHotKey(None, hid, mods, vk))
            self.registration_status[action_name] = ok
            if ok:
                registered_ids.append(hid)
        self._ready.set()

        msg = wintypes.MSG()
        try:
            while self._running:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    cb = self._callbacks.get(int(msg.wParam))
                    if cb is not None:
                        try:
                            cb()
                        except Exception:
                            pass
        finally:
            for hid in registered_ids:
                try:
                    user32.UnregisterHotKey(None, hid)
                except Exception:
                    pass
