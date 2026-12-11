# Case 7 · v0.10.0 全布通跨 Vref 芯片平替

**实测日期** 2026-12-11。嘉立创 EDA Pro 4.1.126 半离线无头模式。A–D 各用独立 D 盘副本。 [原创 Case 7](../examples/case7_routed_dcdc_chip_swap) · [机器可读验收数据](./case7_acceptance_v0.10.json) · [审批预览](./demo_plan_case7.html) · [执行报告](./demo_report_case7_chip_swap.html) · [采购差异 CSV](./demo_bom_diff_case7.csv)

## 原创电路

- MSEUP3458VIR1 `C49375221` 是 12 V ±5% 输入、标称 3.3 V 输出的同步降压。原分压 R1/R2 为 31.6 kΩ 和 10 kΩ，以 0.8 V 名义 Vref 计算得到 3.328 V。该手册列出的典型 Vref 为 0.807 V。下文 0.6061% 是目标 3.3 V 与新名义分压结果之差。 [MSKSEMI 手册](https://atta.szlcsc.com/upload/public/pdf/source/20250730/39BD8BA42063BB80832CC0F20F2E9C59.pdf)
- 三颗芯片物理脚号顺序一致，分别为 BST、GND、FB、EN、VIN、SW。原始 U1 库封装在 PCB 上为 0°。MT2492 和 SY8120B1ABC 当前库封装都需要补偿 **+90°**。两次平替保持 U1 的锚点 `(760, 580) mil` 和顶层，再以同号物理焊盘对齐。目标焊盘轮廓略有差异，脚号和走线连接相同。 [MT2492 手册](https://xonstorage.blob.core.windows.net/pdf/xianaerosemitech_mt2492_apr22_xonlink.pdf) · [SY8120B1 手册](https://datasheet.lcsc.com/datasheet/pdf/1a73960ee12443e8876a93b8fb6fffac.pdf?productCode=C88474)
- R3/R4 为 27 kΩ / 10 kΩ，EN 在 12 V 名义输入下为 3.243 V，在 12.6 V 输入与 ±1% 阻值最坏组合下约 3.456 V。使用 3.5 V 作为 J2 仅接高阻探头时的工程上界。R5 为 330 Ω，3.32 V 时约 33.4 mW，低于该 100 mW 器件的 50% 降额线。
- 输入为 `C466768` 100 nF 去耦和四颗 `C13585` 10 µF / 50 V，输出为两颗 `C12891` 22 µF / 25 V。自举 `C4` 为 100 nF，L1 `C207840` 为 4.7 µH。功率级、R1–R5 和两组排针全部通过系统库 `getByLcscIds` 核验。11 个 GND 过孔将局部地接入无孤岛的双面平面。 [输入 MLCC](https://jlcpcb.com/partdetail/C13585) · [功率电感](https://www.lcsc.com/de/product-detail/C207840.html)
- 首件上电按限流台式电源、J1 正负极、轻载 VOUT、EN、启动波形、纹波与温升顺序验证。J2 的 FB、EN 用高阻探头，避免外部驱动。当前已完成 EDA 与制造几何复核，实物打样和上电数据仍待采集。实际有效容值、环路稳定性、瞬态和温升由首件台架验证。

## 工程与 Gerber

EDA 重开读回 65 段走线、27 个 45° 转折，17 个过孔，40 个焊盘网络。所有分支沿 0°/45°/90° 轴向或斜向直线布线，转折的内角为 135°。VIN、VOUT 为 24 mil，SW、GND 为 22 mil，信号线为 10 mil。过孔是 12 mil 钻孔和 24 mil 外径。两面各有一个连通的有效 GND 正铜区，原生“保留孤岛”关闭。

| DFM 指标 | Case 7 原版 | A · MT2492 单组 | B · 联合 ECO | 本例验收 |
| --- | ---: | ---: | ---: | ---: |
| 成品板框 | 39.878 × 25.019 mm | 39.878 × 25.019 mm | 39.878 × 25.019 mm | 四角倒角 |
| 铜到板边最小值 | 0.60960 mm | 0.60960 mm | 0.60960 mm | ≥ 0.50 mm |
| 最窄阻焊桥 | 0.24795 mm | 0.31636 mm | 0.31636 mm | ≥ 0.10 mm |
| 丝印到阻焊开窗最小值 | 0.32856 mm | 0.32856 mm | 0.32856 mm | ≥ 0.15 mm |
| 导出实际字形最小字高 | 1.11760 mm | 1.11760 mm | 1.11760 mm | ≥ 1.00 mm |
| 最小钻孔 | 0.30480 mm | 0.30480 mm | 0.30480 mm | ≥ 0.30 mm |
| 双面有效 GND 正铜区 | 1 / 1 | 1 / 1 | 1 / 1 | 每层 1 块 |

采用原生 `pcb_ManufactureData.getGerberFile` 生成毫米 4:5 RS-274X。测量使用制版文件中的实画笔画、阻焊开窗、铜图形及板框。导出配置保留工程位号、极性和 U1 一脚标记，取消库封装的自带丝印图形。默认全选导出的某些库丝印边线会靠近开窗，请使用下方脚本生成已量测的制造文件。走线、过孔、覆铜边框、全板锚点与已连接焊盘网络都通过回读。GND 重铺铜后，顶层填充随新焊盘轮廓重算避让，底层平面拓扑保持一致。 [嘉立创工艺能力](https://jlcpcb.com/capabilities/pcb-capabilities)

## A、B、C 实写对账

| 验收 | 实际批准与写入 | 预计净换料费 | 格式 | ERC / PCB DRC / 飞线 |
| --- | --- | ---: | ---: | --- |
| A 单批芯片原子组 | `chip-U1`，U1 → C89358、R1 → C23231、R2 → C22809。C1 仍为 C466768 | 消除 2 / 新增 1 / 净省 ¥20.00 | 3 文件 0 Error | 0→0 / 0→0 / 0→0 |
| B 联合 ECO | `chip-U1` 和 `basic-C1`，在 A 三项外再写 C1 → C14663 | 消除 3 / 新增 1 / 净省 ¥40.00 | 3 文件 0 Error | 0→0 / 0→0 / 0→0 |
| C 动态手册 | `chip-U1`，U1 → C88474、R1 → C23231、R2 → C22809 | 消除 2 / 新增 1 / 净省 ¥20.00 | 3 文件 0 Error | 0→0 / 0→0 / 0→0 |

三次均经独立重开回读，Vref 0.6 V、68 kΩ / 15 kΩ，名义输出 3.320 V，误差 0.6061%。A 的 3 行采购差异 CSV 和 B 的 4 行采购差异 CSV 均通过回执离线重导逐字节比对。走线及过孔保持原样，位号字号和位置恢复一致。三个格式校验文件是 PCB、原理图页和原理图配置，宽松校验模式保留 EDA 默认字段缺省提示。

**真云端首答** `deepseek-v4.1-flash` 40.353 s，3,477 输入 / 1,635 输出 / 5,112 总 Token，路由器参考费用 ¥0.021637，纠错 0，截断 0。模型自主给出 C89358、R1/R2 反馈拓扑及全板降本。首轮冻结失败于确定性作用域误判，原解析器把“J2 的 FB 与 EN 仅接高阻测量”判成只写提及位号，正确拒绝了超范围计划。在作用域提取修正后，用同一首答原样离线重放并生成冻结单，再在 A、B 两份副本实际应用。云端请求总数为 1。

**动态 PDF** C 使用标准单页 FlateDecode 测试 PDF，现场通过标准库提取了 `0.6 V` Vref、`4.5–18 V` 推荐 VIN、`19 V` VIN 极限、`4 V` FB 限值和测试用 `5.5 V` EN 静态上限。用独立 PDF 明确试验阈值以测试解析器。实际 SY8120B1 手册的 EN 极限是 `VIN + 0.3 V`，测试阈值不替代手册。原位补偿和改版 PCB DRC 都实际执行。

## D · 拒写与回滚

| 反例 | 实测结论 |
| --- | --- |
| D1 无外部供电声明 | 网名 `VIN_12V` 提供 12 V 标称线索，真实供电上界仍缺失。U1 为 `PIN_LIMIT_MISSING`，C1 为 `SUPPLY_BOUND_MISSING`。冻结组为 0，四个源文件 SHA-256 保持一致。 |
| D2 EN 改接 VIN | 在独立副本原理图用 Source API 改接并保存重开，确认 U1.4 真正接到 `VIN_12V`。MT2492 按 12.6 V 上界核对 6 V 绝对最大值，报告 `PIN_ABS_MAX_EXCEEDED`，芯片原子组拒写。 |
| D3 保存重开后回读故障 | 先真实写入并读到 U1 为 C89358，再只在观察结果注入 C88474。保存和重开门禁仍为 0，逐项料号对账在 `after_reopen` 触发 `TRANSACTION_ROLLED_BACK`，回执逐项列出 Schematic1 / P1 / U1 的预期 C89358 与注入的 C88474，写入数归零，四个源文件 SHA-256 全部恢复。 |

Case 6 独立副本仅实写 C5 → C15849，ERC、PCB DRC、飞线均为 0→0。137 项离线单测通过。

## 复现

从仓库根目录运行。在嘉立创 EDA 已选半离线的前提下执行下面离线规划。A 的真实首答字段也完整保留在机器可读证据中，可导出 `cloud_first_response.model_fields` 作为 `--plan-file` 重放。

```powershell
$env:PYTHONPATH = 'src'
$run = '.jlc_backups/case7-demo'
New-Item -ItemType Directory -Force $run | Out-Null
Copy-Item -Recurse examples/case7_routed_dcdc_chip_swap $run
$project = "$run/case7_routed_dcdc_chip_swap"

python scripts/check_case7_gerber.py $project --out-dir "$run/baseline-dfm"
jlc-eco plan $project --offline-heuristic --swap-chip U1:C89358:vout=3.3 --rail-max VIN_12V=12.6 --rail-max EN_3V3=3.5 --out "$run/approval.json" --html-out "$run/plan.html"
jlc-eco apply $project --approval-file "$run/approval.json" --only-group chip-U1 --bom-diff-out "$run/bom.csv" --html-out "$run/report.html" --receipt-out "$run/receipt.json"
jlc-eco export --receipt "$run/receipt.json" --bom-diff-out "$run/reexport.csv"
python scripts/check_case7_gerber.py $project --out-dir "$run/eco-dfm"
```

用新副本从规划重新开始，额外传 `--only-group basic-C1` 可复现 B。C 在新副本将目标改为 `U1:C88474:vout=3.3` 并加 `--datasheet`。最小 FlateDecode 测试文件的生成辅助在 [PDF 单测](../tests/test_datasheet_extractor.py)，按本报告 C 的数据范围构造。D1 去掉两处 `--rail-max`。D2 将 U1.4 的 EN 引出线网络标签改为 VIN，更改后先读网表，再执行相同规划。D3 仅在试验副本对保存重开的回读结果注入错误，并比较事务前、失败点和恢复后的文件清单。

[原创工程生成配方](../scripts/build_case7_dcdc.py) 也可用 `python scripts/build_case7_dcdc.py --out-dir .jlc_backups/case7-built` 生成新工程。Gerber ZIP、动态 PDF 测试文件和临时工程均由本地生成。
