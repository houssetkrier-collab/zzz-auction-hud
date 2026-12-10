# ZZZ Auction HUD (`zzz-auction-hud`)

面向《绝区零》（Zenless Zone Zero）限时玩法「拍卖大亨」的 **PC 端外部屏幕识别估值 HUD 与收入账本**。

> **100% 纯外部无侵入设计**：仅通过屏幕区域截图（OpenCV 网格解析 + 可选本地 OCR）与带约束概率模型进行数学估价和收支记账；**不读取游戏内存、不注入进程、不修改客户端文件、不含任何解包游戏美术资源**。

---

## 核心功能

- **无侵入屏幕捕获与 12×10 棋盘视觉解析**
  - 自动定位《绝区零》窗口客户区（启用 Windows Per-Monitor V2 DPI 感知，防止系统缩放错位）。
  - OpenCV HSV 色域分类（未揭露白框 / 绿 C / 蓝 B / 紫 A / 金 S / 红 Z）+ LAB 边界缝隙检测，能准确拆分紧挨着的同品质藏品。
  - 内置**半透明可视化拖拽 ROI 校准器（`F10`）**，框选棋盘时实时绘制 12×10 对齐网格，自动按窗口相对比例保存，适配任意 16:9 / 21:9 / 窗口化分辨率。
- **带约束蒙特卡洛概率估值与收益决策引擎**
  - 精确稀有度配额分配 + 向量化 NumPy 批量采样（10,000 组样本毫秒级完成），联合融合官方参考估值区间 `[min, max]`、稀有度数量线索（如 `共有2件Z级`、`至少3件S级`、`无C级`）与占格尺寸。
  - 实时输出 **保险价（P25）/ 预期中位价（P50）/ 激进价（P62.5）**、**赚钱概率**、**期望净收益（EV）**、**最坏 10% 风险（CVaR10）** 与 **“抢拍 vs 停手吃超价返还”** 策略建议。
  - 自动标记高方差雷区格（如 Z 级低价刺客风险与大轮廓未揭露格）。
- **透明置顶赛博风 HUD（支持鼠标穿透）**
  - 始终置顶、透明度可调、一键折叠迷你条；
  - 全局热键随时操控（无需管理员权限）：
    - `F8`：切换**鼠标穿透模式**（游戏操作零遮挡，再按 `F8` 恢复 HUD 交互）
    - `F9`：立即截屏识图并重算
    - `F10`：打开可视化 ROI 框选校准器
  - 交互式 12×10 迷你棋盘支持左键点选纠错 / 右键清空，一改立刻重算。
- **SQLite 收入账本 & 贝叶斯先验自校准**
  - 记录每局场次（大众 / 新贵 / 富豪）、角色、线索成本、出价、开箱实得或返还金额与净盈亏，自动汇总累计净赚、盈利局率与分场次/分角色均利；
  - 一键导出 **CSV / JSON**；
  - 支持导入自定义/社区 JSON 或 CSV 图鉴，也支持在每次结算后写入单品实价，自动通过经验贝叶斯平滑校准本地先验（`data/learned_priors.json`）。

---

## 架构概览

```text
src/zzz_auction/
├── models.py              # 领域模型（Rarity, Venue, BoardBlock, ClueConstraints, ValuationResult）
├── catalog.py             # 图鉴加载、外部 JSON/CSV 导入、经验贝叶斯自校准
├── engine.py              # 向量化带约束蒙特卡洛估价与博弈决策引擎
├── ledger.py              # SQLite 收入账本、统计聚合与导出
├── hotkeys.py             # Windows user32 全局热键（F8 / F9 / F10）
├── cli.py                 # CLI 入口（HUD / Demo / 离线截图估值）
├── vision/
│   ├── capture.py         # Win32 客户区定位 + mss / Pillow 截屏 + Unicode 安全读图
│   ├── board_parser.py    # OpenCV 12×10 HSV 解析 + LAB 边界缝隙拆块 + 演示盘面合成器
│   └── ocr_clues.py       # 中文数值/线索正则解析 + 可选 RapidOCR 后端
└── ui/
    ├── overlay_win32.py   # DPI 感知 + WS_EX_TRANSPARENT 鼠标穿透封装
    ├── roi_calibrator.py  # 可视化拖拽 ROI 框选校准器
    └── hud_app.py         # 透明置顶赛博风 HUD 主界面与账本抽屉
```

---

## 快速开始

### 1. 安装核心依赖（Windows / Python 3.10+）

```bash
pip install -r requirements.txt
```

如需更快的截屏速率与自动 OCR 读取线索文字，可选安装加速包（不装也可完整运行，支持手动输入区间与线索）：

```bash
pip install -r requirements-optional.txt
```

### 2. 启动 HUD

```bash
# 正常启动 HUD（挂在游戏角落，按 F10 首次校准棋盘框，按 F9 识图，按 F8 切鼠标穿透）
python run_hud.py

# 未开游戏时，启动内置富豪场演练局（经真实 OpenCV 解析管线演示）
python run_hud.py --demo
```

### 3. 离线命令行识图与估价（适合脚本集成或批量复盘）

```bash
python run_hud.py --eval-image path/to/screenshot.png --full-screenshot \
  --venue tycoon --bid 22万 --clue-cost 15000 \
  --clue "18万~46万" --clue "共有2件Z级藏品"
```

---

## 外部图鉴导入规范（JSON / CSV）

本仓库自带的 `data/default_catalog.json` 为**开源默认统计先验基线**（不含客户端解包数据）。如果你手头有整理好的完整 355 件社区图鉴表，可以直接在 HUD「收入账本 & 校准 → 导入图鉴」中导入，格式如下：

### JSON 格式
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

### CSV 格式
表头包含：`id,name,rarity,width,height,category,price_min,price_max,weight`（或用 `price` 替代 `price_min,price_max`）。

---

## 运行测试

```bash
python -m unittest discover -s tests -v
```

---

## 开源协议与免责声明

- 代码采用 **MIT License** 开源（见 `LICENSE`）。
- 本项目与米哈游（HoYoverse / miHoYo）无任何官方关联，仅作为玩家社区的个人学习、统计建模与收益记账辅助工具。
