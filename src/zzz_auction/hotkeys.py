"""Windows global hotkeys using user32 RegisterHotKey (no admin required)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import threading
from typing import Callable, Dict


WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

# Virtual key codes
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79


class GlobalHotkeyManager:
    """Listens for F8/F9/F10 globally on Windows and dispatches callbacks safely."""

    def __init__(self) -> None:
        self._callbacks: Dict[int, Callable[[], None]] = {}
        self._vkeys: Dict[int, int] = {}
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._running = False

    def register(self, hotkey_id: int, vk_code: int, callback: Callable[[], None]) -> None:
        self._vkeys[hotkey_id] = vk_code
        self._callbacks[hotkey_id] = callback

    def start(self) -> bool:
        if sys.platform != "win32" or self._running:
            return False
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="zzz-hotkeys", daemon=True)
        self._thread.start()
        return True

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
        for hid, vk in self._vkeys.items():
            if user32.RegisterHotKey(None, hid, 0, vk):
                registered_ids.append(hid)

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
