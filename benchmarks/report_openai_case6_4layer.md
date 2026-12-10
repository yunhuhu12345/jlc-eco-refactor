# Case 6 双页原理图与四层 PCB 闭环实测

2026-12-10，嘉立创 EDA Pro V4.1.126 半离线无头会话。Codex 宿主通过 `ask --plan-file` 提交自然语言计划，在 D 盘 `.jlc_backups/` 副本执行。12 件器件均来自立创官方系统库。 [基准工程](../examples/case6_4layer_multisheet_board) · [离线 HTML 审计](./demo_report_case6_4layer.html)

## 原理图与四层布线

- **Power** 页用 ST L78M05ABDT-TR（C58069）将标称 12 V 的 `VIN_BUS` 降至 `VCC_5V`，再由 AMS1117-3.3（C6186）生成 `SYS_3V3`。**Control** 页含 J2、10 kΩ 上拉 R1、220 Ω 最小负载 R2、1 µF 去耦 C5，以及精密 C0G ±5% 滤波 C3。`SYS_3V3` 用一对 OUT/IN NetPort 跨页，GND 用 NetFlag。原生网表确认两页共 5 个网络和 31 个焊盘端点。
- PCB 约 38.0 × 18.2 mm，铜层从顶到底为 1 / 15 / 16 / 2。Inner1 为 GND，Inner2 为 `SYS_3V3`，两层均为有网名的实心正片铜面，并移除孤岛。本版客户端的 `modifyLayer(..., {type: "PLANE"})` 返回 `false`，样例采用正片内层覆铜。
- 板框四角倒角。顶层 34 段、底层 5 段、共 18 个 45° 转折。电源线 26 mil，CTRL 12 mil，局部接地 16 mil。通孔 18 个，含 10 个 GND、6 个 3.3 V 和 2 个 5 V 换层孔，尺寸均为 12/24 mil。有效规则至少 10 mil 铜间距和 20 mil 铜到板边。

## 供电核算

样例的设计工况为稳压 12 V ±5% 输入、环境温度 ≤50 °C，J1 的 5 V 与 J2 的 3.3 V 外部负载各 ≤5 mA。U1 的 IN/OUT/GND 为 1/3/4 脚，输入上界 12.6 V 低于手册 35 V 上限。U1 的输出范围按 4.8–5.2 V 复核，给 3.3 V 的 U2 至少留出 1.401 V 压差，高于 U2 的 1.3 V 最大压差规格。U2 的 2/4 脚均为输出，3 脚是 VIN，1 脚是地。两级均为三端稳压器，无独立 EN。C4 保留 22 µF 钽电容，R2 提供约 15 mA 最小负载。 [ST L78M 手册](https://www.st.com/resource/en/datasheet/l78m.pdf) · [AMS1117 手册](https://datasheet.lcsc.com/datasheet/pdf/e6935943fc6b1bbf350a1a0f3e90dc4a.pdf?productCode=C6186)

按 U1 输出电流上取 37 mA、静态电流预留 8 mA，U1 功耗估算约 0.39 W。按 DPAK 100 °C/W 估算，50 °C 环境下结温约 89 °C。U2 按 21 mA 输出及 11 mA 地脚电流估算约 0.10 W，采用保守的 160 °C/W 估算值时，结温约 66 °C。以上为手册校核和设计估算，尚未做实物通电与温升测量。 [ST 热数据](https://www.st.com/resource/en/datasheet/l78m.pdf#page=5) · [AMS1117 热设计说明](https://datasheet.lcsc.com/datasheet/pdf/e6935943fc6b1bbf350a1a0f3e90dc4a.pdf?productCode=C6186#page=5)

## 降本与保存重开核验

| 图页 | 位号 | 原料 | 实际结果 |
| --- | --- | --- | --- |
| Power | C1 | C466768，100 nF / 25 V | C14663，100 nF / 50 V，基础库 |
| Control | C5 | C3015156，1 µF / 16 V | C15849，1 µF / 50 V，基础库 |
| Control | R1 | C2073738，10 kΩ | C25804，10 kΩ，基础库，PCB 重建后恢复原位 |
| Control | C3 | C22399613，150 pF / C0G / ±5% | 保留，X7R 候选触发 `DIELECTRIC_DOWNGRADE_BLOCKED` |

共消除 3 种扩展库物料，预计单次 SMT 节省换料费 **¥60.00**。

| 验收项 | 基准 → 换料后 |
| --- | --- |
| `format validate --lenient true` | 0 → 0 Error。6 个格式 warning 保留，PCB 4 个，两页各 1 个 |
| 两页原生 ERC | 0 → 0 Error，0 → 0 warning |
| 原生 PCB DRC | 0 → 0 |
| 原生飞线 | 0 → 0 |
| 器件 X/Y、角度与层 | 12/12 一致 |
| 原理图与 PCB 焊盘网络 | 31/31 端点一致，跨页 `SYS_3V3` 与 GND 保持连接 |
| 走线、过孔与板框 | 39/39 段走线、18/18 个过孔与完整轮廓一致 |
| 内层铜面 | 两层均已重建。忽略生成的图元 ID 后，铜面、开窗和热焊盘连接线的几何一致 |

首次生成时，刚保存的两页立即同步 PCB 会漏掉 J2 或部分网络。生成器在原理图保存后关闭并重开工程，逐页激活再同步，并按 31 个焊盘网络逐脚检查。换料复测也分别关闭、重开基准和已写入副本后独立回读。

## 复现

用以下命令生成独立副本，或先复制基准工程到 D 盘 `.jlc_backups/`。将下方 JSON 保存为 `.jlc_backups/case6.plan.json`。

```powershell
python scripts/build_case6.py --out-dir .jlc_backups/case6_generated
jlc-eco ask .jlc_backups/case6_generated/case6_4layer_multisheet_board "请对这块双页四层供电板降本，优先换基础库料，保留 C3 的 C0G 介质和精度，确保四层连通。" --plan-file .jlc_backups/case6.plan.json --vendor OpenAI --model gpt-6 --html-out .jlc_backups/case6_report.html
```

<details>
<summary>本次经过验证的宿主计划</summary>

```json
{
  "run_basic_costdown": true,
  "chip_swaps": [],
  "rail_voltages": {
    "VIN_BUS": 12.6,
    "VCC_5V": 5.2,
    "SYS_3V3": 3.399,
    "CTRL": 3.399,
    "GND": 0
  },
  "component_roles": {
    "C1": {
      "role": "hv_input_filter",
      "max_voltage_v": 12.6
    },
    "C2": {
      "role": "decoupling",
      "max_voltage_v": 5.2
    },
    "C3": {
      "role": "signal_coupling",
      "max_voltage_v": 3.399
    },
    "C4": {
      "role": "decoupling",
      "max_voltage_v": 3.399
    },
    "C5": {
      "role": "decoupling",
      "max_voltage_v": 3.399
    },
    "C6": {
      "role": "hv_input_filter",
      "max_voltage_v": 12.6
    },
    "R1": {
      "role": "pull_up_down",
      "max_voltage_v": 3.399
    },
    "R2": {
      "role": "general_passive",
      "max_voltage_v": 3.399
    }
  },
  "feedback_dividers": [],
  "explanation_zh": "Power 页由 L78M05ABDT-TR 将 12 V 输入降至 5 V，再由 AMS1117-3.3 得到 3.3 V。Control 页通过 SYS_3V3 端口与 GND 电源标识接入。按输入上界 12.6 V 和两级稳压器的输出上界校核耐压，筛选 C1、C5 及 R1 的兼容基础库料。保留 C3 的 150 pF、C0G 和 ±5% 精度，以及稳压器和输出钽电容。写入后复查两页 ERC、PCB 层叠、内层覆铜、DRC 和飞线。"
}
```

</details>
