# ZZZ Auction HUD (`zzz-auction-hud`)

[![License: MIT](https://img.shields.io/badge/License-MIT-F2D600.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-38BDF8.svg)](pyproject.toml)
[![CI](https://github.com/houssetkrier-collab/zzz-auction-hud/actions/workflows/ci.yml/badge.svg)](https://github.com/houssetkrier-collab/zzz-auction-hud/actions/workflows/ci.yml)

面向《绝区零》（Zenless Zone Zero）限时玩法「拍卖大亨」的 **PC 端外部屏幕识别估值 HUD 与 SQLite 收入账本**。

> **100% 纯外部无侵入设计**：仅通过屏幕区域截图（OpenCV 12×10 网格解析 + 可选本地 RapidOCR）与带约束概率模型进行数学估价和收支记账；**不读取游戏内存、不注入进程、不修改客户端文件、不含任何解包游戏美术资源**。

---

## 核心功能

- **无侵入屏幕捕获与 12×10 棋盘视觉解析**
  - 自动定位《绝区零》窗口客户区（启用 Windows Per-Monitor V2 DPI 感知，过滤最小化窗口，`mss -> Pillow` 双级截屏容错）。
  - OpenCV HSV 色域分类（未揭露白框 / 绿 C / 蓝 B / 紫 A / 金 S / 红 Z）+ LAB 边界缝隙检测，能准确拆分紧挨着的同品质藏品。
  - 内置**半透明可视化拖拽 ROI 校准器（`F10`）**，框选棋盘时实时绘制 12×10 对齐网格，自动按窗口相对比例保存；支持一键保存 **12×10 识图调试叠加图（`存调试图`）** 便于排查色偏。
- **带约束蒙特卡洛概率估值与收益决策引擎**
  - 精确稀有度槽位分配 + 向量化 NumPy 批量采样（10,000 组样本毫秒级完成），联合融合官方参考估值区间 `[min, max]`、稀有度数量线索（如 `共有2件Z级`、`至少包含3件S级`、`无C级`）与占格尺寸。
  - 实时输出 **保险价（P25）/ 预期中位价（P50）/ 激进价（P62.5）**、**赚钱概率**、**期望净收益（EV）**、**最坏 10% 风险（CVaR10）** 与 **“抢拍 vs 停手吃超价返还”** 策略建议。
  - 自动标记高方差雷区格（如 Z 级低价刺客风险与大轮廓未揭露格）。
- **透明置顶赛博风 HUD（支持鼠标穿透）**
  - 始终置顶、透明度可调、一键折叠迷你悬浮条、自带自定义绝区零风图标；
  - 全局热键随时操控（无需管理员权限；若游戏本体以管理员权限运行则建议同步以管理员身份启动 HUD）：
    - `F8`：切换**鼠标穿透模式**（游戏操作零遮挡，再按 `F8` 恢复 HUD 交互）
    - `F9`：立即截屏识图并重算
    - `F10`：打开可视化 ROI 框选校准器
  - 交互式 12×10 迷你棋盘支持左键点选纠错 / 右键清空，一改立刻重算。
- **SQLite 收入账本、盈亏趋势图 & 贝叶斯先验自校准**
  - 记录每局场次（大众 / 新贵 / 富豪）、角色、线索成本、出价、开箱实得或返还金额与净盈亏，自动展示**近 18 局红绿盈亏趋势柱状图**、累计净赚、盈利局率与分场次均利；
  - 一键导出 **CSV / JSON**；
  - 支持导入外部自定义/社区 JSON 或 CSV 图鉴（附校验器 `--validate-catalog`），也支持在结算后写入单品实价，自动通过经验贝叶斯平滑校准本地先验（`data/learned_priors.json`）。

---

## 快速开始

### 1. 安装依赖（Windows / Python 3.10+）

```bash
# 核心依赖
pip install -r requirements.txt

# 可选加速：高速截屏 (mss) + 本地中文 OCR 自动读线索与估值 (rapidocr-onnxruntime)
pip install -r requirements-optional.txt

# 安装命令行入口 zzz-auction-hud
pip install --no-build-isolation --no-deps -e .
```

### 2. 一键创建桌面快捷方式（Windows，无黑框启动）

```bash
python scripts/install_shortcut.py
```

执行后会在桌面生成带自定义图标的 **`ZZZ拍卖大亨HUD.lnk`**，双击即可静默拉起 HUD；或直接双击仓库内的 `start_hud.bat` / `start_hud_demo.bat`。

### 3. 命令行启动与离线工具

```bash
# 实战模式启动 HUD
zzz-auction-hud

# 离线演练模式（加载富豪场合成盘面，经真实 OpenCV 管线完整演示）
zzz-auction-hud --demo

# 无 GUI 离线截图估值（适合脚本集成或批量复盘）
zzz-auction-hud --eval-image path/to/screenshot.png --full-screenshot \
  --venue tycoon --bid 22万 --clue-cost 15000 \
  --clue "18万~46万" --clue "共有2件Z级藏品"

# 校验自定义 JSON / CSV 藏品图鉴格式
zzz-auction-hud --validate-catalog examples/sample_custom_catalog.csv
```

---

## 外部图鉴导入规范（JSON / CSV）

本仓库自带的 `data/default_catalog.json` 为**开源默认统计先验基线**（不含客户端解包数据）。如果你手头有整理好的完整 355 件社区图鉴表，可先用 `--validate-catalog` 校验格式，再在 HUD「收入账本 & 校准 → 导入图鉴」中一键导入。

- CSV 示例见 [`examples/sample_custom_catalog.csv`](examples/sample_custom_catalog.csv)。
- JSON 支持对象数组或 `{"items": [...]}`：

```json
[
  {
    "id": "item_001",
    "name": "示例藏品",
    "rarity": "S",
    "width": 2,
    "height": 2,
    "category": "古董",
    "price_min": 48000,
    "price_max": 76000,
    "weight": 1.0
  }
]
```
> 也支持单价固定字段 `"price": 62000`（自动视作 `price_min = price_max = 62000`）。

---

## 常见问题排查 (FAQ)

- **按 `F9` 提示「屏幕截取失败」或截到黑屏怎么办？**
  1. 在《绝区零》设置中将显示模式改为 **无边框窗口** 或 **窗口化**（不要用独占全屏）；
  2. 如果游戏以管理员权限启动，请**右键桌面快捷方式 → 以管理员身份运行** HUD；
  3. 也可以直接截图后点 HUD 上的 **「读截图」** 离线识别。
- **某几个格子颜色识别偏了怎么办？**
  - 按 `F10` 重新对齐 12×10 网格外框，或点 **「存调试图」** 查看 `debug_captures/` 里的叠加框图；
  - 局内可直接在 HUD 的 12×10 迷你盘面上**左键点击格子瞬间修正品质**并毫秒级重算；
  - 若开启了 HDR/滤镜导致整体色偏，可在 `config/roi_profile.json` 中微调 `hsv_thresholds`。
- **遇到未知崩溃去哪看报错？**
  - 启动与回调异常会自动写入 `user_data/crash.log`，提 Issue 时附上该日志即可快速定位。

---

## 项目结构

```text
zzz-auction-hud/
├── assets/zzz_hud.ico          # 自定义多分辨率 HUD 图标
├── data/                       # 默认统计先验与默认 ROI/HSV 配置
├── examples/                   # 自定义外部图鉴 CSV 模板
├── scripts/install_shortcut.py # Windows 桌面快捷方式一键安装器
├── src/zzz_auction/
│   ├── models.py               # 领域模型
│   ├── catalog.py              # 图鉴加载、外部导入与经验贝叶斯自校准
│   ├── engine.py               # 向量化带约束蒙特卡洛估价与博弈决策引擎
│   ├── ledger.py               # SQLite 收入账本与统计导出
│   ├── hotkeys.py              # Windows user32 全局热键（F8 / F9 / F10）
│   ├── vision/                 # 屏幕捕获、12×10 OpenCV 拆块解析、RapidOCR 线索解析
│   └── ui/                     # 置顶鼠标穿透 HUD、ROI 校准器、收益趋势图
└── tests/                      # 单元与端到端测试套件
```

---

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 开源协议与免责声明

- 代码采用 **MIT License** 开源（见 [`LICENSE`](LICENSE)），变更日志见 [`CHANGELOG.md`](CHANGELOG.md)，参与贡献请阅 [`CONTRIBUTING.md`](CONTRIBUTING.md)。
- 本项目与米哈游（HoYoverse / miHoYo）无任何官方关联，仅作为玩家社区的个人学习、统计建模与收益记账辅助工具。
