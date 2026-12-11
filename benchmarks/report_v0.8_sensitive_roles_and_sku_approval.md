# v0.8.0 Pix 六层实板敏感电容与 SKU 审批验收

2026-12-11。源码 `33c9696f2d7bc623e9dd6c33185029de791c638e`。Windows Python 3.13，嘉立创 EDA Pro 半离线，确定性规划。所有写入均在 D 盘独立副本上。源工程由立创开发板发布，工程基线 SHA-256 为 `2baaf7265591bf8a16a31b70c076a19d23b68f87af98fd6c75ed7d22a0b38199`。 [官方 Pix ESP32-P4 项目](https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb) · [v0.7 实板基线](./report_v0.7_pix_esp32_p4_6layer.md)

## 敏感位置与整包锁定

| 位置 / 旧 SKU | 回读到的物理依据 | 审批结果 |
| --- | --- | --- |
| C3 / C91701 | 同时连接 VDD_HP 与 U3.5 的 FB_DCDC，与 R1 并联。VDD_HP 由 U3.3 经 L1 供电 | `feedback_feedforward`。实库核对两颗均为 0603、22 pF、50 V、C0G、±5%。明确确认 C3 后批准 C91701 |
| C6 / C14664 | U1.103 CHIP_PU 到地，R3 上拉至 +3V3 | `startup_reset_rc`。同 SKU 共 9 实例，8 个候选可单独批准，C6 未复核时整包拒绝，部分替换预计省 ¥0 |
| C107、C110 / C77091 | SYS_5V 同时接理想二极管 U104 输出和 U106 输入，输入储能 | 2 个候选可单独批准，旧 SKU 仍在 C111 使用 |
| C111 / C77091 | U106.5 SW 经 L101 到 +3V3，电容接该输出与地 | `regulator_output_bulk`。工作偏压下的有效容值、纹波与 ESR 未复核，C77091 整包拒绝，C111 保留 |
| C2 / C87996 | 稳压输出 VDD_HP 到地。旧料 X7R、新候选 X5R，上温限 125 °C → 85 °C | `regulator_output_bulk` 和 `DIELECTRIC_DOWNGRADE_BLOCKED`，保留原件 |
| C4、C5 | X1 的振荡网络 XTAL_P / XTAL_N 到地 | `crystal_load`，保留原件 |

未提交人工确认时，C91701、C77091、C14664 均触发 `SKU_BUNDLE_REVIEW_REQUIRED`。本次只确认 C3。选料核对覆盖封装、典型容值、公差、耐压、介质、网络位置和 R1 前馈关系。有效容值、环路裕量及实物验证仍取决于相关器件资料与样板测量。 [原料 C91701](https://www.lcsc.com/product-detail/C91701.html) · [目标料 C1653](https://www.lcsc.com/product-detail/C1653.html) · [TI LM66200](https://www.ti.com/product/LM66200)

## 三次规划性能

所有时间为秒。候选函数次数、实际关键词请求数与按 SKU 拉库批次分开记录。拉库时间可能与候选检索包含的拉库开销重叠。三次规划都在独立副本上执行，封存摘要一致 `fb1e6da2600beb97c6a98c788b0549c4a8cbff6eb5d055ee566b4f15d9a58dfc`。

| 次数 | 总耗时 | 多页与多板检查 | 候选检索累计 | 格式校验 | 候选调用 | 关键词远程请求 | 按 LCSC 拉库 | 原始池命中 | 冻结组 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 88.48 | 30.54 | 36.94 | 14.33 | 39 | 22 | 3 | 17 | 13 |
| 2 | 87.62 | 28.98 | 37.05 | 14.64 | 39 | 22 | 3 | 17 | 13 |
| 3 | 91.73 | 29.79 | 39.07 | 15.85 | 39 | 22 | 3 | 17 | 13 |

v0.8 总耗时中位数 **88.48 s**。v0.7 三次的中位数为 89.36 s、每次 38 次候选函数调用。v0.7 归档缺少远程请求单独计数。v0.8 有 13 组，C2 因温区门禁保留，第二关键词仍按原候选策略检索。

同一 v0.8 门禁下，仅恢复 v0.7 的关键词缓存策略作单次对照。总耗时 87.15 s，候选调用 39，关键词远程请求 22，按料号拉库 3 批。冻结单 SHA-256 与三次正式样本一致。旧策略在此板已复用等量远程查询，原始池减少了重复组装与筛选。本板耗时差与轮间波动同量级。

## 保存和重开后的实际 ECO

- 唯一实写 **C3 · C91701 → C1653**。官方库回读原件 0603CG220J500NT · 22pF · ±5% · 0603，目标 CL10C220JB8NNNC · 22pF · ±5% · 0603。回执包含 `cli_only_sku:C91701` 和 `cli_ack_review`。
- **消除 1、新增 0、净减少 1，预计净省 ¥20.00**。采购 CSV 唯一变更行为 C3，回执离线重导 Markdown、HTML、CSV 三个文件逐字节一致。
- 独立重开验收后再次校验，13 份设计源文件格式 **0 Error**。8 页 ERC **0→0**，双 PCB DRC 合计 **1→0**，飞线 **0→0**。Pix 原有的 DRC 是主板 Import Changes 的 Netlist Error。
- 主 PCB 器件 134、焊盘网络 490、直线 1749、圆弧 0、过孔 237、覆铜边界 28、已填铜区 27。两块 PCB 的核心铜几何哈希一致，全部 490 个焊盘按位号、脚号和网络逐项一致。EDA 保存时为 PAD_NET 补齐默认字段并重建 C3 的两个原始焊盘 ID。位置按保存精度比较，坐标最大差 **5e-05 mil**，层号一致。6 个器件的角度记录由 270° 改写为等值 −90°，其物理朝向一致。
- 原生泪滴新增 2、减少 0。按原生记录单列变化位置，保铜几何与过孔复核独立执行。变化文件 `pcb/USB Display.epcb2`, `pix-esp32-p4.eprj3`, `sch/USB Display/05 Core and decoupling.esch2`。

```json
{
  "added": [
    {
      "board": "USB Display",
      "geometry": {
        "partitionId": "",
        "netName": "FB_DCDC",
        "layerId": 2,
        "path": [
          260.2567,
          343.307,
          "L",
          267.3433,
          343.307,
          "ARC",
          53.1301,
          272.6583,
          332.6771,
          "L",
          254.9417,
          332.6771,
          "ARC",
          53.1301,
          260.2567,
          343.307
        ],
        "groupId": 0,
        "refs": [
          "e921",
          "5c93b00d80866842e14"
        ],
        "locked": false
      }
    },
    {
      "board": "USB Display",
      "geometry": {
        "partitionId": "",
        "netName": "VDD_HP",
        "layerId": 2,
        "path": [
          189.4488,
          354.8819,
          "L",
          209.9213,
          354.8819,
          "ARC",
          66.2438,
          224.4085,
          332.6771,
          "L",
          192.9125,
          332.6771,
          "ARC",
          17.7319,
          189.4488,
          354.8819
        ],
        "groupId": 0,
        "refs": [
          "e1516",
          "5c93b00d80866842e15"
        ],
        "locked": false
      }
    }
  ],
  "removed": []
}
```

[静态审批预览](./demo_plan_pix_esp32_p4_v0.8.html) · [离线执行报告](./demo_report_pix_esp32_p4_v0.8.html) · [采购 ECO 差异 CSV](./demo_bom_diff_pix_esp32_p4_v0.8.csv)

## 写后故障注入与回滚

在第二个干净副本真实保存 C3 后，独立重开并取到原生数据，再只在内存中注入一条 C3.2 警告。基线与保存快照均无这条警告。离线另测 ERC 错误数不变、对象换项的反例。

```json
{
  "failure_stage": "after_reopen",
  "message": "出现新的 ERC/PCB DRC 项、飞线增加或重开门禁不一致",
  "differences": {
    "sch_errors": {
      "added": [],
      "removed": []
    },
    "sch_warnings": {
      "added": [
        {
          "type": "warn",
          "rule": "CHECKFLOATPIN (injected)",
          "schematicName": "USB Display",
          "pageName": "05 Core and decoupling",
          "net": "FB_DCDC",
          "primitives": [
            {
              "designator": "C3",
              "pin": "2"
            }
          ]
        }
      ],
      "removed": []
    },
    "pcb_violations": {
      "added": [],
      "removed": [
        {
          "ruleName": "Import Changes",
          "errorType": "Netlist Error",
          "layerIds": [],
          "position": {
            "x": 0,
            "y": 0
          },
          "obj1": "",
          "obj1Type": "Schematic Netlist",
          "obj2Type": "PCB Netlist",
          "explanation": "PCB and schematic netlist does not match. You can click on the rule name \"Import Changes\" to view the difference.",
          "globalIndex": "err0",
          "board": "93c9f26c9d08e3c7",
          "boardName": "USB Display"
        }
      ]
    },
    "ratlines_by_board": [],
    "counts": {
      "pcb_violation_count": [
        1,
        0
      ]
    }
  }
}
```

写入 0 项，换料费净省 ¥0.00。回滚恢复 **15/15 文件 SHA-256**。回执的 `after_rollback` 来自恢复源树哈希核验，沿用对应基线门禁快照。实际重开取样记录在 `after_reopen`。

## Case 6 回归

给定 VIN_BUS 上界 12.6 V，按 `--only-group basic-C5` 批准。首跑在保存时三项为 0，重开时 PCB1 新增 `Import Changes / Netlist Error`，安全回滚并核实 5/5 文件恢复。记录到的异常与 v0.7 首跑所处阶段相同。另取干净副本复用同一冻结单，重开回读 **C5 → C15849**，净省 ¥20.00。格式 0 Error，ERC、PCB DRC、飞线均 **0→0**。两次运行均执行原有重开门禁。

## 复现

将官方目录化工程复制到 `.jlc_backups/pix-working`，保留原始工程，使用同一 EDA 半离线模式。

```powershell
jlc-eco plan .jlc_backups/pix-working --offline-heuristic --preserve-pours --rail-max USB_VBUS=5.25 --rail-max EXT_5V=5.25 --rail-max SYS_5V=5.25 --rail-max +3V3=3.45 --out .jlc_backups/pix.approval.json
jlc-eco apply .jlc_backups/pix-working --approval-file .jlc_backups/pix.approval.json --only-sku C91701 --ack-review C3 --receipt-out .jlc_backups/pix.receipt.json --bom-diff-out .jlc_backups/pix.csv
jlc-eco export --receipt .jlc_backups/pix.receipt.json --report-out .jlc_backups/pix.md --html-out .jlc_backups/pix.html --bom-diff-out .jlc_backups/pix.reexport.csv
```

归档 HTML 的工程路径使用可移植显示名。CSV 为采购复核用 ECO 差异表。
