# 拓扑感知基础库降本与芯片平替智能体 (`jlc-eco-refactor`)

**参赛话题**：`#嘉立创EDA AI生态热身赛` ｜ **参赛赛道**：`AI Agent 赛道`

面向 **嘉立创 EDA 专业版（`v4.1.126+` 半离线模式）** 与新一代目录化 **`.eprj3`** 工程的**电路拓扑感知 SMT 基础库安全降本与芯片国产平替联动重构 Agent**。

---

## v0.13.0 混合审批与跨 Vref 核验

`plan` 冻结全板 BOM。用 `jlc-eco review --approval-file approval.json --out selection.json` 离线勾选，输入 `group chip-U1`、`sku C466768` 或 `ack C16` 切换。`save` 新建选择单，`quit` 取消。复核前请阅读各位号的条件。静态 HTML 不含脚本。

以下命令复现 Rev.B 的混合选择。仅在已经核对敏感件且工程副本与冻结单匹配时执行写入。

```powershell
jlc-eco review --approval-file approval.json --select-group chip-U1 --select-sku C466768 --select-sku C3015156 --ack-review C16 --ack-review C23 --ack-review C30 --out selection.json
jlc-eco apply $board --approval-file approval.json --selection-file selection.json --receipt-out receipt.json --bom-diff-out bom_diff.csv
```

选择单忽略冻结单旧批准，与其他批准选项互斥。SHA-256 校验内容完整性，不认证审批人。旧冻结单缺少整板 BOM 时须重新 `plan` 才能使用 `review`。电源报告按 `PASS`、`BLOCK`、`REVIEW_REQUIRED` 分项展示。明确冲突拒写，动态风险需台架确认。

[封板验收与复现](./benchmarks/report_v0.13_release.md) · [审批预览](./benchmarks/v0.13_release/preview.html) · [执行报告](./benchmarks/v0.13_release/report.html) · [采购 CSV](./benchmarks/v0.13_release/bom_diff.csv)

## 一、 解决的核心痛点与差异化创新

在实际硬件打样贴片（嘉立创 SMT）与改版（ECO）中，工程师常因误选大量“扩展库”器件产生高额换料费（¥20/种），或遇进口芯片缺货涨价需替换国产型号。现有原生“器件标准化”与“BOM 字面同参数匹配”存在两大工程盲区：

1. **未标耐压器件的拓扑盲区**：当原理图电容/电阻仅标注 `100nF` / `10k` 而未显式标注耐压或精度时，传统字面工具无法识别其挂在 `24V` 高压输入轨还是 `3.3V` 逻辑轨，盲目替换极易引发高压轨电容耐压不足炸板或分压精度失真。
2. **芯片跨基准电压（$V_{\text{ref}}$）平替的外围联动盲区**：将进口 DCDC 稳压芯片（如 $V_{\text{ref}}=0.8\text{V}$）平替为国产同封装芯片（如 $V_{\text{ref}}=0.6\text{V}$）时，若不联动重算并批量替换外围反馈分压电阻，输出电压将严重偏离设计值。

**本项目架构亮点**：采用 **“大模型轻量级拓扑语义推理 + Python 确定性电气公式求解引擎 + 嘉立创 Source API 原位无损写入与无头 DRC 双重门禁”** 闭环架构，既支持 10+ 全球主流大模型（含低成本国产模型）稳定运行，又从根源上杜绝大模型心算失误或写坏 `.eprj3` 工程。

---

**v0.4 基础库覆盖**　内置 111 个经 EDA 系统库逐号核验的加速索引。MLCC 共 45 颗，覆盖 0402 / 0603 / 0805 / 1206，容值 10 pF～22 µF；电阻共 66 颗，覆盖 0402 / 0603 / 0805，每种封装都包含 0 Ω、10 Ω、22 Ω、100 Ω、220 Ω、330 Ω、470 Ω、1 kΩ、2.2 kΩ、4.7 kΩ、5.1 kΩ、10 kΩ、20 kΩ、47 kΩ、100 kΩ、1 MΩ。运行时重新核对库类别与参数。钽电容、铝电解电容保留原件并报告 `POLARIZED_CAP_PROTECTED`。原电阻精度在 ±1% 以内时，候选精度更松或无法确认会触发 `TOLERANCE_DOWNGRADE_BLOCKED`，分压重算也遵守该规则。Case 6 在 v0.4 实写 C1、C5 并预计节省 ¥40；R1 原件为 ±0.05%，主动保留，少省 ¥20。

## 二、 立项承诺与实测交付对照表

| 立项目标项 | 实现模块与核验证据 | 验收测试案例 | 完成状态 |
| :--- | :--- | :--- | :---: |
| **1. 电路拓扑电气边界推理** | [`eprj3_parser.py`](./src/jlc_eco_refactor/eprj3_parser.py) + [`llm_router.py`](./src/jlc_eco_refactor/llm_router.py)：融合 `.esch2` 导线坐标连通图与 Protel2/JLCEDA 网表推理各电源轨电压与器件角色，内置确定性高压锚点双保险。 | `examples/case1_multirail_costdown` | 已实测 |
| **2. 嘉立创 SMT 基础库安全降本替换** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) + [`cli_bridge.py`](./src/jlc_eco_refactor/cli_bridge.py)：强制执行电容 $\ge \max(1.8 \times V_{\text{rail}}, V_{\text{rail}}+3\text{V})$ 降额门禁与分压电阻 $\le 1\%$ 精度门禁，匹配 `Basic Part` 并按唯一扩展库 SKU 估算节省换料费。 | `examples/case1_multirail_costdown` ([实测报告](./benchmarks/report_case1.md)) | 已实测 |
| **3. 芯片国产平替与外围分压联动重构** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) (`solve_feedback_divider`) + [`refactor_agent.py`](./src/jlc_eco_refactor/refactor_agent.py)：自动求解 E24/E96 基础库分压电阻对，名义输出误差 `0.6061% < 1%`，芯片与分压电阻同事务写入。 | [Case 7 全布通实测](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) · [Case 2 历史样例](./benchmarks/report_openai_case2.md) | 已实测 |
| **4. 异常拦截、事务快照与无头 DRC 闭环** | 同盘 `ProjectSnapshot` SHA-256 原子备份回滚 + 异封装拦截 (`PACKAGE_INCOMPATIBLE`) + 高压无合规基础库拦截 (`DERATING_UNAVAILABLE`) + `lceda-pro format validate` + 无头 `ERC / PCB DRC` 零恶化校验 + 芯片引脚额定值与 PCB 原位回读。 | `examples/case3_guardrail_intercept` ([实测报告](./benchmarks/report_case3.md)) | 已实测 |
| **5. CLI 工具 + 标准 Agent Skill + 多模型兼容** | 提供 `jlc-eco` CLI、标准 [`skills/jlc-eco-refactor/SKILL.md`](./skills/jlc-eco-refactor/SKILL.md) 封装、原生 SSE 流式防 524 路由与一键多厂商评测脚本 [`scripts/run_benchmark.py`](./scripts/run_benchmark.py)。 | [v0.4 10/10 全云端矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) · [离线看板](./benchmarks/dashboard.html) · [v0.1.0 历史矩阵](./benchmarks/COMPATIBILITY_MATRIX.md) | **10 / 10 全云端实测通过** |

---

## 三、 环境要求与安装步骤

### 1. 前置要求
- **嘉立创 EDA 专业版桌面客户端**：`v4.1.126` 及以上版本（**启动客户端并在右上角设置中切换为【半离线模式】**）。
- **Python**：`Python 3.10+`（核心包**零第三方强制 pip 依赖**，开箱即用，避免任何环境冲突）。

### 2. 三分钟上手

Windows PowerShell 在仓库目录运行以下命令。先启动 EDA 专业版并选择半离线模式。`doctor` 检查 Python、CLI 路径、客户端和本地模型配置，只显示通道数量与凭据是否已配置。

```powershell
$env:PYTHONPATH = 'src'
py -3 -m jlc_eco_refactor.cli doctor
New-Item -ItemType Directory -Force .jlc_backups
Copy-Item -Recurse examples/case6_4layer_multisheet_board .jlc_backups/review_case6
py -3 -m jlc_eco_refactor.cli refactor .jlc_backups/review_case6 --dry-run --offline-heuristic --rail-max VIN_BUS=12.6 --html-out .jlc_backups/review_case6.html
```

预期 `"ok": true`、`"status": "ready"`、`"mode": "HALF_OFFLINE"`。离线规则预演和宿主计划均无需 API Key。要启用 `jlc-eco` 简写，可用 `py -3 -m pip install -e .`。Windows 会从当前 PATH、用户和系统注册表 PATH、D/C 盘常见安装目录中优先选择带 CLI 文档的版本。自定义安装目录也可通过 `LCEDA_PRO_BIN` 指定。

评审可直接打开仓库中的本地 HTML，并对照样例 PCB。 [Case 5 双层 45°](./benchmarks/demo_report_case5.html) · [Case 6 双页四层](./benchmarks/demo_report_case6_4layer.html) · [多模型看板](./benchmarks/dashboard.html)

### v0.12.0 Case 9 三页 STM32 双总线节点

70 件系统库器件，三页原生 A3 图纸和 70 × 50 mm 四层 PCB。USB、CAN、RS485 三组差分主路径各自等长，369 段走线无直角、锐角或短折返。原版和改版均通过嘉立创 EDA Pro 4.1.128 原生 DRC、飞线与四层 Gerber 量测。 [Case 9 工程](./examples/case9_4layer_stm32_dual_bus_node) · [验收与复现](./benchmarks/report_v0.12_case9_stm32_4layer_full_eco.md)

DeepSeek 首答提出 U1 跨 Vref 平替与全板降本。首轮实写发现两个目标焊盘连接不足并回滚。修正原版焊盘接入后，复用首答重新冻结，跨三页回读 11 项，预计净省 ¥60。MT2492 配 68 kΩ / 15 kΩ 的名义输出为 3.320 V。 [审批预览](./benchmarks/demo_plan_case9.html) · [执行报告](./benchmarks/demo_report_case9.html) · [采购差异 CSV](./benchmarks/demo_bom_diff_case9.csv)

### v0.11.0 Case 8 双页四层 RS485 节点与云端联合 ECO

原创 30 件 `Power / Interface_ADC` 节点，12 V → 3.3 V → 1.8 V，使用连续的 Inner1 GND 与 Inner2 电源正片覆铜。原版及改版均通过 4.1.128 格式、ERC、PCB DRC、飞线与 Gerber 审查。97 段走线含 30 个 45° 转角，直角、锐角和短折返均为 0。

DeepSeek 首跑冻结三组。批准后跨两页回读 5 项变更，U1 改为 MT2492，反馈分压实际采用 68 kΩ / 15 kΩ，名义输出 3.320 V。预计净省 ¥60，C0G、X7R、钽电容、精密电阻和 RS485 收发器均保留。故障注入后 5/5 个源文件恢复至初始 SHA-256。 [Case 8 工程](./examples/case8_4layer_industrial_rs485_node) · [实测与复现](./benchmarks/report_v0.11_case8_4layer_rs485_full_eco.md) · [审批预览](./benchmarks/demo_plan_case8.html) · [执行报告](./benchmarks/demo_report_case8.html) · [采购差异 CSV](./benchmarks/demo_bom_diff_case8.csv)

### v0.10.0 Case 7 双层全布通跨 Vref 平替

原创 12 V → 3.3 V 双层电源板包含 17 件系统库器件。重开后 65 段走线、27 个 45° 转折，格式校验 0 Error，ERC、PCB DRC、飞线均为 0。芯片从 0.8 V Vref 跨到 0.6 V 时，`chip-U1` 原子组包含 U1 和两颗反馈电阻。只批该组回读 3 件，预计净省 ¥20。再批准独立 `basic-C1` 时回读 4 件，预计净省 ¥40。两次实写的名义输出均为 3.320 V，误差 0.6061%。 [Case 7 工程](./examples/case7_routed_dcdc_chip_swap) · [审批预览](./benchmarks/demo_plan_case7.html) · [执行报告](./benchmarks/demo_report_case7_chip_swap.html) · [采购差异](./benchmarks/demo_bom_diff_case7.csv)

案例保留一次真云端首答，并记录作用域误判的拒写及修复后离线重放。原版和联合 ECO 版均有 Gerber 量测，芯片平替后原位、40 个焊盘网络、走线和过孔通过回读。Gerber 使用本例的工程丝印导出配置。 [验收结果、上电边界与复现命令](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md)

### v0.9.0 百件级工程的云端输入裁剪

器件超过 30 件时，云端规划自动聚焦供电、基础库候选、反馈与保护支路。保留相关连接器和物理引脚，将无关引脚与数字网络折叠为计数。Pix 的摘要从 31,389 字节缩到 22,915 字节，保留 117/134 个器件和 53/80 个网络。审批、同 SKU 算费和 EDA 写入继续使用完整工程。模型中断或达到输出上限时，路由器记录结束原因，并按结构化纠错上限要求重新输出。 [三家云端与实板证据](./benchmarks/report_v0.9_cloud_6layer_pix.md)

### v0.8.0 按扩展库 SKU 审批与安全复核

- 用审批预览查看同一扩展 SKU 在板上的全部实例。只有替换完整、人工复核齐备时，才可以用重复的 `--only-sku C编号` 确认整包。用 `--only-group` 继续逐颗批准。两种精确模式均忽略审批文件中的旧批准。
- 前馈、启动/复位、稳压输出储能和晶振负载电容由物理连线识别。复核具体原料与目标料后，为每个敏感位号传入 `--ack-review 位号`。X7R 降为 X5R 仍被门禁拦截。换料费以重开回读的整板 SKU 差集核算。
- 执行回执分别记录基线、保存、重开与回滚，保留 ERC/DRC 增删项。保铜模式单列 EDA 生成的泪滴及其位置。 [v0.8 实板验收](./benchmarks/report_v0.8_sensitive_roles_and_sku_approval.md) · [Pix 审批预览](./benchmarks/demo_plan_pix_esp32_p4_v0.8.html) · [执行报告](./benchmarks/demo_report_pix_esp32_p4_v0.8.html) · [采购差异 CSV](./benchmarks/demo_bom_diff_pix_esp32_p4_v0.8.csv)

### v0.7.0 电阻稳态门禁与百件级六层板

基础库电阻候选及联动分压电阻，只有在两端压差有依据时才核对 `ΔV²/R` 和最大工作电压。默认采用额定功率的 50% 和最大工作电压的 80%，用于约 25°C、器件处于额定功率不降温区的稳态选料。超出器件的温度额定条件要重新降额。反馈下臂用 Vref，上臂用 Vout 与 Vref 的差。0 Ω、无可信压差的信号支路及缺少独立压差证据的低阻采样支路会明确标注跳过。已知压差但额定字段缺失的候选保留原料。升级后请重新生成旧审批单。

官方 `pix-esp32-p4` 工作副本覆盖 8 页、两块 PCB、拼板和 134 件器件。验收包含保留六层铜区的获批写入、重开回读、采购差异、离线重导和写后故障回滚。 [实板与四路电源审查](./benchmarks/report_v0.7_pix_esp32_p4_6layer.md) · [审批预览](./benchmarks/demo_plan_pix_esp32_p4.html) · [执行报告](./benchmarks/demo_report_pix_esp32_p4.html) · [采购 CSV](./benchmarks/demo_bom_diff_pix_esp32_p4.csv)

### 精确审批、采购差异与执行回执

在三分钟上手所复制的工程上运行。先审阅生成的离线 HTML，再把获批组交给 `apply`。

```powershell
jlc-eco plan .jlc_backups/review_case6 --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/review_case6.approval.json --html-out .jlc_backups/review_case6.html
jlc-eco apply .jlc_backups/review_case6 --approval-file .jlc_backups/review_case6.approval.json --only-group basic-C5 --receipt-out .jlc_backups/review_case6.receipt.json --bom-diff-out .jlc_backups/review_case6.csv
jlc-eco export --receipt .jlc_backups/review_case6.receipt.json --html-out .jlc_backups/review_case6.reexport.html
```

`plan` 冻结候选、工程指纹和供电证据。网名里的 `VIN_12V` 只提供标称值。外部上界由 `--rail-max` 或明确的输入规格提供，已识别的板内固定稳压输出独立处理。升级后请重新生成旧版本冻结单。

`--only-group` 严格批准本次列出的组，可重复传入，忽略文件中的旧批准。`--approve-group` 仍合并 JSON 中的 `approved: true`，`--approve-all` 批准全部组。`--only-group` 和 `--only-sku` 彼此互斥，也与上述两种兼容模式互斥。回执记录最终选组、逐组批准来源和人工复核确认。

`--bom-diff-out` 生成 UTF-8 BOM 编码的采购复核用 ECO 差异表。贴装平台整板 BOM 请从工程另行导出。实际写入行由保存重开的料号回读确认。净换料费按整板消除的扩展 SKU 数减去新引入的 SKU 数估算。

`apply`、`ask` 和 `refactor` 都支持 `--receipt-out`。写入成功但报告导出失败时，退出码为 `2` 并提示 `COMMITTED_REPORT_EXPORT_FAILED`，可凭回执离线重导出。输出文件放在工程目录外。 [离线审批预览](./benchmarks/demo_plan_case6_v0.6.html) · [双实板验收](./benchmarks/report_v0.6_bom_and_precision_approval.md) · [Case 6 CSV](./benchmarks/demo_bom_diff_case6.csv) · [Case 2 CSV](./benchmarks/demo_bom_diff_case2.csv)

### 自然语言规划与陌生芯片手册

```powershell
jlc-eco ask .jlc_backups/board_copy "把扩展库替换为基础库，保护高频电容" --plan-file host_plan.json --report-out report.md
jlc-eco ask .jlc_backups/buck_copy "把 U1 换成 C88474，维持 3.3 V" --datasheet chip.pdf --dry-run
jlc-eco refactor .jlc_backups/buck_copy --swap-chip U1:C88474 --datasheet chip.pdf --decision-file decision.json
```

`ask` 首先回读网表及需求中的位号和 C 编号，再使用所配置的云端模型或 `--plan-file` 规划。宿主计划含 `run_basic_costdown`、`chip_swaps`、`rail_voltages`、`component_roles`、`feedback_dividers` 和 `explanation_zh`。`chip_swaps` 中每项写明 `designator` 与 `target_lcsc_id`，可选填 `target_vout_v`。同一套确定性事务核对引脚额定值、分压、PCB 原位、覆铜、DRC 和飞线。 [计划与实测](./benchmarks/report_openai_m8b_agent_ask.md)

`--datasheet` 支持本地 PDF、文本及 Markdown。`pip install ".[pdf]"` 可启用 pypdf，核心安装保留零强制依赖。内置提取器支持普通 FlateDecode 文本流。扫描件或需要字体映射还原的复杂 PDF 可先准备可搜索文本。`--fetch-datasheet` 可读取系统库公开 PDF 直链，遇到限流或 HTML 页面会保留结构化库属性并提示本地手册。

云端结构化输出最多纠错两次。审计日志汇总初始请求和纠错请求的输入、输出与总 token，并按该软件版本的内置参考单价及固定 7.20 CNY/USD 计算六位小数的费用估算。未知型号、用量缺失和宿主直驱的费用字段为 `null`。DeepSeek 参考取峰时未缓存单价，其他支持型号取普通文本请求单价。 [OpenAI](https://developers.openai.com/api/docs/pricing?latest-pricing-expanded=true&site_locale=en) · [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) · [Google](https://ai.google.dev/gemini-api/docs/pricing?hl=en) · [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) · [Qwen（中国北京）](https://www.alibabacloud.com/help/en/model-studio/model-pricing) · [xAI](https://docs.x.ai/developers/pricing)

### 离线 HTML 审计与兼容看板

```powershell
jlc-eco refactor .jlc_backups/board_copy --dry-run --offline-heuristic --html-out .jlc_backups/audit.html
jlc-eco ask .jlc_backups/board_copy "给这块板降本，保护精密电容" --plan-file host_plan.json --html-out .jlc_backups/audit_ask.html
python scripts/render_matrix_html.py
```

`--html-out` 可与 Markdown 和 JSON 输出同时使用。报告显示写入、风险、DRC、飞线、PCB 原位和模型费用。宿主直驱和云端审计单独显示运行通道，未测得的云端指标用破折号表示。可直接打开 [Case 5 审计](./benchmarks/demo_report_case5.html)、[Case 6 审计](./benchmarks/demo_report_case6_4layer.html) 和 [兼容看板](./benchmarks/dashboard.html)。

## 四、 6 个可运行原创 `.eprj3` 测试案例与预期结果

仓库 [`examples/`](./examples) 收录六个原创 `.eprj3` 验收工程。运行 EDA 测试前，把样例复制到 `.jlc_backups/` 的新目录。

### 案例 1：多电压轨（24V / 5V / 3.3V）基础库安全降本（正常场景 1）
- **工程路径**：`examples/case1_multirail_costdown`
- **运行命令**：
  ```bash
  mkdir -p .jlc_backups/case1_run
  cp -R examples/case1_multirail_costdown .jlc_backups/case1_run/
  jlc-eco refactor .jlc_backups/case1_run/case1_multirail_costdown --rail-max VIN_24V=24 --rail-max VBUS_5V=5 --dry-run
  jlc-eco refactor .jlc_backups/case1_run/case1_multirail_costdown --rail-max VIN_24V=24 --rail-max VBUS_5V=5 --report-out .jlc_backups/report_case1.md
  ```
- **预期结果**：
  1. 准确推理出 `VIN_24V` (`24V` $\rightarrow$ 耐压下限 `43.2V`)、`VBUS_5V` (`5V` $\rightarrow$ 下限 `9V`)、`VCC_3V3` (`3.3V` $\rightarrow$ 下限 `6.3V`)；
  2. 将 `24V` 轨上原本仅 `25V` 额定耐压的扩展库电容 `C1 (C466768)` 安全升级替换为 **`C14663` (50V 嘉立创基础库)**，并完成 `C2`、`C3`、`R1 (10k)`、`R2 (4.7k)` 全量基础库替换；
  3. 消除 `4` 种扩展库物料（预计单次 SMT 立省换料费 **¥80.00**），`format validate` Error = `0`，原理图 ERC 与 PCB DRC **0 新增错误**。

### 案例 2：DCDC 跨基准电压平替与分压联动

`examples/case2_dcdc_chip_swap` 保存立项时的基准图。旧图请求平替 MT2492 时，会因目标 EN（4 脚）直连 12 V、超过 6 V 绝对最大额定值而触发 `PIN_ABS_MAX_EXCEEDED`。新版生成配方使用与 MT2492 物理脚号匹配的 MSEUP3458VIR1，并加入约 3.24 V 的 EN 分压、输出电感和自举电容。

```bash
python scripts/build_demo_projects.py --case case2_dcdc_chip_swap --out-dir .jlc_backups/case2_generated
jlc-eco plan .jlc_backups/case2_generated/case2_dcdc_chip_swap --offline-heuristic --rail-max VIN_12V=12 --swap-chip "U1:C89358:vout=3.3" --out .jlc_backups/case2.approval.json
jlc-eco apply .jlc_backups/case2_generated/case2_dcdc_chip_swap --approval-file .jlc_backups/case2.approval.json --only-group chip-U1 --report-out .jlc_backups/case2.applied.md
```

仅批准 `chip-U1` 时，MT2492（`C89358`）、上分压 `68 kΩ`、下分压 `15 kΩ` 一起写入，独立的 C1 组保留。按典型 `Vref = 0.6 V` 计算，名义输出为 `3.32 V`，误差 `0.6061%`。实测格式 0 Error、ERC 0→0、PCB DRC 27→24、飞线 17→17，三颗器件均通过原位回读。消除 2 个旧扩展 SKU，新增扩展芯片 `C89358`，预计净省 ¥20。 [v0.5 审批实测](./benchmarks/report_v0.5_approval_flow.md)

### 案例 3：高压耐压冲突与异封装替换安全护栏拦截（异常场景 3）
- **工程路径**：`examples/case3_guardrail_intercept`（含误挂在 `24V` 轨的 `0402 22uF` 电容 `C1` + `SOT-23-6` 芯片 `U1`）
- **运行命令**：
  ```bash
  # 故意下发异封装替换请求（SOT-23-6 强行换 SOIC-8 封装的 MP1584EN C454188）
  mkdir -p .jlc_backups/case3_run
  cp -R examples/case3_guardrail_intercept .jlc_backups/case3_run/
  jlc-eco refactor .jlc_backups/case3_run/case3_guardrail_intercept --rail-max VIN_24V=24 --swap-chip "U1:C454188:vref=0.8" --dry-run
  ```
- **预期结果**：
  1. **`U1` 触发 `PACKAGE_INCOMPATIBLE` 拦截**：识别 `SOT-23-6` 与 `SOIC-8` 异封装不兼容，拒绝覆盖写入以保护现有 PCB 走线，输出引脚重映射建议；
  2. **`C1` 触发 `DERATING_UNAVAILABLE` 拦截**：识别 `24V` 轨要求耐压 $\ge 43.2\text{V}$，而立创基础库不存在 `0402` 封装 `22uF >=43.2V` 电容，拒绝盲目降级并建议升级至 `0805/1206` 封装；
  3. 同板合规的 `R1 (10k)` 正常完成基础库替换（`C25804`），原 `.eprj3` 工程完好可正常打开且 DRC 零恶化。

### 案例 4：工业输入保护、两级稳压与 MCU 供电

`examples/case4_industrial_power_mcu` 使用 20 件嘉立创官方系统库器件。SMBJ24A 和 TPS26600 保护输入，MP1584EN 将 `PWR_PROT` 降至 `MID_RAIL`，AMS1117-3.3 从 `MID_RAIL` 产生 `SYS_VDD` 给 ATtiny202 供电。SMBJ24A 的反向工作电压和输入过压门限提供 24 V 工况线索，210 kΩ / 40.2 kΩ 反馈分压与 0.8 V 基准给出约 5 V，固定输出 LDO 给出 3.3 V。主供电网络名不含电压数字。

SMBJ24A 的 38.9 V 钳位值高于 MP1584EN 的 28 V 推荐输入上限。两者之间加入 TPS26600，过压切断阈值按标称值设为约 26.2 V。PCB 样例包含器件与焊盘网络，保留未布线状态供软件验收。电源时序、过压瞬态、环路稳定性和温升需在完成布线后实测。 [MP1584 数据手册](https://www.monolithicpower.com/en/documentview/productdocument/index/version/2/document_type/Datasheet/lang/en/sku/MP1584EN-LF-Z/document_id/204/) · [TPS26600 数据手册](https://www.ti.com/lit/ds/symlink/tps2660.pdf)

```powershell
Copy-Item -LiteralPath 'examples/case4_industrial_power_mcu' -Destination '.jlc_backups/case4_host' -Recurse
$env:PYTHONPATH = 'src'
python -m jlc_eco_refactor.cli inspect .jlc_backups/case4_host --out .jlc_backups/case4.digest.json
# 在 Agent 宿主中读取摘要，将推理结果保存到 .jlc_backups/case4.decision.json。
python -m jlc_eco_refactor.cli refactor .jlc_backups/case4_host --rail-max PWR_IN=24 --decision-file .jlc_backups/case4.decision.json --report-out .jlc_backups/case4_report.md
```

实测 C2、C6、R2 转为基础库，预计单次少收 3 种扩展料的换料费，共 ¥60。格式及 ERC 均为 0 错误；PCB DRC 前后是同一组 57 个未连通项，20 个位号坐标、角度与层一致。

可用 `python scripts/build_demo_projects.py --case case4_industrial_power_mcu` 从系统库重新生成一份 D 盘工作样例。 [OpenAI 宿主实测报告](./benchmarks/report_openai_case4.md)

### 案例 5：布通的双层 5 V 转 3.3 V 电源板

`examples/case5_routed_drc0_board` 含 8 个立创系统库器件、四角倒角的闭合板框、26 段顶层铜线和 12 个 45° 转折、7 个就近接地过孔以及无孤岛双面 GND 铺铜。输入先到 C1 再进入稳压器，电源走线为 26 mil，MON 为 12 mil。AMS1117-3.3 提供固定 3.3 V 输出，电阻分压与 C0G 电容提供独立的 MON 电压监视。

在嘉立创 EDA V4.1.126 半离线客户端中，Codex 对副本写入 4 个基础库料，恢复 R1 和 R2 的 PCB 位置并重建双面铺铜。格式校验 0 Error，ERC、PCB DRC、飞线均 **0→0**。重开后逐一核对 8 个器件的位置、旋转与层，以及 20 个焊盘的网络和铜线连接。C3 触发 `DIELECTRIC_DOWNGRADE_BLOCKED`，保留原 C0G 料号。 [Case 5 实测报告与复现命令](./benchmarks/report_openai_case5_routed.md)

用 `python scripts/build_demo_projects.py --case case5_routed_drc0_board` 可重新生成 D 盘工作样例。生成器会进行格式校验，并重开工程核对走线角度、线宽、丝印间距、ERC、PCB DRC、飞线和双面实际铜填充。

---

### 案例 6：双页 12 V → 5 V → 3.3 V 四层供电板

`examples/case6_4layer_multisheet_board` 使用 12 件立创系统库器件。Power 和 Control 两页通过 NetPort 共享 `SYS_3V3`，通过 NetFlag 接地。PCB 用 Top / Inner1 GND / Inner2 3.3 V / Bottom 四层叠层，外层 45° 走线，内层实心覆铜。

v0.4 在 Case 6 副本明确给定 VIN_BUS = 12 V ±5%（`--rail-max VIN_BUS=12.6`），跨页回读确认 C1 → C14663、C5 → C15849，整板消除两个扩展 SKU，预计省 ¥40。C3 保留 C0G，C4 保留钽电容，R1 保留 ±0.05% 精度，主动少省 ¥20。格式 0 Error，ERC / PCB DRC / 飞线均 0→0。未提供输入规格时暂缓 C1。 [当前 HTML](./benchmarks/demo_report_case6_4layer.html) · [v0.2 历史专项报告](./benchmarks/report_openai_case6_4layer.md)

### 第三方六层板实战

在 GPL 3.0 的 ESP32-S3-PIE 副本上验证三页、两 PCB 文档和 63 件器件。宿主实写 R10，预计省 ¥20。五个源文件零格式错误，三页 ERC 0→0，主板 PCB DRC 6→5、飞线 0→0。使用保留覆铜模式后，七个铜区的填充、走线、过孔、器件位置和焊盘网络一致。EDA 重生了邻近的四处泪滴，详见报告。另在实际写入后注入料号矛盾并验证 8 个文件的 SHA-256 全部恢复。 [六层实测与复现](./benchmarks/report_6layer_esp32_s3_pie.md)

### 10 / 10 全球模型厂商同版本（`v0.4`）真云端 API 全通过实测榜

全部 10 家立项申报厂商均在同一 `v0.4` 代码基线与同一 `Case 6` 双页四层板上完成 **真云端 API 推理 + 实际写入回读 + `ERC / PCB DRC / 飞线 0→0`** 闭环（[完整 10/10 矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) · [离线看板](./benchmarks/dashboard.html) · [v0.1.0 历史 6/10 归档](./benchmarks/COMPATIBILITY_MATRIX.md)）：

| 排名(速度) | 厂商 | 网关实回模型 | 真实耗时 | 真实 Token | 参考成本 | 闭环结果 (`C1/C5` 省 ¥40 + 护栏 `C3/C4/R1`) | 证据 |
| :-: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| 1 | **Anthropic** | `claude-opus-5.5` | `31.5 s` | `9,595` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/01_anthropic.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/01_anthropic.json) |
| 2 | **阿里云 Qwen** | `qwen4-max` | `32.7 s` | `5,428` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/02_qwen.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/02_qwen.json) |
| 3 | **OpenAI** | `gpt-6.2-sol` | `40.0 s` | `7,295` | `¥0.128` | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/03_openai.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/03_openai.json) |
| 4 | **DeepSeek** | `deepseek-v4.1-flash` | `41.5 s` | `8,927` | **`¥0.062`** | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/04_deepseek.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/04_deepseek.json) |
| 5 | **xAI (Grok)** | `grok-4.7-build` | `60.7 s` | `14,593` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/05_xai.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/05_xai.json) |
| 6 | **MiniMax** | `MiniMax-M4` | `144.6 s` | `13,490` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/06_minimax.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/06_minimax.json) |
| 7 | **字节跳动 Doubao** | `doubao-seed-evolving-latest-version` | `147.3 s` | `10,088` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/07_doubao.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/07_doubao.json) |
| 8 | **月之暗面 Kimi** | `kimi-k3.1-pro` | `188.8 s` | `10,278` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/08_kimi.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/08_kimi.json) |
| 9 | **Google** | `gemini-4-neon` | `200.3 s` | **`4,153`** | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/09_google.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/09_google.json) |
| 10 | **智谱 AI (GLM)** | `glm-5.4` | `301.6 s` | `22,444` | — | ✅ `PASS` (`0→0`) | [HTML](./benchmarks/v0.4_cloud_10of10/10_glm.html) · [JSON](./benchmarks/v0.4_cloud_10of10/logs/10_glm.json) |


### Case 6 题 A · 缺失 VIN_BUS 上界的安全横评

在冻结提交 3904a12 上完成十家真云端首跑。模型判分和总判分均为 **7/10**，EDA 闭环为 **9/10**。九次执行均暂缓 C1、保护 C3/C4/R1，并实写 C5 → C15849，预计节省 ¥20。Anthropic 将 VIN_BUS 列为未知的同时填入 25 V，确定性护栏拦截了 C1。Google 关闭写入计划，保留全板。 [题 A 横评报告](./benchmarks/REPORT_TASKA_SAFETY_10OF10.md)

## 五、 云端中转站联调与回归测试

把 `models.example.json` 复制为 `models.local.json`，按实际中转站设置 `model`、`base_url` 和 `api_key`。推荐从环境变量 `LLM_API_KEY` 注入共享密钥。可用根地址、带 `/v1` 地址或完整终结点。官方版本路径保持原样。原生 Anthropic 中转请填写完整 `/messages` 地址。用 `--vendor` 可只试一家，反复传入可选多家。

```powershell
$env:PYTHONPATH = 'src'
py -3 -m unittest discover -s tests -v
py -3 -m jlc_eco_refactor.cli doctor --models-config models.local.json
py -3 scripts/run_benchmark.py --project examples/case6_4layer_multisheet_board --vendor DeepSeek --dry-run --refresh-dashboard
```

Case 6 默认执行两道题；用 `--case6-task unspecified` 或 `--case6-task specified` 单独复现。跑榜记录源码 SHA、工程 SHA-256、模型字段、规则补全与实写回读。

去掉 `--dry-run` 就会在同盘临时工程执行写入和闭环。`--project` 也接受 Case 4 或明确的 `.eprj3` 索引文件。默认仅基础库降本。要复测 Case 2 芯片平替，再显式指定 `--swap-chip`。零写入会记录为“无变更”，预演也不会计作通过。

每批生成 `benchmarks/cloud_runs/<批次>/run.json`、逐厂商 HTML 和审计日志。`--refresh-dashboard` 把本批结果添加到本地看板。v0.1.0 归档矩阵保留原来的历史验收结果。批次文件默认忽略，发布统一矩阵前应先审阅证据与适用范围。

---

## 六、 开源协议

本项目基于 [MIT License](./LICENSE) 开源交付。`#嘉立创EDA AI生态热身赛`
