"""Convenience launcher for ZZZ Auction HUD with crash logging."""

from __future__ import annotations

import ctypes
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _report_fatal(exc: BaseException) -> None:
    log_path = ROOT_DIR / "user_data" / "crash.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    tb = traceback.format_exc()
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"\n=== FATAL {datetime.now().isoformat(timespec='seconds')} ===\n{tb}")
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                f"ZZZ 拍卖大亨 HUD 启动或运行出错：\n\n{exc}\n\n完整堆栈已写入：\n{log_path}",
                "ZZZ Auction HUD 错误",
                0x10,
            )
        except Exception:
            pass


if __name__ == "__main__":
    try:
        from zzz_auction.cli import main

        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        _report_fatal(exc)
        raise SystemExit(1)
