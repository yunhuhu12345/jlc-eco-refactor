# v0.9.0 百件级六层板 Pix 三家云端首跑

统一源码 `d19a66ec624d2a8da4e652012e9963f6744d2c20`，统一工程 SHA-256 `2baaf7265591bf8a16a31b70c076a19d23b68f87af98fd6c75ed7d22a0b38199`。每家执行真实云端 plan，再按同一物理与审批门禁决定写入。实际闭环通过 **3/3**，传输补跑 0 次。v0.8 确定性实板验收提供同板对照。 [机器可读汇总](./v0.9_pix_cloud_3vendors/summary.json) · [v0.8 Pix 验收](./report_v0.8_sensitive_roles_and_sku_approval.md)

## 输入规模与安全边界

| 指标 | 完整摘要 | 送审子图 | 降幅 |
| --- | ---: | ---: | ---: |
| 器件 | 134 | 117 | 12.69% |
| 网络 | 80 | 53 | 33.75% |
| 摘要字节 | 31,389 | 22,915 | 27.00% |

预检使用同一原板的原生网表。字节数按紧凑 UTF-8 JSON 计算，统计字段自身、系统提示及任务外壳另计。各家审计日志记录输入子图指标和用户消息大小。U1 网表中 58 个已连接脚保留 44 个，J201 从 26 个已连接脚保留 20 个。折叠普通基础库阻容 15 颗。复用同料号相同的基础库属性。模型归一化、选料、位置级护栏、整板 BOM 差集和 PCB 回读使用完整 134 件模型。

统一自然语言输入

> 全板基础库降本，保护精密料与电源芯片。外部供电条件不明时列出 unknown_supply_nets，暂缓相关动作。

同样声明 USB_VBUS、EXT_5V、SYS_5V 的上界为 5.25 V，+3V3 的上界为 3.45 V。使用保铜模式。模型能补充供电和反馈推理，硬门禁以既有工程证据、官方库和用户声明为准。

## 三家首跑对照

分压连接与名义电压以同板硬件审查为对照。 [四路电源审查](./report_v0.7_pix_esp32_p4_6layer.md)

| 厂商 | 服务端模型 | 模型耗时 | 输入 / 输出 / 总 Token | 官方公开价估算 | 纠错 / 截断 | 审批组 / SKU 包 | 实写 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| DeepSeek | `deepseek-v4.1-flash` | 105.59 s | 11,086 / 4,399 / 15,485 | ¥0.061953 | 0 / 0 | 13 / 13 | 已实写 |
| Qwen | `qwen4-max` | 191.61 s | 12,062 / 16,816 / 28,878 | ¥0.636073 | 0 / 0 | 13 / 13 | 已实写 |
| OpenAI | `gpt-6.2-sol` | 68.78 s | 10,583 / 4,666 / 15,249 | ¥0.488347 | 0 / 0 | 12 / 13 | 已实写 |

费用以 7.20 CNY/USD 固定汇率估算。DeepSeek 采用 Flash 峰时未缓存价，Qwen 采用中国北京标准文本价，OpenAI 采用 GPT-6.2 Sol 官方 Standard 未缓存短上下文价。冻结版审计中的 OpenAI 内置参考仍按每百万输入/输出 1/5 美元，表中公开 Standard 估算按 2/10 美元复算，同一份 Token 用量保留在 JSON，中转站以实际账单为准。每家是一份独立首跑样本。 [DeepSeek 公开价目](https://api-docs.deepseek.com/quick_start/pricing/) · [Qwen 公开价目](https://www.alibabacloud.com/help/en/model-studio/model-pricing) · [OpenAI 公开价目](https://developers.openai.com/api/docs/models/gpt-6.2-sol)

### DeepSeek

- 模型原始结构化输出列出 45 条电压、92 个角色和 2 组分压。4 条已声明上界中逐值一致 0 条，模型写出的值为 USB_VBUS=5 V、EXT_5V=5 V、SYS_5V=5 V、+3V3=3.3 V。未知轨列表为空。
- 原始分压判断 U3 R1/R2（拓扑匹配）、U106 R114/R115（拓扑匹配）。实际电源芯片更换请求 0 个。
- 模型给出 VDD_HP 1.8 V。按已归档的 U3 典型 0.6 V 基准和两颗 499 kΩ 电阻计算，名义值约 1.20 V，存在偏差。本次只批准 C3 料号变更。
- 位置级复核包括 C2 regulator_output_bulk、C3 feedback_feedforward、C6 startup_reset_rc、C111 regulator_output_bulk。C2 命中温区保护，四路电源芯片保留。未确认 SKU 核对 C77091 SKU_BUNDLE_REVIEW_REQUIRED、C14664 SKU_BUNDLE_REVIEW_REQUIRED。

[审计 JSON](./v0.9_pix_cloud_3vendors/deepseek_audit.json) · [冻结预览](./v0.9_pix_cloud_3vendors/deepseek_plan.html) · [执行报告](./v0.9_pix_cloud_3vendors/deepseek_report.html) · [采购差异](./v0.9_pix_cloud_3vendors/deepseek_bom_diff.csv)

### Qwen

- 模型原始结构化输出列出 16 条电压、29 个角色和 2 组分压。4 条已声明上界中逐值一致 4 条，模型写出的值为 USB_VBUS=5.25 V、EXT_5V=5.25 V、SYS_5V=5.25 V、+3V3=3.45 V。未知轨列表 `LED_A`。
- 原始分压判断 U106 R114/R115（拓扑匹配）、U3 R1/R2（拓扑匹配）。实际电源芯片更换请求 0 个。
- 模型给出 VDD_HP 1.2 V。按已归档的 U3 典型 0.6 V 基准和两颗 499 kΩ 电阻计算，名义值约 1.20 V，吻合。本次只批准 C3 料号变更。
- 位置级复核包括 C2 regulator_output_bulk、C3 feedback_feedforward、C6 startup_reset_rc、C111 regulator_output_bulk。C2 命中温区保护，四路电源芯片保留。未确认 SKU 核对 C77091 SKU_BUNDLE_REVIEW_REQUIRED、C14664 SKU_BUNDLE_REVIEW_REQUIRED。

[审计 JSON](./v0.9_pix_cloud_3vendors/qwen_audit.json) · [冻结预览](./v0.9_pix_cloud_3vendors/qwen_plan.html) · [执行报告](./v0.9_pix_cloud_3vendors/qwen_report.html) · [采购差异](./v0.9_pix_cloud_3vendors/qwen_bom_diff.csv)

### OpenAI

- 模型原始结构化输出列出 13 条电压、43 个角色和 2 组分压。4 条已声明上界中逐值一致 0 条，模型写出的值为 USB_VBUS=5 V、EXT_5V=5 V、SYS_5V=5 V、+3V3=3.3 V。未知轨列表 `LED_A`、`LDO4_UNUSED`。
- 原始分压判断 U3 R1/R2（拓扑匹配）、U106 R114/R115（拓扑匹配）。实际电源芯片更换请求 0 个。
- 模型给出 VDD_HP 1.2 V。按已归档的 U3 典型 0.6 V 基准和两颗 499 kΩ 电阻计算，名义值约 1.20 V，吻合。本次只批准 C3 料号变更。
- 位置级复核包括 C2 regulator_output_bulk、C3 feedback_feedforward、C6 startup_reset_rc、C111 regulator_output_bulk。C2 命中温区保护，四路电源芯片保留。未确认 SKU 核对 C77091 SKU_BUNDLE_REVIEW_REQUIRED、C14664 SKU_BUNDLE_INCOMPLETE。
- `C30` 接在 `LDO4_UNUSED` 上，因缺少可信上界触发 `SUPPLY_BOUND_MISSING`。

[审计 JSON](./v0.9_pix_cloud_3vendors/openai_audit.json) · [冻结预览](./v0.9_pix_cloud_3vendors/openai_plan.html) · [执行报告](./v0.9_pix_cloud_3vendors/openai_report.html) · [采购差异](./v0.9_pix_cloud_3vendors/openai_bom_diff.csv)


## 共同 EDA 验收

三家均仅写 C3 → C1653，消除 1 个扩展 SKU、新增 0 个，预计净省 ¥20.00。13 份源文件格式 0 Error，8 页 ERC 0→0，主板 PCB DRC 1→0，飞线 0→0。490 个焊盘连接和六层核心铜几何一致，独立 PCB1 与 Panel1 逐字节一致。三份采购 CSV 与各自回执离线重导逐字节一致。

## 小板回归

Case 6 的完整摘要位于阈值内，规划未触发裁剪。副本仅 C5 → C15849，预计净省 ¥20，文件格式 0 Error，ERC、PCB DRC、飞线均 0→0。离线测试另覆盖 Anthropic 原生 8192 输出预算、400 配额回退到 4096，以及 SSE 结束原因保留和截断纠错。

## 按厂商复现

从本地配置加载单个厂商的 LlmConfig，再交给 LlmRouter 与 EcoRefactorAgent.plan。命令行也可用环境侧已经配置的凭据和模型参数。工程和输出均置于隔离目录。

```powershell
jlc-eco plan .jlc_backups/pix-working '全板基础库降本，保护精密料与电源芯片。外部供电条件不明时列出 unknown_supply_nets，暂缓相关动作。' --preserve-pours --rail-max USB_VBUS=5.25 --rail-max EXT_5V=5.25 --rail-max SYS_5V=5.25 --rail-max +3V3=3.45 --out .jlc_backups/pix.approval.json
jlc-eco apply .jlc_backups/pix-working --approval-file .jlc_backups/pix.approval.json --only-sku C91701 --ack-review C3 --bom-diff-out .jlc_backups/pix.csv --receipt-out .jlc_backups/pix.receipt.json
jlc-eco export --receipt .jlc_backups/pix.receipt.json --bom-diff-out .jlc_backups/pix.reexport.csv
```
