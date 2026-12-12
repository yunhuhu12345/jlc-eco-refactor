# Case 9 · 三页四层 STM32 双总线节点与联合 ECO

70 个嘉立创原生系统库器件组成受控 12 V 输入、3.3 V 同步 Buck、1.8 V LDO、STM32F103C8T6、8 MHz HSE、CH340C 下载口、RS485/CAN 和缓冲 ADC。板框 70 × 50 mm。 [原版工程](../examples/case9_4layer_stm32_dual_bus_node) · [冻结审批](./demo_plan_case9.html) · [回读报告](./demo_report_case9.html) · [采购差异](./demo_bom_diff_case9.csv) · [机器可读证据](./case9_acceptance_v0.12.json)

## 原理图与原版 EDA

| 图页 | 物理器件 | 虚线分区框 | 注释行 | A3 页号 |
| --- | ---: | ---: | ---: | --- |
| 01_Power | 24 | 3 | 9 | 1/3 |
| 02_MCU_USB | 27 | 4 | 12 | 2/3 |
| 03_Bus_Analog | 19 | 3 | 9 | 3/3 |

使用嘉立创 EDA Pro 4.1.128 的原生虚线 `DASHED=1` 矩形和逐行 `LEFT_TOP` 文本。一页样板保存、关闭、重开后核对 PDF/SVG、逐脚网表和 ERC，装饰未新增 Warning。三页正式版均导出 PDF、SVG 和 PNG 检查。标题栏显示 A3、修订 A 和页号，文档号 `ECO-009` 从原生字段回读。系统库信息已核查，实时库存待采购时确认。

`Top / Inner1 GND / Inner2 SYS_3V3 / Bottom` 原生叠层重开回读为 JLC04161H-3313。外铜 0.035 mm、内铜 0.0152 mm、两片 3313 各 0.0994 mm、芯板 1.265 mm。两个内层各一块正片覆铜，均去除孤岛。 [嘉立创物理叠层](https://jlcpcb.com/impedance) · [嘉立创工艺能力](https://jlcpcb.com/capabilities/pcb-capabilities)

## 原版和改版 Gerber

| 门禁或实测指标 | 原版 | 联合 ECO 重开 |
| --- | ---: | ---: |
| 原生格式校验 Error | 0／5 次检查 | 0／5 次检查 |
| ERC Error | 0 | 0 |
| ERC Warning | 396 | 396 |
| PCB DRC、飞线 | 0、0 | 0、0 |
| 铜线段、过孔、45° 转角 | 369、122、169 | 369、122、169 |
| 普通直角、锐角、短折返 | 0、0、0 | 0、0、0 |
| 分叉、焊盘或过孔接入中的锐角 | 0 | 0 |
| 最小铜至板边（mm） | 0.609447 | 0.609447 |
| 最窄阻焊桥（mm） | 0.118965 | 0.118965 |
| 最小丝印至开窗（mm） | 0.203200 | 0.203200 |
| 最小实际字高（mm） | 1.135380 | 1.135380 |
| 最小钻孔（mm） | 0.304800 | 0.304800 |

格式检查保留 7 条 Warning，包含页 CANVAS 兼容记录。ERC 保留 `NETOBJECTONGRID` 等既有 Warning。制造检查读实际 Gerber 的圆角阻焊单区和闭合光圈多边形。USB-C 及局部 SOP 封装的阻焊扩展按实测收敛，保留料号、铜焊盘与钢网数据。70 个位号和 17 条接口标注均已保存重开。从空工程用随附脚本复现了相同的 EDA 门禁与制造量测。 [Altium 45° 布线方法](https://www.altium.com/documentation/altium-designer/pcb/routing/interactive)

| 顶层差分主路径 | 单腿长度（mil） | 差长（mil） | 线宽（mil） | 最小铜边间隙（mil） | G1 样点／腿 |
| --- | ---: | ---: | --- | ---: | ---: |
| USB D+ / D− | 286.069 | 0.000 | 6、8 | 13.6 | 435 |
| CANH / CANL | 307.955 | 0.000 | 8 | 42.0 | 390 |
| RS485 A / B | 197.955 | 0.000 | 8 | 42.0 | 225 |

CAN 与 RS485 均使用 120 Ω 终端。两对在连接器末端保留 50 mil 的规则反焊盘区，其余主路径每隔不超过 2 mil 采样线心和两条铜边，全部在 G1 铜内。USB 主路径无端点扣除，长度表按 CH340C 到 A6/A7 的物理端点计，反向插接的回接含换层。8 mil 主干采用 $W=0.2032$ mm、$h=0.0994$ mm、$t=0.035$ mm、介电常数 4.1，宽间距近似下以 Hammerstad–Jensen 得到单端 46.0 Ω、差分约 92.1 Ω。6 mil 接入段阻抗另受焊盘和过渡影响，实板阻抗与公差待量测。 [微带线计算模型](https://qucs.github.io/tech/node75.html) · [嘉立创阻抗计算](https://jlcpcb.com/pcb-impedance-calculator/) · [ST USBLC6-2 手册](https://www.st.com/resource/en/datasheet/usblc6-2.pdf)

## DeepSeek 首答、保护和回读

| 指标 | 实测 |
| --- | --- |
| 请求和返回模型 | deepseek-v4.1-flash |
| 请求次数／纠错／截断 | 1／0／0 |
| 耗时 | 96.495 s |
| 输入／输出／总 Token | 7,066／17,473／24,539 |
| 参考费用 | ¥0.166229 |
| 摘要裁剪／实际发送内容 | 16,478 → 12,894 B（−21.75%）／14,121 B |
| 器件条目／网络／折叠引脚 | 73→67／41→29／24 |
| 首答 | `run_basic_costdown=true`，U1→C89358，3.3 V，`unknown_supply_nets=[]` |

73 个摘要条目包含 3 个标题栏符号。模型保留受控输入、VDDA、U1 引脚、反馈分压、复位和晶振证据。确定性门禁以完整工程及声明上界校核。10 个冻结组中批准芯片原子组和两个跨三页 SKU 的全部 8 个器件组。C13 前馈组保留待复核。C9/C10 识别为 `regulator_output_bulk`，C17/C18 为 `crystal_load`，C19 为 `startup_reset_rc`，C13 为 `feedback_feedforward`。C3 的 C0G、C9 的 X7R 温区、C10 的极性、R15 的 ±0.05% 精度、C32 的耐压降额均触发硬保护。U2–U9 保留。

首份云端冻结计划实写后发现 U1.3（DCDC_FB）和 U1.5（VIN_12V）各有一条飞线，PCB DRC 0→4、飞线 0→2，门禁自动回滚。两条走线原先只搭到旧封装焊盘边缘。将 FB 端点从 X=810 延至 792 mil、VIN 端点从 X=670 延至 696 mil 后，进入新旧封装的共同铜区。重新通过原版 DRC 与 DFM，然后将同一份首答交由 `--plan-file` 绑定新工程指纹。验收只调用云端一次。

| 实际回读 | 物料变化 | 件数 |
| --- | --- | ---: |
| U1 | C49375221 → C89358（MT2492） | 1 |
| R1 / R2 | C25967 → C23231，C25804 → C22809 | 2 |
| C1 / C20 / C21 / C22 / C29 | C466768 → C14663 | 5 |
| C16 / C23 / C30 | C3015156 → C15849 | 3 |

名义输出 0.6 × (1 + 68/15) = 3.320 V，较 3.3 V 偏差 0.6061%。整板消除 4、引入 1、净少 3 个扩展 SKU，预计净省 ¥60。重开的 257 个焊盘网络、全部走线、过孔、板框及双内层覆铜几何逐项一致。U1 坐标 (740, 1470) mil 和层不变，封装角度由 0° 补偿为 90°。其余 69 件的位置、角度及层一致。未获批料号全部保持。凭回执离线重导的采购 CSV 字节一致。 [MSEUP3458VIR1 手册](https://atta.szlcsc.com/upload/public/pdf/source/20250730/39BD8BA42063BB80832CC0F20F2E9C59.pdf) · [MT2492 手册](https://pdf.voron.ua/files/pdf/AEROSEMI/MT2492.pdf)

## 多 SKU、拒写和回滚验收

| 独立副本 | 结果 |
| --- | --- |
| C13 缺人工复核 | `--only-sku C91701` 触发 `SKU_BUNDLE_REVIEW_REQUIRED`，写入 0，6/6 文件 SHA-256 一致 |
| 两个安全包 | 同一事务传两次 `--only-sku`，8 件回读，消除 2 个旧扩展 SKU，预计净省 ¥40 |
| VIN 上界未提供 | 只请求 U1 平替时触发 `PIN_LIMIT_MISSING`，冻结 0 组，写入 0，6/6 文件 SHA-256 一致 |
| 写后故障注入 | 保存并重开后将返回的 `01_Power / U1` 料号由 C89358 注入为 C88474，`after_reopen` 定位 BOM 异常，触发 `TRANSACTION_ROLLED_BACK`，6/6 文件 SHA-256 恢复 |

## 复现

在仓库根目录使用嘉立创 EDA Pro 4.1.128 半离线模式。构建、Gerber 和变更均使用 D 盘独立副本。

```powershell
$env:PYTHONPATH = 'src'
$run = '.jlc_backups/case9-rebuild'
$board = "$run/case9_4layer_stm32_dual_bus_node"
python scripts/build_case9_stm32_node.py --out-dir $run
python scripts/route_case9_stm32_node.py $board --mode manual --seeds scripts/case9_stm32_routes.json
python scripts/case9_stm32_silkscreen.py $board --out "$run/silkscreen.json"
python scripts/check_case9_stm32_node.py $board --out-dir "$run/original-dfm"
```

在独立副本重放归档首答。若复测真实云端，可通过本地配置提供凭据和请求地址，使用 `--vendor DeepSeek --model deepseek-v4.1-flash`，省略 `--plan-file`。

```powershell
$run = '.jlc_backups/case9-demo'
$board = "$run/case9_4layer_stm32_dual_bus_node"
New-Item -ItemType Directory -Force $run
Copy-Item -Recurse examples/case9_4layer_stm32_dual_bus_node $board
$evidence = Get-Content benchmarks/case9_acceptance_v0.12.json -Raw -Encoding utf8 | ConvertFrom-Json
$evidence.cloud.model_fields | ConvertTo-Json -Depth 20 | Set-Content "$run/first-answer.json" -Encoding utf8NoBOM
$limits = @(
    '--rail-max','VIN_RAW=12.6','--rail-max','VIN_FUSED=12.6','--rail-max','VIN_12V=12.6',
    '--rail-max','EN_3V3=3.5','--rail-max','DCDC_FB=0.83','--rail-max','SYS_3V3=3.5',
    '--rail-max','VDDA=3.5','--rail-max','AUX_1V8=1.85','--rail-max','USB_VBUS=5.25',
    '--rail-max','USB_3V3=3.45','--rail-max','ADC_IN=5.0'
)
python -m jlc_eco_refactor.cli plan $board $evidence.query --plan-file "$run/first-answer.json" @limits --out "$run/approval.json"
$approved = 'chip-U1','basic-C1','basic-C20','basic-C21','basic-C22','basic-C29','basic-C16','basic-C23','basic-C30'
$approvalArgs = $approved | ForEach-Object { '--only-group'; $_ }
python -m jlc_eco_refactor.cli apply $board --approval-file "$run/approval.json" @approvalArgs --receipt-out "$run/receipt.json" --bom-diff-out "$run/bom_diff.csv"
python scripts/check_case9_stm32_node.py $board --out-dir "$run/eco-dfm"
python -m jlc_eco_refactor.cli export --receipt "$run/receipt.json" --bom-diff-out "$run/bom_diff_reexport.csv"
```

联合 ECO 的验收范围为设计文件、EDA、Gerber 与采购差异。供电输出为名义计算值。12 V 输入使用受控稳压电源，电源瞬态、负载稳定性、环路补偿、晶振起振、USB 两种插向、CAN/RS485 和 ADC 仍待实物验证。 [STM32F103C8 手册](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) · [TI THVD1410](https://www.ti.com/product/THVD1410) · [TI TCAN332](https://www.ti.com/product/TCAN332)
