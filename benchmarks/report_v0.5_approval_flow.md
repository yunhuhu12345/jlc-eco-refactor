# v0.5 工程师审批流程实板验收

2026-12-10，嘉立创 EDA Pro 4.1.126 半离线模式。两份 D 盘工程副本使用内置规则选料和官方库在线复核。核心实现见审批引擎提交 `340edb2`。应用成功后关闭并重开工程，独立读取已保存的料号和网络。

| 场景 | 获批范围与重开回读 | 格式 Error | ERC Error | PCB DRC | 飞线 |
| --- | --- | ---: | ---: | ---: | ---: |
| Case 6 双页四层板 | 只写 C5 → C15849，整板扩展库差集预计省 ¥20 | 0 | 0→0 | 0→0 | 0→0 |
| Case 2 跨 Vref 平替 | 只写 U1 → C89358、R1 → C23231、R2 → C22809 | 0 | 0→0 | 27→24 | 17→17 |

格式列采用 `format validate --lenient true` 的 Error 计数。Case 6 共校验 3 个源文件，另有 6 个格式 Warning。Case 2 共校验 2 个源文件，另有 5 个格式 Warning。

## Case 6 部分审批与过期拒写

工程 SHA-256 为 `da4641044f6713ed65a8947401a142193cb955b69bb04cad06c276b0b721d854`。以 `VIN_BUS=12.6` 冻结两个独立审批组，默认均待审批。整单预计节省 ¥40。 [打开离线审批预览](./demo_plan_case6.html)

| 审批组 | 冻结动作 | 实际批准 | 重开回读 |
| --- | --- | --- | --- |
| `basic-C1` | Power 页 C1，C466768 → C14663 | 否 | C466768 |
| `basic-C5` | Control 页 C5，C3015156 → C15849 | 是 | C15849 |

C3 保留 `C22399613`（C0G，`DIELECTRIC_DOWNGRADE_BLOCKED`），C4 保留 `C11376`（钽电容，`POLARIZED_CAP_PROTECTED`），R1 保留 `C2073738`（±0.05%，`TOLERANCE_DOWNGRADE_BLOCKED`）。C5 依旧位于 PCB1 的 (1160, 720) mil、0°、层 ID 1。两片内层覆铜重建后，保存文件中的焊盘网络、走线、过孔和铜面几何经对比一致。

过期拒写测试用另一份 Case 6 干净副本，在 `.eprj3` 索引文件末尾追加一个换行，随后尝试应用旧单的 `basic-C5`。CLI 返回 1 和 `STALE_PROJECT_PLAN`。拒写前后逐文件计算 SHA-256，5 个文件全部一致。

```powershell
Copy-Item -LiteralPath examples/case6_4layer_multisheet_board -Destination .jlc_backups/review_case6 -Recurse
jlc-eco plan .jlc_backups/review_case6 --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/review_case6.approval.json --html-out .jlc_backups/review_case6.html
jlc-eco apply .jlc_backups/review_case6 --approval-file .jlc_backups/review_case6.approval.json --approve-group basic-C5
jlc-eco inspect .jlc_backups/review_case6 --out .jlc_backups/review_case6.reopened.json
```

## Case 2 芯片和上下分压原子组

生成配方中的 R2 保持原阻值 10 kΩ，采用 ±1% 的 `C25804`，使同精度的 15 kΩ 联动换料通过精度门禁。仓库内原始 Case 2 工程保持归档状态。

| 位号 | 原料号 | 冻结并回读的料号 | PCB (X, Y) mil，旋转，层 ID |
| --- | --- | --- | --- |
| U1 | C49375221 | C89358（MT2492） | (261.7445, −805.0984)，0°，1 |
| R1 | C25967 | C23231（68 kΩ） | (806.4985, −620.4844)，0°，1 |
| R2 | C25804 | C22809（15 kΩ） | (806.4985, −1006.4924)，0°，1 |

只批准 `chip-U1`，独立的 C1 组未获批，重开后 C1 仍是 `C466768`。实际阻值代入 `0.6 × (1 + 68/15)` 得到名义输出 **3.32 V**，相对 3.3 V 误差 **0.6061%**。按整板扩展库差集消除两个旧 SKU，预计省 ¥40。

首轮应用因新封装改变了同一物理脚的焊盘中心，坐标比较将原有未连通项判为新增并回滚。修正后，可唯一识别的单焊盘未连通项按 PCB 文档、位号、物理脚、网络及层对账。间距违规仍按几何位置对账，PCB 受影响焊盘网络、原理图引脚网络、飞线和料号也分别复核。复跑通过。该生成板仍保留未布线的飞线和未连通项。本轮为 EDA 写入验收，输出电压是理论值。

```powershell
python scripts/build_demo_projects.py --case case2_dcdc_chip_swap --out-dir .jlc_backups/case2_generated
jlc-eco plan .jlc_backups/case2_generated/case2_dcdc_chip_swap --offline-heuristic --swap-chip "U1:C89358:vout=3.3" --out .jlc_backups/case2.approval.json
jlc-eco apply .jlc_backups/case2_generated/case2_dcdc_chip_swap --approval-file .jlc_backups/case2.approval.json --approve-group chip-U1
jlc-eco inspect .jlc_backups/case2_generated/case2_dcdc_chip_swap --out .jlc_backups/case2.reopened.json
```

## 离线回归

86 项单测通过。新增覆盖未知电源轨保留角色并拒绝盲写、工程指纹、过期拒写、部分审批、零批准、官方 SKU 属性漂移、芯片原子组缺件拒绝、HTML 转义与离线性，以及同一未连通焊盘移动和实际换脚之间的区分。

审批单 SHA-256 用于检测冻结内容变更。审批标记可由工程师编辑。请仅使用自己生成并审阅过的审批单。
