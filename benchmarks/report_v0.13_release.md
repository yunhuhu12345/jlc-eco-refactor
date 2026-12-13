# v0.13.0 封板验收

2026-12-13 · 基线 `bee26e8` · Python 3.13.9 · 嘉立创 EDA Pro 4.1.128 半离线 · 核心依赖 `[]`

三块板均在 D 盘 `.jlc_backups` 独立副本上完成规划、审批、实写、保存关闭、重开和整板核验。下列金额按扩展库换料费 ¥20/种估算，不含元件单价或运费。未做实物上电测试。

| 工程 | 实写 | 器件 / 焊盘网络 | 格式错误 / 警告 | ERC 错误 / 警告 | PCB DRC / 飞线 | 预计净省 |
|---|---|---|---|---|---|---:|
| Case 6 | 仅 C5 → C15849 | 12 / 31 | 0 / 6 | 0→0 / 0→0 | 0→0 / 0→0 | ¥20 |
| Case 7 | U1、R1、R2 | 17 / 40 | 0 / 5 | 0→0 / 0→0 | 0→0 / 0→0 | ¥20 |
| Case 9 Rev.B | 3 件原子组和 8 件阻容 | 72 / 261 | 0 / 7 | 0→0 / 0→0 | 0→0 / 0→0 | ¥60 |

Rev.B 三页 ERC 无警告。格式检查在 PCB 上报告 1 项 `preferenceConfig`、3 项 `display` 缺字段，3 张原理图各报 1 项 `CANVAS` 缺失。每块板均核对两个铜区。各次执行的 Markdown、HTML 与采购 CSV 在清理前通过回执重导逐字节比对。

## 云端首答和本地授权

`deepseek-v4.1-flash` 仅调用一次，耗时 102,765.49 ms。输入 7,253 token，输出 17,706 token，总计 24,959 token。路由器参考成本 ¥0.168646，未核对账单。结束原因 `stop`，纠错 0 次，截断 0 次。裁剪前后摘要 16,868 → 13,334 B，减少 20.95%。符号记录 75 → 69，网络 41 → 29，省略 24 个引脚。实际请求用户提示 14,561 B。多单元记录与物理器件数量分开统计。

原始 `plan` 使用旧版问句，模型返回 U1 → C89358、SYS_3V3 目标 3.3 V 和 R1/R2 分压关系。问句要求保护一类敏感件但没有明确排除位号，授权检查报 `WRITE_SCOPE_DENIED U1`，未冻结、未写入。第一次列举范围时，U1 后方的电容位号被解析为第二个目标料号，触发 `CHIP_TARGET_MISMATCH`。将清单里的 U1 放在最后，明确只允许目标 11 件并排除 C13 后，以同一首答的 `model_fields` 通过 `--plan-file` 离线重放。未修改模型字段、未放宽门禁、未再次请求云端。模型解释中对反馈电阻的举例未用作选料值。

[脱敏审计与首答](v0.13_release/audit.json) 包含两次授权拒绝、最终问句、裁剪统计、三板回读和故障前后哈希。审批与执行证据见[冻结单](v0.13_release/approval.json)、[静态预览](v0.13_release/preview.html)、[选择单](v0.13_release/selection.json)、[执行回执](v0.13_release/receipt.json)、[HTML](v0.13_release/report.html)、[Markdown](v0.13_release/report.md) 和 [CSV](v0.13_release/bom_diff.csv)。预览和回执中的运行目录已换为相对示例路径。

## 混合审批和重导

- Case 6 使用 `plan --offline-heuristic --rail-max VIN_BUS=12.6` 和 `apply --only-group basic-C5`。Case 7 使用 `--swap-chip U1:C89358:vout=3.3`，声明 VIN_12V 12.6 V、EN_3V3 3.5 V、DCDC_FB 0.83 V、VOUT_3V3 3.5 V。`review` 仅选择 `chip-U1`，再用 `--selection-file` 实写。
- Rev.B 选中 `chip-U1`、`C466768` 的 C1/C20/C21/C22/C29 和 `C3015156` 的 C16/C23/C30。后者逐位号记录有效容量、纹波、ESR 与稳压器稳定性复核要求。确认记录表示本次副本操作授权，器件偏压曲线和环路仍需实测。C13 保留。
- 9 组共 11 件，U1/R1/R2 分别换为 C89358/C23231/C22809。消除 C25967、C3015156、C466768、C49375221，新增 C89358，净减 3 种。CSV 的 `selection_mode` 为 `selection_file`，逐行含选择摘要与批准来源。CSV SHA-256 为 `ae24860a4b0c77ef77d8e905d34a1c3ca35fd900a11cc31b6a60aeee51bacf06`。

在仓库根目录用一个空的 D 盘临时目录离线复现选择与重导，不启动 EDA。`review` 会拒绝覆盖已有文件。

```powershell
$env:PYTHONPATH = 'src'
$art = 'benchmarks/v0.13_release'
$run = New-Item -ItemType Directory -Path (Join-Path '.jlc_backups' ([guid]::NewGuid().ToString()))
python -B -m jlc_eco_refactor.cli review --approval-file "$art/approval.json" --select-group chip-U1 --select-sku C466768 --select-sku C3015156 --ack-review C16 --ack-review C23 --ack-review C30 --out "$run/selection.json"
python -B -m jlc_eco_refactor.cli export --receipt "$art/receipt.json" --bom-diff-out "$run/bom_diff.csv"
Get-FileHash "$run/bom_diff.csv", "$art/bom_diff.csv"
```

## 电源证据与边界

按原件 31.6 kΩ / 10 kΩ、新件 68 kΩ / 15 kΩ、上下臂各 ±1% 计算。25°C 下将 Vref 下限与上臂最小、下臂最大组合，上限取反向组合。原简化直流输出窗口 3.2411–3.4762 V，新窗口 3.2008–3.4424 V，均低于本次声明的 3.5 V 上界。新名义输出 0.6 × (1 + 68/15) = 3.320 V，相对 3.3 V 的误差 0.6061%。MT2492 的 VIN 推荐上限 16 V、绝对最大值 17 V，EN 和 FB 绝对最大值分别为 17 V、6 V。

| 核验来源 | 25°C Vref 最小 / 典型 / 最大 | 典型开关频率 | PDF SHA-256 |
|---|---|---|---|
| [MSKSEMI MSEUP3458VIR1 第 3–4 页](https://datasheet.lcsc.com/datasheet/pdf/b754f01b85a5a62adedf7cdd095dfb59.pdf?productCode=C49375221) | 0.791 / 0.807 / 0.823 V | 1.4 MHz | `af65088d0c74bb485cae59472b679032c1d1c53199d9ffbdb1ef51aba8a31151` |
| [Aerosemi MT2492 第 2–3 页](https://atta.szlcsc.com/upload/public/pdf/source/20221209/5C81DA9662873D3A116170FFBF63E49D.pdf) | 0.588 / 0.600 / 0.612 V | 600 kHz | `cf3a04ca129be44f5339ae73ed95c887aff26678ffe494556dead44a2f1aec8e` |

SW 至输出轨的 L1 为 4.7 µH。以同一目标 3.3 V 比较，理想 CCM 纹波 `ΔIL ≈ Vo(1−Vo/Vin)/(L fs)` 在 12 V 时为 0.364 → 0.848 A，在 12.6 V 上界时为 0.370 → 0.864 A，均为 2.33 倍。保留 C13 22 pF 仍会使 `fz ≈ 1/(2π Rt Cff)` 从 228.93 kHz 移至 106.39 kHz。两项均为 `REVIEW_REQUIRED`。这些估算未计入全温域、L 公差或闭环动态，需核对饱和电流、负载峰值并台架测量启动、纹波、负载阶跃、稳定性和温升。

Rev.B 重开后 U1 旋转 0° → 90°。6 脚最大中心偏移 7.9121 mil 以内，最小重叠 71.34%，最小同网端点余量 3.0685 mil。项目门限分别为 ≤10 mil、≥50%、≥1 mil。

## 故障与发布检查

独立副本复用原选择单，在保存重开后的 `Board.verify` 注入异常。`baseline`、`after_save`、`after_reopen`、`after_rollback` 均有记录，失败定位 `after_reopen`。回滚后 6/6 源文件 SHA-256 逐一一致，最终写入 0 件。回滚阶段以恢复文件哈希为证据，DRC 字段沿用基线。

全量 `python -B -m unittest discover -s tests -q` 通过 221 项，含真实选择单 stdin 回放和 CSV 字节回归。核心依赖保持为空。所有运行工程均位于 D 盘，验收副本、临时导出、临时手册和本轮运行日志已清理。未修改原始示例、两份六层基线和历史验收文件。

发布扫描覆盖 282 个跟踪及待提交文件，KEY_LEAK_HITS = 0。Markdown 与 HTML 相对路径 320/320 可达，EDA 活动工程会话 0。
