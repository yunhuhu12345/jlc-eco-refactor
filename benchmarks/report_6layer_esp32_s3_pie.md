# ESP32-S3-PIE 六层原板 ECO 与回滚实测

2026-12-10 在嘉立创 EDA 专业版 4.1.126（半离线）测试。原工程是 **ESP32-S3-PIE 基于 ESP32-S3 的卡片随身终端**，作者 `eda_kwazdnpkc`，**GPL 3.0**。作者的实物验证针对原设计。本报告记录软件 ECO，本轮结果尚未打板通电。MIT 仓库只分发通用工具、离线测试及本篇脱敏记录。 [OSHWHub 原工程](https://oshwhub.com/eda_kwazdnpkc/esp32-s3-pie)

## 原板摸底

| 对象 | 原始回读 |
| --- | --- |
| 原理图 | CORE 42 件，LCD 6 件，POWER 15 件，共 63 件。原版解析把 55 个仅含 Name 的旧网络标志计作器件，线上图元清单与修复后的解析均为 63 件。 |
| ERC | 三页各 0 Error、1 Warning。三条记录均为同一 `GLOBALNETSHORTED`，涉及 VCC 与 VDD33 的跨页命名。 |
| PCB1 | 六个铜层 `1 / 15 / 16 / 17 / 18 / 2`。四内层为 SIGNAL。六层都有 GND 正片覆铜，Inner1 另外有 +5V，共 7 个覆铜区域。PCB DRC 6 条（5 条 Other Spacing、1 条 Netlist Error），飞线 0。 |
| PCB2 | 独立 `PCB` 文档，双层定义，12 个图形轮廓，0 器件、0 覆铜、0 DRC、0 飞线。按辅助板独立检查。 |
| 源文件校验 | 两个 PCB 文件和三页原理图共 0 Error、111 Warning，使用 `--lenient true`。 |

### U3 与选料范围

U3 为 Silergy `SY8089A1AAC / C479074`，SOT-23-5。按实板网表，1 EN 和 4 IN 接 +5V，2 接 GND，3 LX 经 L2 接 VCC，5 接 FB。R10 为 VCC 到 FB 的 100 kΩ ±1% 上臂，R12 为 FB 到 GND 的 22.1 kΩ ±1% 下臂，C15 并联在上臂。按手册典型 Vref = 0.6 V 计算，名义输出约 3.315 V。实测方案使用单一 5 V ±5% 输入作为计算条件，VCC 的筛选上界按 3.42 V 输入。 [Silergy 手册](https://www.silergy.com/download/downloadFile?ftype=note&id=3756&type=product)

经 EDA 官方系统库按 C 编号核验，`C78988 / C5187495 / C141836 / C47117578 / C79313 / C20542 / C324564 / C49208502` 均为 Extended Part。另一待查编号 `C29603763` 未返回。TI TLV62569DBVR 管脚排列可对照手册，但未通过本轮 Basic Part 条件。因此保留 U3、下臂 R12、C15、L2 和稳压器外围，仅替换经核准且保持标称阻值和精度的上臂 R10。 [TI 手册](https://www.ti.com/lit/ds/symlink/tlv62569.pdf#page=3)

首轮未限制的预演建议 5 处替换。R21 实写被拒绝，返回源器件未绑定可替换符号。R21、R22、C20 的源引脚几何回读均为空。修复后，这三颗和其余缺失源符号几何的器件归为 `SOURCE_SYMBOL_UNVERIFIED`。全板预演剩 R10、C15 两个候选。六个 ±0.5% 电阻继续触发精度保护，晶振支路与 C15 都保留。CARD1、RF1 这类位号归入未覆盖类型。

## 阶段耗时与加固

| 操作 | 实际耗时 |
| --- | ---: |
| 旧版五文件格式校验 | 5.72 秒 |
| 旧版读取拓扑和 ERC/DRC | 24.95 秒 |
| 旧版全板预演 | 118.95 秒，其中库检索 87.42 秒，29 次拉索引、累计提交 1,704 个 C 编号 |
| 加固后全板预演 | 45.51 秒，其中全工程读取 19.62 秒、库检索 14.56 秒、格式校验 5.63 秒。两次拉索引共 111 个 C 编号 |
| PCB1 原始层叠和 DRC/飞线 | 9.09 秒 |
| 独立 PCB2 层叠与 DRC/飞线 | 3.37 秒 |
| PCB1 单独重铺铜并保存的对照 | API 耗时 1.45 秒，返回 7 个区域 |

探针抽查器件加各页 ERC 耗时为 CORE 1.53 秒、LCD 0.99 秒、POWER 1.29 秒。全量读取另含逐件属性、引脚几何、网表与会话开销。前后全板预演的差异包含缓存复用和提前跳过缺少引脚几何的器件。两轮均未触及读取超时。应用前按批准的 C 编号重新从官方库核验。

保留覆铜模式用于本次现有板，原因来自单独重铺的对照。即使无 ECO，当前版本重铺也会改变旧版七个区域的生成填充，顶层 GND 图形数从 227 变 226。默认流程仍会重铺。此次使用 `--preserve-pours`，保存后强制比对整个工程的铺铜边界、填充、走线、过孔与焊盘网。出现差异即回滚。


## 证据 A · 成功 ECO

| 核验项 | 保存后的结果 |
| --- | --- |
| 实际写入 | POWER 的 R10 从 C14675 转为 Basic Part C25803，0603、100 kΩ、±1%。宿主计划运行约 60.53 秒，采集及回读合计 29.79 秒，写入和 PCB 同步 13.77 秒，格式检查 5.39 秒。关闭会话后用 CLI 重新打开，R10 料号、焊盘网络与原图设计对应。 |
| BOM 差集 | 消除一个扩展 SKU C14675，预计单次换料费节省 ¥20。已写入 1，已保护 27，资料或条件不足 16，类型未覆盖 19。 |
| 校验 | 五文件 0→0 Error，格式警告 111→114，新增三条均出现在 PCB1。三页 ERC Error 0→0，同一跨页警告 3→3。 |
| PCB1 DRC 与飞线 | 6→5，原有 Import Changes 网表差异消失，五条 Other Spacing 原位保留。飞线 0→0。 |
| PCB2 DRC 与飞线 | 0→0、0→0。文件 SHA-256 相同。 |
| PCB1 几何与连通 | 六层叠序、63 个器件位置和层、304 条焊盘网络、989 段直线、7 段圆弧、165 个过孔、全部七区的填充几何一致。15 个角度由 270° 记为 −90°，归一化后相同。 |
| 局部生成铜差异 | EDA 在同步时把 R10 邻近四个 FB/VCC 泪滴从直边重生成弧边，泪滴总数仍为 322。这四处是已确认的图形差异，评估制造数据时应按实际 ECO 文件复核。 |

## 证据 B · 实际写入后故障回滚

在另一份干净副本重复批准 R10。先由 EDA 正常替换并同步，确认磁盘指纹已变化。仅在传回主控的回读结果中将 R10 的 C25803 改为 C999999。实际落盘发生在故障注入之前。格式与 DRC 通过后，主控仍因料号不符触发 TRANSACTION_ROLLED_BACK。报告确认写入为 0。约 58.47 秒完成整次事务及恢复。

- 回滚前的原始工程聚合 SHA-256 为 63cbd143fee6e0976298bd635306e28f8427a1adc2f4ff7a3898b3f62ac12fd5。
- 写入后的聚合指纹为 18e7cf0a1861a1918f9c144e38645530729afd98749d766508d9153a74fb72ee。
- 回滚后聚合指纹恢复为原值，8 个文件逐一对照 SHA-256，全数相同。流程还覆盖 Windows 关闭 EDA 会话后目录仍有句柄的情形。目录重命名被拒绝时，先留存失败态再逐文件恢复并重算哈希。

复现注入时，在调用真实 execute_replacements_and_sync 后改写返回值 applied[0] 的 supplierPart，然后交回正常主控。使用独立副本，回滚后重新运行 SHA-256 对账。

Case 6 原样副本同步完成回归。C1/C5 实写，ERC / PCB DRC / 飞线均 0→0，约 48.3 秒。78 项离线单测通过。

## 复现

从作者项目页下载工程。压缩工程可在嘉立创 EDA 专业版通过「文件 → 导入」导入，在半离线工程路径下保存目录化项目。核对目标目录包含一个 .eprj3 索引、三份 .esch2 和两份 .epcb2。保留完整输入目录，复制到 D 盘 .jlc_backups 内的新目录后再执行。 [官方导入流程](https://prodocs.lceda.cn/cn/import-export/import-lceda-pro/) · [V3 工程格式](https://prodocs.lceda.cn/cn/introduction/introduction/)

在仓库 PowerShell 中设置 PYTHONPATH 为 src，使用 CLI 的 validate、inspect 与 refactor --dry-run --offline-heuristic 依次核验。把以下最小宿主计划保存到工程副本目录之外。
```json
{
  "host": "Codex",
  "run_basic_costdown": true,
  "chip_swaps": [],
  "rail_voltages": {"+5V": 5.25, "VCC": 3.42, "GND": 0},
  "component_roles": {"R10": {"role": "feedback_divider", "max_voltage_v": 3.42}},
  "feedback_dividers": [],
  "explanation_zh": "保持反馈分压比及器件精度，仅换 R10。"
}
```

```powershell
$env:PYTHONPATH = 'src'
py -3 -m jlc_eco_refactor.cli ask '.jlc_backups/six_layer_run/success' '只替换 R10，执行基础库降本。' --plan-file '.jlc_backups/six_layer_run/plan.json' --rail-max '+5V=5.25' --rail-max 'VCC=3.42' --preserve-pours
py -3 -m jlc_eco_refactor.cli inspect '.jlc_backups/six_layer_run/success'
```
