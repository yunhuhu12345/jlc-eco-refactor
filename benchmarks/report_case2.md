# 工程重构与安全降额核验报告：`case2_dcdc_chip_swap`

- **工程路径**：`D:/jlc-eco-refactor/.jlc_backups/e2e_verify/case2_dcdc_chip_swap`
- **执行模式**：`已写入并闭环验证`
- **推理模型**：`DeterministicFallback / heuristic-v1` (耗时 `0.3 ms`)
- **预计单次 SMT 节省扩展库换料费**：**¥80.00** （消除 `4` 种扩展库物料，共替换 `4` 个位号）

## 1. 拓扑供电轨电压推理结果

| 网络名称 | 推理工作电压 (V) | 安全电容额定耐压下限 (V) |
| :--- | :---: | :---: |
| `GND` | `0V` | `0V` |
| `VIN_12V` | `12V` | `21.6V` |
| `VOUT_3V3` | `3.3V` | `6.3V` |

## 2. 芯片国产平替与外围分压网络联动重算

| 稳压芯片 | 目标平替 C 编号 | 新基准 $V_{\text{ref}}$ | 目标 $V_{\text{out}}$ | 重算后上/下分压电阻 | 实际 $V_{\text{out}}$ (理论误差) |
| :---: | :---: | :---: | :---: | :---: | :---: |
| `U1` | `C89358` | `0.6V` | `3.3V` | `R1=68k` / `R2=15k` | `3.32V` (`0.6061%`) |

## 3. 嘉立创 SMT 基础库与平替写入清单

| 位号 | 角色 | 原物料 (库类别 / 耐压) | 新物料 (库类别 / 耐压) | 工程核验依据 |
| :---: | :--- | :--- | :--- | :--- |
| `U1` | `regulator_chip_swap` | `C558426` `TPMP1470GJ-Z` (Extended Part, -) | **`C89358`** `MT2492` (Extended Part, -) | 同封装 (SOT-23-6) 芯片国产平替 |
| `R1` | `feedback_divider` | `C325735` `33kΩ` (Extended Part, -) | **`C23231`** `68kΩ` (Basic Part, -) | 随 U1 平替 (Vref=0.6V) 联动重算分压: 33kΩ -> 68k (±1%), Vout=3.32V (误差 0.6061%) |
| `R2` | `feedback_divider` | `C2073738` `10kΩ` (Extended Part, -) | **`C22809`** `15kΩ` (Basic Part, -) | 随 U1 平替 (Vref=0.6V) 联动重算分压: 10kΩ -> 15k (±1%), Vout=3.32V (误差 0.6061%) |
| `C1` | `hv_input_filter` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 12V (要求耐压 >= 21.6V)，匹配同封装 50V 嘉立创基础库 |
| `C2` | `decoupling` | `C3015156` `1uF` (Extended Part, 16V) | **`C15849`** `1uF` (Basic Part, 50V) | 识别所在电源轨 3.3V (要求耐压 >= 6.3V)，匹配同封装 50V 嘉立创基础库 |

## 5. `format validate` 与无头 ERC / PCB DRC 闭环核验

- **`.eprj3` 源文件格式校验**：共校验 `2` 个源文件，格式 Error 数 = `0`
- **原理图 ERC Error 数**：重构前 `0` $\rightarrow$ 重构后 `0`
- **PCB DRC 违规项数**：重构前 `12` $\rightarrow$ 重构后 `12`
