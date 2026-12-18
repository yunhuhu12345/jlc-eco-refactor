---
name: jlc-eco-refactor
description: 面向嘉立创EDA专业版 (.eprj3 + lceda-pro CLI) 的电路拓扑感知 SMT 基础库降本与芯片国产平替自动重构技能。当用户需要对 .eprj3 硬件工程执行基础库替换省换料费、核查未标耐压电容安全降额、或执行电源/功能芯片国产平替并联动重算外围反馈分压电阻时激活本技能。
---

# JLC-EcoRefactor / 寸金 Skill（拓扑感知降本、芯片平替与实板核验智能体）

本 Skill 驱动 **寸金（`jlc-eco-refactor`）** 结合嘉立创 EDA 专业版（`v4.1.126+` 半离线模式）与本地确定性电气引擎，完成 `.eprj3` 工程与 `.epcb2` 单板的采购成本评估、拓扑安全降本、跨 $V_{\text{ref}}$ 电源芯片联动与 7 类大料 Pin-to-Pin 国产平替、单价防倒亏审批、以及隔离副本写板重开零违规闭环。

## 寸金对话式 Agent 工作台（推荐主入口）

- **免 EDA 一键演示**：双击根目录 [CunJin-Demo.cmd](../../CunJin-Demo.cmd) 或运行 `python -B scripts/cunjin.py --demo`。零 EDA、零 Key、零云端费用，预载 Case 9 Rev.B 演示参考快照（40/40 成本排行、手焊/SMT 换料费试算、按需确认刷新立创公开价）、7 颗大料问答与 7 张本地物理反证卡。
- **完整工程工作台**：双击 [scripts/CunJin.cmd](../../scripts/CunJin.cmd)（自动连接当前半离线 EDA 窗口），或将 `.eprj3` / `.epcb2` 直接拖到启动器上（支持多 PCB 工程自动识别主板、圆角/圆弧板框与正反双面贴片板）。
- **核心 Agent 能力闭环**：
  1. **多模型热插拔 + BYOK**：默认使用免费本地规则引擎，顶部「配置模型 API」支持 10 家主流厂商预设与自定义中转站（Windows 本机保存采用 DPAPI 加密），每次云端调用前均须人工确认发送与计费。
  2. **主动电路简报与确定性护栏**：自动识别层数、器件数、供电轨/关键节点、受保护器件（MCU、晶振负载、前馈补偿、钽电容、精密电阻、Flash/ADC 固件耦合器件）以及可评估大料；自然语言问答覆盖成本概览、芯片清单、保护区与物理反证。
  3. **联合降本与 7 类大料 Pin-to-Pin 核验**：支持默认勾选「芯片平替 + 全板扩展阻容转基础库」联合方案；除 Buck 跨 $V_{\text{ref}}$ 联动重算上下臂分压外，覆盖数字隔离器、RS485、CAN、运放/比较器、固定 LDO、独立 ADC/DAC/传感器与 MCU 保护，逐脚核对功能方向、封装几何与供电上界。
  4. **审批页 `/review` 实时单价防倒亏**：支持 `1/5/10/100` 块板数与 `嘉立创 SMT / 手焊散料` 实时切换，复用工作台已查报价或按需查询变动料号立创公开单价与库存；新料无货或综合倒亏时在总账、分组卡与执行弹窗同步红字拦截。
  5. **隔离副本写板与交付栏**：仅在独立副本同步原理图 → PCB、补偿芯片旋转与坐标、保存关闭再重开核验全板器件、焊盘网络、逐脚接触门槛（偏移 ≤10 mil、重叠 ≥50%、线端余量 ≥1 mil）与 ERC/DRC/飞线 `0→0`，异常自动回滚；结果页提供副本路径复制、`bom_diff.csv` 下载与零脚本 `report.html` 查看。

## v0.13.0 混合审批与电源兼容性（CLI 自动化接口）

在 `.jlc_backups` 的独立副本运行 `plan`。明确写入范围、芯片料号与外部供电上界。离线 `review --approval-file approval.json --out selection.json` 可逐行输入 `group ID`、`sku C编号`、`ack 位号`，再次输入取消，`save` 保存。脚本可重复传 `--select-group`、`--select-sku`、`--ack-review`。仅确认已逐项复核的位号。按整板净差额核对金额。选择单不可覆盖，原审批单保持不变。

`apply <副本> --approval-file approval.json --selection-file selection.json --receipt-out receipt.json` 不再混用其他审批开关。核对指纹、实时库与网表、逐脚额定值和分压最坏窗口。检查保存重开后焊盘偏移、重叠率、端点余量和 ERC 警告。`BLOCK` 拒写。`REVIEW_REQUIRED` 需补证或实测，尤其是更换开关频率和上臂阻值后保留的前馈电容。用 `export --receipt` 重导采购 CSV 并比对字节。详见[封板验收](../../benchmarks/report_v0.13_release.md)。

## v0.12.0 Case 9 三页联合 ECO

在独立副本声明受控的 VIN、USB 和 ADC 外部上界，冻结并审阅 U1 与反馈电阻的原子组。联合批准原子组和跨页 SKU 时，逐次传入 `--only-group`，并用 `--receipt-out` 留存证据。仅处理阻容整包时重复传入 `--only-sku`。C13 前馈支路须按位号人工复核。回读出现新的飞线时检查原料与目标芯片焊盘的共同可接入区，修正原版后按新指纹重新冻结。 [Case 9 完整流程](../../benchmarks/report_v0.12_case9_stm32_4layer_full_eco.md)

## v0.11.0 Case 8 四层板联合 ECO

在 Case 8 的 D 盘副本上显式声明外部 VIN 与相关支路上界。审阅 `chip-U1` 的 U1/R1/R2 原子组及两页各自的 `basic-C1`、`basic-C5` 后再用 `--only-group` 逐组选批。C0G、温区、钽电容、精密电阻由确定性门禁保护，接口芯片按作用域保留。保存重开后逐项核对器件、焊盘网络、核心铜几何和三项零门禁。用 `--receipt-out` 保留执行证据，凭 `export --receipt` 离线重导；制造文件以 `scripts/check_case8_rs485.py` 复核。 [Case 8 复现流程](../../benchmarks/report_v0.11_case8_4layer_rs485_full_eco.md)

## v0.10.0 全布通跨 Vref 联合 ECO

在 Case 7 副本先冻结 `chip-U1`，核对其同时包含 U1 和两颗反馈电阻。声明 `VIN_12V=12.6` 与测试端高阻条件下的 `EN_3V3=3.5` 上界。用 `--only-group chip-U1` 只批准芯片组。若同时批准 C1，另传 `--only-group basic-C1`。芯片同名封装也要核对物理脚号及焊盘方向。保存重开后检查焊盘网络、铜几何、位号丝印与三项零门禁，再导出采购差异或用回执离线重导。 [Case 7 操作与制造文件复核](../../benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md)

## v0.9.0 大板云端规划

云端 plan、ask 和 refactor 遇到超过 30 件的工程时自动裁剪送模摘要。查看审计日志的 subgraph_pruning 和模型的结束原因，核对输入范围、输出截断与纠错轮次。子图保留供电、候选阻容、反馈和敏感连接，冻结审批和应用使用完整工程。对缺上界的外部电源提供可信的 --rail-max，逐项确认需人工复核的位号再应用。 [Pix 六层板云端验收](../../benchmarks/report_v0.9_cloud_6layer_pix.md)

## v0.8.0 SKU 审批与敏感网络

用审批预览审阅每个扩展库 SKU 的整板实例数、已核验位号及待复核位号。用户批准完整且合规的包后，用 `--only-sku C编号` 应用。旧文件批准被忽略。可重复指定 SKU，且与组审批参数互斥。单独换掉同一 SKU 的部分实例时，仍按整板 BOM 差集估算省费。

敏感电容先回读网络证据，复核前馈容值与补偿、启动/复位时序、稳压输出有效容值与 ESR、或晶振负载。由工程师确认后才逐颗使用 `--ack-review 位号`。已有温区、介质或其他硬门禁的拦截无法通过确认绕过。v0.7 或更早的冻结单需要重新规划。回滚时读取回执的 `failure_diagnostic` 和 `gate_checkpoints` 定位实际差项。 [实板复现](../../benchmarks/report_v0.8_sensitive_roles_and_sku_approval.md)

## v0.7.0 电阻稳态门禁与六层板

候选电阻和跨 Vref 联动电阻在两端稳态压差可信时核对 `ΔV²/R` 和最大工作电压。按功率额定值 50%、工作电压额定值 80% 筛选。温度升高、脉冲和跳线电流能力按器件手册另行校核。已知压差但缺额定参数的候选须保留原料。升级后重新规划审批单。执行六层板 ECO 前用 `--preserve-pours` 冻结只含阻容的计划，再使用 `--only-group` 批准已核对的组。 [六层板实测与复现](../../benchmarks/report_v0.7_pix_esp32_p4_6layer.md)

## 工程审批与回读

公测工程先在独立副本生成冻结单。把预览交给工程师审阅，收到明确的组 ID 后再应用。

```powershell
jlc-eco plan .jlc_backups/board_copy --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/approval.json --html-out .jlc_backups/approval.html
jlc-eco apply .jlc_backups/board_copy --approval-file .jlc_backups/approval.json --only-group basic-C5 --receipt-out .jlc_backups/applied.json --bom-diff-out .jlc_backups/applied.csv
jlc-eco export --receipt .jlc_backups/applied.json --report-out .jlc_backups/applied.md
```

`plan` 同时支持自然语言、`--plan-file`、`--decision-file`、`--swap-chip` 与手册参数。未知供电轨写入 `unknown_supply_nets`，同时保留器件 `role`，将 `max_voltage_v` 设为 `null` 或省略。缺少可信上界的相关动作会暂缓。芯片与联动分压电阻必须整组批准。审批前核对组 ID。整单确认后才使用 `--approve-all`。遇到 `STALE_PROJECT_PLAN` 或官方库参数漂移，重新规划并送审。 [审批预览](../../benchmarks/demo_plan_case6_v0.6.html) · [双实板验收](../../benchmarks/report_v0.5_approval_flow.md)

`--only-group` 可重复，忽略审批文件中旧的 `approved: true`。回执记录最终获批组和批准来源。升级后请重新生成旧版本冻结单。外部网络的名字只提供标称值，使用 `--rail-max` 声明已知上界。采购复核用 ECO 差异表按重开回读生成，贴装平台使用工程另行导出的整板 BOM。遇到 `COMMITTED_REPORT_EXPORT_FAILED`，使用提示中的 `jlc-eco export --receipt` 命令恢复报告。 [双实板验收](../../benchmarks/report_v0.6_bom_and_precision_approval.md)

## v0.4 已归档能力

先在工程副本执行。自然语言“只检查 R12”仅预演，“只替换 R12”限制写入位号。外部供电使用 `--rail-max VIN_BUS=12.6` 明确给定上界（12 V ±5%）。成功写入须按图页、位号、目标 C 编号及引脚网络回读对账。Case 6 给定规格时实写 C1/C5、省 ¥40，保留 C3/C4/R1。 [v0.4 报告](../../benchmarks/demo_report_case6_4layer.html)

## 前置检查

执行任何重构前，先运行桥接健康与半离线模式自检：

```bash
python -m jlc_eco_refactor.cli doctor
```

确认返回 `"ok": true`、`"doctor": {"status": "ready"}` 和 `"mode": "HALF_OFFLINE"`。用 `--models-config models.local.json` 只读验证配置，输出不包含 API Key。仅宿主计划和内置规则预演可在没有 Key 的情况下使用。 [Case 5 双层 45°](../../benchmarks/report_openai_case5_routed.md) · [v0.2 Case 6 历史实测](../../benchmarks/report_openai_case6_4layer.md)

## 核心工作流

### 0. 免外部 API Key 模式（Agent 宿主直驱推荐！）

在 **Google Antigravity / Claude Code / Codex / Trae / 嘉立创 Agent** 等宿主中，无需配置外部 `.env` API Key，宿主模型可直接充当推理大脑：

```bash
# 第 1 步：提取精简拓扑摘要 JSON
python -m jlc_eco_refactor.cli inspect <path/to/project.eprj3> --out digest.json

# 第 2 步：宿主大模型阅读 digest.json，推理各电源轨电压、器件角色与反馈分压网络，写入 decision.json
# （decision.json 包含 host / vendor / model / rail_voltages / component_roles / feedback_dividers）

# 第 3 步：由确定性电气引擎与嘉立创 Source API 执行安全校验、替换写回与无头 DRC 闭环
python -m jlc_eco_refactor.cli refactor <path/to/project.eprj3> --decision-file decision.json --report-out report.md
```

### 1. 仅预览拓扑电压推理与基础库降本方案（Dry-Run）

在不改动原工程的前提下，输出全板各电源轨电压推理、耐压安全降额核验及预计节省的 SMT 换料费：

```bash
python -m jlc_eco_refactor.cli refactor <path/to/project.eprj3> --dry-run
```

### 2. 执行全板基础库安全降本写入 + 无头 ERC/DRC 闭环核验

复制样例到同盘 `.jlc_backups/`。写入前关闭目标副本的编辑器标签，程序将用独立会话处理和必要时回滚。只在有可写入项时创建快照。PCB 同步后回读坐标、旋转和层，并重建覆铜，校验 `format validate`、ERC、PCB DRC 和飞线。

```bash
python -m jlc_eco_refactor.cli refactor <path/to/project.eprj3> --report-out report.md
```

### 3. 芯片国产平替 + 外围反馈分压电阻联动重算

当更换具有不同反馈基准电压（$V_{\text{ref}}$）的 Pin-to-Pin 稳压芯片（例如将 $V_{\text{ref}}=0.8\text{V}$ 芯片平替为 $V_{\text{ref}}=0.6\text{V}$ 国产芯片）时，自动求解最优 E24/E96 1% 基础库分压电阻对并协同写入：

```bash
python -m jlc_eco_refactor.cli refactor <path/to/project.eprj3> --swap-chip U1:C123456:vref=0.6 --report-out eco_report.md
```

### 4. 用自然语言规划降本或芯片平替

```bash
jlc-eco ask <project.eprj3> "给这块板降本，保护 C0G 电容" --plan-file host_plan.json --report-out report.md
jlc-eco ask <project.eprj3> "将 U1 换成 C88474，保持 3.3 V 输出" --datasheet chip.pdf --dry-run
jlc-eco refactor <project.eprj3> --swap-chip U1:C88474 --datasheet chip.pdf --decision-file decision.json
```

宿主先用 `inspect` 读取工程，再填写 `host_plan.json`。计划包含 `run_basic_costdown` 布尔值、`chip_swaps` 数组、`rail_voltages`、`component_roles`、`feedback_dividers` 和 `explanation_zh`。平替项示例为 `{"designator":"U1","target_lcsc_id":"C88474","target_vout_v":3.3}`。`host`、`vendor` 和 `model` 可用于审计。省略 `--plan-file` 时用已配置的 API 模型规划。

`--datasheet` 接受 PDF、文本或 Markdown。一份本地手册对应一个目标芯片，手册已注明 Vref 时可省略手工 Vref。安装 `pip install ".[pdf]"` 可启用可选 pypdf，基础文本型 PDF 可使用内置 FlateDecode。`--fetch-datasheet` 允许获取系统库 PDF 直链，获取失败时保留库属性并提示本地手册。执行前核对封装、物理脚号、反馈网络和耐压，写入后检查格式、ERC、PCB DRC 及飞线。

### 5. 导出工程审计 HTML

`ask` 和 `refactor` 均支持 `--html-out <path.html>`，可同时保留 `--report-out` 和 `--json-out`。输出为单文件离线 HTML。预演显示门禁基线，实际写入显示完整前后对比。`python scripts/render_matrix_html.py` 从归档矩阵、审计 JSON 和本地云端批次重建兼容看板。用 `scripts/run_benchmark.py --vendor … --project … --refresh-dashboard` 可单厂商联调。

## 安全护栏约定

- 若目标高压供电轨（如 `24V` 要求电容额定耐压 $\ge 43.2\text{V}$）在嘉立创基础库中无同封装合规器件，工具会**主动拦截降级替换**并输出封装升级建议。
- 若 `--swap-chip` 目标芯片与原芯片封装不兼容（异封装），工具会**主动拦截覆盖写入**以保护现有 PCB 走线。
- 写入后若 `ERC` 或 `PCB DRC` 出现任何新增违规，工具会从同盘快照回滚并核验 SHA-256。无法确认恢复成功时保留快照和诊断。

#嘉立创EDA AI生态热身赛
