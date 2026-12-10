# M8b 自然语言 ask 与动态手册实测

2026-12-10 使用 Codex / OpenAI GPT-6 宿主生成 `--plan-file`，在 Windows 嘉立创 EDA 专业版 V4.1.126 半离线客户端执行。写入在 D 盘 `.jlc_backups` 副本完成。三份报告顶部都有中文工程答复。宿主直驱的用量和费用为 `null`，云端纠错与计费由模拟响应的单测验证。

| 场景 | 格式 Error | ERC Error | PCB DRC | 飞线 | 实际结果 |
| :--- | ---: | :---: | :---: | :---: | :--- |
| A · Case 5 45° 已布线板 | 0 | 0 → 0 | 0 → 0 | 0 → 0 | 写入 4 个基础库料，保留 C3 |
| B · EN 接 12 V 的 Case 2 配方副本 | 0 | 0 → 0 | 27 → 27 | 17 → 17 | 拦截 U1，未写入。副本原先未布线 |
| B · EN 安全的已布通副本 | 0 | 0 → 0 | 0 → 0 | 0 → 0 | 写入 U1、R1、R2，理论输出 3.32 V |

超压副本的四份工程文件在运行前后 SHA-256 一致。安全副本和 Case 5 均重开回读了料号与铜线。

## A · 已布线供电板降本

输入是「帮我把这块已布线板子里的扩展库换成嘉立创基础库省换料费，注意保护精密高频电容不要降级介质」。宿主识别了 5 V 输入、3.3 V 输出和约 1.055 V 的 MON 节点。C1 → C14663、C2 → C15849、R1 → C25804、R2 → C23162。C3 的 150 pF C0G 降级候选被 `DIELECTRIC_DOWNGRADE_BLOCKED` 拦截，回读仍为 C22399613。预计单次少收 4 种扩展库换料费，共 ¥80。双面铜皮已重建，26 段铜线、7 个过孔和原理图引脚网络一致。 [宿主日志](./logs/20261210_114333_OpenAI_gpt-6.json)

## B · SY8120B1ABC 动态手册门禁

实物料号为立创 C88474。符号引脚与 MSEUP3458VIR1 按物理脚号核对一致，C88474 无内置知识卡。用标准 PDF 对象、xref 和 FlateDecode 文本流生成本地测试手册，提取到典型 Vref **0.6 V**、VIN 推荐 4.5–16 V、VIN / EN / FB 绝对上限 **18 / 5.5 / 4 V**。这些数值定义本次软件测试阈值，真实硬件额定值以厂商手册为准。 [立创收录的 Silergy 手册](https://datasheet.lcsc.com/datasheet/pdf/1a73960ee12443e8876a93b8fb6fffac.pdf?productCode=C88474)

- **EN 超压**。源芯片 EN 接 `VIN_12V`。动态门禁把 EN 映射到物理 4 脚，在 12 V 超过 5.5 V 时触发 `PIN_ABS_MAX_EXCEEDED`。U1、R1、R2 均保留，`refactor --datasheet --dry-run` 也回读到相同风险码。 [宿主日志](./logs/20261210_113120_OpenAI_gpt-6.json)
- **EN 安全**。4 脚接独立 27 kΩ / 10 kΩ 分压，名义 3.243 V，按 3.3 V 核验。U1 写入 C88474，反馈上臂 R1 写入 C23231（68 kΩ），下臂 R2 写入 C22809（15 kΩ）。按 0.6 V 重算得到 3.32 V，目标 3.3 V，误差 0.6061%。重开后回读三颗料号，92 段铜线和 8 个过孔逐图元一致，原理图引脚网络一致。 [宿主日志](./logs/20261210_114119_OpenAI_gpt-6.json)

第一次布通副本平替时，两种库封装零度方向相差 90°，DRC 从 0 增至 23、飞线从 0 增至 5，事务回滚。按同脚号焊盘方向进行补偿后，飞线清零，仍有两处真实的铜线到焊盘间距违规。最终用有足够焊盘间距余量的版图副本复验，U1 的 X/Y 与层保留，旋转从 0° 补偿为 90°，通过相同规则下的 0→0 闭环。

## 复现

A 复制 `examples/case5_routed_drc0_board` 后用 `jlc-eco inspect` 读取拓扑。B 根据 `scripts/build_demo_projects.py` 的 Case 2 配方在 D 盘生成副本。安全支路保留 `EN_3V3`，超压支路把 `pinNets["U1"]["4"]` 改为 `VIN_12V`。将安全 PCB 布通后先确认 0 DRC 与 0 飞线。本次采用双层布线，配置线宽 10 mil、铜间距 13 mil、焊盘间距 17 mil。

最小 FlateDecode 手册可复用 `tests/test_datasheet_extractor.py` 中的 `make_flate_pdf` 与 `MANUAL`。保存宿主计划和测试手册后运行以下命令。

```powershell
jlc-eco ask .jlc_backups/board_copy "给这块已布线板降本，保护精密高频电容" --plan-file case5.plan.json --report-out case5.md
jlc-eco ask .jlc_backups/buck_copy "把U1换成C88474，保持3.3 V，核对EN和VIN" --plan-file buck.plan.json --datasheet chip.pdf --report-out buck.md
```

B 的计划将 `run_basic_costdown` 设为 `false`。`chip_swaps` 指定 `{"designator":"U1","target_lcsc_id":"C88474","target_vout_v":3.3}`，Vref 由手册提取。`feedback_dividers` 对应 U1、`DCDC_FB`、`VOUT_3V3`、R1、R2。A 将 `run_basic_costdown` 设为 `true`，芯片平替数组为空。

全量 30 项 unittest 通过。本次验收覆盖 EDA 软件验证与电气计算。
