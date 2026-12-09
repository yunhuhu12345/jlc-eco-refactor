# 工程重构与安全降额核验报告：`case4_industrial_power_mcu`

- **工程路径**：`D:/jlc-eco-refactor/.jlc_backups/host_run_openai_case4`
- **执行模式**：`Codex 宿主直驱，EDA 副本写入并闭环验证`
- **推理模型**：`OpenAI / gpt-6.2-sol`（采用本次 Codex 聊天配置，宿主耗时和 Token 用量未采集）
- **预计单次 SMT 节省扩展库换料费**：**¥60.00** （消除 `3` 种扩展库物料，共替换 `3` 个位号）

## 1. 拓扑供电轨电压推理结果

| 网络名称 | 推理工作电压 (V) | 安全电容额定耐压下限 (V) |
| :--- | :---: | :---: |
| `GND` | `0V` | `0V` |
| `MID_RAIL` | `5V` | `9V` |
| `PWR_IN` | `24V` | `43.2V` |
| `PWR_PROT` | `24V` | `43.2V` |
| `SYS_VDD` | `3.3V` | `6.3V` |

## 2. 嘉立创 SMT 基础库与平替写入清单

| 位号 | 角色 | 原物料 (库类别 / 耐压) | 新物料 (库类别 / 耐压) | 工程核验依据 |
| :---: | :--- | :--- | :--- | :--- |
| `R2` | `feedback_divider` | `C2073738` `10kΩ` (Extended Part, -) | **`C25804`** `10kΩ` (Basic Part, -) | 角色 feedback_divider，匹配同封装 (0603) ±1% 嘉立创基础库 |
| `C2` | `signal_coupling` | `C466768` `100nF` (Extended Part, 25V) | **`C14663`** `100nF` (Basic Part, 50V) | 自举端对开关端按 6 V 差分上限校核（要求耐压 ≥ 10.8 V），匹配同封装 50V 嘉立创基础库 |
| `C6` | `decoupling` | `C3015156` `1uF` (Extended Part, 16V) | **`C15849`** `1uF` (Basic Part, 50V) | 识别所在电源轨 3.3V (要求耐压 >= 6.3V)，匹配同封装 50V 嘉立创基础库 |

## 3. 安全护栏风险拦截与人工复核建议

| 位号 | 风险码 | 拦截原因 | 工程建议 |
| :---: | :--- | :--- | :--- |
| `C1` | `DERATING_UNAVAILABLE` | C1 为 10 µF / 1206，按 27.5 V 设计上限计算，要求至少 49.5 V。本次自动候选检索未命中。 | 保留原 50 V 器件。另行按 C 编号核对到 C13585 为 10 µF / 50 V / 1206 基础库件，本次写入未采用该候选。 |
| `C4` | `DERATING_UNAVAILABLE` | C4 是串联补偿支路的 150 pF C0G 电容，本次自动候选检索未命中。 | 保留原 C0G 器件及补偿网络。 |

## 4. `format validate` 与无头 ERC / PCB DRC 闭环核验

- **`.eprj3` 源文件格式校验**：共校验 `2` 个源文件，格式 Error 数 = `0`
- **原理图 ERC Error 数**：重构前 `0` $\rightarrow$ 重构后 `0`
- **PCB DRC 违规项数**：重构前 `57` $\rightarrow$ 重构后 `57`

## 5. PCB 器件原位核验

| PCB | 位号 | 保存后 X / Y (mil) | 旋转 (°) | 层 ID | 原位检查 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PCB1` | `C2` | `676.5375` / `-423.5514` | `0` | `1` | 原位回读一致 |
| `PCB1` | `C6` | `1337.9865` / `-2228.6439` | `0` | `1` | 原位回读一致 |
| `PCB1` | `R2` | `92.325` / `-2146.9939` | `0` | `1` | 恢复后回读一致 |

## 6. 模型推理依据与独立回读

- 嘉立创 EDA 专业版 v4.1.126 半离线模式。样例包含 20 件系统库器件，逐位号回读官方 C 编号和已连接引脚网络。单独运行基于网络名的规则，仅识别出 `GND = 0 V`。
- `PWR_IN` 接 SMBJ24A 的阴极和 TPS26600 的输入。SMBJ24A 的 24 V 反向工作电压与约 26.18 V 的标称过压切断设计支持 24 V 名义工况，正常导通时 `PWR_PROT` 随输入。按两颗 1% 电阻、比较器阈值上限及漏电估算，静态切断上限约 27.5 V。 [SMBJ24A 资料](https://www.lcsc.com/product-detail/TVS_Littelfuse_C224017.html) · [TPS26600 数据手册](https://www.ti.com/lit/ds/symlink/tps2660.pdf)
- 从网表追踪 MP1584EN 的 4 脚到 `BUCK_FB`。上臂 R4 210 kΩ 接 `MID_RAIL`，下臂 R5 40.2 kΩ 接地，按典型基准计算 `0.8 × (1 + 210/40.2) = 4.979 V`。2 脚留空，使用芯片内部约 3 V 上拉。自举电容跨接 BST 和 SW，9 脚散热焊盘接地。 [MP1584 数据手册](https://www.monolithicpower.com/en/documentview/productdocument/index/version/2/document_type/Datasheet/lang/en/sku/MP1584EN-LF-Z/document_id/204/)
- AMS1117-3.3 的输出和散热焊盘连接 `SYS_VDD`，再供给 ATtiny202。按 5 V 输入、3.3 V 输出及 50 mA 示例负载计算，LDO 线性压差功耗约 85 mW。按所用 LDO 手册，实物工作点应满足 10 mA 最小负载要求。 [AMS1117-3.3 数据手册](https://datasheet.lcsc.com/datasheet/pdf/e6935943fc6b1bbf350a1a0f3e90dc4a.pdf?productCode=C6186)
- 重开副本后，原理图和 PCB 中的 C2、C6、R2 均回读为新物料。独立比较全部 20 个 PCB 位号及每个已连接焊盘，X/Y、旋转和层全部一致。R2 在导入后触发了原位恢复。
- 以 `--lenient true` 单独复验两个源文件，格式 0 错误、5 条警告。ERC 为 0 错误，警告数 1 → 1。PCB DRC 按规则、位号、脚号、网络逐项比对，仍为相同的 57 项 `No Connection`，新增 0 项。
- 该未布线样例用于 EDA 软件闭环。瞬态尖峰、上电时序、环路稳定性和温升需要在实际布局布线后做硬件验证。 [自动归档的模型审计 JSON](./logs/20261209_191428_OpenAI_gpt-6.2-sol.json)
