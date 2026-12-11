# v0.11.0 Case 8 双页四层 RS485 节点与云端联合 ECO

2026-12-11 在嘉立创 EDA Pro `4.1.128.eafc08c8` 半离线模式验收。原版为 30 件原创板，`Power` 与 `Interface_ADC` 两页。一次 DeepSeek 首答冻结 3 个审批组，保存重开回读 5 件，预计净省换料费 **¥60.00**。原版及改版的格式校验、ERC、PCB DRC、飞线均为 0。本文的尺寸、走线、连通及制造数据来自 EDA 与实际导出的 Gerber。上电、瞬态、温升、环路稳定性和 EMC 尚未板测。

[原始工程](../examples/case8_4layer_industrial_rs485_node) · [离线审批预览](demo_plan_case8.html) · [执行报告](demo_report_case8.html) · [采购 ECO 差异表](demo_bom_diff_case8.csv) · [实测数据与完整 SHA-256](case8_acceptance_v0.11.json)

## 架构与数据手册核对

- **主 Buck**使用 `MSEUP3458VIR1 C49375221`。系统库实时确认 `C25805` 为 0603 110 kΩ ±1% **扩展库**，按同值、封装、精度筛选也未找到基础库，因此采用 **12 V → 3.3 V → 1.8 V**。U1 物理脚 1–6 依次为 BST、GND、FB、EN、VIN、SW。输入用 4 × 10 µF / 50 V 加 C1 100 nF，C4 为 100 nF 自举，L1 为 4.7 µH、标称饱和电流 9 A、DCR 38 mΩ，C9 和 C10 合计 44 µF 标称输出储能。原分压 31.6 kΩ / 10 kΩ 以 0.8 V 设计基准估算 3.328 V。手册电气特性表的典型 Vref 为 0.807 V，实际误差还由 Vref、公差、负载和温度决定。EN 由 27 kΩ / 10 kΩ 分压，12 V 输入时约 3.243 V，12.6 V 和两电阻 ±1% 组合下最坏低于 3.5 V。X7R 有效容值、钽电容 ESR 与启动纹波需结合首板测量。 [MSKSEMI 原厂手册](https://atta.szlcsc.com/upload/public/pdf/source/20250730/39BD8BA42063BB80832CC0F20F2E9C59.pdf) · [C49375221](https://item.szlcsc.com/51886933.html) · [C25805](https://www.lcsc.com/product-detail/C25805.html) · [L1 C207840](https://www.lcsc.com/de/product-detail/C207840.html) · [钽电容 C11376](https://jlcpcb.com/partdetail/KyoceraAVX-TAJC226K016RNJ/C11376)
- **MT2492 平替**核对物理脚号与网路。标称 Vref 0.6 V，VIN 工作范围 4.5–16 V、极限 17 V，EN 极限 6 V。固定 12.6 V 输入上界与 3.5 V EN 上界后放行。按实际配套 68 kΩ / 15 kΩ 得到 **3.320 V**，距 3.300 V 目标 **0.6061%**。目标料开关频率约 600 kHz，原件约 1.4 MHz，首板仍需测开关纹波、瞬态和环路稳定性。 [Aerosemi MT2492 原厂手册](https://datasheet.lcsc.com/lcsc/2212101330_XI-AN-Aerosemi-Tech-MT2492_C89358.pdf)
- **辅助 LDO U2**使用 `AP2112K-1.8TRG1 C176944`。物理脚 1 IN、2 GND、3 EN、4 NC、5 OUT。EN 随 IN，NC 明确留空，输入输出各 2.2 µF / 50 V X7R，辅助 `AUX_1V8` 接 J3.6。 [Diodes 原厂手册](https://www.diodes.com/datasheet/download/AP2112.pdf) · [官方系统库 C176944](https://jlcpcb.com/partdetail/AP2112K-1.8TRG1/C176944)
- **RS485 U3**使用 TI `THVD1410DR C2671345`，工作供电 3–5.5 V，500 kbps 限摆率。核对 1 R、2 /RE、3 DE、4 D、5 GND、6 A、7 B、8 VCC。J2 附近用 120 Ω / 125 mW 终端 R5，A 上拉和 B 下拉各 330 Ω。总线两端均有 120 Ω 终端时，3.3 V 下名义差分偏置约 0.275 V。R10 将共用 DE、/RE 控制线拉低，默认接收。样例按终端节点及单点外部偏置配置设计，布网时需核实偏置位置和 R5 的高温功率降额。 [TI 原厂手册](https://www.ti.com/lit/ds/symlink/thvd1410.pdf) · [系统库 C2671345](https://www.lcsc.com/product-detail/C2671345.html) · [TI 终端说明](https://www.ti.com/document-viewer/lit/html/SSZT500/GUID-01F0FE11-3C17-49A5-9444-4BF74E5E0488) · [TI 偏置说明](https://www.ti.com/document-viewer/lit/html/ssztak0) · [120 Ω 终端 C17437](https://jlcpcb.com/partdetail/C17437)
- **ADC 支路**以 10 kΩ / 10 kΩ 分压，输入上界 3.3 V，输出名义上界 1.65 V。R8 为 ±0.05% 薄膜电阻，150 pF C0G 和 1 nF 并联，源为低阻时等效 5 kΩ × 1.15 nF，名义截止频率约 27.7 kHz。外接 ADC 需要适合该源阻抗的采样时间。

## 四层 API 与布线

`lceda-pro doc api` 显示 `IPCB_LayerModifyOptions.type` 可选 `PLANE`。对 Inner1 的名称与类型同时调用 `modifyLayer` 返回 `false`，对已有内层仅改 `type` 也返回 `false`。回读的 Inner1/Inner2 仍为 `SIGNAL`，文档搜索也未找到设置负片网络绑定的调用。采用可核验的正片方案 **Top / Inner1 GND / Inner2 SYS_3V3 / Bottom**，层 ID 为 `1/15/16/2`。EDA 回读两层各为一个连续正铜区域，均未启用孤岛保留。

功率区位于左侧，VIN、SW 走线宽 24 mil，利用输入电容邻近引脚的布局和短 SW 连线；FB 从输出电容正端引出。通信和 ADC 支路位于右侧。Top RS485 主干等距 50 mil，转接到 100 mil 接线端采用对称 45° 扇出。两线分别为 **307.955 mil**，长度差 **0 mil**。检查了地层连续覆盖的 300 个点，每 5 mil 沿两线中心和边缘采样，末端 50 mil 留出端子过孔的正常反焊盘。`JLC04161H-3313` 的外层与相邻参考面介质厚度为 0.09940 mm。**总线终端为 120 Ω**；本次未验收 PCB 受控阻抗试片。 [嘉立创阻抗叠层](https://jlcpcb.com/impedance) · [Altium 交互走线](https://www.altium.com/documentation/altium-designer/pcb/routing/interactive) · [Altium 差分走线](https://www.altium.com/documentation/altium-designer/pcb/high-speed-design/interactively-routing-differential-pairs)

## 原版及 ECO 改版 Gerber 与几何

使用原生 `pcb_ManufactureData.getGerberFile`。导出配置保留检查过的原生板级丝印图元，关闭库器件默认丝印生成，以免与板上的人工位号叠印。两版输出 `GTL / G1 / G2 / GBL`。按实际 Gerber 量测，报告的最低验收值是本案例使用的检查阈值。 [嘉立创 PCB 工艺能力](https://jlcpcb.com/capabilities/pcb-capabilities) · [复核脚本](../scripts/check_case8_rs485.py)

| 指标 | 本例阈值 | 原版 | ECO 改版 |
| --- | ---: | ---: | ---: |
| 板框尺寸 | 约 50 × 35 mm | 50.038 × 35.001 mm | 50.038 × 35.001 mm |
| 铜到板边最小值 | 0.500 mm | 0.60960 mm | 0.60960 mm |
| 阻焊桥最小值 | 0.100 mm | 0.14660 mm | 0.14660 mm |
| 丝印到开窗最小值 | 0.150 mm | 0.19519 mm | 0.19519 mm |
| 检查字高的最小值 | 1.000 mm | 1.11760 mm | 1.11760 mm |
| 钻孔最小值 | 0.300 mm | 0.30480 mm | 0.30480 mm |
| 内层正铜区域 / 孤岛 | 每层 1 / 0 | 每层 1 / 0 | 每层 1 / 0 |
| G1 在 RS485 下方采样 | 300 | 300/300 | 300/300 |
| 走线 / 过孔 / 45° 转角 | — | 97 / 34 / 30 | 97 / 34 / 30 |
| 直角 / 锐角 / 短折返 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 个文件格式校验 Error | 0 | 0 | 0 |
| 双页 ERC / PCB DRC / 飞线 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |

全部 30 颗器件的 X/Y/层、80 个焊盘身份及网络（含明确留空的 U2.4）、97 条走线、34 个过孔及板框保持一致。U1 按库封装修正从 0° 转到 90°，其余角度不变。铺铜边界和网络保持，两层均实际重灌。G1 解码后的铜几何相同；G2 重灌生成的填充轮廓重新离散，采样顶点的最大最近点位移约 **0.099 µm**，内层连通与 DFM 量测一致。

## DeepSeek 首跑与实写

`deepseek-v4.1-flash` 单次首答直接生成有效计划，49.886 s，输入 5,413 Token、输出 2,099 Token、合计 7,512 Token，路由器参考估算 ¥0.029827，纠错 0、截断 0。自动核验后冻结并准确批准 `chip-U1`、`basic-C1`、`basic-C5` 三组。这里的换料费按重开回读的扩展 SKU 整板差集计算，每种 ¥20，实际费用以贴装报价为准。

| 审批组 | 图页 | 位号 | 原料 → 重开回读料 | 作用 |
| --- | --- | --- | --- | --- |
| `chip-U1` | Power | U1 | C49375221 → C89358 | MT2492，Vref 0.8 V → 0.6 V |
| `chip-U1` | Power | R1 | C25967 → C23231 | 31.6 kΩ → 68 kΩ |
| `chip-U1` | Power | R2 | C25804 → C22809 | 10 kΩ → 15 kΩ |
| `basic-C1` | Power | C1 | C466768 → C14663 | 100 nF / 25 V → 100 nF / 50 V，X7R |
| `basic-C5` | Interface_ADC | C5 | C3015156 → C15849 | 1 µF / 16 V → 1 µF / 50 V |

回读确认消除 4 个扩展 SKU（`C49375221`、`C25967`、`C466768`、`C3015156`），新增 1 个（`C89358`），净少 3 个。原版 CSV 字节与凭回执离线重新导出的 CSV 一致。该 CSV 用于采购复核 ECO 差异。

| 位号 | 实测决定 |
| --- | --- |
| C3 | `DIELECTRIC_DOWNGRADE_BLOCKED`，保留 150 pF C0G ±5% |
| C9 | `DIELECTRIC_DOWNGRADE_BLOCKED`，X7R 不降到 X5R，并识别为稳压器输出储能 |
| C10 | `POLARIZED_CAP_PROTECTED`，保留 22 µF 钽电容 |
| R8 | `TOLERANCE_DOWNGRADE_BLOCKED`，保留 ±0.05% 薄膜电阻 |
| U3 | 接口芯片按任务作用域保留，重开实读 `C2671345`。U2 同样保留 |

## 拒写、写后故障与新版回归

- **缺少 VIN 上界**。取消全部 `--rail-max` 后，`VIN_12V` 保留 12 V 标称线索，上界仍为空。U1 触发 `PIN_LIMIT_MISSING`，输入电容 C1 触发 `SUPPLY_BOUND_MISSING`。冻结 0 组，写入 0，源文件 5/5 SHA-256 相同。
- **真实写入后回读故障**。独立干净副本执行三组获批写入，4/5 个源文件在回滚前发生实际磁盘变更。确认关闭重开时读到实际 U1 `C89358` 之后，仅在回读测试拦截器注入 `C88474`。结构化回执在 `after_reopen` 报出 `Schematic1/Power/U1` 预期与回读差异，触发 `TRANSACTION_ROLLED_BACK`，返回码 1。基线、保存、重开、回滚四个检查点均有记录，恢复后 **5/5 SHA-256 原样一致**。 [逐文件完整哈希及变更位置](case8_acceptance_v0.11.json)
- **Case 6 在 4.1.128 的回归**。独立副本只批准 `basic-C5`，保存重开回读 `C5 → C15849`，格式 0 Error，ERC、PCB DRC、飞线均 0→0。

## 复现

以半离线模式启动 EDA。以下命令使用 Windows PowerShell，所有新项目和制板临时文件放在 D 盘仓库的 `.jlc_backups`。离线规划命令提供同一安全任务的确定性重跑。

```powershell
$env:PYTHONPATH = 'src'
$env:TEMP = (Resolve-Path .jlc_backups).Path
$env:TMP = $env:TEMP
python scripts/build_case8_rs485.py --out-dir .jlc_backups/case8-demo
$case = '.jlc_backups/case8-demo/case8_4layer_industrial_rs485_node'
python scripts/check_case8_rs485.py $case --out-dir .jlc_backups/case8-demo/original-gerber
python -m jlc_eco_refactor.cli plan $case --offline-heuristic --swap-chip U1:C89358:vout=3.3 --rail-max VIN_12V=12.6 --rail-max EN_3V3=3.5 --rail-max SYS_3V3=3.5 --rail-max AUX_1V8=1.85 --rail-max ADC_IN=3.3 --rail-max ADC_OUT=1.7 --out .jlc_backups/case8-demo/approval.json
python -m jlc_eco_refactor.cli apply $case --approval-file .jlc_backups/case8-demo/approval.json --only-group chip-U1 --only-group basic-C1 --only-group basic-C5 --receipt-out .jlc_backups/case8-demo/receipt.json --bom-diff-out .jlc_backups/case8-demo/bom.csv
python -m jlc_eco_refactor.cli export --receipt .jlc_backups/case8-demo/receipt.json --bom-diff-out .jlc_backups/case8-demo/bom.reexport.csv
python scripts/check_case8_rs485.py $case --out-dir .jlc_backups/case8-demo/eco-gerber
```
