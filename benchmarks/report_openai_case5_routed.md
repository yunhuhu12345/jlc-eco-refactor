# Case 5 已布线 PCB 软件闭环实测

2026-12-10 在 Windows 上使用 Codex 宿主直驱（OpenAI GPT-6）和嘉立创 EDA 专业版 V4.1.126 半离线客户端。先读取已布线的 Case 5，再对 D 盘工作副本执行替换、PCB 导入、器件原位恢复、双面覆铜重建和保存。写入前后均关闭无头会话并重新打开工程回读。 [宿主审计日志](./logs/20261210_103448_OpenAI_gpt-6.json)

## 验收结果

| 检查项 | 重构前 | 重构后 |
| :--- | ---: | ---: |
| PCB1.epcb2 格式 Error（Warning） | 0（4） | 0（4） |
| P1.esch2 格式 Error（Warning） | 0（1） | 0（1） |
| 原理图 ERC Error | 0 | 0 |
| PCB DRC 全部 violations | 0 | 0 |
| PCB 全部飞线 | 0 | 0 |
| 顶层铜线段 / GND 通孔 | 32 / 2 | 32 / 2 |
| 顶层 / 底层 GND 填充子区域 | 24 / 5 | 24 / 5 |

`format validate --lenient true` 共检查 2 个源文件。PCB DRC 取自 `pcb_Drc.checkDetailed().violations`，飞线取自 `pcb_Document.getRatlines()`。生成时，飞线接口曾读到未布线阶段的 16 条飞线。重构时 `rebuildAllCopperRegions()` 返回 2 个覆铜区域，关闭并重开后仍能读到两层的实际填充。

32 段走线的端点、网络、层和线宽全部一致，其中 GND 15 段、VOUT_3V3 8 段、MON 5 段、VIN_5V 4 段。两枚 GND 过孔的位置、孔径和外径一致。逐焊盘比较 20 个焊盘的网络、层及接触到的走线和过孔，20 个均一致。独立折叠两份 `PCB1.epcb2` 的 V3 日志，复核保存后的铜线记录、过孔和器件坐标。

## PCB 器件位置

| 位号 | 重构前与重构后 (X, Y, rotation, layerId) | PCB Unique ID |
| :--- | :--- | :--- |
| C1 | (560, 660, 0°, 1) | gge3 |
| C2 | (812, 615, 0°, 1) | gge4 |
| C3 | (910, 250, 0°, 1) | gge5 |
| C4 | (875, 530, 180°, 1) | gge6 |
| J1 | (350, 200, 0°, 1) | gge1 |
| R1 | (755, 350, 0°, 1) | gge7 → gge9 |
| R2 | (900, 350, 0°, 1) | gge8 → gge10 |
| U1 | (555, 530, 0°, 1) | gge2 |

坐标单位为 mil。R1 和 R2 在导入后均实际触发原位恢复。另在独立副本上单独调用 `sch_SourcePrimitiveComponent.replace`，确认 R1 从 `C2073738` 换到 `C25804` 会以 `REPLACE_REJECTED` 拒绝，原因为符号外框高度 10 与 8 的偏差超过 5%。完整事务走符号重建与引脚网络重绑路径，恢复 PCB 坐标后重新铺铜，R1 的两个焊盘均保持原铜线连接。

## 供电拓扑与写入结果

J1 提供 5 V 输入、地、3.3 V 输出与 MON。AMS1117-3.3 的 2 脚和散热焊盘 4 同接 3.3 V。R1/R2 分压给出 MON 标称电压 3.3 × 4.7 / (10 + 4.7) ≈ 1.055 V，C3 对 MON 滤波。C4 保留 22 µF 钽电容，用于 LDO 输出储能与稳定性。

| 位号 | 原料 → 实际回读 | 结果 |
| :--- | :--- | :--- |
| C1 | C466768 → C14663 | 100 nF / 50 V / 0603 基础库 |
| C2 | C3015156 → C15849 | 1 µF / 50 V / 0603 基础库 |
| R1 | C2073738 → C25804 | 10 kΩ / 0603 基础库，非精密 MON 分压上臂由 ±0.05% 换为 ±1% |
| R2 | C2904521 → C23162 | 4.7 kΩ / 0603 基础库，MON 分压下臂 |
| C3 | C22399613 → C22399613 | `DIELECTRIC_DOWNGRADE_BLOCKED` 拦截同封装 150 pF / 50 V 的 `C1594` X7R ±10%，保留 C0G ±5% |

重新打开工程后，原理图 8 个位号的料号及全部 20 个引脚网络均已回读。4 种扩展库料转为基础库，按每种 ¥20 估算换料费减少 ¥80。另通过运行中客户端的 `eda.lib_Device.getByLcscIds(['C13585'])` 核实其为 10 µF / 50 V / 1206 X5R 基础库物料。

## 复现

在 D 盘仓库根目录运行以下命令。将下方宿主决策保存为 `.jlc_backups/case5.decision.json`。`PYTHONIOENCODING=gbk:strict` 用于复现 GBK 管道条件，本次 `refactor` 正常输出 `¥`、`→`、`±` 并以 0 退出。

```powershell
Copy-Item -LiteralPath 'examples/case5_routed_drc0_board' -Destination '.jlc_backups/host_run_case5_routed' -Recurse
$env:PYTHONPATH = 'src'
python -m jlc_eco_refactor.cli inspect .jlc_backups/host_run_case5_routed --out .jlc_backups/case5.digest.json
$env:PYTHONIOENCODING = 'gbk:strict'
python -m jlc_eco_refactor.cli refactor .jlc_backups/host_run_case5_routed --decision-file .jlc_backups/case5.decision.json --json-out .jlc_backups/case5.result.json
```

```json
{
  "host": "Codex",
  "vendor": "OpenAI",
  "model": "gpt-6",
  "rail_voltages": {"VIN_5V": 5, "VOUT_3V3": 3.3, "GND": 0, "MON": 1.0551020408163265},
  "component_roles": {
    "J1": {"role": "power_and_monitor_connector", "max_voltage_v": 5},
    "U1": {"role": "fixed_output_ldo", "max_voltage_v": 5},
    "C1": {"role": "decoupling", "max_voltage_v": 5},
    "C2": {"role": "decoupling", "max_voltage_v": 3.3},
    "C3": {"role": "signal_filter", "max_voltage_v": 1.06},
    "C4": {"role": "ldo_output_stability", "max_voltage_v": 3.3},
    "R1": {"role": "monitor_divider", "max_voltage_v": 3.3},
    "R2": {"role": "monitor_divider", "max_voltage_v": 1.06}
  },
  "feedback_dividers": []
}
```

本次验收覆盖 EDA 软件连接、规则与落盘检查。测试套件 20 项通过，其中一项单独验证 PCB DRC 仍为 0、飞线从 0 增至 1 时会回滚。
