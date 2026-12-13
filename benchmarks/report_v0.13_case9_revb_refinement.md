# Case 9 Rev.B 四层板精修与联合 ECO

2026-12-13 · EDA Pro 4.1.128 半离线 · `24925ce` 电气及等价内核 · 版本仍为 0.12.0。使用已有规划意图和明确的位号授权，没有请求云端模型。

[交付工程](../examples/case9_revb_4layer_stm32_dual_bus_node/) · [Rev.A 量测](case9_revb/rev_a.json) · [Rev.B 量测](case9_revb/rev_b.json) · [ECO 量测](case9_revb/eco.json)

|项目|Rev.A 副本|Rev.B|联合 ECO|
|---|---:|---:|---:|
|器件数|70|72|72|
|离网格端点|132|0|0|
|ERC 错误 / 唯一警告|0 / 132|0 / 0|0 / 0|
|PCB DRC / 飞线|0 / 0|0 / 0|0 / 0|
|VDDA 去耦距离 mm|C14 13.434|C33 1.702，C34 1.679|同左|
|ADC C32 至 U3.10 mm|14.363|2.578|2.578|
|OSC_IN / OUT 全网平面铜长 mil|521.066 / 402.782|374.984 / 304.432|同左|
|晶振过孔 / 层|2 / Top+Bottom|0 / Top|0 / Top|
|VIN_RAW / FUSED / 12V 最小宽度 mil|18 / 6 / 6|18 / 18 / 18|同左|
|VIN 小于 18 mil 的段数|8，含 U1 末段 61 mil|0|0|
|走线段数 / 过孔|369 / 122|386 / 121|386 / 121|
|普通直角、锐角、短折返、接入锐角|均 0|均 0|均 0|
|USB A6 / A7 平面 mil|286.069 / 286.069|同左|同左|
|USB B6 / B7 平面 mil|524.720 / 524.153|同左|同左|
|铜边 / 阻焊桥 / 丝印净距 mm|0.60945 / 0.11897 / 0.20320|同左|同左|
|字高 / 钻孔 mm|1.13538 / 0.30480|同左|同左|
|全板白名单|未在 Rev.A 运行联合替换|基准|72 件、261 焊盘网络、2 铜区通过|

## 原理图证据

[三页原始结果](case9_revb/rev_a_erc.json) 中每次调用返回完全相同的 132 条 NETOBJECTONGRID，按 primitives.sheet、primitiveId 对应 35、66、31 个端点。396 是逐页累加值。仅改 32 为 30、保留 45 的[对照组](case9_revb/grid_30_erc.json)和[最终交付版](case9_revb/rev_b_erc.json)均为三次空数组。桥接层按原生明细去除跨页重复，保留同页最大重数与身份不足的记录。

三页 A3 使用 ECO-009B 和 B 版标题栏，10 个原生虚线框在文件内为 SHORT_DASH。Buck 与反馈分压纵向布置，C13 跨接 R1，标注 0.8 V / 3.328 V 与 0.807 V / 3.357 V。晶振、UART 两向信号、ADC 跟随器与滤波、两路总线终端及偏置均使用局部导线。R15、R16 同为 C2073738。已导出 PDF，逐页查看渲染，并核验 SVG 和 PNG 各三页、PNG 3332 × 2362。未做逐字形自动比对。

## PCB 与回流

板框 69.99986 × 49.99990 mm，JLC04161H-3313，GND 和 SYS_3V3 各一片正铜且无孤岛。C14、C31 保留。C33 为 C15195 10 nF，C34 为 C52923 1 µF。U3.24、36、48 至最近 100 nF 分别 3.41、7.08、3.20 mm，36 至 1 µF 为 5.39 mm。VSSA 以及三个 VSS 至最近地过孔均 1.27 mm。数字去耦中 U3.36 路径仍较长，距离为中心直线距离，未量测回路电感。

两份最终 G1 在晶振两网中心和边缘以 2 mil 步长分别采样 573、468 点，全覆盖。CAN 每腿 307.955 mil，RS485 每腿 197.955 mil，均零差长，沿用原检查器的连接器末端 50 mil 通孔反焊盘豁免。SW 未加宽，逐网宽度及旧缩颈逐段数据见量测 JSON。

USB 正插无换层，反插平面差 0.5664 mil。B7 D− 两次换层，按两外层铜中心间距估计垂直增加 3.0584 mm，三维几何差约 3.044 mm。两个信号过孔至最近地过孔分别 3.327 和 3.295 mm，底层短段邻近 Inner2 电源面。D2 的 1/6 为 D+、3/4 为 D−、5 接 VBUS、2 至地孔 0.630 mm。保留原版 USB 布线，换层回流连续性、阻抗和时延仍需 SI 与实物验证。未做振荡裕量、ADC 建立时间或负载瞬态实测。

## 真实事务

[审批预览](case9_revb/plan.html) · [执行报告](case9_revb/report.html) · [采购差异](case9_revb/bom_diff.csv) · [重开回执](case9_revb/eco3_checkpoints.json) · [回滚回执](case9_revb/failure_checkpoints.json)

旧问题的类目保护语句触发授权拒绝。改用明确范围 `U1 平替为 C89358，联动 R1 R2 保持输出 3.3 V。降本 C1 C20 C21 C22 C29 C16 C23 C30。`，沿用 Rev.A 归档 cloud.model_fields 和设计脚本 RAIL_LIMITS。C466768 五件自动安全，C3015156 三件被标为 regulator_output_bulk。副本验收按同封装、SYS_3V3 对地、1 µF 16 V 换 50 V 逐件登记 C16、C23、C30 复核。尚未完成偏压有效容量、ESR、纹波及稳定性验证，生产前仍需复核。

首次写入过原生 DRC，但重开端点余量 −3.6555 mil 被拦截并回滚。调整 U1 接入后按 9 组执行，11 件 verified，U1、R1、R2 分别换 C89358、68 kΩ、15 kΩ，名义 3.320 V，偏差 0.6061%。六脚重叠率 71.34%–71.35%，最小端点余量 3.0685 mil。五文件格式 0 错误，另有 4 条 SCHEMA_REQUIRED 和 3 条 COMPANION_MISSING，独立于 ERC。采购汇总只占首行，离线重导 SHA-256 均为 `ba11d7247b3ccc9da663a3c696d49c95569e77e960a34a58303a0fd78d06d9f5`。

独立副本在 Board.verify 真正通过后抛出 WP3_INJECTED_AFTER_REOPEN。baseline、after_save、after_reopen、after_rollback 均观测，定位 after_reopen，六个工程文件 SHA-256 全部恢复。

## 复现

```powershell
$env:PYTHONPATH='src'
python -B scripts/check_case9_revb.py
python -B scripts/build_case9_revb.py .jlc_backups/revb_fresh
python -B -m unittest discover -s tests -v
```

离线审计使用归档焊盘中心并检查当前放置。原生复建需独立新目录。已从空目录复建，BOM、网络、走线统计及三对主路径一致。C33/C34 角度 −90° 与 270° 等价。工程 UUID 随生成改变。
