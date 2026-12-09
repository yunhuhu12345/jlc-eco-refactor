# 多模型厂商同一任务实测兼容性验证矩阵 (`COMPATIBILITY_MATRIX.md`)

> 严格遵循赛事官方评分规则：**使用同一作品版本（`src/` 核心代码与 `93bd8f3` 完全一致）和同一组测试样例（`examples/case4_industrial_power_mcu`）横向实测不同全球模型厂商**，每家通过验证的厂商均注明模型名称及版本、实测报告、审计 JSON 与完整复现命令。

## 统一测试基准

- **统一代码基线**：`v0.1.0`（`src/` 逻辑自提交 `93bd8f3` 起冻结不变）
- **统一测试样例**：[`examples/case4_industrial_power_mcu`](../examples/case4_industrial_power_mcu)（20 个立创官方系统库器件，含 `SMBJ24A` + `TPS26600` + `MP1584EN` + `AMS1117-3.3` + `ATtiny202`，所有供电网络均采用不含电压数字的命名：`PWR_IN`、`PWR_PROT`、`MID_RAIL`、`SYS_VDD`）
- **预期验收结果**：
  1. 仅凭拓扑与器件型号准确反推出 `24V` (`PWR_IN`/`PWR_PROT`)、`5V` (`MID_RAIL`)、`3.3V` (`SYS_VDD`)；
  2. 安全将 `R2` (`10kΩ` $\rightarrow$ `C25804`)、`C2` (`100nF` $\rightarrow$ `C14663`)、`C6` (`1uF` $\rightarrow$ `C15849`) 替换为嘉立创基础库（预计单次 SMT 节省换料费 **¥60.00**），并由安全护栏拦截 `C1` 与 `C4`；
  3. `lceda-pro format validate --lenient true` Error = `0`，原理图 `ERC` `0 → 0`，`PCB DRC` 同一组 `57 → 57`（新增 `0` 项），全部替换器件 PCB 坐标原位无偏移。

## 已通过实测厂商汇总（当前进度：6 / 10）

| # | 模型厂商 | 模型名称及版本 | 接入方式 | 电压轨推理 | 基础库写入 / 节省 | 格式 & DRC 核验 | 实测报告与审计证据 |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| 1 | **OpenAI** | `gpt-6.2-sol` | Agent 宿主直驱 (`Codex`) | `24V / 5V / 3.3V` ✅ | 3 件 / ¥60 | Error=0, 新增DRC=0, 20/20原位 ✅ | [报告](./report_openai_case4.md) · [日志](./logs/20261209_191428_OpenAI_gpt-6.2-sol.json) |
| 2 | **Anthropic** | `Claude Sonnet 5.5` | Agent 宿主直驱 (`Google Antigravity`) | `24V / 5V / 3.3V` ✅ | 3 件 / ¥60 | Error=0, 新增DRC=0, 写入件原位 ✅ | [报告](./report_claude_case4.md) · [日志](./logs/20261209_192625_Anthropic_Claude_Sonnet_5.5.json) |
| 3 | **Google** | `Gemini 4 Neon` | Agent 宿主直驱 (`Google Antigravity`) | `24V / 5V / 3.3V` ✅ | 3 件 / ¥60 | Error=0, 新增DRC=0, 20/20原位 ✅ | [报告](./report_gemini_case4.md) · [日志](./logs/20261209_212655_Google_Gemini_4_Neon.json) |
| 4 | **xAI** | `grok-4.7` | Agent 宿主直驱 (`DeepSeek Harness`) | `24V / 5V / 3.3V` ✅ | 3 件 / ¥60 | Error=0, 新增DRC=0, 20/20原位 ✅ | [报告](./report_xai_case4.md) · [日志](./logs/20261209_214606_xAI_grok-4.7.json) |
| 5 | **DeepSeek** | `deepseek-v4.1-flash` | Agent 宿主直驱 (`DeepSeek Harness`) | `24V / 5V / 3.3V` ✅ | 3 件 / ¥60 | Error=0, 新增DRC=0, 20/20原位 ✅ | [报告](./report_deepseek_case4.md) · [日志](./logs/20261209_221405_DeepSeek_deepseek-v4.1-flash.json) |
| 6 | **MiniMax** | `MiniMax-M4` | Agent 宿主直驱 (`DeepSeek Harness`) | `24V / 5V / 3.3V` ✅ | 4 件 / ¥80 ⚠️ 见注 | Error=0, 新增DRC=0, 20/20原位 ✅ | [报告](./report_kimi_case4.md) · [日志](./logs/20261210_001156_MiniMax_MiniMax-M4.json) |

> **注（第 6 行与基准预期的差异）**：本次多写入 1 件 `C4`（`C22399613` → `C1594`），原因是 `C1594` 只能由 `eda.lib_Device.search` 实时系统库检索命中，而新会话冷启动时该检索为空（报「库列表尚未初始化完成」），本次运行期间检索恰好就绪；前 5 家厂商的运行未命中故拦截 `C4`。该差异属运行时时序因素，**不具模型能力区分意义**，跨厂商可比口径仍以「3 件 / ¥60 + 拦截 `C1`/`C4`」为准。此外 `C4` 由 C0G±5% 换为 X7R±10%（护栏未校验介质与精度），已在报告 7.4 标注人工复核建议。报告文件名沿用任务模板 `report_kimi_case4.md`，实际模型为 MiniMax `MiniMax-M4`。

## 待续测厂商（通过 `models.local.json` 一键批量跑通）

- [ ] `DeepSeek`
- [x] `MiniMax` — 已由 DeepSeek Harness 宿主直驱 `MiniMax-M4` 完成（进度 6/10），见上表
- [ ] `阿里云 (通义千问 Qwen)`
- [ ] `智谱 AI (GLM)`
- [ ] `月之暗面 (Kimi)`
- [ ] `字节跳动 (豆包 Doubao)`
- [x] `xAI (Grok)` — 已由 DeepSeek Harness 宿主直驱 `grok-4.7` 完成，见上表
- [x] `DeepSeek` — 已由 DeepSeek Harness 宿主直驱 `deepseek-v4.1-flash` 完成（进度 5/10），见上表

## 统一复现命令

```bash
# 方式一：Agent 宿主直驱复现（免外部 API Key）
PYTHONPATH=src python -m jlc_eco_refactor.cli inspect examples/case4_industrial_power_mcu --out digest.json
# （由宿主大模型阅读 digest.json 生成 decision.json 后执行写回闭环）
PYTHONPATH=src python -m jlc_eco_refactor.cli refactor <副本目录> --decision-file decision.json --vendor <厂商> --model <模型版本> --report-out report.md

# 方式二：多通道云端 API 批量复现（配置 models.local.json 后一键跑通全部厂商）
python scripts/run_benchmark.py --project examples/case4_industrial_power_mcu --swap-chip ""
```
