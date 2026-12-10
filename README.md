# ZZZ Auction HUD (`zzz-auction-hud`) v0.2.0

[![License: MIT](https://img.shields.io/badge/License-MIT-F2D600.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-38BDF8.svg)](pyproject.toml)
[![CI](https://github.com/houssetkrier-collab/zzz-auction-hud/actions/workflows/ci.yml/badge.svg)](https://github.com/houssetkrier-collab/zzz-auction-hud/actions/workflows/ci.yml)

面向《绝区零》（Zenless Zone Zero）3.4「迷宫诡域：拍卖大亨」的 **PC 端外部只读估值 HUD、1.25× 博弈决策终端、局域网副屏透视控制台与 SQLite 收入账本**。

> **100% 纯外部只读无侵入 & 纯血 MIT 开源**：仅通过屏幕视觉识别与概率博弈建模辅助决策和记账；**不读取游戏内存、不注入进程、不自动点击抢拍、不含任何游戏解包图片/图标素材**。

---

## v0.2.0 核心亮点（集齐各家精华）

- **341 件全量纯数值图鉴 + 自动结构铁律**
  - 内置 341 件真实藏品数值表（300 ~ 400 万，6 大品类：`音像文件 / 收藏纪念 / 珠宝饰品 / 战术装备 / 日用服饰 / 工业物资`），自动执行结构过滤（如 `3×4 / 4×3` 必为 Z/S、`3×3` 零 Z 级）。
- **1.25× 非对称超价返还博弈最优止损上限 $B^*$**
  - 针对官方「对手溢价获拍分红 25%」机制，二分精确求解 $\mathbb{E}[V - B^*] - 0.25\,\mathbb{E}[\max(0, B^* - V)] \ge 0$，直接给出 **最优止损上限 $B^*$**、**保险 P25**、**预期 P50**、**400 万头奖概率 / 20 万 Z 级刺客概率**，并自动换算场馆 **`+50万 / +200万`** 加价按钮按法。
- **神级线索解析 + OCR 误读修正 + 一致性闸门**
  - 支持「单格均价 / 格均价」「最高品质为 S 级」「Z 级总占格」「S 级总价值」「排除工业物资」等高价值线索；内置 `方→万`、`O→0`、`2级→Z级`、`5级→S级` OCR 稳定纠错与冲突拦截闸门。
- **12×10 X-Ray 透视盘面 + 12 位角色联动 + 手机/副屏局域网控制台**
  - 盘面每块直接标注**后验条件期望均价**（如 `Z 128w`、`? 42w`）；支持 12 位角色机制联动提示；点击标题栏 **「副屏」** 即可启动零依赖局域网网页控制台，手机/平板同 Wi-Fi 打开实时查看透视盘面。
- **防录屏/防自拍隐身（`WDA_EXCLUDEFROMCAPTURE`）+ 可自定义全局热键**
  - 默认开启系统级防截屏隐身：即使 HUD 直接盖在棋盘上，按 `F9` 识图也绝不会拍到自己！
  - 全局热键支持在 `config/hud_config.json` 自定义（默认 `F7` 隐显 / `F8` 鼠标穿透 / `F9` 识图 / `F10` ROI 校准），启动时真实检测系统热键冲突。
- **SQLite 收入账本 + 盈亏趋势柱状图 + 100 局策略回测 + 经验贝叶斯自校准**
  - 一键跑 100 局四人博弈回测，直观对比「1.25× 博弈最优 $B^*$ vs 保守 P25 vs 激进 P62.5」的真实场均净利。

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

### 3. 启动与命令行工具

```bash
# 实战模式启动 HUD
zzz-auction-hud

# 341全图鉴富豪场演练局（无游戏也能体验完整识图、B*博弈与X-Ray盘面）
zzz-auction-hud --demo

# 100 局四人博弈策略回测
zzz-auction-hud --backtest --venue tycoon --rounds 100

# 无 GUI 离线截图估值
zzz-auction-hud --eval-image path/to/screenshot.png --full-screenshot \
  --venue tycoon --bid 240万 --clue-cost 12万 \
  --clue "180万~620万" --clue "共有2件Z级藏品" --clue "单格均价10万"

# 转换/校验任意社区外部图鉴 JSON / CSV
python scripts/convert_catalog.py external.csv -o my_catalog.json
zzz-auction-hud --validate-catalog examples/sample_custom_catalog.csv
```

---

## 自定义热键（`config/hud_config.json`）

如 `F7~F10` 与其他软件冲突，可新建 `config/hud_config.json`：

```json
{
  "hotkeys": {
    "toggle_visible": "ctrl+alt+h",
    "click_through": "ctrl+alt+p",
    "capture_now": "f9",
    "calibrate_roi": "f10"
  }
}
```

---

## 常见问题排查 (FAQ)

- **按 `F9` 提示「屏幕截取失败」或截到黑屏？**
  1. 将《绝区零》显示模式设为 **无边框窗口** 或 **窗口化**；
  2. 若游戏以管理员权限启动，请**右键桌面快捷方式 → 以管理员身份运行** HUD；
  3. 也可截图后点 **「读截图」** 直接识别。
- **某几格颜色识别偏了？**
  - 按 `F10` 重新对齐 12×10 框，点 **「存调试图」** 查看 `debug_captures/` 叠加框图；局内直接左键点击 HUD 格子即可毫秒修正。
- **遇到未知异常？**
  - 完整堆栈自动记录在 `user_data/crash.log`。

---

## 开源协议与致谢

- 本项目代码采用 **MIT License** 开源（见 [`LICENSE`](LICENSE)）。
- 内置 341 件纯数值图鉴表（不含任何游戏图标素材）基于 [`Terry1238832/zzz-auction-bot`](https://github.com/Terry1238832/zzz-auction-bot)（MIT License, Copyright (c) 2026 Terry1238832）整理转换，特此致谢。
- 本项目与米哈游（HoYoverse / miHoYo）无任何官方关联，仅作统计建模、概率推演与个人记账辅助研究。
