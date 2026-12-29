# 寸金 · PCB 降本助手 (`jlc-eco-refactor`)

**参赛话题**：`#嘉立创EDA AI生态热身赛` ｜ **参赛赛道**：`AI Agent 赛道`

**5 颗电容用了同一个扩展料号，只换 4 颗，为什么还要付换料费？** 只要板上还有 1 颗需要这盘料，贴片时就可能仍要上料。最后 1 颗也换成板上已有的基础料，这个例子才按演示费率少算 ¥20。

寸金是面向硬件新手和中小批量打样的嘉立创 SMT 降本 AI Agent。它读取嘉立创 EDA 专业版工程，按整板料号核算换料费和物料差额。点器件可查看引脚接到哪里、哪些替换有风险。完整工作台在人工审批后只写独立副本，保存重开后核对器件、焊盘网络和设计检查结果。

---

## 一、先试只读演示（无需启动 EDA 或填写密钥）

环境仅需 Windows + **Python 3.10+**（核心包 `dependencies = []`，无需 `pip install` 第三方库）。解压仓库后，直接双击根目录的 [CunJin-Demo.cmd](./CunJin-Demo.cmd)（或运行 `python -B scripts/cunjin.py --demo`），保持终端窗口打开。如果浏览器未自动弹出，复制终端中的本机回环地址打开（仅限本机访问，2 小时有效）。

1. **查采购成本**。点「查看采购清单」，在「采购决策」里选「成本从高到低」。Case 9 Rev.B 的 40/40 组原料号都有演示参考价。按 1 块板试算，`C466768 → C14663` 让元件估算从 ¥31.72 降至 ¥31.59。切换「嘉立创 SMT」和「手焊散料」，换料费差额分别为 −¥20 和 ¥0。快照不代表实时库存、贴片仓或结算价。
2. **点器件提问**。随包 [Case 9 Rev.B](./examples/case9_revb_4layer_stm32_dual_bus_node) 是一块四层双总线控制板，共 72 件器件。左侧列出 7 颗可评估芯片。点 PCB 上的器件，再点「能换吗？」，或用快捷任务「@C13 为什么不能改？」查看前馈电容的接线依据。
3. **看拦截依据**。点「演练物理反证」查看 7 项本地反证。把 C13 错当成反馈上臂时，错接模型推算输出为 1.463 V，目标为 3.32 V。两者都是计算值。切到「电源兼容风险」可查看纹波与前馈零点估算。

> `--demo` 使用本地规则，不含下文的 `/review` 实际审批和写板流程。演示模式不连接 EDA、不写工程、不读取已有 `models.local.json`、不调用付费云端模型（云端费用 ¥0）。模型配置弹窗在演示中仅存内存，关闭终端即清除。

---

## 二、真机完整写板闭环（`scripts/CunJin.cmd`）

1. 启动嘉立创 EDA 专业版（实测 `v4.1.128`，含官方 CLI），在「设置 → 系统设置 → 文件存储」切为 **半离线模式**，打开已保存的 `.eprj3` 工程。双击 [scripts/CunJin.cmd](./scripts/CunJin.cmd)（多窗口或无头模式可直接将 `.eprj3` 工程目录或单板 `.epcb2` 拖到启动器上）。
2. 默认使用 **免费本地规则引擎**；如需接入大模型，点顶部「配置模型 API」可自配 10 家主流厂商或自定义中转站（Windows 本机保存采用账户 DPAPI 加密，每次云端请求前强制二次确认计费）。
3. 在对话内嵌的供电确认卡核对电源轨上界（已按网名 +5% 预填参考值，未知轨标橙提示），查看实时步骤时间轴后进入 `/review` 审批页。
4. 在 `/review` 审批页查看正反面走线与过孔，按板数试算。查价前，SMT 模式只估换料费。查价后核对已覆盖件数，原件缺价时可在行内查商城、补原价，同料号一起重算。物料多花的金额超过省下的换料费时，页面会标红，是否继续由你确认。
5. 人工逐项确认敏感件与大料后点击「执行到新副本」。写入并重开核验通过后，结果页直接提供 **副本目录一键复制**、**`bom_diff.csv` 下载**、**零脚本离线 `report.html`**、逐脚焊盘接触门槛表及实改地图对比。请在结果页核对原工程摘要与各项检查结果。

---

## 三、核心痛点与防幻觉闭环架构

同一规格的电容可能分别用于去耦、反馈和复位，能否替换要看实际网络。更换降压芯片时，如果参考电压从 0.8 V 变为 0.6 V，而分压比不变，按直流分压公式算出的输出会降到原来的 75%。还要检查反馈、纹波与负载要求。算成本时，新增的扩展料号和变贵的元件都要计入。

本地规则或用户自配的模型负责理解需求。程序根据电气、封装和网络证据筛选候选，再由用户审批。

```mermaid
flowchart LR
    A["原理图 .esch2 + PCB .epcb2"] --> B["拓扑连通图 & 电源轨证据"]
    B --> C["本地规则引擎 / 自配 10 厂商云端 LLM"]
    C --> D["确定性物理护栏\n降额 / 跨Vref分压 / 逐脚核验 / 3D尺寸"]
    D --> E["/review 人工审批页\n双面预览 / 参考单价与倒亏提醒 / 敏感件逐项确认"]
    E --> F["隔离副本同步写入\n原理图 + PCB 原位旋转补偿"]
    F --> G["保存关闭重开回读\n全板器件 / 焊盘网络 / 接触余量 / ERC & DRC"]
    G -->|核验失败| H["尝试回滚副本 · 核对恢复结果"]
    G -->|核验通过| I["输出副本 + receipt.json + 零脚本 report.html + bom_diff.csv"]
```

---

## 四、能力与实测证据一览表

| 能力模块 | 实测证据与覆盖范围 | 明确能力边界 |
| :--- | :--- | :--- |
| **阻容基础库降本与碎片归并** | 真实 EDA 写板实测（[Rev.B 执行报告](./benchmarks/v0.13_release/report.html)）；支持嘉立创 SMT / 手焊散料双口径、同板已有基础库归并、常见封装别名归一化（`R0603`、`0603(1608)` 等） | SMT 换料费按整板扩展料号净变化估算，以实际下单为准；前馈/补偿/晶振/复位电容、精密电阻、极性电容、反馈分压电阻均自动保护或强制复核。 |
| **Buck 分压联动（14 款已建档）** | 真实 EDA 写板实测（[Case 7](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) 与 Rev.B 同组替换 `U1 + R1 + R2`）；[本地知识库](./src/jlc_eco_refactor/electrical_solver.py) 含 SOT-23-5、SOT-23-6 与 SOIC-8 共 5 种引脚排列（`MT2492 / MSEUP3458 / MP2359 / JW5026 / TPMP1470 / TPS563201 / MSTPS563201 / AP63201 / TLV62569 / SY8089 / SY8088 / MT3410L / MT3410LB / MP1584`） | 分压输出为名义直流计算结果，附带 3D 封装尺寸对比（`ΔL/ΔW/ΔH`）；未建档 Buck 保护反馈分压与前馈电容不乱动；启动、纹波、瞬态与温升须实物台架验证。 |
| **[Pin-to-Pin 候选核验](./src/jlc_eco_refactor/pin_to_pin_swap.py)与专用 IC 保护** | 覆盖数字隔离器、RS485、CAN、运放/比较器、固定 LDO、**高侧/负载开关**（含使能高/低有效电平校验，如 `SY6280 ↔ MT9700 / TPS2553 / TPS22919`）、独立 ADC/DAC/传感器/Flash；[Rev.B 实测记录](./STATE.md) 记录了 `U2` 固定 LDO 副本写入、5 组写前拦截和 1 组写后回滚；含[无 C 编号提示 DeepSeek 自主选型实证](./benchmarks/v0.16_unhinted_ic_proposal/report.md)（历史单次费用约 ¥0.13，回答给出型号家族，未给出目标 C 编号） | **已识别的 MCU、USB 转串口（CH340/CP2102/FT232）与专用协议/PMIC（TUSB320/LM66200/CH224K 等）禁止自动换料**；独立 ADC/Flash 须另核对寄存器与固件驱动。 |
| **参考价与六层板只读盘点** | 12 份工程离线读取，包括 10 个随包工程和 2 个六层工程。`pix-esp32-p4` 有 134 件器件，54 件在顶面、80 件在底面。12 个 IC 位号对应 11 种料号，U107 和 U108 共用一种。`ESP32-S3-PIE` 有 63 件器件、4 个 IC 位号。历史记录见 [Pix](./benchmarks/report_v0.7_pix_esp32_p4_6layer.md) 和 [PIE](./benchmarks/report_6layer_esp32_s3_pie.md)。 | 识别出位号后仍要核对器件角色。Pix 上 8 个 IC 位号可评估，4 个受保护。公开参考价不含 SMT 专属仓实时库存，缺价或限流时请人工核对。 |
| **BYOK 10 厂商自配与安全审计** | 离线及模拟测试覆盖 10 家厂商预设、自定义中转站、Windows DPAPI 加密与逐次计费确认；另有 [v0.4 10/10 全云端真测矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) 与 [题 A 安全横评](./benchmarks/REPORT_TASKA_SAFETY_10OF10.md) | 自配密钥默认仅存内存；历史云端归档明确标注对应版本，不冒充当前版本全量重跑。 |
| **隔离写板回读与回滚实测** | [Rev.B 历史回执](./benchmarks/v0.13_release/receipt.json) 对应另一次 11 件改动。重开后 72/72 件等价、261 个焊盘网络一致，ERC 错误、PCB DRC 违规和飞线均为 0→0。[封板验收](./benchmarks/report_v0.13_release.md) 另有回滚注入记录。 | 6 组大料反例中，3 组错脚、2 组线端余量不足写前拦截，`U7` 保存后新增 1 项间距违规并自动回滚。 |

> **工程边界**　静态库数据与拓扑核验通过，具备 Pin-to-Pin 候选资格。投产前需按手册与实物复核。请结合器件核对固件、输入压差、通信速率、隔离耐压、温升和环路稳定性。

---

## 五、目标验收表（立项承诺与实测交付对照）

| 立项目标项 | 实现模块与核验证据 | 验收案例 | 状态 |
| :--- | :--- | :--- | :---: |
| **1. 电路拓扑电气边界推理** | [`eprj3_parser.py`](./src/jlc_eco_refactor/eprj3_parser.py) + [`llm_router.py`](./src/jlc_eco_refactor/llm_router.py)：融合 `.esch2` 导线坐标连通图与网表推理电源轨电压与器件角色 | `examples/case1_multirail_costdown` | 已实测 |
| **2. 嘉立创 SMT 基础库降本** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) + [`cli_bridge.py`](./src/jlc_eco_refactor/cli_bridge.py)：电容 $\ge \max(1.8 \times V_{\text{rail}}, V_{\text{rail}}+3\text{V})$ 降额与分压电阻 $\le 1\%$ 精度门禁 | [Case 1 实测报告](./benchmarks/report_case1.md) | 已实测 |
| **3. 芯片国产平替与分压联动** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) (`solve_feedback_divider`) + [`refactor_agent.py`](./src/jlc_eco_refactor/refactor_agent.py)：自动求解 E24/E96 分压电阻对并同事务写入 | [Case 7 全布通实测](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) · [Case 2 历史样例](./benchmarks/report_openai_case2.md) | 已实测 |
| **4. 异常拦截与无头 DRC 闭环** | 同盘 `ProjectSnapshot` SHA-256 原子备份回滚 + `PACKAGE_INCOMPATIBLE` / `DERATING_UNAVAILABLE` + `format validate` + 无头 `ERC / PCB DRC` 零恶化 | [Case 3 实测报告](./benchmarks/report_case3.md) | 已实测 |
| **5. CLI + Agent Skill + 多模型** | `jlc-eco` CLI、[`skills/jlc-eco-refactor/SKILL.md`](./skills/jlc-eco-refactor/SKILL.md)、BYOK 10 厂商自配与 [`scripts/run_benchmark.py`](./scripts/run_benchmark.py) | [v0.4 10/10 矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) · [v0.16 无提示实证](./benchmarks/v0.16_unhinted_ic_proposal/report.md) | 已实测 |

---

## 六、安装与 3 个可直接运行的测试案例（免 EDA / 免密钥）

**安装步骤**（Windows + **Python 3.10+**，核心包 `dependencies = []`，无需安装第三方依赖）：

```powershell
git clone https://github.com/yunhuhu12345/jlc-eco-refactor.git
cd jlc-eco-refactor
$env:PYTHONPATH = 'src'
```

*(也可执行 `pip install -e .` 注册 `jlc-eco` 命令；以下案例均直接从源码运行，不依赖嘉立创 EDA 或云端 API Key，不会修改 `examples/` 或产生任何费用。)*

| 案例 | 运行命令 | 预期结果 |
| :--- | :--- | :--- |
| **案例 1：Rev.B 只读演示工作台**（72 件四层板 + C13 拦截反证） | 双击 [`CunJin-Demo.cmd`](./CunJin-Demo.cmd) 或运行 `python -B scripts/cunjin.py --demo` | 浏览器打开工作台：显示 72 件器件、40/40 演示参考价；切换 SMT / 手焊分别为 −¥20 / ¥0 换料费差额；点「@C13 为什么不能改？」展示 3.32 V 目标与 1.463 V 错接推算反证 |
| **案例 2：Rev.B 审批单离线选型核验**（含跨 Vref 门禁） | `python -B -m jlc_eco_refactor.cli review --approval-file benchmarks/v0.13_release/approval.json --select-group chip-U1 --select-sku C466768 --out revb-selection.json` | 退出码 `0`；终端输出 `已选 8 件`、`扩展 SKU 消除 3 / 新增 1 / 净减 2`、`预计净省 ¥40.00` 及 `U1` 逐脚/输出/纹波/前馈检查行（含 `REVIEW_REQUIRED` 人工复核提示），并生成 `revb-selection.json` |
| **案例 3：离线交互审批页 & 历史回执报告导出** | `python -B -m jlc_eco_refactor.cli workbench --approval-file benchmarks/v0.13_release/approval.json --project examples/case9_revb_4layer_stm32_dual_bus_node --out ECO-Studio-RevB.html`<br>`python -B -m jlc_eco_refactor.cli export --receipt benchmarks/v0.13_release/receipt.json --html-out revb-history.html` | 均以退出码 `0` 完成，生成单文件 `ECO-Studio-RevB.html`（离线交互审批页）与 `revb-history.html`（零脚本历史回执报告，对应另一次 11 件选择：72/72 等价、261 焊盘网络、ERC/DRC/飞线 0→0） |

**全量回归测试与工具速查**：

仓库另提供标准 Agent Skill 声明（[skills/jlc-eco-refactor/SKILL.md](./skills/jlc-eco-refactor/SKILL.md)）、零依赖 `jlc-eco` CLI 及单板只读扩展原型：

```powershell
# 1. 运行全量自动化回归（无需预设 PYTHONPATH；含 10 个 Node .cjs 脚本需本机已装 Node）
python -B -m unittest discover -s tests -v

# 2. 检查本机嘉立创 EDA Pro 半离线环境与 CLI 连通性
py -3 -m jlc_eco_refactor.cli doctor

# 3. 构建嘉立创 EDA Pro 本地离线盘点扩展 (.eext)
py -3 -B scripts/build_studio_extension.py --scan --out ECO-Studio-Scan.eext
```

- **单板 `.epcb2` 快速盘点/查价**：直接把 `.epcb2` 文件拖到 [scripts/CunJin.cmd](./scripts/CunJin.cmd) 即可免 EDA 只读查库存与价格，识别缺编号/冲突项，并支持一键升级绑定所属 `.eprj3` 工程。
- **可选 PDF 手册解析与商城 MCP**：默认核心依赖为空；如需更强 PDF 解析可 `pip install ".[pdf]"`；如需接入立创商城官方 MCP 数量档查询可运行 `scripts/CunJinMarket.cmd`（终端隐藏输入 Key，不落盘）。

---

## 七、10 / 10 全球模型厂商实测榜（`v0.4` 真云端归档）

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

另有 **无 C 编号提示的云端选型实验**（`v0.16` 为历史实验目录名，当前软件版本见 [pyproject.toml](./pyproject.toml)）。该次实验使用 `DeepSeek deepseek-v4.1-flash`，耗时 88.0 s，20,132 Token，参考费用 **¥0.127**。在没有提供目标 C 编号的情况下，模型分析了 `U2`（1.8 V 固定 LDO）与 `U9`（单位增益运放缓冲），提出国产型号家族，未给出目标 C 编号，完整审计见 [v0.16_unhinted_ic_proposal/report.md](./benchmarks/v0.16_unhinted_ic_proposal/report.md)。

---

## 八、随包样例工程与历史实测档案

<details>
<summary>展开查看 10 个原创样例工程、历史报告索引与 EDA 进阶复现命令（完整保留所有验收链接）</summary>

### 1. 仓库内 10 个可运行 `.eprj3` 样例工程（[`examples/`](./examples)）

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

### 2. 第三方六层板与专项报告索引

- 官方 6 层 `pix-esp32-p4`（134 件）：[v0.7 实板与四路电源审查](./benchmarks/report_v0.7_pix_esp32_p4_6layer.md) · [审批预览](./benchmarks/demo_plan_pix_esp32_p4.html) · [执行报告](./benchmarks/demo_report_pix_esp32_p4.html) · [CSV](./benchmarks/demo_bom_diff_pix_esp32_p4.csv) · [v0.8 敏感电容与 SKU 审批](./benchmarks/report_v0.8_sensitive_roles_and_sku_approval.md) · [v0.8 预览](./benchmarks/demo_plan_pix_esp32_p4_v0.8.html) · [v0.8 执行报告](./benchmarks/demo_report_pix_esp32_p4_v0.8.html) · [v0.8 CSV](./benchmarks/demo_bom_diff_pix_esp32_p4_v0.8.csv) · [v0.9 三家云端裁剪证据](./benchmarks/report_v0.9_cloud_6layer_pix.md)
- 第三方 6 层 `ESP32-S3-PIE`（63 件）：[六层实测与复现](./benchmarks/report_6layer_esp32_s3_pie.md)
- 自然语言规划与宿主直驱：[M8b Agent Ask 报告](./benchmarks/report_openai_m8b_agent_ask.md)
- 完整里程碑流水账见 [STATE.md](./STATE.md)。

### 3. EDA 进阶复现与评测命令

```powershell
# 在仓库根目录回放 Rev.B 归档。两条命令分别读取审批单和历史回执。
$env:PYTHONPATH = 'src'
python -B -m jlc_eco_refactor.cli review --approval-file benchmarks/v0.13_release/approval.json --select-group chip-U1 --select-sku C466768 --out revb-selection.json
python -B -m jlc_eco_refactor.cli export --receipt benchmarks/v0.13_release/receipt.json --html-out revb-history.html
```

第一条选中 8 件，扩展料号净减 2 种，按演示费率预计省换料费 ¥40。第二条重导的是已写入 11 件的历史回执，扩展料号净减 3 种，预计省换料费 ¥60。两项均未计物料单价差额，不能相加。以上命令只在当前目录生成文件。

**以下为有 EDA 环境的独立示例。** 在已安装 CLI 的环境中，将路径换成自己的隔离副本。`apply` 会写入传入的工程，执行前请核对审批单、目标路径和选组。下面的 Case 6 示例与上面的 Rev.B 归档相互独立。

```powershell
# Case 6 的冻结与执行使用同一份审批单。先打开 HTML 审阅，再单独运行 apply。
jlc-eco plan .jlc_backups/review_case6 --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/review_case6.approval.json --html-out .jlc_backups/review_case6.html
jlc-eco apply .jlc_backups/review_case6 --approval-file .jlc_backups/review_case6.approval.json --only-group basic-C5 --receipt-out .jlc_backups/review_case6.receipt.json --bom-diff-out .jlc_backups/review_case6.csv

# 自然语言规划与本地手册示例。请先核对副本和模型配置，云端模式可能计费。
jlc-eco ask .jlc_backups/board_copy "把扩展库替换为基础库，保护高频电容" --plan-file host_plan.json --report-out report.md --dry-run
jlc-eco ask .jlc_backups/buck_copy "把 U1 换成 C88474，维持 3.3 V" --datasheet chip.pdf --dry-run

# Rev.B 四题使用离线模型回放，仍需 EDA 半离线环境
python -B scripts/run_benchmark.py --revb-task all --dry-run
```

[自然语言规划与手册提取](./benchmarks/report_openai_m8b_agent_ask.md)和[云端评测脚本](./scripts/run_benchmark.py)另有使用条件。普通云端评测的 `--dry-run` 只跳过工程写入，仍会发出模型请求，可能产生费用。`--refresh-dashboard` 会更新历史看板。仅体验时请用 `CunJin-Demo.cmd`。

历史费用按当时采用的参考价估算，汇率固定为 7.20 CNY/USD。相关定价页包括[OpenAI](https://developers.openai.com/api/docs/pricing?latest-pricing-expanded=true&site_locale=en) · [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) · [Google](https://ai.google.dev/gemini-api/docs/pricing?hl=en) · [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) · [Qwen](https://www.alibabacloud.com/help/en/model-studio/model-pricing) · [xAI](https://docs.x.ai/developers/pricing)。

</details>

---

## 九、开源协议

本项目采用 [MIT License](./LICENSE)。`#嘉立创EDA AI生态热身赛`
