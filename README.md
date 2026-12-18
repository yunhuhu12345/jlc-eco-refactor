# 寸金 · PCB 降本助手 (`jlc-eco-refactor`)

**参赛话题**：`#嘉立创EDA AI生态热身赛` ｜ **参赛赛道**：`AI Agent 赛道`

寸金是面向嘉立创 EDA 专业版的 **对话式硬件降本与国产平替 AI Agent**。它直接读取原理图与 PCB 拓扑，结合确定性电气护栏、3D 封装尺寸核验与实时单价防倒亏测算，解释哪些器件可换、哪些必须保护；真实改板经人工逐项审批后仅写入隔离副本，保存并重开工程回读核验，任何异常自动回滚，原工程零改动。

---

## 一、30 秒评委零门槛体验（免 EDA / 免 Key / ¥0）

环境仅需 Windows + **Python 3.10+**（核心包 `dependencies = []`，无需 `pip install` 第三方库）。解压仓库后，直接双击根目录的 [CunJin-Demo.cmd](./CunJin-Demo.cmd)（或运行 `python -B scripts/cunjin.py --demo`），保持终端窗口打开。如果浏览器未自动弹出，复制终端中的本机回环地址打开（仅限本机访问，2 小时有效）。

1. **0 秒看整板成本排行与省钱试算**：切到右侧「省钱与采购」，已内置明确标注的 Case 9 Rev.B 演示参考快照（零自动外网请求），直接展示 40/40 料号成本占比、`C466768 → C14663` 缺料补齐及「嘉立创 SMT / 手焊散料」换料费差额；如需看实时公开价，可点右上角「联网刷新立创公开价」并二次确认。
2. **点器件直接问 Agent**：随包 [Case 9 Rev.B](./examples/case9_revb_4layer_stm32_dual_bus_node) 为 4 层、72 件器件的双总线控制板。点击左侧 7 颗大料胶囊或右侧 PCB 器件，直接问 `@C13 为什么不能改？`、`哪个芯片能国产替代？`、`这块板最贵的是什么？怎么省钱？`。
3. **演练防幻觉物理护栏**：点击「演练物理反证」，查看基于真实焊盘与网络连接的 7 项本地反证（错脚拦截、前馈电容误换、18 V 越限、精密电阻/极性电容保护），并切到「电源兼容风险」查看跨 $V_{\text{ref}}$ 纹波与前馈零点核算。

> 演示模式不连接 EDA、不写工程、不读取已有 `models.local.json`、不调用付费云端模型（云端费用 ¥0）。模型配置弹窗在演示中仅存内存，关闭终端即清除。

---

## 二、真机完整写板闭环（`scripts/CunJin.cmd`）

1. 启动嘉立创 EDA 专业版（实测 `v4.1.128`，含官方 CLI），在「设置 → 系统设置 → 文件存储」切为 **半离线模式**，打开已保存的 `.eprj3` 工程。双击 [scripts/CunJin.cmd](./scripts/CunJin.cmd)（多窗口或无头模式可直接将 `.eprj3` 工程目录或单板 `.epcb2` 拖到启动器上）。
2. 默认使用 **免费本地规则引擎**；如需接入大模型，点顶部「配置模型 API」可自配 10 家主流厂商或自定义中转站（Windows 本机保存采用账户 DPAPI 加密，每次云端请求前强制二次确认计费）。
3. 在对话内嵌的供电确认卡核对电源轨上界（已按网名 +5% 预填参考值，未知轨标橙提示），查看实时步骤时间轴后进入 `/review` 审批页。
4. 在 `/review` 审批页查看正反双面 PCB 走线与过孔预览，点击「联网查变动料号单价」核对 1/5/10/100 块板综合净省——元件变贵超过省下的换料费或商城无货时亮红警示防倒亏；纯国内老料缺海外公开价时可点行内「补原价」与「查商城 ↗」即时补录重算。
5. 人工逐项确认敏感件与大料后点击「执行到新副本」。写入并重开核验通过后，结果页直接提供 **副本目录一键复制**、**`bom_diff.csv` 下载**、**零脚本离线 `report.html`**、逐脚焊盘接触门槛表及实改地图对比。原工程始终零改动。

---

## 三、核心痛点与防幻觉闭环架构

传统“BOM 字面同参数替换”存在三大硬伤：**① 看不懂电路拓扑**（无耐压标注的电容挂在 24 V 轨极易误换炸板，前馈/补偿/复位电容与反馈分压电阻不能乱动）；**② 看不懂芯片跨 $V_{\text{ref}}$ 联动**（0.8 V 基准芯片换 0.6 V 国产平替不重算分压会直接烧后端负载）；**③ 只算换料费不算单价差**（为了省 ¥20 换料费换贵了元件反而倒亏）。

寸金采用 **「自然语言/语义理解 + 确定性电气/几何/3D 护栏 + 人工审批 + 隔离副本重开核验」** 闭环架构，杜绝大模型心算或盲目写坏工程：

```mermaid
flowchart LR
    A["原理图 .esch2 + PCB .epcb2"] --> B["拓扑连通图 & 电源轨证据"]
    B --> C["本地规则引擎 / 自配 10 厂商云端 LLM"]
    C --> D["确定性物理护栏\n降额 / 跨Vref分压 / 逐脚核验 / 3D尺寸"]
    D --> E["/review 人工审批页\n双面预览 / 实时单价防倒亏 / 敏感件逐项确认"]
    E --> F["隔离副本同步写入\n原理图 + PCB 原位旋转补偿"]
    F --> G["保存关闭重开回读\n全板器件 / 焊盘网络 / 接触余量 / ERC & DRC"]
    G -->|任一异常| H["自动回滚 · 原工程 SHA-256 零变动"]
    G -->|全部通过| I["输出副本 + receipt.json + 零脚本 report.html + bom_diff.csv"]
```

---

## 四、能力与实测证据一览表

| 能力模块 | 实测证据与覆盖范围 | 明确能力边界 |
| :--- | :--- | :--- |
| **阻容基础库降本与碎片归并** | 真实 EDA 写板实测（[Rev.B 执行报告](./benchmarks/v0.13_release/report.html)）；支持嘉立创 SMT / 手焊散料双口径、同板已有基础库归并、社区野生封装归一化（`R0603`、`0603(1608)` 等） | SMT 换料费按整板扩展料号净变化估算，以实际下单为准；前馈/补偿/晶振/复位电容、精密电阻、极性电容、反馈分压电阻均自动保护或强制复核。 |
| **Buck 跨/同 $V_{\text{ref}}$ 联动（14 款已验证）** | 真实 EDA 写板实测（[Case 7](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) 与 Rev.B 同组替换 `U1 + R1 + R2`）；覆盖 4 类主流 SOT-23-5/6 与 SOIC-8 脚位家族（`MT2492 / MSEUP3458 / MP2359 / JW5026 / TPMP1470 / TPS563201 / MSTPS563201 / AP63201 / TLV62569 / SY8089 / SY8088 / MT3410L / MT3410LB / MP1584`） | 分压输出为名义直流计算结果，附带 3D 封装尺寸对比（`ΔL/ΔW/ΔH`）；未建档 Buck 保护反馈分压与前馈电容不乱动；启动、纹波、瞬态与温升须实物台架验证。 |
| **8 类 Pin-to-Pin 核验与专用 IC 保护** | 覆盖数字隔离器、RS485、CAN、运放/比较器、固定 LDO、**高侧/负载开关**（含使能高/低有效电平校验，如 `SY6280 ↔ MT9700 / TPS2553 / TPS22919`）、独立 ADC/DAC/传感器/Flash；[Rev.B 实测记录](./STATE.md) 完成 `U2` 固定 LDO 真实写入并拦截 6 组反例；含[无 C 编号提示 DeepSeek 自主选型实证](./benchmarks/v0.16_unhinted_ic_proposal/report.md)（¥0.13，0 幻觉编造料号） | **MCU（30+ 家族）、USB 转串口（CH340/CP2102/FT232）与专用协议/PMIC（TUSB320/LM66200/CH224K 等）禁止自动换料**；独立 ADC/Flash 须另核对寄存器与固件驱动。 |
| **单价防倒亏与野生 6 层板实测** | 已通过 12 块真实工程回归，含官方 6 层双面开源板 `pix-esp32-p4`（134 件，**11/11 IC 零盲区全识别**、[实板报告](./benchmarks/report_v0.7_pix_esp32_p4_6layer.md)）与第三方 6 层 `ESP32-S3-PIE`（63 件，**4/4 IC 全识别**、[实板报告](./benchmarks/report_6layer_esp32_s3_pie.md)） | 免费公开价取自立创公开商品页，不含 SMT 专属仓实时库存；纯国内老料缺公开目录页时保留新料单价，并在 `/review` 提供「手动补原价」与「查商城 ↗」实时重算。 |
| **BYOK 10 厂商自配与安全审计** | 离线及模拟测试覆盖 10 家厂商预设、自定义中转站、Windows DPAPI 加密与逐次计费确认；另有 [v0.4 10/10 全云端真测矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) 与 [题 A 安全横评](./benchmarks/REPORT_TASKA_SAFETY_10OF10.md) | 自配密钥默认仅存内存；历史云端归档明确标注对应版本，不冒充当前版本全量重跑。 |
| **隔离写板回读与自动回滚** | 真实 EDA 隔离副本实测：保存重开逐项核对全板器件、全部焊盘网络、焊盘偏移/重叠/线端余量与 `ERC/DRC/飞线 0→0`，原工程 SHA-256 零变动 | 6 组大料反例中，3 组错脚、2 组线端余量不足写前拦截，`U7` 保存后新增 1 项间距违规并自动回滚。 |

> **工程口径说明**：软件「静态库数据与拓扑核验通过」代表具备 Pin-to-Pin 候选资格。投产前仍需工程师按原厂手册与实物工况完成最终复核（最低输入压差、温升、环路稳定性、通信速率与隔离耐压等）。

---

## 五、CLI、标准 Agent Skill 与离线工作台速查

仓库提供标准 Agent Skill 声明（[skills/jlc-eco-refactor/SKILL.md](./skills/jlc-eco-refactor/SKILL.md)）、零依赖 `jlc-eco` CLI、单板只读扩展原型及离线 HTML 审批工作台：

```powershell
# 1. 运行全量自动化回归（无需预设 PYTHONPATH）
python -B -m unittest discover -s tests -v

# 2. 检查本机嘉立创 EDA Pro 半离线环境与 CLI 连通性
$env:PYTHONPATH = 'src'
py -3 -m jlc_eco_refactor.cli doctor

# 3. 从已冻结的 approval.json 生成单文件离线交互审批页（免 EDA / 免联网）
py -3 -B -m jlc_eco_refactor.cli workbench `
  --approval-file benchmarks/v0.13_release/approval.json `
  --project examples/case9_revb_4layer_stm32_dual_bus_node `
  --out ECO-Studio-RevB.html

# 4. 构建嘉立创 EDA Pro 本地离线盘点扩展 (.eext)
py -3 -B scripts/build_studio_extension.py --scan --out ECO-Studio-Scan.eext
```

- **单板 `.epcb2` 快速盘点/查价**：直接把 `.epcb2` 文件拖到 [scripts/CunJin.cmd](./scripts/CunJin.cmd) 即可免 EDA 只读查库存与价格，识别缺编号/冲突项，并支持一键升级绑定所属 `.eprj3` 工程。
- **可选 PDF 手册解析与商城 MCP**：默认核心依赖为空；如需更强 PDF 解析可 `pip install ".[pdf]"`；如需接入立创商城官方 MCP 数量档查询可运行 `scripts/CunJinMarket.cmd`（终端隐藏输入 Key，不落盘）。

---

## 六、10 / 10 全球模型厂商实测榜（`v0.4` 真云端归档）

全部 10 家立项申报厂商在同一 `v0.4` 基线与 `Case 6` 双页四层板上完成 **真云端 API 推理 + 实际写入回读 + `ERC / PCB DRC / 飞线 0→0`** 闭环（[完整 10/10 矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) · [离线看板](./benchmarks/dashboard.html) · [v0.1.0 历史归档](./benchmarks/COMPATIBILITY_MATRIX.md)）：

| 排名(速度) | 厂商 | 网关实回模型 | 耗时 | Token | 参考成本 | 闭环结果 (`C1/C5` 省 ¥40 + 护栏 `C3/C4/R1`) | 证据 |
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

另有 **v0.16 无 C 编号提示真云端自主选型实证**（`DeepSeek deepseek-v4.1-flash`，耗时 88.0 s，20,132 Token，实付参考费用 **¥0.127**）：不给任何目标 C 编号，模型准确推理 `U2`（1.8 V 固定 LDO）与 `U9`（单位增益运放缓冲），提出国产型号家族并拒绝编造假 C 编号，完整审计见 [v0.16_unhinted_ic_proposal/report.md](./benchmarks/v0.16_unhinted_ic_proposal/report.md)。

---

## 七、随包样例工程与历史实测档案

<details>
<summary>展开查看 10 个原创样例工程、立项对照表、CLI 复现命令与历史勘误（完整保留所有验收链接）</summary>

### 1. 立项承诺与实测交付对照表

| 立项目标项 | 实现模块与核验证据 | 验收案例 | 状态 |
| :--- | :--- | :--- | :---: |
| **1. 电路拓扑电气边界推理** | [`eprj3_parser.py`](./src/jlc_eco_refactor/eprj3_parser.py) + [`llm_router.py`](./src/jlc_eco_refactor/llm_router.py)：融合 `.esch2` 导线坐标连通图与网表推理电源轨电压与器件角色 | `examples/case1_multirail_costdown` | 已实测 |
| **2. 嘉立创 SMT 基础库降本** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) + [`cli_bridge.py`](./src/jlc_eco_refactor/cli_bridge.py)：电容 $\ge \max(1.8 \times V_{\text{rail}}, V_{\text{rail}}+3\text{V})$ 降额与分压电阻 $\le 1\%$ 精度门禁 | [Case 1 实测报告](./benchmarks/report_case1.md) | 已实测 |
| **3. 芯片国产平替与分压联动** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) (`solve_feedback_divider`) + [`refactor_agent.py`](./src/jlc_eco_refactor/refactor_agent.py)：自动求解 E24/E96 分压电阻对并同事务写入 | [Case 7 全布通实测](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) · [Case 2 历史样例](./benchmarks/report_openai_case2.md) | 已实测 |
| **4. 异常拦截与无头 DRC 闭环** | 同盘 `ProjectSnapshot` SHA-256 原子备份回滚 + `PACKAGE_INCOMPATIBLE` / `DERATING_UNAVAILABLE` + `format validate` + 无头 `ERC / PCB DRC` 零恶化 | [Case 3 实测报告](./benchmarks/report_case3.md) | 已实测 |
| **5. CLI + Agent Skill + 多模型** | `jlc-eco` CLI、[`skills/jlc-eco-refactor/SKILL.md`](./skills/jlc-eco-refactor/SKILL.md)、BYOK 10 厂商自配与 [`scripts/run_benchmark.py`](./scripts/run_benchmark.py) | [v0.4 10/10 矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) · [v0.16 无提示实证](./benchmarks/v0.16_unhinted_ic_proposal/report.md) | 已实测 |

### 2. 仓库内 10 个可运行 `.eprj3` 样例工程（[`examples/`](./examples)）

1. **Case 1** (`case1_multirail_costdown`)：24 V / 5 V / 3.3 V 多电压轨阻容基础库降本（[报告](./benchmarks/report_case1.md)）。
2. **Case 2** (`case2_dcdc_chip_swap`)：DCDC 跨 $V_{\text{ref}}$ 平替与分压联动（[v0.5 审批实测](./benchmarks/report_v0.5_approval_flow.md)）。
   - *历史勘误*：按立创 C89358 的 [WJ202107 规格书](https://atta.szlcsc.com/upload/public/pdf/source/20221209/5C81DA9662873D3A116170FFBF63E49D.pdf) 第 2 页，MT2492 的 EN（4 脚）绝对最大额定值为 17 V、FB（3 脚）为 6 V；现行 `PIN_ABS_MAX_EXCEEDED` 反例使用 EN 18 V。
3. **Case 3** (`case3_guardrail_intercept`)：异封装 (`PACKAGE_INCOMPATIBLE`) 与 24 V 高压降额不足 (`DERATING_UNAVAILABLE`) 双重拦截（[报告](./benchmarks/report_case3.md)）。
4. **Case 4** (`case4_industrial_power_mcu`)：20 件工业保护 + 两级稳压 + ATtiny202，无数字电压网名推理（[报告](./benchmarks/report_openai_case4.md) · [MP1584 手册](https://www.monolithicpower.com/en/documentview/productdocument/index/version/2/document_type/Datasheet/lang/en/sku/MP1584EN-LF-Z/document_id/204/) · [TPS26600 手册](https://www.ti.com/lit/ds/symlink/tps2660.pdf)）。
5. **Case 5** (`case5_routed_drc0_board`)：布通双层板 0→0 DRC 回读与 C0G 介质保护（[报告](./benchmarks/report_openai_case5_routed.md) · [HTML](./benchmarks/demo_report_case5.html)）。
6. **Case 6** (`case6_4layer_multisheet_board`)：双页四层板、C0G/钽电容/±0.05% 精密电阻保护与 10/10 云端横评基准（[HTML](./benchmarks/demo_report_case6_4layer.html) · [v0.6 验收](./benchmarks/report_v0.6_bom_and_precision_approval.md) · [v0.2 报告](./benchmarks/report_openai_case6_4layer.md) · [审批预览](./benchmarks/demo_plan_case6_v0.6.html) · [Case 6 CSV](./benchmarks/demo_bom_diff_case6.csv) · [Case 2 CSV](./benchmarks/demo_bom_diff_case2.csv)）。
7. **Case 7** (`case7_routed_dcdc_chip_swap`)：双层全布通跨 $V_{\text{ref}}$ 平替与焊盘接触回读（[报告](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) · [审批预览](./benchmarks/demo_plan_case7.html) · [执行报告](./benchmarks/demo_report_case7_chip_swap.html) · [CSV](./benchmarks/demo_bom_diff_case7.csv)）。
8. **Case 8** (`case8_4layer_industrial_rs485_node`)：30 件双页四层 RS485 节点联合 ECO 与故障回滚（[报告](./benchmarks/report_v0.11_case8_4layer_rs485_full_eco.md) · [审批预览](./benchmarks/demo_plan_case8.html) · [执行报告](./benchmarks/demo_report_case8.html) · [CSV](./benchmarks/demo_bom_diff_case8.csv)）。
9. **Case 9** (`case9_4layer_stm32_dual_bus_node`)：70 件三页四层 STM32 双总线节点（[报告](./benchmarks/report_v0.12_case9_stm32_4layer_full_eco.md) · [审批预览](./benchmarks/demo_plan_case9.html) · [执行报告](./benchmarks/demo_report_case9.html) · [CSV](./benchmarks/demo_bom_diff_case9.csv)）。
10. **Case 9 Rev.B** (`case9_revb_4layer_stm32_dual_bus_node`)：72 件完整演示与封板基准（[封板验收](./benchmarks/report_v0.13_release.md) · [审批预览](./benchmarks/v0.13_release/preview.html) · [执行报告](./benchmarks/v0.13_release/report.html) · [采购 CSV](./benchmarks/v0.13_release/bom_diff.csv)）。

### 3. 第三方六层板与专项报告索引

- 官方 6 层 `pix-esp32-p4`（134 件）：[v0.7 实板与四路电源审查](./benchmarks/report_v0.7_pix_esp32_p4_6layer.md) · [审批预览](./benchmarks/demo_plan_pix_esp32_p4.html) · [执行报告](./benchmarks/demo_report_pix_esp32_p4.html) · [CSV](./benchmarks/demo_bom_diff_pix_esp32_p4.csv) · [v0.8 敏感电容与 SKU 审批](./benchmarks/report_v0.8_sensitive_roles_and_sku_approval.md) · [v0.8 预览](./benchmarks/demo_plan_pix_esp32_p4_v0.8.html) · [v0.8 执行报告](./benchmarks/demo_report_pix_esp32_p4_v0.8.html) · [v0.8 CSV](./benchmarks/demo_bom_diff_pix_esp32_p4_v0.8.csv) · [v0.9 三家云端裁剪证据](./benchmarks/report_v0.9_cloud_6layer_pix.md)
- 第三方 6 层 `ESP32-S3-PIE`（63 件）：[六层实测与复现](./benchmarks/report_6layer_esp32_s3_pie.md)
- 自然语言规划与宿主直驱：[M8b Agent Ask 报告](./benchmarks/report_openai_m8b_agent_ask.md)
- 完整里程碑流水账见 [STATE.md](./STATE.md)。

### 4. CLI 精确审批、自然语言规划与评测复现命令

```powershell
# 冻结审批单 -> 离线选择 -> 副本执行 -> 离线重导报告
jlc-eco plan .jlc_backups/review_case6 --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/review_case6.approval.json --html-out .jlc_backups/review_case6.html
jlc-eco review --approval-file approval.json --select-group chip-U1 --select-sku C466768 --out selection.json
jlc-eco apply .jlc_backups/review_case6 --approval-file .jlc_backups/review_case6.approval.json --only-group basic-C5 --receipt-out .jlc_backups/review_case6.receipt.json --bom-diff-out .jlc_backups/review_case6.csv
jlc-eco export --receipt .jlc_backups/review_case6.receipt.json --html-out .jlc_backups/review_case6.reexport.html

# 自然语言规划 & 本地手册提取
jlc-eco ask .jlc_backups/board_copy "把扩展库替换为基础库，保护高频电容" --plan-file host_plan.json --report-out report.md
jlc-eco ask .jlc_backups/buck_copy "把 U1 换成 C88474，维持 3.3 V" --datasheet chip.pdf --dry-run

# Rev.B 四题离线护栏回归（零云端费用）
python -B scripts/run_benchmark.py --revb-task all --dry-run

# 自配 models.local.json 联调（不提交仓库）
py -3 -m jlc_eco_refactor.cli doctor --models-config models.local.json
py -3 scripts/run_benchmark.py --project examples/case6_4layer_multisheet_board --vendor DeepSeek --dry-run --refresh-dashboard
```

云端费用估算采用各厂商公开参考单价（固定 7.20 CNY/USD）：[OpenAI](https://developers.openai.com/api/docs/pricing?latest-pricing-expanded=true&site_locale=en) · [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) · [Google](https://ai.google.dev/gemini-api/docs/pricing?hl=en) · [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) · [Qwen](https://www.alibabacloud.com/help/en/model-studio/model-pricing) · [xAI](https://docs.x.ai/developers/pricing)。

</details>

---

## 八、开源协议

本项目基于 [MIT License](./LICENSE) 开源交付。`#嘉立创EDA AI生态热身赛`
