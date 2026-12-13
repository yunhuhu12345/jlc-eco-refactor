# 工程重构与安全降额核验报告：`case9_revb_4layer_stm32_dual_bus_node`

## 工程答复

仅执行审批单中已批准的冻结动作。

- 审批单 SHA-256 `2c019ee5580353a46dd68dbccd1a5153640209303eb3b5ba0a24d28e5b8e3bd8`，工程 SHA-256 `1e7acbb14cadee6ea188679d174c2a00462f8421e0adecea5b222adcc1e044ac`
- 选择单 SHA-256 `210f220195636e7651414558ca1951a2e0542ee9d5b3d7bf2d69953babf4d29f`
- 选组模式 `selection_file`，批准来源 `{'chip-U1': ['selection_group:chip-U1'], 'basic-C1': ['selection_sku:C466768'], 'basic-C16': ['selection_sku:C3015156'], 'basic-C20': ['selection_sku:C466768'], 'basic-C21': ['selection_sku:C466768'], 'basic-C22': ['selection_sku:C466768'], 'basic-C23': ['selection_sku:C3015156'], 'basic-C29': ['selection_sku:C466768'], 'basic-C30': ['selection_sku:C3015156']}`
- 忽略的旧文件批准组 `—`

- **工程路径**：`board-copy/case9_revb_4layer_stm32_dual_bus_node`
- **执行模式**：`已提交并核验通过`（`committed`）
- **模型推理**：`— / —`
- **预计单次 SMT 净省扩展库换料费**：**¥60.00** （扩展 SKU 消除 4 / 新增 1 / 净减少 3，实际写入 `11` 个位号）
- **CSV** 采购复核用 ECO 差异表。贴装平台整板 BOM 请单独导出。

## 1. 拓扑供电轨电压推理结果

| 网络名称 | 推理工作电压 (V) | 安全电容额定耐压下限 (V) |
| :--- | :---: | :---: |
| `ADC_IN` | `5V` | `9V` |
| `AUX_1V8` | `1.85V` | `6.3V` |
| `DCDC_FB` | `0.83V` | `6.3V` |
| `EN_3V3` | `3.5V` | `6.5V` |
| `GND` | `0V` | `0V` |
| `SYS_3V3` | `3.5V` | `6.5V` |
| `USB_3V3` | `3.45V` | `6.45V` |
| `USB_VBUS` | `5.25V` | `9.45V` |
| `VDDA` | `3.5V` | `6.5V` |
| `VIN_12V` | `12.6V` | `22.68V` |
| `VIN_FUSED` | `12.6V` | `22.68V` |
| `VIN_RAW` | `12.6V` | `22.68V` |

### 供电依据

| 网络 | 网名标称 (V) | 已确认工作上界 (V) | 依据 |
| --- | ---: | ---: | --- |
| `ADC_BUF` | — | — | unverified |
| `ADC_DIV` | — | — | unverified |
| `ADC_IN` | — | 5.0 | declared_rail_limit |
| `ADC_PA0` | — | — | unverified |
| `AUX_1V8` | 1.8 | 1.85 | declared_rail_limit |
| `BOOT0` | — | — | unverified_external |
| `BOOT1_PB2` | — | — | unverified |
| `CANH` | — | — | unverified_external |
| `CANL` | — | — | unverified_external |
| `CAN_RX` | — | — | unverified |
| `CAN_TX` | — | — | unverified |
| `CH340_RX` | — | — | unverified |
| `CH340_TX` | — | — | unverified |
| `DCDC_FB` | — | 0.83 | declared_rail_limit |
| `DCDC_SW` | — | — | unverified |
| `EN_3V3` | 3.3 | 3.5 | declared_rail_limit |
| `GND` | 0.0 | 0.0 | ground_reference |
| `NRST` | — | — | unverified_external |
| `OSC_IN` | — | — | unverified |
| `OSC_OUT` | — | — | unverified |
| `RS485_A` | — | — | unverified_external |
| `RS485_B` | — | — | unverified_external |
| `RS485_DE` | — | — | unverified |
| `RS485_RX` | — | — | unverified |
| `RS485_TX` | — | — | unverified |
| `SWCLK` | — | — | unverified_external |
| `SWDIO` | — | — | unverified_external |
| `SW_BST` | — | — | unverified |
| `SYS_3V3` | 3.3 | 3.5 | declared_rail_limit |
| `USART1_RX` | — | — | unverified |
| `USART1_TX` | — | — | unverified |
| `USB_3V3` | 3.3 | 3.45 | declared_rail_limit |
| `USB_CC1` | — | — | unverified_external |
| `USB_CC2` | — | — | unverified_external |
| `USB_DM` | — | — | unverified_external |
| `USB_DP` | — | — | unverified_external |
| `USB_VBUS` | — | 5.25 | declared_rail_limit |
| `VDDA` | — | 3.5 | declared_rail_limit |
| `VIN_12V` | 12.0 | 12.6 | declared_rail_limit |
| `VIN_FUSED` | — | 12.6 | declared_rail_limit |
| `VIN_RAW` | — | 12.6 | declared_rail_limit |

## 2. 芯片国产平替与外围分压网络联动重算

| 稳压芯片 | 目标平替 C 编号 | 新基准 $V_{\text{ref}}$ | 目标 $V_{\text{out}}$ | 重算后上/下分压电阻 | 实际 $V_{\text{out}}$ (理论误差) |
| :---: | :---: | :---: | :---: | :---: | :---: |
| `U1` | `C89358` | `0.6V` | `3.3V` | `R1=68kΩ` / `R2=15kΩ` | `3.32V` (`0.60606060606061%`) |

## 3. 嘉立创 SMT 基础库与平替写入清单

| 位号 | 角色 | 原物料 (库类别 / 耐压) | 新物料 (库类别 / 耐压) | 工程核验依据 |
| :---: | :--- | :--- | :--- | :--- |
| `U1` | `regulator_chip_swap` | `C49375221` `MSEUP3458VIR1` (Extended Part, -) | **`C89358`** `MT2492` (Extended Part, -) | 同封装 (SOT-23-6) 芯片国产平替 |
| `R1` | `feedback_divider` | `C25967` `31.6kΩ` (Extended Part, -) | **`C23231`** `68kΩ` (Basic Part, -) | 随 U1 平替 (Vref=0.6V) 联动重算分压：31.6kΩ → 68k (±1%)，Vout=3.32V (误差 0.6061%)。稳态 ΔV=2.72 V，P=0.0001099 W，满足额定功率 0.1 W 的 50% 和最大工作电压 75 V 的 80%。 |
| `R2` | `feedback_divider` | `C25804` `10kΩ` (Basic Part, -) | **`C22809`** `15kΩ` (Basic Part, -) | 随 U1 平替 (Vref=0.6V) 联动重算分压：10kΩ → 15k (±1%)，Vout=3.32V (误差 0.6061%)。稳态 ΔV=0.6 V，P=2.424e-05 W，满足额定功率 0.1 W 的 50% 和最大工作电压 75 V 的 80%。 |
| `C1` | `hv_input_filter` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 12.6V (要求耐压 >= 22.68V)，匹配同封装 50V 嘉立创基础库 |
| `C16` | `regulator_output_bulk` | `C3015156` `1uF` (Extended Part, 16V) | **`C15849`** `1uF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |
| `C20` | `decoupling` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |
| `C21` | `decoupling` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |
| `C22` | `decoupling` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |
| `C23` | `regulator_output_bulk` | `C3015156` `1uF` (Extended Part, 16V) | **`C15849`** `1uF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |
| `C29` | `decoupling` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |
| `C30` | `regulator_output_bulk` | `C3015156` `1uF` (Extended Part, 16V) | **`C15849`** `1uF` (Basic Part, 50V) | 识别所在电源轨 3.5V (要求耐压 >= 6.5V)，匹配同封装 50V 嘉立创基础库 |

## 4. 安全护栏风险拦截与人工复核建议

| 位号 | 风险码 | 拦截原因 | 工程建议 |
| :---: | :--- | :--- | :--- |
| `SHEET1` | `DESIGNATOR_UNVERIFIED` | 位号跨器件重复，无法唯一归属网络及 PCB。 | 重编位号后再试。 |

## 5. 格式与 EDA 门禁核验

- **格式 Error 数** `0`
- **PCB 覆铜重建区域数** 2
- **ERC** 0 → 0
- **PCB DRC** 0 → 0
- **飞线** 0 → 0

## 6. PCB 器件原位核验

| PCB | 位号 | 保存后 X / Y (mil) | 旋转 (°) | 层 ID | 原位检查 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PCB1` | `C1` | `620` / `1520` | `90` | `1` | 原位回读一致 |
| `PCB1` | `C16` | `570` / `1005` | `90` | `1` | 原位回读一致 |
| `PCB1` | `C20` | `1220` / `800` | `90` | `1` | 原位回读一致 |
| `PCB1` | `C21` | `1720` / `950` | `0` | `1` | 原位回读一致 |
| `PCB1` | `C22` | `1610` / `1260` | `90` | `1` | 原位回读一致 |
| `PCB1` | `C23` | `1540` / `1260` | `90` | `1` | 原位回读一致 |
| `PCB1` | `C29` | `2260` / `1400` | `90` | `1` | 原位回读一致 |
| `PCB1` | `C30` | `2070` / `930` | `90` | `1` | 原位回读一致 |
| `PCB1` | `R1` | `930` / `1490` | `90` | `1` | 原位回读一致 |
| `PCB1` | `R2` | `1030` / `1520` | `0` | `1` | 原位回读一致 |
| `PCB1` | `U1` | `740` / `1470` | `90` | `1` | 恢复后回读一致（已补偿库封装零度方向差） |

### 已写入

- 01_Power / U1 · 保存后回读通过
- 01_Power / R1 · 保存后回读通过
- 01_Power / R2 · 保存后回读通过
- 01_Power / C1 · 保存后回读通过
- 01_Power / C16 · 保存后回读通过
- 02_MCU_USB / C20 · 保存后回读通过
- 02_MCU_USB / C21 · 保存后回读通过
- 02_MCU_USB / C22 · 保存后回读通过
- 02_MCU_USB / C23 · 保存后回读通过
- 03_Bus_Analog / C29 · 保存后回读通过
- 03_Bus_Analog / C30 · 保存后回读通过

### 已保护

- 01_Power / D1 · 已是基础库，保留
- 01_Power / R3 · 已是基础库，保留
- 01_Power / R4 · 已是基础库，保留
- 01_Power / C2 · 已是基础库，保留
- 01_Power / C4 · 已是基础库，保留
- 01_Power / C6 · 已是基础库，保留
- 01_Power / C7 · 已是基础库，保留
- 01_Power / C8 · 已是基础库，保留
- 01_Power / C11 · 已是基础库，保留
- 01_Power / C12 · 已是基础库，保留
- 01_Power / L2 · 已是基础库，保留
- 01_Power / C14 · 已是基础库，保留
- 02_MCU_USB / C17 · 已是基础库，保留
- 02_MCU_USB / C18 · 已是基础库，保留
- 02_MCU_USB / C19 · 已是基础库，保留
- 02_MCU_USB / R7 · 已是基础库，保留
- 02_MCU_USB / R8 · 已是基础库，保留
- 02_MCU_USB / R9 · 已是基础库，保留
- 02_MCU_USB / R5 · 已是基础库，保留
- 02_MCU_USB / R6 · 已是基础库，保留
- 02_MCU_USB / C24 · 已是基础库，保留
- 02_MCU_USB / C25 · 已是基础库，保留
- 02_MCU_USB / C26 · 已是基础库，保留
- 02_MCU_USB / C27 · 已是基础库，保留
- 02_MCU_USB / C28 · 已是基础库，保留
- 02_MCU_USB / C33 · 已是基础库，保留
- 02_MCU_USB / C34 · 已是基础库，保留
- 03_Bus_Analog / R11 · 已是基础库，保留
- 03_Bus_Analog / R12 · 已是基础库，保留
- 03_Bus_Analog / R13 · 已是基础库，保留
- 03_Bus_Analog / R17 · 已是基础库，保留
- 03_Bus_Analog / R14 · 已是基础库，保留
- 03_Bus_Analog / R19 · 已是基础库，保留
- 03_Bus_Analog / C31 · 已是基础库，保留

### 资料不足 / 条件缺失

- 01_Power / SHEET1 · 位号跨器件重复，无法唯一归属网络及 PCB。
- 01_Power / C9 · 预演、作用域限制或缺少合规候选
- 01_Power / C10 · 预演、作用域限制或缺少合规候选
- 01_Power / C13 · 预演、作用域限制或缺少合规候选
- 02_MCU_USB / SHEET1 · 位号跨器件重复，无法唯一归属网络及 PCB。
- 03_Bus_Analog / SHEET1 · 位号跨器件重复，无法唯一归属网络及 PCB。
- 03_Bus_Analog / R15 · 预演、作用域限制或缺少合规候选
- 03_Bus_Analog / R16 · 预演、作用域限制或缺少合规候选
- 03_Bus_Analog / C3 · 预演、作用域限制或缺少合规候选
- 03_Bus_Analog / C32 · 预演、作用域限制或缺少合规候选

### 类型未覆盖

- 01_Power / J1 · 未参与本次自动替换
- 01_Power / F1 · 未参与本次自动替换
- 01_Power / L1 · 未参与本次自动替换
- 01_Power / U2 · 未参与本次自动替换
- 02_MCU_USB / U3 · 未参与本次自动替换
- 02_MCU_USB / Y1 · 未参与本次自动替换
- 02_MCU_USB / J3 · 未参与本次自动替换
- 02_MCU_USB / J4 · 未参与本次自动替换
- 02_MCU_USB / J8 · 未参与本次自动替换
- 02_MCU_USB / U4 · 未参与本次自动替换
- 02_MCU_USB / U5 · 未参与本次自动替换
- 02_MCU_USB / U6 · 未参与本次自动替换
- 02_MCU_USB / J2 · 未参与本次自动替换
- 02_MCU_USB / D2 · 未参与本次自动替换
- 03_Bus_Analog / U7 · 未参与本次自动替换
- 03_Bus_Analog / J5 · 未参与本次自动替换
- 03_Bus_Analog / U8 · 未参与本次自动替换
- 03_Bus_Analog / J6 · 未参与本次自动替换
- 03_Bus_Analog / J7 · 未参与本次自动替换
- 03_Bus_Analog / U9 · 未参与本次自动替换

## 电源兼容性 · 一阶计算与实测边界

```json
{
  "U1": {
    "regulator": "U1",
    "sources": [
      "MSKSEMI MSEUP3458VIR1 C49375221 PDF pp.3–4, TA=25°C, VIN 4–18 V (feedback test)",
      "Aerosemi MT2492 Rev1.0/V2.1 C89358 WJ202107 pp.2–3, TA=25°C, VIN 4.5–16 V (operating)"
    ],
    "checks": {
      "pinout_compatibility": {
        "status": "PASS",
        "formula": "old[pin] = new[pin]",
        "conclusion": "按物理脚号比较 C49375221 → C89358，共 6 脚",
        "pins": [
          {
            "pin": "1",
            "old": "BST",
            "new": "BST",
            "net": "SW_BST"
          },
          {
            "pin": "2",
            "old": "GND",
            "new": "GND",
            "net": "GND"
          },
          {
            "pin": "3",
            "old": "FB",
            "new": "FB",
            "net": "DCDC_FB"
          },
          {
            "pin": "4",
            "old": "EN",
            "new": "EN",
            "net": "EN_3V3"
          },
          {
            "pin": "5",
            "old": "VIN",
            "new": "VIN",
            "net": "VIN_12V"
          },
          {
            "pin": "6",
            "old": "SW",
            "new": "SW",
            "net": "DCDC_SW"
          }
        ]
      },
      "footprint_and_pad_contact": {
        "status": "PASS",
        "formula": "同号焊盘中心偏移 ≤10 mil，重叠 ≥50%，铜线端点余量 ≥1 mil",
        "conclusion": "旋转 0° → 90°，重开后 6 脚接触通过",
        "contacts": [
          {
            "ref": "U1",
            "pin": "3",
            "shift_mil": 7.912001011122202,
            "overlap": 0.7134008207410419,
            "endpoint_margins_mil": [
              3.068500000000004
            ]
          },
          {
            "ref": "U1",
            "pin": "2",
            "shift_mil": 7.912001011122202,
            "overlap": 0.7134008207410419,
            "endpoint_margins_mil": [
              10.468500000000095
            ]
          },
          {
            "ref": "U1",
            "pin": "1",
            "shift_mil": 7.912001011122202,
            "overlap": 0.7134008207410419,
            "endpoint_margins_mil": [
              9.868499999999958
            ]
          },
          {
            "ref": "U1",
            "pin": "6",
            "shift_mil": 7.90800101163374,
            "overlap": 0.7134827172880198,
            "endpoint_margins_mil": [
              9.344499999999961
            ]
          },
          {
            "ref": "U1",
            "pin": "5",
            "shift_mil": 7.908001011633739,
            "overlap": 0.7134827172880198,
            "endpoint_margins_mil": [
              7.4764999999999056
            ]
          },
          {
            "ref": "U1",
            "pin": "4",
            "shift_mil": 7.908001011633739,
            "overlap": 0.7134827172880198,
            "endpoint_margins_mil": [
              8.068500000000004
            ]
          }
        ],
        "rotation_deg": [
          0,
          90
        ]
      },
      "pin_voltage_limits": {
        "status": "PASS",
        "formula": "声明上界 ≤ 已知推荐上限及绝对最大值",
        "conclusion": "VIN / EN / FB 逐脚上界，空值表示缺少证据",
        "pins": [
          {
            "name": "VIN",
            "pin": "5",
            "net": "VIN_12V",
            "operating_max_v": 16.0,
            "absolute_max_v": 17.0,
            "upper_v": 12.6,
            "source": "declared_rail_limit",
            "status": "PASS"
          },
          {
            "name": "EN",
            "pin": "4",
            "net": "EN_3V3",
            "operating_max_v": null,
            "absolute_max_v": 17.0,
            "upper_v": 3.5,
            "source": "declared_rail_limit",
            "status": "PASS"
          },
          {
            "name": "FB",
            "pin": "3",
            "net": "DCDC_FB",
            "operating_max_v": null,
            "absolute_max_v": 6.0,
            "upper_v": 0.83,
            "source": "declared_rail_limit",
            "status": "PASS"
          }
        ]
      },
      "nominal_vout_error": {
        "status": "PASS",
        "formula": "Vout=Vref·(1+Rt/Rb), |Vout/target−1| < 1%",
        "conclusion": "名义输出 3.320 V，误差 0.6061%",
        "resistors_ohm": [
          68000.0,
          15000.0
        ],
        "target_v": 3.3,
        "actual_v": 3.32,
        "error_pct": 0.60606060606061,
        "vref_v": 0.6
      },
      "worst_case_vout_window": {
        "status": "PASS",
        "formula": "25°C Vref_min/max·[1+Rt·(1∓tt)/(Rb·(1±tb))]，仅直流分压误差",
        "conclusion": "25°C 窗口 [3.2411, 3.4762] V → [3.2008, 3.4424] V，SYS_3V3 上界 3.5 V",
        "old_window_v": [
          3.2410637623762377,
          3.4762189898989897
        ],
        "new_window_v": [
          3.2008158415841583,
          3.442448484848485
        ],
        "rail": "SYS_3V3",
        "upper_v": 3.5,
        "lower_v": null,
        "source": "declared_rail_limit",
        "old_resistors_ohm": [
          31600.0,
          10000.0
        ],
        "new_resistors_ohm": [
          68000.0,
          15000.0
        ],
        "old_tol_pct": [
          1.0,
          1.0
        ],
        "new_tol_pct": [
          1.0,
          1.0
        ],
        "old_vref_v": [
          0.791,
          0.807,
          0.823
        ],
        "new_vref_v": [
          0.588,
          0.6,
          0.612
        ]
      },
      "switching_freq_and_inductor_ripple": {
        "status": "REVIEW_REQUIRED",
        "formula": "CCM ΔIL≈Vo·(1−Vo/Vin)/(L·fs)，同目标电压比较",
        "conclusion": "纹波 0.364 → 0.848 A，2.33×，须核对 Isat、峰值负载并实测纹波和瞬态",
        "inductors": [
          "L1"
        ],
        "inductance_h": 4.7e-06,
        "switching_hz": [
          1400000,
          600000
        ],
        "vin_hint_v": 12.0,
        "target_v": 3.3,
        "ripple_pp_a": [
          0.3636018237082067,
          0.848404255319149
        ],
        "ratio": 2.3333333333333335,
        "vin_upper_v": 12.6,
        "ripple_at_upper_a": [
          0.3701693443334781,
          0.8637284701114489
        ]
      },
      "feedforward_compensation_shift": {
        "status": "REVIEW_REQUIRED",
        "formula": "fz≈1/(2π·Rt·ΣCff)",
        "conclusion": "C13 前馈零点 229 → 106 kHz，须台架核验环路补偿",
        "capacitors": [
          "C13"
        ],
        "total_f": 2.1999999999999998e-11,
        "zero_hz": [
          228934.037819182,
          106386.99404538459
        ],
        "top_ohm": [
          31600.0,
          68000.0
        ]
      },
      "loop_dynamic_stability": {
        "status": "REVIEW_REQUIRED",
        "formula": "无环路增益或相位裕量实测数据",
        "conclusion": "须台架实测启动、纹波、负载阶跃与温升，未做 SPICE 仿真"
      }
    },
    "summary": [
      "U1 PASS · 按物理脚号比较 C49375221 → C89358，共 6 脚",
      "U1 PASS · 旋转 0° → 90°，重开后 6 脚接触通过",
      "U1 PASS · VIN / EN / FB 逐脚上界，空值表示缺少证据",
      "U1 PASS · 名义输出 3.320 V，误差 0.6061%",
      "U1 PASS · 25°C 窗口 [3.2411, 3.4762] V → [3.2008, 3.4424] V，SYS_3V3 上界 3.5 V",
      "U1 REVIEW_REQUIRED · 纹波 0.364 → 0.848 A，2.33×，须核对 Isat、峰值负载并实测纹波和瞬态",
      "U1 REVIEW_REQUIRED · C13 前馈零点 229 → 106 kHz，须台架核验环路补偿",
      "U1 REVIEW_REQUIRED · 须台架实测启动、纹波、负载阶跃与温升，未做 SPICE 仿真"
    ],
    "status": "REVIEW_REQUIRED"
  }
}
```

## 分阶段门禁

```json
{
  "baseline": {
    "observed": true,
    "ERC": 0,
    "PCB DRC": 0,
    "飞线": 0
  },
  "after_save": {
    "observed": true,
    "format": {
      "ok": true,
      "expected_files": [
        "pcb/PCB1.epcb2",
        "sch/Schematic1/01_Power.esch2",
        "sch/Schematic1/02_MCU_USB.esch2",
        "sch/Schematic1/03_Bus_Analog.esch2",
        "sch/Schematic1/Schematic1.ecfg"
      ],
      "validated_files": [
        "pcb/PCB1.epcb2",
        "sch/Schematic1/01_Power.esch2",
        "sch/Schematic1/02_MCU_USB.esch2",
        "sch/Schematic1/03_Bus_Analog.esch2",
        "sch/Schematic1/Schematic1.ecfg"
      ],
      "files": [
        {
          "file": "pcb/PCB1.epcb2",
          "ok": true,
          "errors": 0,
          "warnings": 4,
          "problems": [
            {
              "severity": "warning",
              "code": "SCHEMA_REQUIRED",
              "message": "缺少必填字段 \"preferenceConfig\"",
              "expected": "该字段必填（类型里没有 ? 或 | undefined）",
              "field": "preferenceConfig",
              "docIndex": 104,
              "docUuid": "1f2a57cb6d384299",
              "docType": "PCB",
              "recordIndex": 3688,
              "fileLine": 3689,
              "offset": 1064173,
              "type": "PREFERENCE",
              "id": "PREFERENCE"
            },
            {
              "severity": "warning",
              "code": "SCHEMA_REQUIRED",
              "message": "缺少必填字段 \"display\"",
              "expected": "该字段必填（类型里没有 ? 或 | undefined）",
              "field": "display",
              "docIndex": 104,
              "docUuid": "1f2a57cb6d384299",
              "docType": "PCB",
              "recordIndex": 3693,
              "fileLine": 3694,
              "offset": 1066149,
              "type": "PRIMITIVE",
              "id": "[\"PRIMITIVE\",\"DRC\",0]"
            },
            {
              "severity": "warning",
              "code": "SCHEMA_REQUIRED",
              "message": "缺少必填字段 \"display\"",
              "expected": "该字段必填（类型里没有 ? 或 | undefined）",
              "field": "display",
              "docIndex": 104,
              "docUuid": "1f2a57cb6d384299",
              "docType": "PCB",
              "recordIndex": 3694,
              "fileLine": 3695,
              "offset": 1066239,
              "type": "PRIMITIVE",
              "id": "[\"PRIMITIVE\",\"PROHIBITEDREGION\",0]"
            },
            {
              "severity": "warning",
              "code": "SCHEMA_REQUIRED",
              "message": "缺少必填字段 \"display\"",
              "expected": "该字段必填（类型里没有 ? 或 | undefined）",
              "field": "display",
              "docIndex": 104,
              "docUuid": "1f2a57cb6d384299",
              "docType": "PCB",
              "recordIndex": 3695,
              "fileLine": 3696,
              "offset": 1066342,
              "type": "PRIMITIVE",
              "id": "[\"PRIMITIVE\",\"PARTITION\",0]"
            },
            {
              "severity": "info",
              "code": "REF_UNVERIFIABLE",
              "message": "META.board=\"bbe2684dc5484db0\" 指向工程内另一份文档；本文件不含该文档，无法校验",
              "field": "board",
              "value": "bbe2684dc5484db0",
              "docIndex": 104,
              "docUuid": "1f2a57cb6d384299",
              "docType": "PCB",
              "recordIndex": 3552,
              "fileLine": 3553,
              "offset": 1034281,
              "type": "META",
              "id": "META"
            }
          ]
        },
        {
          "file": "sch/Schematic1/01_Power.esch2",
          "ok": true,
          "errors": 0,
          "warnings": 1,
          "problems": [
            {
              "severity": "warning",
              "code": "COMPANION_MISSING",
              "message": "SCH_PAGE 文档段缺少 CANVAS",
              "hint": "生成的格式应包含 DOCHEAD → CANVAS → 其他图元；缺 CANVAS 时编辑器使用缺省画布配置。",
              "docIndex": 54,
              "docUuid": "47618e4c259a47ba",
              "docType": "SCH_PAGE"
            },
            {
              "severity": "info",
              "code": "REF_UNVERIFIABLE",
              "message": "META.schematic=\"e4d26de76f3b4b41\" 指向工程内另一份文档；本文件不含该文档，无法校验",
              "field": "schematic",
              "value": "e4d26de76f3b4b41",
              "docIndex": 54,
              "docUuid": "47618e4c259a47ba",
              "docType": "SCH_PAGE",
              "recordIndex": 1054,
              "fileLine": 1055,
              "offset": 345931,
              "type": "META",
              "id": "META"
            }
          ]
        },
        {
          "file": "sch/Schematic1/02_MCU_USB.esch2",
          "ok": true,
          "errors": 0,
          "warnings": 1,
          "problems": [
            {
              "severity": "warning",
              "code": "COMPANION_MISSING",
              "message": "SCH_PAGE 文档段缺少 CANVAS",
              "hint": "生成的格式应包含 DOCHEAD → CANVAS → 其他图元；缺 CANVAS 时编辑器使用缺省画布配置。",
              "docIndex": 59,
              "docUuid": "8591a392828b4707",
              "docType": "SCH_PAGE"
            },
            {
              "severity": "info",
              "code": "REF_UNVERIFIABLE",
              "message": "META.schematic=\"e4d26de76f3b4b41\" 指向工程内另一份文档；本文件不含该文档，无法校验",
              "field": "schematic",
              "value": "e4d26de76f3b4b41",
              "docIndex": 59,
              "docUuid": "8591a392828b4707",
              "docType": "SCH_PAGE",
              "recordIndex": 2349,
              "fileLine": 2350,
              "offset": 739218,
              "type": "META",
              "id": "META"
            }
          ]
        },
        {
          "file": "sch/Schematic1/03_Bus_Analog.esch2",
          "ok": true,
          "errors": 0,
          "warnings": 1,
          "problems": [
            {
              "severity": "warning",
              "code": "COMPANION_MISSING",
              "message": "SCH_PAGE 文档段缺少 CANVAS",
              "hint": "生成的格式应包含 DOCHEAD → CANVAS → 其他图元；缺 CANVAS 时编辑器使用缺省画布配置。",
              "docIndex": 41,
              "docUuid": "839f4458a6f9482b",
              "docType": "SCH_PAGE"
            },
            {
              "severity": "info",
              "code": "REF_UNVERIFIABLE",
              "message": "META.schematic=\"e4d26de76f3b4b41\" 指向工程内另一份文档；本文件不含该文档，无法校验",
              "field": "schematic",
              "value": "e4d26de76f3b4b41",
              "docIndex": 41,
              "docUuid": "839f4458a6f9482b",
              "docType": "SCH_PAGE",
              "recordIndex": 1011,
              "fileLine": 1012,
              "offset": 329671,
              "type": "META",
              "id": "META"
            }
          ]
        },
        {
          "file": "sch/Schematic1/Schematic1.ecfg",
          "ok": true,
          "errors": 0,
          "warnings": 0,
          "problems": [
            {
              "severity": "info",
              "code": "CRLF_DETECTED",
              "message": "文件使用 CRLF 行尾",
              "hint": "读取端兼容 CRLF，但协议写出恒为 LF（\"|\\n\"）；外部工具改写文件后建议归一。"
            },
            {
              "severity": "info",
              "code": "REF_UNVERIFIABLE",
              "message": "META.board=\"bbe2684dc5484db0\" 指向工程内另一份文档；本文件不含该文档，无法校验",
              "field": "board",
              "value": "bbe2684dc5484db0",
              "docIndex": 0,
              "docUuid": "e4d26de76f3b4b41",
              "docType": "SCH",
              "recordIndex": 1,
              "fileLine": 2,
              "offset": 208,
              "type": "META",
              "id": "META"
            }
          ]
        }
      ]
    },
    "page_order_anchors": [
      {
        "file": "sch/Schematic1/01_Power.esch2",
        "page": "47618e4c259a47ba",
        "ticket": 2,
        "saved_client": "9f44b06ca0f423dc#api-place",
        "original_client": "9071e93fb4b4356d"
      },
      {
        "file": "sch/Schematic1/02_MCU_USB.esch2",
        "page": "8591a392828b4707",
        "ticket": 2,
        "saved_client": "9f44b06ca0f423dc#api-place",
        "original_client": "9071e93fb4b4356d"
      },
      {
        "file": "sch/Schematic1/03_Bus_Analog.esch2",
        "page": "839f4458a6f9482b",
        "ticket": 2,
        "saved_client": "9f44b06ca0f423dc#api-place",
        "original_client": "9071e93fb4b4356d"
      }
    ],
    "ERC": 0,
    "PCB DRC": 0,
    "飞线": 0
  },
  "after_reopen": {
    "observed": true,
    "ERC": 0,
    "PCB DRC": 0,
    "飞线": 0
  },
  "after_rollback": {
    "observed": false
  }
}
```

## 电阻压差与额定值核验

```json
{
  "R1": {
    "status": "verified",
    "delta_v": 2.7199999999999998,
    "passed": true,
    "reason": "稳态 ΔV=2.72 V，P=0.0001099 W，满足额定功率 0.1 W 的 50% 和最大工作电压 75 V 的 80%。"
  },
  "R2": {
    "status": "verified",
    "delta_v": 0.6,
    "passed": true,
    "reason": "稳态 ΔV=0.6 V，P=2.424e-05 W，满足额定功率 0.1 W 的 50% 和最大工作电压 75 V 的 80%。"
  }
}
```

## 位置级敏感电容复核

```json
{
  "C9": {
    "review_required": true,
    "sensitive_role": "regulator_output_bulk",
    "anchors": [
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
    "schematic_name": "Schematic1",
    "page_name": "01_Power",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "GND"
    }
  },
  "C10": {
    "review_required": true,
    "sensitive_role": "regulator_output_bulk",
    "anchors": [
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
    "schematic_name": "Schematic1",
    "page_name": "01_Power",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "GND"
    }
  },
  "C13": {
    "review_required": true,
    "sensitive_role": "feedback_feedforward",
    "anchors": [
      "U1.3 (FB)",
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "核对原厂前馈容值、公差、介质与闭环补偿要求。",
    "schematic_name": "Schematic1",
    "page_name": "01_Power",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "DCDC_FB"
    }
  },
  "C11": {
    "review_required": true,
    "sensitive_role": "regulator_output_bulk",
    "anchors": [
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
    "schematic_name": "Schematic1",
    "page_name": "01_Power",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "GND"
    }
  },
  "C16": {
    "review_required": true,
    "sensitive_role": "regulator_output_bulk",
    "anchors": [
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
    "schematic_name": "Schematic1",
    "page_name": "01_Power",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "GND"
    }
  },
  "C17": {
    "review_required": true,
    "sensitive_role": "crystal_load",
    "anchors": [
      "Y1.1"
    ],
    "review_conditions": "核对晶体负载容值、公差和板级寄生参数。",
    "schematic_name": "Schematic1",
    "page_name": "02_MCU_USB",
    "pin_nets": {
      "1": "OSC_IN",
      "2": "GND"
    }
  },
  "C18": {
    "review_required": true,
    "sensitive_role": "crystal_load",
    "anchors": [
      "Y1.3"
    ],
    "review_conditions": "核对晶体负载容值、公差和板级寄生参数。",
    "schematic_name": "Schematic1",
    "page_name": "02_MCU_USB",
    "pin_nets": {
      "1": "OSC_OUT",
      "2": "GND"
    }
  },
  "C19": {
    "review_required": true,
    "sensitive_role": "startup_reset_rc",
    "anchors": [
      "U3.7 (NRST)"
    ],
    "review_conditions": "核对启动和复位时序、容差及实际充放电时间。",
    "schematic_name": "Schematic1",
    "page_name": "02_MCU_USB",
    "pin_nets": {
      "1": "NRST",
      "2": "GND"
    }
  },
  "C23": {
    "review_required": true,
    "sensitive_role": "regulator_output_bulk",
    "anchors": [
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
    "schematic_name": "Schematic1",
    "page_name": "02_MCU_USB",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "GND"
    }
  },
  "C30": {
    "review_required": true,
    "sensitive_role": "regulator_output_bulk",
    "anchors": [
      "U1.6 (SW) → L1"
    ],
    "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
    "schematic_name": "Schematic1",
    "page_name": "03_Bus_Analog",
    "pin_nets": {
      "1": "SYS_3V3",
      "2": "GND"
    }
  }
}
```

## 审批复核确认

```json
{
  "C16": {
    "group_id": "basic-C16",
    "sensitive_role": "regulator_output_bulk",
    "source": "selection_ack_review",
    "evidence": {
      "review_required": true,
      "sensitive_role": "regulator_output_bulk",
      "anchors": [
        "U1.6 (SW) → L1"
      ],
      "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
      "schematic_name": "Schematic1",
      "page_name": "01_Power",
      "pin_nets": {
        "1": "SYS_3V3",
        "2": "GND"
      }
    }
  },
  "C23": {
    "group_id": "basic-C23",
    "sensitive_role": "regulator_output_bulk",
    "source": "selection_ack_review",
    "evidence": {
      "review_required": true,
      "sensitive_role": "regulator_output_bulk",
      "anchors": [
        "U1.6 (SW) → L1"
      ],
      "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
      "schematic_name": "Schematic1",
      "page_name": "02_MCU_USB",
      "pin_nets": {
        "1": "SYS_3V3",
        "2": "GND"
      }
    }
  },
  "C30": {
    "group_id": "basic-C30",
    "sensitive_role": "regulator_output_bulk",
    "source": "selection_ack_review",
    "evidence": {
      "review_required": true,
      "sensitive_role": "regulator_output_bulk",
      "anchors": [
        "U1.6 (SW) → L1"
      ],
      "review_conditions": "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。",
      "schematic_name": "Schematic1",
      "page_name": "03_Bus_Analog",
      "pin_nets": {
        "1": "SYS_3V3",
        "2": "GND"
      }
    }
  }
}
```
