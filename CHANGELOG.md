# Changelog

All notable changes to `zzz-auction-hud` are documented here.

## [0.3.0] - 2026-12-11

### Added
- **Standalone Mobile PWA (`docs/index.html` + `manifest.json` + `catalog_341.json`)**:
  - Works offline directly in iOS Safari / Android Chrome (Add to Home Screen supported) with embedded 11 KB 341-item catalog, JS 1.25× $B^*$ solver, touch-painted 12×10 board, local browser Canvas HSV screenshot board parser, and localStorage income ledger + CSV export.
  - Seamlessly switches to live PC HUD sync mode when opened from the PC LAN server (`:18765`).
- **⚠️ High-Risk Autopilot / One-Dragon FSM (`src/zzz_auction/automation/`)**:
  - Locked by default with prominent red high-risk warning banner and mandatory risk-acknowledgment gate + confirmation dialog before enabling real Win32 `SendInput` clicks.
  - Ships with safe **Dry-Run simulation mode**, global **`F11` emergency stop**, **human mouse movement fail-safe**, **45ms pre-bid fuse**, and foreground-window guard.
- **Area-Weighted Bootstrap Prior Calibrator (`calibrator.py` & `--calibrate-priors`)**:
  - Converts observed per-match tile counts to item-count shares via `tile_share[r] / mean_tiles[r]` with 2000× match-level Bootstrap 90% confidence intervals.
- **Early-Snipe VoI Advisor** (`early_snipe_advice`), **Static Frame Hash Cache** (reduces idle polling CPU load), and **Per-Match JSON Replay Store** (`user_data/replays/`).

## [0.2.0] - 2026-12-11

### Added
- **Full 341-Item Pure Numeric Catalog** (adapted under MIT License from `Terry1238832/zzz-auction-bot`, zero game icon assets): real ZZZ 3.4 prices (300 ~ 4,000,000) and automatic structural shape invariants (`3×4/4×3` strictly Z/S, `3×3` zero Z-rank).
- **1.25× Asymmetric Overbid Refund Game-Theoretic Solver (`B*`)**: binary-searches the optimal bid ceiling $B^*$ satisfying $\mathbb{E}[V - B] - 0.25\,\mathbb{E}[\max(0, B - V)] \ge M$, plus venue bid-button press planner (`+50万 / +200万`), 400w jackpot probability, and Z-rank 20w assassin trap radar.
- **X-Ray 12×10 Board Preview & LAN Phone/Second-Screen Web Mirror**: displays per-block posterior conditional expected value directly on the board and via a zero-dependency local HTTP console (`http://<LAN-IP>:18765`).
- **12 ZZZ Character Skill Profiles**: quick selector with skill hints and automatic category exclusion (e.g., Ellen excluding `收藏纪念`).
- **Anti-Capture Stealth Mode (`WDA_EXCLUDEFROMCAPTURE`)**: HUD hides itself from screen captures/recordings by default so `F9` never accidentally captures the HUD over the board.
- **God-Tier Clue Parser + OCR Misread Normalizer + Consistency Gate**: parses per-tile average value (`单格均价`), highest rarity cap (`最高品质为S级`), rarity tile/value totals, excluded categories, fixes `方->万`/`O->0`/`2级->Z级`, and blocks contradictory OCR spikes.
- **Configurable Global Hotkeys (`config/hud_config.json`)**: live `RegisterHotKey` conflict detection + `F7` toggle visibility.
- **100-Round Strategy Backtester** (`--backtest` CLI & HUD button) and community catalog converter (`scripts/convert_catalog.py`).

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
