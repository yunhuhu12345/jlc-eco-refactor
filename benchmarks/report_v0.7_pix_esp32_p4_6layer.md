# v0.7.0 官方 pix-esp32-p4 六层板 ECO 与回滚验收

2026-12-11，嘉立创 EDA Pro 4.1.126 半离线。所有 EDA 运行使用 D 盘隔离副本，规划采用本地确定性输入。

## 发布基线

立创开发板 / 嘉立创官方发布，作者眉毛比头发还多的吴工，版本 `P4_USB_Display_V1.0`，更新于 2026-12-03 13:46:07，MIT License。发布信息采用项目提供的已核验记录，原始归档与解包目录指纹均在本机重新计算。 [立创开源硬件项目页](https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb)

- 原始 EPRO2 共 756,962 bytes，SHA-256 为 `cf9ac97600729aba19448b8dda098d150d3722e35b30fcf7a5c72c3344a8d06e`。
- 解包基线树 SHA-256 为 `2baaf7265591bf8a16a31b70c076a19d23b68f87af98fd6c75ed7d22a0b38199`。
- 独立的空 `Schematic1/P1`、七页 `USB Display`、两块 PCB 和 `panel/Panel1.epan2` 均参与检查。两份 ECFG 和拼板由本版加入原生格式校验，工程索引以 JSON 解析验证。

## 原生格式、ERC 与 PCB DRC

13 个可直接送入 `format validate --lenient true` 的源文件在正常 ECO 前后均为 0 Error，格式 Warning 7→7。索引 JSON 和随工程附带说明另核对全文件 SHA-256。

| 原理图 / 页 | 器件 | ERC Error | ERC Warning |
|---|---:|---:|---:|
| USB Display / 01 USB and CC | 14 | 0→0 | 0→0 |
| USB Display / 02 System power | 22 | 0→0 | 0→0 |
| USB Display / 03 Display power | 16 | 0→0 | 0→0 |
| USB Display / 04 MCU and startup | 13 | 0→0 | 0→0 |
| USB Display / 05 Core and decoupling | 41 | 0→0 | 0→0 |
| USB Display / 06 Flash and UART | 13 | 0→0 | 0→0 |
| USB Display / 07 LCD and touch | 15 | 0→0 | 0→0 |
| Schematic1 / P1 | 0 | 0→0 | 0→0 |

| PCB | DRC | 飞线 | 说明 |
|---|---:|---:|---|
| USB Display | 1→0 | 0→0 | 原始 Netlist Error，经同步复核 |
| PCB1 | 0→0 | 0→0 | 空白辅板，文件 SHA-256 一致 |

### 六层物理叠序与正片覆铜

物理铜层顺序为 1 / 15 / 16 / 17 / 18 / 2，四个内层类型为 SIGNAL，内层电源与地使用正片 POUR。主板有 28 个 POUR 定义、27 个已生成的 POURED 记录。全板共 134 件、490 条 PAD_NET、1,749 段 LINE、0 条独立 ARC 和 237 个 VIA。

| 层 | ID | LINE | POUR |
|---|---:|---:|---:|
| Top | 1 | 664 | 11 |
| Inner1 | 15 | 21 | 1 |
| Inner2 | 16 | 280 | 5 |
| Inner3 | 17 | 56 | 1 |
| Inner4 | 18 | 12 | 1 |
| Bottom | 2 | 716 | 9 |

## 电源器件的保留依据

下列料号和库类别来自立创官方系统库，全部为 Extended Part。引脚后的网络来自本板回读。四颗芯片均保留。

| 位号与原料 | 实际拓扑及计算 | 平替之前仍需验证 |
|---|---|---|
| U109 · TPS61165DBVR · C58756 | VIN 1→SYS_5V、SW 3→BL_SW，外接 L102 与 D103。FB 6→LED_K，R113 1.5 Ω 到地。200 mV 典型反馈对应满量程约 133 mA，属于恒流采样。 | LED 串电压、开路保护、CTRL 调光协议、电感及二极管额定值。此支路排除于跨 Vref 分压求解。 |
| U101 · TLV75533PDBVR · C404027 | IN 1 与 EN 3→USB_VBUS，OUT 5→CC_3V3。固定 3.3 V，无外部分压。 | 真实负载和压差、EN 与输出放电行为、最小有效输出容值、候选脚号及确切库料。 |
| U3 · TLV62569DBVR · C141836 | VIN 4→+3V3、EN 1→EN_DCDC、SW 3 经 L1 到 VDD_HP，FB 5→FB_DCDC。R1/R2 499 kΩ / 499 kΩ，典型 0.6 V 基准给出约 1.20 V。 | 物理脚和使能时序、软启、电感饱和及瞬态、输出有效 C 与环路、目标库料。 |
| U106 · AP63201WU-7 · C2071044 | VIN 2 与 EN 3→SYS_5V、SW 5 经 L101 到 +3V3，FB 1→BUCK_FB。R114/R115 196 kΩ / 62 kΩ，典型 0.8 V 基准给出约 3.329 V。 | 物理脚含 BST、强制 PWM 与开关频率、软启及输入阈值、LC 环路、目标库料。 |

[TPS61165](https://www.ti.com/lit/ds/symlink/tps61165.pdf) · [TLV755P](https://www.ti.com/lit/ds/symlink/tlv755p.pdf) · [TLV62569](https://www.ti.com/lit/ds/symlink/tlv62569.pdf) · [AP63201](https://www.diodes.com/assets/Datasheets/AP63200-AP63201-AP63203-AP63205.pdf)

## 同输入三次确定性性能基线

每轮从相同哈希的独立副本启动新 EDA 会话，使用 `--offline-heuristic --preserve-pours`。声明 USB_VBUS、EXT_5V 与 SYS_5V 上界 5.25 V，+3V3 上界 3.45 V，适用于本次受控 ECO 选料工况。目录复制在计时起点前。候选检索是内部调用数，按料号拉库次数单列。按料号拉库耗时已包含在检索或冻结阶段，逐列不宜直接求和。

| 轮次 | 会话打开 | 图元/网表与 DRC | 候选检索次数 / 耗时 | 按料号拉库次数 / 耗时 | 格式检查 | 规划总时长 | 组数 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2.36 s | 28.12 s | 38 / 32.76 s | 3 / 3.23 s | 13.16 s | 80.31 s | 14 |
| 2 | 2.38 s | 31.77 s | 38 / 36.96 s | 3 / 3.52 s | 13.93 s | 89.36 s | 14 |
| 3 | 2.53 s | 34.43 s | 38 / 40.76 s | 3 / 3.56 s | 13.87 s | 95.81 s | 14 |

三个冻结审批单摘要一致，中位全程 89.36 s。另在独立会话内重复相同检索，空缓存 4.059 s，命中会话缓存 0.000039 s，两次均返回 6 个料号。热缓存数字只衡量同一检索。

## 获批写入、原位与离线回执

只批准 `basic-C107`。C107 位于 `02 System power`，跨 SYS_5V 与 GND。C77091 → C12891，官方库属性均为 22 µF、25 V、X5R、±10%、同一 1206 封装。保存重开后 C107 是唯一换料位号。原料 C77091 仍用于 C110/C111，扩展 SKU 消除 0 / 新增 0 / 净减少 0，预计净省 ¥0。此证据覆盖软件 ECO 与标称物料核对，电容偏压曲线与整机负载瞬态未实测。

执行 `--preserve-pours`，134 件的角度与层完全一致，490 条焊盘网络和全板原理图引脚网络一致。原 EDA 保存时将坐标写为四位小数，133 件出现数值舍入，最大轴差 0.00005 mil（约 1.27 nm），在半个末位保存单位以内。六层走线、过孔、铜区边界与填充的规范化指纹一致。EDA 在底层 GND 的 C107.2 与线段 e1967 接合处新增 1 个泪滴，起点约 (739.4141, 401.2105) mil。PCB1 与 Panel1 均字节一致。

保存后发生字节变化的文件为 `pcb/USB Display.epcb2`、`pix-esp32-p4.eprj3`、`sch/USB Display/02 System power.esch2`。旧 EDA 索引的 CONFIG 日志转为等值 settings，并补齐默认页。只读规划在隔离副本转换。实写后 EDA 另更新主 PCB、原理图和被改图页的版本信息、所有者元数据及空仿真表，并省略了 PCB 的空 zIndex。原始整树指纹仍用于审批与回滚。

采购 CSV 以 UTF-8 BOM 写出，唯一一行 C107 与 EDA 回读一致。离线 `export` 在禁止构造 EDA 桥接对象的情况下从回执重导，工程指纹一致。

| 报告 | 首次输出与重导共同 SHA-256 |
|---|---|
| MD | `05bfc8bdfbe0a22c7d0cd43299f74186847ddcdef508f850ce8d246a89a53e1a` |
| HTML | `28f7bfca7f1569d39ed5deeae6d99d970bb2c89cc59a1bd1530a5eb7ce1592c4` |
| CSV | `01caf479c27b4e75bf4bf53310172af52c44fafd3fdc25959e477bd0e5dd4c05` |

[离线审批预览](./demo_plan_pix_esp32_p4.html) · [完整执行报告](./demo_report_pix_esp32_p4.html) · [采购差异 CSV](./demo_bom_diff_pix_esp32_p4.csv)

## 写后注入故障与原始文件恢复

另一份基线副本执行同一获批组。实际保存之后先计算全工程 SHA-256，确认磁盘已经变化，再将返回给执行器的 C107 料号改为 C999999。由正常事务对账触发 `TRANSACTION_ROLLED_BACK`，CSV 仅含表头。恢复后所有 15 个文件与基线逐字节一致。

| 恢复文件 | 恢复后与基线共同 SHA-256 |
|---|---|
| `eprj3-intro.md` | `562c143f175d6d8f86f9566f28444a5154caa9d4c01ee4d57eea092910486c5f` |
| `panel/Panel1.epan2` | `eabe7487af2f01412ea90069be533ac7ef6faa5b7fb21f02e7e331ecf6da473c` |
| `pcb/PCB1.epcb2` | `6d5a2d6c605dd7cb278358d96361e8f3deff04e1a67b16f3b2d35abf6d4e55db` |
| `pcb/USB Display.epcb2` | `11467b9c75b4c0ab9a260147a845f41e6b74756b1f7b3c4e5e5c14102f0bcd50` |
| `pix-esp32-p4.eprj3` | `32a80935af5c47099446341c4d7acd53af672f9fd189bf58ff0d07bd8cbfaaaa` |
| `sch/Schematic1/P1.esch2` | `3cadb7887e457652bedb5012e9221dec8640f4479f7b2cf8c67f3f445fcbec40` |
| `sch/Schematic1/Schematic1.ecfg` | `fac116d0b25dcf3e87bd98089feeb821f7187f837cf8fa1d58ddff97575d6f5d` |
| `sch/USB Display/01 USB and CC.esch2` | `ffd76c9db496523a444c73af692edc0ebbaa0fd19900354c36db2e4698f94127` |
| `sch/USB Display/02 System power.esch2` | `1a9ae02914f6f300bc065a7d3ac98a0af670481b5d8e3b5843a507cf395c139d` |
| `sch/USB Display/03 Display power.esch2` | `b2d286c184e568d06c29d5e5464f4aa8d87f27f8fc8b734deac02f00b6febca8` |
| `sch/USB Display/04 MCU and startup.esch2` | `adfd681dcd79f79014ee0d8b4230829c291504b7300b72ca51c7d30f4d1cd8f9` |
| `sch/USB Display/05 Core and decoupling.esch2` | `707d7d18265a58bc8214af50e37b388663eab2ce4cc92292de10bddcd9d5fc7e` |
| `sch/USB Display/06 Flash and UART.esch2` | `775493c57ba6d540e2783273abd117e1e1750295bbbf58483dca3d4bd816a1a9` |
| `sch/USB Display/07 LCD and touch.esch2` | `9ba5809248f0f40a6c3956ef9585bbda5f910525de7f309070f65464eb69449c` |
| `sch/USB Display/USB Display.ecfg` | `462a6271b604c8db75c79bb09f95dc89456a2b7b286c2e88a0c2c949ad89c7bf` |

## 电阻门禁与 Case 6 回归

按稳态电阻两端压差计算 ΔV²/R，候选上限为额定功率的 50% 和极限工作电压的 80%。以约 25°C、手册额定功率无需继续温降的工况为例。高温和脉冲需按具体料号重新校核。0 Ω 和未知压差信号支路记录跳过，有非零可信压差且缺额定参数时保留原料。

- 用官方库 C25804 的 10 kΩ、100 mW、75 V 额定参数注入 24 V 稳态压差，计算 57.6 mW，命中 `RESISTOR_POWER_EXCEEDED`。
- 用官方库 C25803 的 100 kΩ 额定参数注入 61 V 稳态压差，计算 37.21 mW，命中 `RESISTOR_VOLTAGE_EXCEEDED`。
- 用官方库的 68 kΩ 与 15 kΩ 复核跨 Vref 联动。上臂 ΔV=2.72 V、P≈108.8 µW，下臂 ΔV=0.6 V、P=24 µW，两臂均通过。
- Case 6 独立副本仅 C5 → C15849，C1/C3/C4/R1 保留。预计净省 ¥20，格式 Error 0，ERC / PCB DRC / 飞线均 0→0，固有属性保护码一致。首次回归因重开后的 ERC/DRC 差异门禁回滚（报告中的保存当刻计数仍为 0），未取得该次差异明细。另取干净副本按原判据复跑通过。
- 107 项离线单测全部通过。

## 复现命令

按项目页获取并导出同版本目录化工程，校验上面的工程树指纹。把独立副本放入 D 盘 `.jlc_backups/pix-working`。回滚注入点位于真实 `execute_replacements_and_sync` 返回之后，由主控按现有事务核验。

```powershell
jlc-eco plan .jlc_backups/pix-working --offline-heuristic --preserve-pours --rail-max USB_VBUS=5.25 --rail-max EXT_5V=5.25 --rail-max SYS_5V=5.25 --rail-max +3V3=3.45 --out .jlc_backups/pix.approval.json
jlc-eco apply .jlc_backups/pix-working --approval-file .jlc_backups/pix.approval.json --only-group basic-C107 --report-out .jlc_backups/pix.md --html-out .jlc_backups/pix.html --bom-diff-out .jlc_backups/pix.csv --receipt-out .jlc_backups/pix.receipt.json
jlc-eco export --receipt .jlc_backups/pix.receipt.json --report-out .jlc_backups/pix.reexport.md --html-out .jlc_backups/pix.reexport.html --bom-diff-out .jlc_backups/pix.reexport.csv
```
