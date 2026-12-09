# 工程重构与安全降额核验报告：`case1_multirail_costdown`

- **工程路径**：`D:/jlc-eco-refactor/.jlc_backups/e2e_verify/case1_multirail_costdown`
- **执行模式**：`已写入并闭环验证`
- **推理模型**：`DeterministicFallback / heuristic-v1` (耗时 `0.24 ms`)
- **预计单次 SMT 节省扩展库换料费**：**¥80.00** （消除 `4` 种扩展库物料，共替换 `5` 个位号）

## 1. 拓扑供电轨电压推理结果

| 网络名称 | 推理工作电压 (V) | 安全电容额定耐压下限 (V) |
| :--- | :---: | :---: |
| `GND` | `0V` | `0V` |
| `VBUS_5V` | `5V` | `9V` |
| `VCC_3V3` | `3.3V` | `6.3V` |
| `VIN_24V` | `24V` | `43.2V` |

## 3. 嘉立创 SMT 基础库与平替写入清单

| 位号 | 角色 | 原物料 (库类别 / 耐压) | 新物料 (库类别 / 耐压) | 工程核验依据 |
| :---: | :--- | :--- | :--- | :--- |
| `C1` | `hv_input_filter` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 24V (要求耐压 >= 43.2V)，匹配同封装 50V 嘉立创基础库 |
| `C2` | `decoupling` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 识别所在电源轨 5V (要求耐压 >= 9V)，匹配同封装 50V 嘉立创基础库 |
| `C3` | `decoupling` | `C3015156` `1uF` (Extended Part, 16V) | **`C15849`** `1uF` (Basic Part, 50V) | 识别所在电源轨 3.3V (要求耐压 >= 6.3V)，匹配同封装 50V 嘉立创基础库 |
| `R1` | `pull_up_down` | `C2073738` `10kΩ` (Extended Part, -) | **`C25804`** `10kΩ` (Basic Part, -) | 角色 pull_up_down，匹配同封装 (0603) ±1% 嘉立创基础库 |
| `R2` | `pull_up_down` | `C2904521` `4.7kΩ` (Extended Part, -) | **`C23162`** `4.7kΩ` (Basic Part, -) | 角色 pull_up_down，匹配同封装 (0603) ±1% 嘉立创基础库 |

## 5. `format validate` 与无头 ERC / PCB DRC 闭环核验

- **`.eprj3` 源文件格式校验**：共校验 `2` 个源文件，格式 Error 数 = `0`
- **原理图 ERC Error 数**：重构前 `0` $\rightarrow$ 重构后 `0`
- **PCB DRC 违规项数**：重构前 `6` $\rightarrow$ 重构后 `6`
