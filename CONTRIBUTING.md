# 参与贡献 (Contributing)

欢迎提交 Issue、PR、HSV 校准参数建议或社区图鉴转换脚本！

## 版权与安全铁律（合入 PR 必须遵守）

1. **严禁提交游戏客户端解包资源**：请勿向本仓库提交任何从《绝区零》客户端提取的精灵图、图标、原画或解包数据表。
2. **保持纯外部无侵入**：只接受屏幕视觉识别、OCR、数学建模、UI/账本体验相关的改进；不接受任何读取游戏内存、进程注入、自动按键抢拍脚本。
3. **不提交个人运行数据**：`user_data/`、`config/roi_profile.json`、`data/learned_priors.json`、`debug_captures/` 已在 `.gitignore` 中排除。

## 本地开发与验证

```bash
pip install -r requirements.txt
pip install --no-build-isolation --no-deps -e .
python -m unittest discover -s tests -v
python run_hud.py --validate-catalog examples/sample_custom_catalog.csv
```

如果遇到了实机识图误差，建议在 HUD 中点击 **「存调试图」**，将生成的 12×10 叠加网格图附在 Issue 中，并注明游戏分辨率与画面亮度/HDR 设置。
