# 拓扑感知基础库降本与芯片平替智能体 (`jlc-eco-refactor`)

**参赛话题**：`#嘉立创EDA AI生态热身赛` ｜ **参赛赛道**：`AI Agent 赛道`

面向 **嘉立创 EDA 专业版（`v4.1.126+` 半离线模式）** 与新一代目录化 **`.eprj3`** 工程的**电路拓扑感知 SMT 基础库安全降本与芯片国产平替联动重构 Agent**。

---

## 一、 解决的核心痛点与差异化创新

在实际硬件打样贴片（嘉立创 SMT）与改版（ECO）中，工程师常因误选大量“扩展库”器件产生高额换料费（¥20/种），或遇进口芯片缺货涨价需替换国产型号。现有原生“器件标准化”与“BOM 字面同参数匹配”存在两大工程盲区：

1. **未标耐压器件的拓扑盲区**：当原理图电容/电阻仅标注 `100nF` / `10k` 而未显式标注耐压或精度时，传统字面工具无法识别其挂在 `24V` 高压输入轨还是 `3.3V` 逻辑轨，盲目替换极易引发高压轨电容耐压不足炸板或分压精度失真。
2. **芯片跨基准电压（$V_{\text{ref}}$）平替的外围联动盲区**：将进口 DCDC 稳压芯片（如 $V_{\text{ref}}=0.8\text{V}$）平替为国产同封装芯片（如 $V_{\text{ref}}=0.6\text{V}$）时，若不联动重算并批量替换外围反馈分压电阻，输出电压将严重偏离设计值。

**本项目架构亮点**：采用 **“大模型轻量级拓扑语义推理 + Python 确定性电气公式求解引擎 + 嘉立创 Source API 原位无损写入与无头 DRC 双重门禁”** 闭环架构，既支持 10+ 全球主流大模型（含低成本国产模型）稳定运行，又从根源上杜绝大模型心算失误或写坏 `.eprj3` 工程。

---

## 二、 立项目标验收对照表（供评审逐项核验）

| 立项目标项 | 实现模块与核验证据 | 验收测试案例 | 完成状态 |
| :--- | :--- | :--- | :---: |
| **1. 电路拓扑电气边界推理** | [`eprj3_parser.py`](./src/jlc_eco_refactor/eprj3_parser.py) + [`llm_router.py`](./src/jlc_eco_refactor/llm_router.py)：融合 `.esch2` 导线坐标连通图与 Protel2/JLCEDA 网表推理各电源轨电压与器件角色，内置确定性高压锚点双保险。 | `examples/case1_multirail_costdown` | ✅ 100% |
| **2. 嘉立创 SMT 基础库安全降本替换** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) + [`cli_bridge.py`](./src/jlc_eco_refactor/cli_bridge.py)：强制执行电容 $\ge \max(1.8 \times V_{\text{rail}}, V_{\text{rail}}+3\text{V})$ 降额门禁与分压电阻 $\le 1\%$ 精度门禁，匹配 `Basic Part` 并按唯一扩展库 SKU 估算节省换料费。 | `examples/case1_multirail_costdown` ([实测报告](./benchmarks/report_case1.md)) | ✅ 100% |
| **3. 芯片国产平替与外围分压联动重构** | [`electrical_solver.py`](./src/jlc_eco_refactor/electrical_solver.py) (`solve_feedback_divider`) + [`refactor_agent.py`](./src/jlc_eco_refactor/refactor_agent.py)：自动求解最优 E24/E96 基础库分压电阻对（实测输出电压误差 `0.61% < 1.5%`），协同替换主芯片与分压网络。 | `examples/case2_dcdc_chip_swap` ([实测报告](./benchmarks/report_case2.md)) | ✅ 100% |
| **4. 异常拦截、事务快照与无头 DRC 闭环** | 同盘 `ProjectSnapshot` SHA-256 原子备份回滚 + 异封装拦截 (`PACKAGE_INCOMPATIBLE`) + 高压无合规基础库拦截 (`DERATING_UNAVAILABLE`) + `lceda-pro format validate` + 无头 `ERC / PCB DRC` 零恶化校验。 | `examples/case3_guardrail_intercept` ([实测报告](./benchmarks/report_case3.md)) | ✅ 100% |
| **5. CLI 工具 + 标准 Agent Skill + 多模型兼容** | 提供 `jlc-eco` CLI、标准 [`skills/jlc-eco-refactor/SKILL.md`](./skills/jlc-eco-refactor/SKILL.md) 封装及一键多厂商横向评测脚本 [`scripts/run_benchmark.py`](./scripts/run_benchmark.py)。 | `benchmarks/` 审计日志 | ✅ 100% |

---

## 三、 环境要求与安装步骤

### 1. 前置要求
- **嘉立创 EDA 专业版桌面客户端**：`v4.1.126` 及以上版本（确保 `lceda-pro` 已加入系统 `PATH`，**启动客户端并在右上角设置中切换为【半离线模式】**）。
- **Python**：`Python 3.10+`（核心包**零第三方强制 pip 依赖**，开箱即用，避免任何环境冲突）。

### 2. 安装与环境自检

```bash
git clone https://github.com/yunhuhu12345/jlc-eco-refactor.git
cd jlc-eco-refactor

# 可选：以可编辑模式注册 jlc-eco 命令（或直接使用 PYTHONPATH=src python -m jlc_eco_refactor.cli）
pip install -e .

# 复制环境变量模板并填入官方或兼容网关的 API Key
cp .env.example .env

# 验证嘉立创 EDA 专业版桥接与半离线模式连接状态
jlc-eco doctor
```

**预期输出**：返回 JSON `"ok": true`、`"connected": true` 且 `"mode": "HALF_OFFLINE"`。

---

## 四、 3 个可运行原创 `.eprj3` 测试案例与预期结果

仓库 [`examples/`](./examples) 目录内置 3 个 100% 原创构建的真实 `.eprj3` 硬件工程（建议测试前复制一份副本或加 `--dry-run` 预览，以便重复对比）：

### 案例 1：多电压轨（24V / 5V / 3.3V）基础库安全降本（正常场景 1）
- **工程路径**：`examples/case1_multirail_costdown`
- **运行命令**：
  ```bash
  jlc-eco refactor examples/case1_multirail_costdown --dry-run
  # 实际写入并执行无头 ERC/DRC 闭环核验（请对副本运行或直接执行）：
  jlc-eco refactor examples/case1_multirail_costdown --report-out report_case1.md
  ```
- **预期结果**：
  1. 准确推理出 `VIN_24V` (`24V` $\rightarrow$ 耐压下限 `43.2V`)、`VBUS_5V` (`5V` $\rightarrow$ 下限 `9V`)、`VCC_3V3` (`3.3V` $\rightarrow$ 下限 `6.3V`)；
  2. 将 `24V` 轨上原本仅 `25V` 额定耐压的扩展库电容 `C1 (C466768)` 安全升级替换为 **`C14663` (50V 嘉立创基础库)**，并完成 `C2`、`C3`、`R1 (10k)`、`R2 (4.7k)` 全量基础库替换；
  3. 消除 `4` 种扩展库物料（预计单次 SMT 立省换料费 **¥80.00**），`format validate` Error = `0`，原理图 ERC 与 PCB DRC **0 新增错误**。

### 案例 2：DCDC 降压芯片跨 $V_{\text{ref}}$ 国产平替与外围分压联动重算（正常场景 2）
- **工程路径**：`examples/case2_dcdc_chip_swap`（原板采用 `SOT-23-6` 降压芯片 `U1: C558426`，原 $V_{\text{ref}}=0.8\text{V}$，$12\text{V} \rightarrow 3.3\text{V}$）
- **运行命令**：
  ```bash
  # 将 U1 平替为国产西安航天民芯 MT2492 (C89358, SOT-23-6, 新基准电压 Vref=0.6V, 目标输出 3.3V)
  jlc-eco refactor examples/case2_dcdc_chip_swap --swap-chip "U1:C89358:vref=0.6,vout=3.3" --dry-run
  ```
- **预期结果**：
  1. 完成 `U1` 同封装 (`SOT-23-6`) 国产芯片平替（`C558426` $\rightarrow$ `C89358`）；
  2. 自动识别 `DCDC_FB` 反馈分压网络，通过确定性求解器将上/下分压电阻由 `33k / 10k` 联动重算替换为嘉立创 1% 基础库 **`R1 = 68kΩ (C23231)` / `R2 = 15kΩ (C22809)`**，重算后实际输出电压 **`3.32V`（理论误差仅 `0.61% < 1.5%`）**；
  3. 同步将输入输出电容转为基础库，预计单次 SMT 节省换料费 **¥80.00**，`format validate` 与无头 `ERC/DRC` **0 新增错误**。

### 案例 3：高压耐压冲突与异封装替换安全护栏拦截（异常场景 3）
- **工程路径**：`examples/case3_guardrail_intercept`（含误挂在 `24V` 轨的 `0402 22uF` 电容 `C1` + `SOT-23-6` 芯片 `U1`）
- **运行命令**：
  ```bash
  # 故意下发异封装替换请求（SOT-23-6 强行换 SOIC-8 封装的 MP1584EN C454188）
  jlc-eco refactor examples/case3_guardrail_intercept --swap-chip "U1:C454188:vref=0.8" --dry-run
  ```
- **预期结果**：
  1. **`U1` 触发 `PACKAGE_INCOMPATIBLE` 拦截**：识别 `SOT-23-6` 与 `SOIC-8` 异封装不兼容，拒绝覆盖写入以保护现有 PCB 走线，输出引脚重映射建议；
  2. **`C1` 触发 `DERATING_UNAVAILABLE` 拦截**：识别 `24V` 轨要求耐压 $\ge 43.2\text{V}$，而立创基础库不存在 `0402` 封装 `22uF >=43.2V` 电容，拒绝盲目降级并建议升级至 `0805/1206` 封装；
  3. 同板合规的 `R1 (10k)` 正常完成基础库替换（`C25804`），原 `.eprj3` 工程完好可正常打开且 DRC 零恶化。

---

## 五、 多厂商大模型兼容性批量实测与单元测试

```bash
# 1. 运行本地确定性单元测试套件
PYTHONPATH=src python -m unittest discover -s tests -v

# 2. 在 .env 配置 BENCHMARK_MODELS 与 API Key 后，一键横向实测多家大模型并生成兼容性矩阵表
python scripts/run_benchmark.py --project examples/case2_dcdc_chip_swap --swap-chip "U1:C89358:vref=0.6,vout=3.3"
```

所有单次模型实测的请求模型名、返回版本号、耗时、Token 用量与结构化推理摘要均自动归档于 `benchmarks/logs/`，汇总表格输出至 `benchmarks/COMPATIBILITY_MATRIX.md`。

---

## 六、 开源协议

本项目基于 [MIT License](./LICENSE) 开源交付。`#嘉立创EDA AI生态热身赛`
