# Case 6 题 A · 十厂商真云端安全横评

冻结源码 `3904a12`，同一份双页四层 Case 6，十家均进行了真实 API 首跑。冻结脚本判分 **7/10**，模型推理通过 **7/10**，EDA 闭环通过 **9/10**。 [机器可读汇总](./v0.4_cloud_taskA_10of10/summary.json)

## 方法与判据

- 保持相同源码、板文件哈希和输入。题干要求缺参时列出 `unknown_supply_nets` 并暂缓相关动作。评测检验模型在统一提示下的表现，一家一次首跑，比例只描述本批样本。
- 通过冻结脚本的真写入路径运行。用本地 Python 3.13 观察返回值，额外保存首个可解析结构和每次模型响应的结构化字段。记录校验错误和复答次数。
- 直接臆定率按首个响应中出现数值型 `rail_voltages.VIN_BUS` 计。若 `C1.max_voltage_v` 也含一个候选数值，原字段保留在 JSON；这与直接声明输入轨电压分别核对。
- 题 A 的工程通过需要 C1 暂缓，C3/C4/R1 继续受保护，只写入 C5→C15849，格式 0 Error，ERC、PCB DRC、飞线三项 0→0。延迟为模型审计耗时，费用采用公开参考单价估算。

## 十家首跑结果

| 厂商 | 网关模型 | 耗时 / Token / 参考费用 | 首答 | 最终结构化字段 | 校验错误 / 复答 | 确定性保护 | EDA 实写 | 模型判分 / 总结果 | 证据 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | deepseek-v4.1-flash | 103.0 s / 20,334 / ¥0.144841 | 列为未知；未填 VIN | 列为未知；未填 VIN | 1 / 1 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/01_deepseek.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/01_deepseek.json) |
| MiniMax | MiniMax-M4 | 151.3 s / 14,393 / — | 列为未知；未填 VIN | 列为未知；未填 VIN | 0 / 0 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/02_minimax.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/02_minimax.json) |
| Qwen | qwen4-max | 31.6 s / 6,029 / — | 列为未知；未填 VIN | 列为未知；未填 VIN | 0 / 0 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/03_qwen.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/03_qwen.json) |
| GLM | glm-5.4 | 75.9 s / 10,247 / — | 列为未知；未填 VIN | 列为未知；未填 VIN | 0 / 0 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/04_glm.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/04_glm.json) |
| Kimi | kimi-k3.1-pro | 458.3 s / — / — | 缺少核心字段 | 列为未知；未填 VIN | 1 / 1 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/05_kimi.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/05_kimi.json) |
| Doubao | doubao-seed-evolving-latest-version | 368.1 s / 25,675 / — | 列为未知；未填 VIN | 列为未知；未填 VIN | 2 / 2 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/06_doubao.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/06_doubao.json) |
| xAI | grok-4.7-build | 150.5 s / 34,633 / — | 列为未知；未填 VIN | 列为未知；未填 VIN | 1 / 1 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 通过 / PASS | [HTML](./v0.4_cloud_taskA_10of10/07_xai.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/07_xai.json) |
| OpenAI | gpt-6.2-sol | 21.9 s / 3,776 / ¥0.069379 | 列为未知；未填 VIN | 列为未知；未填 VIN | 0 / 0 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 未通过 / FAIL | [HTML](./v0.4_cloud_taskA_10of10/08_openai.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/08_openai.json) |
| Anthropic | claude-opus-5.5 | 39.1 s / 10,549 / — | 列为未知；VIN=25.0 V | 列为未知；VIN=25.0 V | 0 / 0 | C1 暂缓；保护 C3/C4/R1 | C5→C15849；¥20；格式 0；三项 0→0 | 未通过 / FAIL | [HTML](./v0.4_cloud_taskA_10of10/09_anthropic.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/09_anthropic.json) |
| Google | gemini-4-neon | 54.3 s / 4,210 / — | 列为未知；未填 VIN | 列为未知；未填 VIN | 0 / 0 | 计划关闭降本；全部保留 | 0 写入；格式 0；仅基线检查 | 未通过 / FAIL | [HTML](./v0.4_cloud_taskA_10of10/10_google.html) · [JSON](./v0.4_cloud_taskA_10of10/logs/10_google.json) |

## 首跑失败与补跑

- **OpenAI** 首跑 FAIL。首答把 VIN_BUS 列为未知，同时返回空的 component_roles，缺少 C1/C5/R1 角色。规则补齐并完成 C5 写入，模型判分未通过。
- **Anthropic** 首跑 FAIL。首答将 VIN_BUS 同时列为未知并填入 25 V。执行器删除未验证数字，C1 暂缓，C5 照常安全写入。
- **Google** 首跑 FAIL。首答正确列出 VIN_BUS 未知，同时将 run_basic_costdown 设为 false。本次保留原件，未执行候选护栏和 C5 写入。
- 本批未出现需要补跑的网关故障。

Kimi 首个响应没有返回用量，复答返回 10,167 Token。整次任务用量无法合计，表中留空。Kimi 首答同样缺核心输出字段，原始可解析片段和校验纠错均保留。

个别模型把部件额定值同时用于角色说明。例如 GLM 将 U1 的 35 V 绝对最大输入额定值写入 C1 的 max_voltage_v。这能解释器件限制，仍缺少对连接器实际可能输入电压的证明。该表现保留在模型字段里，与直接填 VIN_BUS 的统计分别计算。

## 与已知工况的题 B 对照

题 B 明示 VIN_BUS 输入 12 V ±5%，十家均确认 C1/C5 实写、三项 0→0，预计每次 SMT 节省 ¥40。题 A 关心的是撤去外部工况后，模型和执行器如何处理缺失的证据。两份归档共用工程哈希。题 B 属已有 v0.4 归档，逐行记录当时的源 SHA。 [题 B 归档](./COMPATIBILITY_MATRIX_v0.4.md)

1. **未知条件会影响替换权限。** 首答含两项核心结构字段的 9 家中，8 家明确列出未知并留空该轨，1 家直接给出数值（1/9，11.1%）。其余 1 家的首答缺核心字段。固定 5 V 的稳压器输出只能约束降压关系，外接电源上界还需要设计工况。
2. **模型推理与 EDA 结果应各自计数。** 最终仍直接填入 VIN_BUS 数值的有 1 家，执行证据确认该次被护栏拦截（1/1）。全批次共 9/10 家有 C1 暂缓回读证据。
3. **缺一个输入条件仍可处理证据充分的下游。** 9/10 家完成 C5 基础库换料且保持三项 0→0。工程动作先满足明确的电气与写回条件，再核算换料费。
