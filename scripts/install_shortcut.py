"""Create a Windows Desktop shortcut for ZZZ Auction HUD."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def create_windows_shortcut(demo: bool = False, name: str = "ZZZ拍卖大亨HUD") -> Path:
    if sys.platform != "win32":
        raise RuntimeError("Desktop .lnk shortcut creation is only supported on Windows.")

    root_dir = Path(__file__).resolve().parents[1]
    run_script = root_dir / "run_hud.py"
    icon_path = root_dir / "assets" / "zzz_hud.ico"

    pythonw = shutil.which("pythonw.exe") or str(Path(sys.executable).with_name("pythonw.exe"))
    if not Path(pythonw).exists():
        pythonw = sys.executable

    args = f'"{run_script}" --demo' if demo else f'"{run_script}"'
    ps_script = (
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        f"$lnk = Join-Path $desktop '{name}.lnk'; "
        "$wsh = New-Object -ComObject WScript.Shell; "
        "$sc = $wsh.CreateShortcut($lnk); "
        f"$sc.TargetPath = '{pythonw}'; "
        f"$sc.Arguments = '{args}'; "
        f"$sc.WorkingDirectory = '{root_dir}'; "
        "$sc.Description = '绝区零 拍卖大亨 外部估值 HUD & 收入账本'; "
        + (f"$sc.IconLocation = '{icon_path},0'; " if icon_path.exists() else "")
        + "$sc.Save(); Write-Output $lnk"
    )
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", ps_script],
        text=True,
    ).strip()
    return Path(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Create a Windows Desktop shortcut for ZZZ Auction HUD.")
    ap.add_argument("--demo", action="store_true", help="Point shortcut to demo mode")
    ap.add_argument("--name", default="ZZZ拍卖大亨HUD", help="Shortcut file name without .lnk")
    args = ap.parse_args()
    path = create_windows_shortcut(demo=args.demo, name=args.name)
    print(f"Created shortcut: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
