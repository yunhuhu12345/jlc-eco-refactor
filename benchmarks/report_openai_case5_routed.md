# Case 5 已布线 PCB 软件闭环实测

2026-12-10 在 Windows 上使用 Codex 宿主直驱（OpenAI GPT-6）和嘉立创 EDA 专业版 V4.1.126 半离线客户端。对已布线工程的 D 盘副本执行替换、PCB 导入、原位恢复、双面覆铜重建和保存。写入前后均关闭无头会话并重新打开工程回读。 [45° 版宿主审计日志](./logs/20261210_110532_OpenAI_gpt-6.json)

## 45° 版 PCB1

- J1 竖排在板子左边。C1 紧邻 U1.VIN，C2 和 C4 靠近 U1 的输出散热焊盘。R1 与 R2 同行，C3 在 R1 下方同列，全部阻容长轴水平。
- 对落盘的 26 段铜线逐段和逐连接点检查，12 个转折均为 45°，其余相邻相连线段共线。电源主线宽 26 mil，MON 线宽 12 mil，局部地线宽 16 mil。对 VIN 铜线图禁用接触 C1.1 的线段后，J1.1 无法到达 U1.3，证实输入确实经过电容焊盘。
- 板框 1040 × 630 mil（约 26.42 × 16.00 mm），四角有 42 mil 的 45° 倒角。默认生效规则实测回读为铜间距至少 10 mil，铜到板边至少 20 mil。双面实心 GND 铺铜轮廓向内退 22 mil，关闭保留孤岛。
- J1.2、C1.2、U1.1、C2.2、C4.2、R2.2、C3.2 各以一条 40–76 mil 的短线连各自的过孔。7 个 GND 通孔外径 24 mil、孔径 12 mil，将正反面的 GND 铜连通。
- 8 个顶层位号统一为 0°、45 mil 字高、6 mil 笔宽。重开后逐个检查位号包围盒，全部在倒角板框内，字间至少 6 mil，到焊盘最近 8.09 mil。重构后的 C1、C2 对齐方式与 R1、R2 位号位置由 EDA 重新排布，重开后 8 个位号仍满足门槛，到焊盘最近 12.49 mil。 [嘉立创制造工艺要求](https://www.jlc.com/portal/1/serviceGuide) · [常规双面板 12/24 mil 过孔](https://m.jlc.com/portal/q1i37372.html)

## 验收结果

| 检查项 | 重构前 | 重构后 |
| :--- | ---: | ---: |
| PCB1.epcb2 格式 Error（Warning） | 0（4） | 0（4） |
| P1.esch2 格式 Error（Warning） | 0（1） | 0（1） |
| 原理图 ERC Error | 0 | 0 |
| PCB DRC 全部 violations | 0 | 0 |
| PCB 全部飞线 | 0 | 0 |
| 顶层走线段数 / 45° 转折数 | 26 / 12 | 26 / 12 |
| GND 过孔数 | 7 | 7 |
| 顶层 / 底层 GND 填充子区域 | 25 / 5 | 25 / 5 |

`format validate --lenient true` 共检查 2 个源文件。PCB DRC 取自 `pcb_Drc.checkDetailed().violations`，飞线取自 `pcb_Document.getRatlines()`，两次均为空。`rebuildAllCopperRegions()` 返回 2 个区域。独立折叠两份 `PCB1.epcb2` V3 日志，确认 26 段走线、7 个过孔、板框和铺铜边界的图元记录一致。20 个焊盘的网络和接触到的走线及过孔逐项一致。

## PCB 器件位置

| 位号 | 重构前后 (X, Y, rotation, layerId) | PCB Unique ID |
| :--- | :--- | :--- |
| C1 | (365, 499.5, 180°, 1) | gge3 |
| C2 | (759, 710, 180°, 1) | gge4 |
| C3 | (790, 215, 0°, 1) | gge5 |
| C4 | (905, 590, 180°, 1) | gge6 |
| J1 | (190, 490, 270°, 1) | gge1 |
| R1 | (790, 320, 0°, 1) | gge7 → gge9 |
| R2 | (980, 320, 0°, 1) | gge8 → gge10 |
| U1 | (580, 590, 180°, 1) | gge2 |

坐标单位为 mil，J1 的负角读数按 0–360° 表示。R1 与 R2 均触发了重建及 PCB 原位恢复。此前在独立副本测得直接替换 R1 的符号高度从 10 到 8，超过 5% 阈值并返回 `REPLACE_REJECTED`。这次完整事务重新绑定了引脚，两个电阻的全部四个焊盘均保持原走线连接。 [原始闭环审计日志](./logs/20261210_103448_OpenAI_gpt-6.json)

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

在 D 盘仓库根目录运行以下命令，或用 `python scripts/build_demo_projects.py --case case5_routed_drc0_board` 重新生成并验证样例。将下方宿主决策保存为 `.jlc_backups/case5.decision.json`。`PYTHONIOENCODING=gbk:strict` 用于复现 GBK 管道条件，GBK 回归验证中的 `refactor` 正常输出 `¥`、`→`、`±` 并以 0 退出。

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
