# ZZZ Auction HUD (`zzz-auction-hud`) v0.3.0

[![License: MIT](https://img.shields.io/badge/License-MIT-F2D600.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-38BDF8.svg)](pyproject.toml)
[![CI](https://github.com/houssetkrier-collab/zzz-auction-hud/actions/workflows/ci.yml/badge.svg)](https://github.com/houssetkrier-collab/zzz-auction-hud/actions/workflows/ci.yml)
[![Mobile PWA](https://img.shields.io/badge/Mobile%20PWA-Ready-22C55E.svg)](https://houssetkrier-collab.github.io/zzz-auction-hud/)

面向《绝区零》（Zenless Zone Zero）3.4「迷宫诡域：拍卖大亨」的 **PC 端外部估值 HUD、独立移动端 PWA 助手、1.25× 博弈决策引擎、实战先验反推校准器与 SQLite 收入账本**（含默认锁定的实验性全自动托管模块）。

> [!CAUTION]
> **🔴 高风险自动化红线警告**
> - 本项目默认的 **HUD 估价 / 识图 / 记账 / 移动端 PWA** 均为 **100% 只读无侵入**（不读内存、不注入、不发点击）。
> - `v0.3.0` 新增的 **「⚠️ 一条龙 / 全自动托管」** 模块属于**高风险实验功能**：开启真实点击模式会通过 Win32 `SendInput` 发送前台鼠标点击，**可能违反游戏用户协议并导致账号风控或封禁**！
> - 该模块**默认完全锁定**在安全演练模式（`Dry-Run`，不发任何点击），必须手动勾选免责确认并二次弹窗确认才可解锁；内置 **`F11` 全局急停、人工移鼠标自动交权、45ms 出价熔断、非前台自动暂停** 四重保险。启用即代表风险完全由使用者本人承担。

---

## v0.3.0 全新特性

- **📱 真正可用的移动端 PWA 助手（离线独立 + 局域网同步双模）**
  - 在线移动端入口（GitHub Pages）：https://houssetkrier-collab.github.io/zzz-auction-hud/
  - 支持 iOS Safari / Android Chrome「添加到主屏幕」全屏运行；
  - 内置 11 KB 精简 **341 全图鉴数值表** + 手机相册上传游戏截图直接 `<canvas>` HSV 自动识盘 + 单指涂抹 12×10 棋盘 + 1.25× $B^*$ 求解 + 手机本地账本与 CSV 导出；
  - 从 PC 端局域网地址（`http://<LAN-IP>:18765`）打开时自动切换为实时同步副屏！
- **🧮 融入 `Wuwang777` & `kinggod899` 工程与统计精华**
  - **静态帧哈希缓存**：自动轮询时棋盘画面无变化直接复用缓存，大幅降低 CPU 占用；
  - **提前抢拍值不值（VoI）量化评估**：综合分布收敛度 CV、头奖概率与最优止损 $B^*$ 提示是否适合提前抢拍；
  - **面积换算实战先验反推校准器（Bootstrap 90% CI）**：按 `件数占比 ∝ 格数占比 / 品质平均格数` 从复盘快照自动反推真实掉落概率并给出 90% 置信区间（CLI `--calibrate-priors` 或 HUD 账本页点「先验校准」）；
  - **轻量 JSON 对局复盘日志**：自动将棋盘格局、线索与估值误差按日期归档至 `user_data/replays/YYYYMMDD/`。
- **🤖 带红色警告的一条龙自动化引擎（默认锁定）**
  - 7 阶段有限状态机（选场次/匹配 → 准备 → 线索 → 按 `安全系数 × B*` 博弈加价/弃标吃 25% 分红 → 结算）；
  - 支持 `Dry-Run` 无点击演练与 `F11` 全局急停，按钮相对坐标可在 `data/default_autopilot.json` 自定义。
- **⚡ 原有 v0.2.0 满血底座全部保留**
  - 341 件纯数值全量图鉴与结构铁律（`3×4/4×3` 必为 Z/S、`3×3` 零 Z 级）；
  - 1.25× 非对称超价返还最优止损 $B^*$、场馆 `+50万/+200万` 按钮按法换算、400w 头奖与 20w Z 刺客雷达；
  - 12 位角色联动、X-Ray 块内期望均价、`WDA_EXCLUDEFROMCAPTURE` 防录屏/防自拍隐身、自定义全局热键（`F7` 隐显 / `F8` 穿透 / `F9` 识图 / `F10` 校准 / `F11` 急停）、SQLite 收入账本与 100 局策略回测。

---

## 快速开始

### 1. 安装依赖（Windows / Python 3.10+）

```bash
pip install -r requirements.txt
pip install -r requirements-optional.txt   # 可选：高速截屏 mss + 本地中文 OCR
pip install --no-build-isolation --no-deps -e .
```

### 2. 一键创建桌面快捷方式（Windows，无黑框启动）

```bash
python scripts/install_shortcut.py
```

### 3. 常用命令

```bash
# 启动 PC HUD（内含实时估价、收入账本、手机副屏广播与默认锁定的一条龙页）
zzz-auction-hud

# 341 全图鉴富豪场演练局
zzz-auction-hud --demo

# 100 局四人博弈策略回测
zzz-auction-hud --backtest --venue tycoon --rounds 100

# 根据已保存的对局复盘快照反推场次先验概率（Bootstrap 90% CI）
zzz-auction-hud --calibrate-priors --venue tycoon

# 离线截图命令行估值
zzz-auction-hud --eval-image path/to/screenshot.png --full-screenshot \
  --venue tycoon --bid 240万 --clue-cost 12万 --clue "Z=2" --clue "单格均价10万"
```

---

## 开源协议与免责声明

- 本项目全部源代码采用 **MIT License** 开源（见 [`LICENSE`](LICENSE)），不含任何从游戏客户端解包提取的美术/图标资源。
- 内置 341 件纯数值图鉴表基于 [`Terry1238832/zzz-auction-bot`](https://github.com/Terry1238832/zzz-auction-bot)（MIT License, Copyright (c) 2026 Terry1238832）整理转换，特此致谢。
- 本项目与米哈游（HoYoverse / miHoYo）无任何官方关联；严禁商业售卖或代练牟利，所有使用风险由使用者自行承担。
