# Changelog

All notable changes to `zzz-auction-hud` are documented here.

## [0.1.1] - 2026-12-11

### Added
- **Visual Debug Overlay (`存调试图`)**: Export the last captured 12×10 board crop with grid lines, block bounds, and rarity labels into `debug_captures/` for easy HSV / ROI troubleshooting.
- **Ledger Profit Trend Chart**: Added an 18-match profit/loss bar chart in the Income Ledger tab.
- **One-Click Windows Shortcut Installer**: Added `scripts/install_shortcut.py` and custom cyber-styled multi-resolution icon `assets/zzz_hud.ico`.
- **Catalog Validator CLI & Example**: Added `--validate-catalog <path>` and `examples/sample_custom_catalog.csv`.
- **Crash Logging**: Uncaught startup and Tkinter callback errors are automatically logged to `user_data/crash.log`.
- **GitHub Actions CI**: Automated cross-platform test matrix on Windows & Ubuntu (Python 3.10–3.12).

### Fixed
- Avoided full-screen `ImageGrab.grab()` when querying primary monitor geometry; now reads `mss.MSS().monitors` / Win32 `GetSystemMetrics` directly.
- Filtered minimized (`IsIconic`) game windows and added `mss -> Pillow ImageGrab` capture fallback with actionable error messages.
- Replaced deprecated `mss.mss()` with `mss.MSS()` when running on `mss>=10`.
- Properly closed SQLite connections on Windows via context manager to prevent file-handle leaks.

## [0.1.0] - 2026-12-11

### Added
- Initial MIT open-source release: Win32 topmost click-through HUD (`F8`/`F9`/`F10`), 12×10 OpenCV board parser, optional RapidOCR clue parser, vectorized constrained Monte Carlo valuation engine, Bayesian prior self-calibration, and SQLite income ledger with CSV/JSON export.
