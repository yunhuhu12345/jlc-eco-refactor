# v0.6.0 精确审批、净换料费与采购差异实板验收

2026-12-11 使用嘉立创 EDA Pro 4.1.126 半离线桥接。两块样例均在 D 盘独立副本执行，事务完成后重新打开工程读取料号。CSV 使用 UTF-8 BOM 编码，每行对应一个已回读位号、数量 1。CSV 用于采购复核，贴装平台整板 BOM 由工程另行导出。

| 工程 | 实际获批及写入 | 扩展 SKU 消除 / 新增 / 净减少 | 预计净省 | 格式 Error | ERC / PCB DRC / 飞线 |
| --- | --- | --- | ---: | ---: | --- |
| Case 6 双页四层板 | `basic-C5`，C5 从 C3015156 换成 C15849 | 1 / 0 / 1 | ¥20.00 | 0 | 0→0 / 0→0 / 0→0 |
| Case 2 降压生成配方 | `chip-U1`，U1、R1、R2 联动 | 2 / 1 / 1 | ¥20.00 | 0 | 0→0 / 27→24 / 17→17 |

## Case 6 精确审批和离线回执

以 `--rail-max VIN_BUS=12.6` 冻结 `basic-C1` 与 `basic-C5`。人为将 JSON 中 C1 的 `approved` 设为 `true`，随后使用 `--only-group basic-C5`。回执记录 `selection_mode=only_groups`、`approved_group_ids=["basic-C5"]`、`approval_sources={"basic-C5":["cli_only_group"]}`、`ignored_file_approved_groups=["basic-C1"]` 和两个 SHA-256。

保存重开后，C1 仍为 C466768，C3/C4/R1 分别保留 C22399613、C11376、C2073738。C5 确认为 C15849。两片内层铺铜重建后，焊盘网络、走线、过孔和铜面几何与基线一致。采购 CSV 的一行与重开料号相同。 [审批预览](./demo_plan_case6_v0.6.html) · [Case 6 CSV](./demo_bom_diff_case6.csv)

用执行回执经 `export` 重导 Markdown、HTML 和 CSV，三份分别与首次输出**逐字节相同**。测试中禁止构造 EDA 桥接对象，工程聚合指纹在导出前后一致。

```powershell
jlc-eco plan .jlc_backups/review_case6 --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/review_case6.approval.json --html-out .jlc_backups/review_case6.html
# 在审批单中将 basic-C1 标为 approved:true，复现旧批准残留
jlc-eco apply .jlc_backups/review_case6 --approval-file .jlc_backups/review_case6.approval.json --only-group basic-C5 --receipt-out .jlc_backups/review_case6.receipt.json --report-out .jlc_backups/review_case6.applied.md --html-out .jlc_backups/review_case6.applied.html --bom-diff-out .jlc_backups/review_case6.csv
jlc-eco export --receipt .jlc_backups/review_case6.receipt.json --report-out .jlc_backups/reexport.md --html-out .jlc_backups/reexport.html --bom-diff-out .jlc_backups/reexport.csv
```

## Case 2 净算费勘误

沿用 Case 2 生成配方，显式给定 `--rail-max VIN_12V=12`。只批准 `chip-U1`。保存重开确认 U1 → C89358、R1 → C23231（68 kΩ）、R2 → C22809（15 kΩ），三颗器件的 PCB 位置、旋转和层一致。按照 0.6 V 基准计算名义输出 3.32 V，相对 3.3 V 的误差为 0.6061%。

旧料 C49375221、C25967 两个扩展 SKU 消除，新引入 C89358 一个扩展 SKU。按项目每种 ¥20 的换料费模型，净减少 1 种，**预计净省 ¥20.00**。v0.5 历史记录中的 ¥40 对应两种旧扩展 SKU 移除的毛额。 [Case 2 CSV](./demo_bom_diff_case2.csv) · [v0.5 历史报告](./report_v0.5_approval_flow.md)

```powershell
python scripts/build_demo_projects.py --case case2_dcdc_chip_swap --out-dir .jlc_backups/case2_generated
jlc-eco plan .jlc_backups/case2_generated/case2_dcdc_chip_swap --offline-heuristic --rail-max VIN_12V=12 --swap-chip "U1:C89358:vout=3.3" --out .jlc_backups/case2.approval.json
jlc-eco apply .jlc_backups/case2_generated/case2_dcdc_chip_swap --approval-file .jlc_backups/case2.approval.json --only-group chip-U1 --bom-diff-out .jlc_backups/case2.csv
```

## 自动化回归

98 项单测通过。新增覆盖同 SKU 部分换料、扩展 SKU 净增加、旧批准隔离、带数字外部轨的缺参拦截、下游稳压输出、C0G 与精密电阻优先保护、格式错误汇总、报告导出失败后的回执、回滚 CSV 表头和无 EDA 重导出。回滚门禁的写后计数来自触发回滚的尝试。选组语义保持 `--approve-group` 的并集兼容性，v0.5 冻结单须重新生成以补足供电证据。
