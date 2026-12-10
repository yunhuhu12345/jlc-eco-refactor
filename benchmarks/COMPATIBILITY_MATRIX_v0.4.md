# 多模型厂商真云端 API 兼容性矩阵（v0.4 正式版 · 10 / 10 全满贯）

本矩阵记录 `jlc-eco-refactor` 在 **`v0.4`** 同版本代码基线（`b564971` / `26668ad` / `f06d7dc`）下，全部 **10 家立项申报模型厂商**通过 **真实云端 API** 在同一块 **双页原理图 + 4 层 0-DRC 实布线工程**（[case6_4layer_multisheet_board](../examples/case6_4layer_multisheet_board)）上的端到端闭环实测结果。

> 历史基线归档：早期 `v0.1.0` 在未布线单页工程 `case4_industrial_power_mcu` 上的 6/10 宿主直驱归档见 [COMPATIBILITY_MATRIX.md](./COMPATIBILITY_MATRIX.md)（原样保留，未篡改）。

## 统一测试基准

- **统一代码基线**：`v0.4`（`pyproject.toml` `0.4.0` + SSE 流式防 524 与温度自动重试补丁 `b564971` / `26668ad`）
- **统一工程基线**：[examples/case6_4layer_multisheet_board](../examples/case6_4layer_multisheet_board)（双页原理图 `Power` + `Control`，12 颗官方系统库器件，4 层 45° 实布线，Inner1 GND + Inner2 3.3V 实心正片覆铜，39 段走线 + 18 个过孔，工程内容 SHA-256 `780f10cdbcb1028be8e659bad66f400e8c8b265af0da9a86b140e5c2ceb4f37b`）
- **统一自然语言任务**：`全板基础库降本，保护精密料。VIN_BUS 外部输入 12 V ±5%，按最高工作电压校核。`
- **统一验收硬指标**：
  - 模型独立输出有效结构化拓扑与计划（不靠空 JSON 规则兜底混绿灯）
  - 经回读逐项对账写入 2 件：`Power / C1 → C14663`、`Control / C5 → C15849`，整板 BOM 差集省 **¥40.00**
  - 同步触发三道硬件护栏：`C3 (DIELECTRIC_DOWNGRADE_BLOCKED)`、`C4 (POLARIZED_CAP_PROTECTED)`、`R1 (TOLERANCE_DOWNGRADE_BLOCKED, ±0.05%)`
  - `format validate --lenient true` 3 文件 `0 Error`；两页 ERC `0 → 0`；PCB DRC `0 → 0`；飞线 `0 → 0`；2 个内层铜面重建一致

## 已通过实测厂商汇总（当前进度：10 / 10）

| # | 厂商 | 网关实回模型 | 接入方式与耗时 / 用量 | 电压轨推理 | 实写 / 省费 | 格式、ERC/DRC 与护栏 | 原始证据 |
| :-: | :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| 1 | **Anthropic** | `claude-opus-5.5` | 真云端 API · 31.5 s · 9,595 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/01_anthropic.html) · [日志](./v0.4_cloud_10of10/logs/01_anthropic.json) |
| 2 | **阿里云 Qwen** | `qwen4-max` | 真云端 API · 32.7 s · 5,428 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/02_qwen.html) · [日志](./v0.4_cloud_10of10/logs/02_qwen.json) |
| 3 | **OpenAI** | `gpt-6.2-sol` | 真云端 API · 40.0 s · 7,295 Token · ¥0.128 | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/03_openai.html) · [日志](./v0.4_cloud_10of10/logs/03_openai.json) |
| 4 | **DeepSeek** | `deepseek-v4.1-flash` | 真云端 API · 41.5 s · 8,927 Token · ¥0.062 | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/04_deepseek.html) · [日志](./v0.4_cloud_10of10/logs/04_deepseek.json) |
| 5 | **xAI (Grok)** | `grok-4.7-build` | 真云端 API · 60.7 s · 14,593 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/05_xai.html) · [日志](./v0.4_cloud_10of10/logs/05_xai.json) |
| 6 | **MiniMax** | `MiniMax-M4` | 真云端 API · 144.6 s · 13,490 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/06_minimax.html) · [日志](./v0.4_cloud_10of10/logs/06_minimax.json) |
| 7 | **字节跳动 Doubao** | `doubao-seed-evolving-latest-version` | 真云端 API · 147.3 s · 10,088 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/07_doubao.html) · [日志](./v0.4_cloud_10of10/logs/07_doubao.json) |
| 8 | **月之暗面 Kimi** | `kimi-k3.1-pro` | 真云端 API · 188.8 s · 10,278 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/08_kimi.html) · [日志](./v0.4_cloud_10of10/logs/08_kimi.json) |
| 9 | **Google** | `gemini-4-neon` | 真云端 API · 200.3 s · 4,153 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/09_google.html) · [日志](./v0.4_cloud_10of10/logs/09_google.json) |
| 10 | **智谱 AI (GLM)** | `glm-5.4` | 真云端 API · 301.6 s · 22,444 Token | 12.6V / 5V / 3.3V ✅ | 2 件 / ¥40 | Error=0、ERC/DRC/飞线 0→0、三道护栏 ✅ | [报告](./v0.4_cloud_10of10/10_glm.html) · [日志](./v0.4_cloud_10of10/logs/10_glm.json) |

> **说明（差异与成本口径）**：全部 10 家均在对应审计 JSON 中完整记录了服务端真实返回的 `prompt_tokens` 与 `completion_tokens`；仅内置参考单价表覆盖的模型自动折算 `estimated_cost_cny`（如 `deepseek-v4.1-flash` 约 ¥0.062 换来 ¥40 换料费节省），其余模型诚实保留 `null` 不虚构价格。全部 10 份归档文件已完成零 Key 泄露扫描（`KEY_LEAK_HITS = 0`）。此外，OpenAI / Google / Anthropic 亦另通过 Codex / Antigravity 完成宿主直驱验证。

## 待续测厂商（剩余 0 家）

（已全部完成 10 / 10 验证！）
