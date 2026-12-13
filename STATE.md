# STATE.md — 开发里程碑与实时接力状态看板

- **项目名称**：拓扑感知基础库降本与芯片平替智能体（`jlc-eco-refactor`）
- **参赛赛道**：AI Agent 赛道（`#嘉立创EDA AI生态热身赛`）
- **立项状态**：2026-12-09 17:34 官方审核已通过
- **仓库地址**：`https://github.com/yunhuhu12345/jlc-eco-refactor`（开发期暂设 Private 防抄袭，提交/推广前切换为 Public）

## v0.13.0 正式封板（2026-12-13）

- 基线 `bee26e8`，混合审批 `eecc196`，跨 Vref 核验 `f1b7700`。Python 3.13.9，EDA Pro 4.1.128，核心依赖为空。全量 221 项通过，其中 3 项直接离线回放新归档。
- Case 6 / 7 / 9 Rev.B 三份独立副本分别实写 1 / 3 / 11 件，预计净省 ¥20 / ¥20 / ¥60。三块板的 ERC 错误、警告、PCB DRC、飞线均 0→0。Rev.B 格式检查 0 错误、7 警告。独立故障副本在重开阶段回滚，四阶段证据完整，6/6 文件原样恢复。
- DeepSeek 一次首答，0 纠错、0 截断。旧问句触发授权拒绝，明确 11 个位号后离线重放同一首答，未重试云端。临时工程及日志已清理，后台工程会话 0。详见[总验收报告](./benchmarks/report_v0.13_release.md)。

## v0.13.0 第三阶段 · 工作包 5（2026-12-13）

- 分压联动组增加 7 项电气与几何检查以及动态稳定性声明。冻结使用实际选料，写前从实时网表、库属性和供电证据重算。明确冲突拒写，缺少频率、公差或实测证据时保留 `REVIEW_REQUIRED`。重开后记录真实旋转、逐脚偏移、重叠和端点余量。
- 核对 C49375221 和 C89358 电气特性表。Case 7 实际 L1 的 `Value` 为空，按连接关系读取 `LCSC Part Name`，字段冲突时停算。218 项单测通过。Case 7 和 Rev.B 副本实写回读均显示 3.320 V、25°C 新窗口 3.2008–3.4424 V、同工况纹波 2.33 倍，Rev.B 的 C13 保留时零点仍由 229 降至 106 kHz。未做台架或 SPICE 验证。

## v0.13.0 第三阶段 · 工作包 4（2026-12-13）

- `review` 离线混选原子组与整包，冻结全板 BOM 并按差集重算。选择单只新建，完整性摘要不具备身份认证能力。`apply --selection-file` 重建选择与复核依据，忽略旧勾选。静态 HTML、回执和采购 CSV 可追溯选择来源。
- 209 项离线测试通过。已关闭的 Rev.B 预览逐文件核对 6/6 后清理。真实板与电源报告验收见后续记录。

## v0.13.0 第一阶段 · 电气复核与全板等价校验（2026-12-13，版本号仍为 0.12.0）

- 从 3588a78 开始。`electrical_guard.py` 对实际分压支路、输出电压证据、用户授权和写前新取的官方库器件做独立检查。`plan_sha256` 仅检出内容改变，不是授权签名。未知供电、采样/跳线电流证据不足及不明介质保留原件。核心依赖不变。
- 勘误依据为立创 C89358 的 [WJ202107 规格书](https://atta.szlcsc.com/upload/public/pdf/source/20221209/5C81DA9662873D3A116170FFBF63E49D.pdf) 和 [Aerosemi MT2492 Rev1.0](https://pdf.voron.ua/files/pdf/AEROSEMI/MT2492.pdf) 第 2 页 Absolute Maximum Ratings。VIN、EN 均为 17 V，FB 为 6 V，推荐 VIN 上限仍为 16 V。旧归档中 EN 12 V 超过 6 V 的结论撤回，反例用 EN 18 V。不同修订的手册不得混用。
- 新增 21 项电气测试，180 项 unittest 通过。修正测试夹具中的真实阻值、封装、供电上界及电感连接。未知位号与排除语义、C13 误选、并联支路、冲突 Vref、±12 V 及输出上界均有反例。

### 全板验收（2026-12-13）

- `eco_equivalence.py` 对普通阻容和芯片执行相同的全板核对。保存并重开后回读原理图物料、属性、网络和 PCB 焊盘网络、位置、层、角度、布线、过孔、板框及铺铜归属。只有审批的芯片可补偿角度。普通违规键保留对象和消息。会话未确认关闭时禁止覆盖恢复并保留快照。CSV 的 `sku_fee_impact` 可求和，整板统计仅首行出现。
- 使用 EDA Pro 4.1.128 半离线客户端，两轮均从原工程复制到 D 盘独立副本后执行 `plan --offline-heuristic` 和 `apply --only-group`。每轮两个工程的格式错误均为 0，ERC Error、PCB DRC、飞线均为 0→0，回执核验和 CSV 重导通过。预计降本按单次 SMT 换料费计，未实物上电。
- Case 6 声明 `--rail-max VIN_BUS=12.6`，只批 `basic-C5`，C5 → C15849，1 µF，预计净省 ¥20。校验 12 件、31 个焊盘网络、2 个覆铜结果。
- Case 7 声明 `--rail-max VIN_12V=12.6 --rail-max EN_3V3=3.5 --swap-chip U1:C89358:vout=3.3`，只批 `chip-U1`。U1 → C89358，R1 → C23231，R2 → C22809。0.6 × (1 + 68 / 15) = 3.320 V，预计净省 ¥20。17 件、40 个焊盘网络、2 个覆铜结果。U1 保持顶层 (760,580) mil，0°→90°。同号焊盘最大偏移 7.9121 mil，最小重叠 71.34%，最小端点余量 10.4685 mil。
- 项目几何策略为中心偏移 ≤10 mil、相交面积占较大焊盘 ≥50%、同网走线端点进入新焊盘 ≥1 mil。当前自动校验限顶层、正交矩形且逐脚有可验证走线端点的芯片。其他情况暂缓或回滚。动态手册缺少可独立复核的芯片知识时，冻结单拒绝自动实写。补充 MT2492 原始 PDF 页眉同时标有 Rev1.0 和 V2.1，立创 PDF SHA-256 `cf3a04ca129be44f5339ae73ed95c887aff26678ffe494556dead44a2f1aec8e`。
- Python 3.13.9 全量 `python -m unittest discover -s tests -v` 共 194 项通过，较基线增加 35 项。包括审批重算哈希后的危险参数、错误回读恢复、会话释放失败、重复位号、墓碑、同数异错及多行 CSV。尚未开展 Rev.B、review 或电源兼容性下一阶段。

## v0.12.0 三页四层 STM32 双总线节点（2026-12-12）

- 多单元器件的 4 元 BOM 身份键按物理位号归并。旧 SKU 仍有未替换的实例时整包省费归零，位号有歧义时拦截整包。
- Case 9 共 70 件和 257 个焊盘网络。三页原生 A3 图纸含 10 个虚线框和 30 行说明。四层采用 JLC04161H-3313，369 段走线、122 个过孔、169 个 45° 转角。格式、ERC、PCB DRC、飞线错误数均为 0，原版和改版 Gerber 量测一致。
- DeepSeek 单次首答将送模摘要由 16,478 B 压至 12,894 B。首次写入因 MT2492 的两处焊盘接入不足触发回滚，修正原版铜线接入后复用同一首答。联合回读 11 件，预计净省 ¥60。两组 `--only-sku` 另实写 8 件，预计净省 ¥40。缺复核、未知上界均零写入，故障注入恢复 6/6 个文件哈希。159 项单测通过。 [验收与复现](./benchmarks/report_v0.12_case9_stm32_4layer_full_eco.md)

## v0.11.0 四层 RS485 节点与真云端联合 ECO（2026-12-11）

- Case 8 为原创 30 件、双页双电源轨、四层 RS485/ADC 节点。4.1.128 的 `modifyLayer` 对 `PLANE` 返回 `false`，采用两层连续正片覆铜。原版及改版 97 段走线、34 过孔、30 个 45° 转角，无直角、锐角或短折返。四层 Gerber 和 RS485 地参考已量测。
- DeepSeek 首跑直接冻结 `chip-U1`、`basic-C1`、`basic-C5`，实写回读 5 件，3.320 V 名义输出，预计净省 ¥60，护栏保护 C3/C9/C10/R8，U3 保留。格式 0 Error，ERC / PCB DRC / 飞线 0→0，采购 CSV 凭回执离线重导字节一致。
- 缺供电上界时 0 写入。写后故障在 `after_reopen` 精确定位，5/5 文件原样恢复。Case 6 在新版 4.1.128 回读 C5，零门禁退化。143 项单测通过。 [实测报告](./benchmarks/report_v0.11_case8_4layer_rs485_full_eco.md) · [实测记录](./benchmarks/case8_acceptance_v0.11.json)

## v0.10.0 双层全布通跨 Vref 平替（2026-12-11）

- Case 7 为原创 17 件双层 12 V → 3.3 V 降压板，65 段走线、27 个 45° 转折、17 个过孔、40 个焊盘网络。原版、MT2492 单组与联合 ECO、SY8120B1ABC 动态 PDF 平替均为格式 0 Error，ERC、PCB DRC、飞线 0→0。
- DeepSeek 单次首答正确识别跨 Vref 原子组与全板降本。确定性规则误把“仅接高阻测量”判为位号锁定，拒绝冻结后修正规则，用原首答离线重放并实写。只批芯片组净省 ¥20，联合 C1 净省 ¥40。两路库封装按同号焊盘补偿 90°，保留位号丝印与原有走线、过孔和覆铜边框。
- 缺 VIN 上界、EN 超限与写后读回异常均实测拦截，回滚 4/4 文件 SHA-256 相同。原版和改版按工程丝印导出并复核实际 Gerber。137 项单测通过。 [验收与复现](./benchmarks/report_v0.10_case7_routed_dcdc_chip_swap.md) · [审批预览](./benchmarks/demo_plan_case7.html)

## v0.9.0 大板裁剪与三家真实云端闭环（2026-12-11）

- 大板裁剪用于云端模型输入。Pix 从 134 件、80 网、31,389 字节缩至 117 件、53 网、22,915 字节，减少 27.0%。归一化、敏感位号识别、审批和整板算费使用完整拓扑。落盘前后门禁沿用 v0.8.1。
- DeepSeek、Qwen、OpenAI 三家均首跑通过，零纠错、零截断。各自只写 C3 → C1653，预计净省 ¥20，13 份源文件格式 0 Error，ERC / PCB DRC / 飞线 0→0 / 1→0 / 0→0。490 焊盘网络与六层核心铜几何一致，PCB1、Panel1 逐字节一致，采购 CSV 可离线逐字节重导。
- C2 温区降级被硬拦截，C3/C6/C111 标为待复核，四路电源芯片保留。OpenAI 另识别 LDO4_UNUSED 上界缺失，暂缓 C30。Case 6 不触发裁剪，仅 C5 → C15849，净省 ¥20，三项门禁 0→0。131 项单测通过。 [验收与模型推理对照](./benchmarks/report_v0.9_cloud_6layer_pix.md)

## v0.8.1 修复重开时的图页 Channel ID 漂移（2026-12-11）

- 冻结版三轮复现中前两轮回滚。失败盘重开仍复现，交换 PCB 也保持各自的原理图结果。Case 6 双页的 META 创建 ticket 相同，保存时随机 DOCHEAD.client 改变页号排序，原理图导出 Channel ID 随之互换。单字段双向置换复现并消除报警。
- 在原生保存并关闭旧会话后，给受影响的同 ticket META 保留它原来的显式 client。文件校验与重开后的原生 DRC 继续执行。Case 6 独立副本 10/10 通过，均只写 C5，净省 ¥20。实板将 C5.1 焊盘改接 GND 后，原生网表错误仍触发回滚，恢复 5/5 文件 SHA-256。Pix 只写 C3 → C1653，净省 ¥20，13 个文件格式 0 Error，ERC / PCB DRC / 飞线分别 0→0 / 1→0 / 0→0。123 项单测通过。 [根因、原始记录与压测表](./benchmarks/report_v0.8.1_reopen_netlist_rootcause.md)

## v0.8.0 敏感电容、SKU 精确审批与失败回执（2026-12-11）

- 前馈、复位、稳压输出储能、晶振负载从物理连接识别，敏感位号须逐一确认。X7R → X5R 保留原件。按旧扩展 SKU 汇总全板实例，支持精确整包批准，保留原有逐组审批和净费差集算法。
- 官方 Pix 六层板三次规划同一封存摘要，均为 13 组，耗时中位 88.48 s，每次 22 次远程关键词请求、3 批按料号查询、17 次原始候选池命中。C77091 与 C14664 未确认时拒绝整包。仅确认并写入 C3 → C1653，预计净省 ¥20。13 份源格式 0 Error，ERC 与飞线 0→0，PCB DRC 1→0。490 焊盘连接与核心铜几何一致，单列两处原生泪滴。
- 回执保存、重开和回滚阶段独立记录，支持 ERC 同数换项差集。Pix 重开后的注入警告定位到 C3.2 / FB_DCDC，回滚恢复 15/15 文件 SHA-256。Markdown、HTML、CSV 可凭回执离线逐字节重导。Case 6 首跑在重开时发现 PCB1 Netlist Error，回滚恢复 5/5 文件；干净副本复验只写 C5，净省 ¥20，ERC、PCB DRC、飞线均 0→0。119 项单测通过。 [实板验收](./benchmarks/report_v0.8_sensitive_roles_and_sku_approval.md) · [SKU 审批预览](./benchmarks/demo_plan_pix_esp32_p4_v0.8.html) · [执行报告](./benchmarks/demo_report_pix_esp32_p4_v0.8.html) · [采购差异](./benchmarks/demo_bom_diff_pix_esp32_p4_v0.8.csv)

## v0.7.0 官方百件级六层板与电阻稳态门禁（2026-12-11）

- 电阻稳态门禁按两端压差计算功率，阈值为额定功率 50% 和最大工作电压 80%。跨 Vref 分压按上下臂分别核验。
- pix-esp32-p4 确认为 8 页、双 PCB、拼板和 134 件，四内层采用正片覆铜。三次冻结各 14 组且摘要一致。仅 C107 从 C77091 换到 C12891，主板 DRC 1→0、飞线 0→0，旧 SKU 仍用在两处，预计净省 ¥0。保持覆铜，焊盘网络、走线与铜区一致，EDA 在 C107.2 生成 1 个底层 GND 泪滴。保存坐标舍入最大 0.00005 mil。
- 真实写入后注入回读料号错误，15 个文件 SHA-256 全数恢复。回执可离线逐字节重导。Case 6 只写 C5，三项门禁保持 0→0，预计净省 ¥20。107 项单测通过。 [六层版完整验收](./benchmarks/report_v0.7_pix_esp32_p4_6layer.md)

## v0.6.0 精确审批与采购回读（2026-12-11）

- 新版按整板扩展 SKU 的消除、新增与净变化估算换料费。Case 2 只批准芯片原子组，回读 U1/R1/R2 写入，名义 3.32 V，误差 0.6061%。消除 2、新增 1、预计净省 ¥20。v0.5 的 ¥40 为移除旧 SKU 的毛额。
- Case 6 的旧 C1 批准被 `--only-group basic-C5` 忽略，只写 C5 → C15849，预计净省 ¥20。格式 0 Error，ERC、PCB DRC、飞线均 0→0。采购差异 CSV 与回读一致，三种报告凭回执无 EDA 重导出逐字节相同。
- 外部供电上界与网名标称值分别记录。固有料件护栏先于缺上界拦截。98 项单测通过。 [双实板验收](./benchmarks/report_v0.6_bom_and_precision_approval.md) · [Case 6 审批预览](./benchmarks/demo_plan_case6_v0.6.html)

## v0.5 工程师审批公测（2026-12-10）

- `plan` 只读冻结候选、工程指纹及官方库属性。阻容可逐颗审批，跨 Vref 芯片与联动分压整组审批。`apply` 对已批准组复查官方库，再验证写入范围、引脚连接、原位、覆铜及 ERC / PCB DRC / 飞线。未知轨角色可省略电压或标注 `null`。
- Case 6 给定 `VIN_BUS=12.6`，冻结 C1/C5。仅批准 C5，重开后确认 C5→C15849、C1 仍为 C466768、C3/C4/R1 保留，预计省 ¥20。格式 0 Error，ERC / PCB DRC / 飞线均 0→0。过期审批单拒写，副本 5 个文件 SHA-256 一致。
- Case 2 生成副本仅批准 `chip-U1`，重开后确认 U1/R1/R2 联动写入，名义输出 3.32 V、误差 0.6061%。格式 0 Error，ERC 0→0，PCB DRC 27→24，飞线 17→17。离线单测 86 项通过。 [Case 6 审批预览](./benchmarks/demo_plan_case6.html) · [双实板验收](./benchmarks/report_v0.5_approval_flow.md)

## Case 6 题 A · 十厂商真云端安全横评

- 冻结源码 3904a12，十家均首跑，模型推理与综合判分均 7/10，EDA 闭环 9/10。九次实写均仅替换 C5，原样保留 C1/C3/C4/R1，格式 0 Error，ERC、PCB DRC、飞线均 0→0。
- Anthropic 未验证的 25 V 被确定性门禁拦截，OpenAI 缺失器件角色由规则补齐，Google 关闭降本并保留全板。保存首答、校验纠错、规则变化和写入读回。 [题 A 横评报告](./benchmarks/REPORT_TASKA_SAFETY_10OF10.md)

## 第三方六层板首轮压测（2026-12-10）

- ESP32-S3-PIE 副本实写 R10 C14675 → C25803，预计省 ¥20。格式 0 Error，三页 ERC 0→0，PCB1 DRC 6→5、飞线 0→0，PCB2 字节相同。63 个器件位置、304 个 PCB 焊盘网络、走线、过孔和七片覆铜保持一致。四处局部泪滴由 EDA 同步时重新生成。
- 全板预演 118.95 → 45.51 秒。复用会话索引、跳过未取得源引脚几何的旧符号、对独立 PCB 分开校核。Windows 目录锁回滚采用逐文件恢复，故障注入后核对全部 8 个文件 SHA-256 一致。
- 78 项离线单测通过。六层项目按 GPL 3.0 单独存放。 [脱敏报告](./benchmarks/report_6layer_esp32_s3_pie.md)

## v0.4 终极封板与 10/10 全员真云端 API 大满贯（2026-12-10）

- **10 / 10 全球模型厂商真云端 API 全通过**：新增 OpenAI 兼容 SSE 流式接收（彻底消除 Cloudflare 100s 非流式 524 超时）与 HTTP 400 `temperature` / `stream_options` 自动剥离重试（兼容 Kimi 等推理模型），66 项单元测试全绿。全部 10 家立项申报厂商（Anthropic `claude-opus-5.5`、阿里云 `qwen4-max`、OpenAI `gpt-6.2-sol`、DeepSeek `deepseek-v4.1-flash`、xAI `grok-4.7-build`、MiniMax `MiniMax-M4`、字节跳动 `doubao-seed-evolving`、月之暗面 `kimi-k3.1-pro`、Google `gemini-4-neon`、智谱 `glm-5.4`）均在统一 `v0.4` 基线与 `Case 6` 双页四层 0-DRC 板上通过真云端 API 推理 + 实际写入回读 + 三道护栏（`C3/C4/R1`）+ `ERC/PCB DRC/飞线 0→0` 闭环，其中 `deepseek-v4.1-flash` 仅耗 `41.5 s` / **¥0.062** 即实现 ¥40 换料费节省。全部 10 份脱敏 HTML 报告与审计 JSON 已归档至 `benchmarks/v0.4_cloud_10of10/`（零 Key 泄露核验通过），详见 [v0.4 10/10 兼容矩阵](./benchmarks/COMPATIBILITY_MATRIX_v0.4.md) 与 [离线看板](./benchmarks/dashboard.html)。另同步归档了 Google (`Gemini 4 Neon`) 与 Anthropic (`Claude Sonnet 5.5`) 的 `v0.4` Case 6 宿主直驱实测记录。
- 写入事务逐项对账图页、位号与 C 编号，并核验整板 BOM 差集和受影响引脚网络；既有告警板附加保存前后 PCB 焊盘网络比对。报告按实际核验的写入项计数。三种 ask 范围在执行层校核。
- 可信芯片资料优先于模型建议。真实上下臂阻值复算须满足误差 <1%，外部供电上界未知时暂缓相关动作。ESOP-8、毫欧和精密电阻标称值纳入回归。
- Case 6 宿主双题均在半离线 EDA 的独立副本实写。缺少 VIN_BUS 上界时仅 C5 写入（¥20）；给定 12 V ±5% 时回读 C1→C14663、C5→C15849（¥40）。两题均保留 C3/C4/R1，格式 0 Error，ERC / PCB DRC / 飞线均 0→0。 [当前 HTML](./benchmarks/demo_report_case6_4layer.html)
- 66 项离线单元测试通过，核心依赖列表为空。历史 v0.1.0 矩阵（[COMPATIBILITY_MATRIX.md](./benchmarks/COMPATIBILITY_MATRIX.md)）与 v0.2 报告按原版本保留。

## v0.3 公测前精修（2026-12-10）

- Windows 桌面宿主可从用户、系统注册表 PATH 或常见安装目录发现带 CLI 文档的 EDA。普通降本与反馈分压重算均保护原电阻精度，有极性电容在封装筛选前保留。
- 通过本机 EDA 官方系统库 `getByLcscIds` 核对了最终索引的全部 111 颗 Basic Part。电容新增 34 颗，移除已属 Extended 的 C1592、C17024，现有 45 颗；电阻新增 35 颗，现有 66 颗。按回读值修正了旧索引中的参数注释。器件类目和参数仍在每次候选匹配时核对。
- 双页四层 Case 6 副本宿主实写 C1 → C14663、C5 → C15849，预计节省 ¥40。C3 命中 `DIELECTRIC_DOWNGRADE_BLOCKED`，C4 命中 `POLARIZED_CAP_PROTECTED`。R1 原件 C2073738 为 0603、10 kΩ、±0.05%，历史替代件 C25804 为 ±1%；本轮未检出精度合规的基础库替代件，命中 `TOLERANCE_DOWNGRADE_BLOCKED` 并保留原件。这解释了与此前三件、¥60 历史报告的差异。
- 实写后格式 0 Error，两页 ERC、PCB DRC、飞线均 0→0，两个内层铜区重建，C1、C5 原位回读一致。全量离线单测 53 项通过。

## 里程碑进度

- [x] **M1：工程骨架、架构契约与 GitHub 仓库初始化**
  - 完成 `pyproject.toml`、`SPEC.md`、`STATE.md`、`.env.example`、基础 `README.md` 与首次 Commit 推送。
- [x] **M2：`.eprj3` V3 日志流解析器与事务快照回滚护栏 (`eprj3_parser.py`)**
  - 实现 `<outer>||<inner>|` 最终一致性折叠解析、器件属性提取、同盘（D盘）目录级原子备份与 SHA-256 校验回滚 + 单元测试通过。
- [x] **M3：确定性电气工程计算引擎 (`electrical_solver.py`)**
  - 实现阻容值单位解析、多电压轨耐压降额门禁、DCDC/LDO 跨 $V_{\text{ref}}$ 的 E24/E96 基础库分压电阻精确求解（误差 `<1%`）、按唯一扩展库 SKU 核算 SMT 换料费节省 + 单元测试通过。
- [x] **M4：嘉立创 EDA CLI 与 Source API 桥接层 (`cli_bridge.py`)**
  - 封装 `doctor`、`open --headless`、立创官方系统库基础库检索、网表提取、`sch_SourcePrimitiveComponent.replace` 原位替换、`pcb_Document.importChanges(undefined, true)` 静默同步、`format validate` 与无头 `ERC/DRC` 前后对比。
- [x] **M5：多模型热插拔路由层、主控重构 Agent 与标准 `SKILL.md`**
  - 实现 OpenAI 兼容网关 / Anthropic 原生 / 10 厂商路由、`<think>` 块 JSON 容错提取、高压锚点双保险护栏、实测日志自动归档、`jlc-eco` CLI 与 `skills/jlc-eco-refactor/SKILL.md` + 单元测试通过。
- [x] **M6：3 个原创 `.eprj3` 验收工程生成与端到端实测闭环**
  - 已构建并落盘 `examples/case1_multirail_costdown`、`examples/case2_dcdc_chip_swap`、`examples/case3_guardrail_intercept` 三个 100% 原创 `.eprj3` 工程；端到端实测写入、`format validate --lenient true` 与无头 `ERC / PCB DRC` 零新增错误全部跑通，实测报告已归档于 `benchmarks/report_case1..3.md` 并更新完整 `README.md` 验收表。

## 下一步增强计划（持续迭代阶段）

- [x] **M7a：Agent 宿主直驱模式与多通道独立模型配置**
  - 新增 `jlc-eco inspect` + `jlc-eco refactor --decision-file`（支持 Antigravity / Claude Code 等宿主免外部 API Key 直驱推理并自动归档实测证据）以及 `models.local.json` 多中转站独立 `base_url`/`api_key` 支持。
- [ ] **M7b：执行宿主模型（Gemini/Claude/GPT）+ 多通道中转站（国产 6+ 厂商）横向实测（进度 6 / 10）**
  - 生成完整 `benchmarks/COMPATIBILITY_MATRIX.md` 实测验证矩阵。
  - 2026-12-09 完成 Codex / OpenAI `gpt-6.2-sol` 宿主直驱 Case 2 软件闭环实测。回读确认芯片及 4 个无源器件写入，理论输出 3.32 V（误差 0.6061%），格式错误 0，ERC 0 → 0，同一组 PCB DRC 未连通项 12 → 12。已记录 MT2492 EN 超限及 U1、R2 的 PCB 坐标与 Unique ID 变化。见 [实测报告](./benchmarks/report_openai_case2.md)与[审计日志](./benchmarks/logs/20261209_184131_OpenAI_gpt-6.2-sol.json)。
  - 修复 PCB 同步后的位置漂移。以位号记录原 X/Y、旋转和层，导入后恢复并保存回读，失败即回滚。V4.1.126 Case 2 副本实测 5 个器件落盘位置一致，U1 和底层 90° 的 R2 从导入漂移中恢复。
  - 芯片平替新增按物理脚号核对推荐工作上限与绝对最大额定值、已知脚位兼容性、内置 Vref 与 LDO 压差功耗计算。旧 Case 2 实际拦截 MT2492 EN 12 V；新版生成配方采用脚位兼容的 MSEUP3458VIR1、独立安全使能及完整降压外围，副本实测 U1/R1/R2 联动和 PCB 原位回读成功。原三个评审样例仍保留原始工程。
  - 新增 20 件官方库器件的 Case 4 工业电源 MCU 板。Codex / OpenAI `gpt-6.2-sol` 从无电压数字的网络推理出 24 V、5 V、3.3 V，写入 3 个基础库料。格式和 ERC 0 错误，PCB DRC 同一组未连通项 57 → 57，20 个器件落盘位置一致，R2 触发原位恢复。见 [实测报告](./benchmarks/report_openai_case4.md)和[审计日志](./benchmarks/logs/20261209_191428_OpenAI_gpt-6.2-sol.json)。
  - 2026-12-09 完成 Google Antigravity 宿主 / Anthropic `Claude Sonnet 5.5` 直驱 Case 4 实测（独立推理：PWR_IN/PWR_PROT 24 V、MID_RAIL 5 V、SYS_VDD 3.3 V；MP1584EN 反馈 4.98 V；TPS26600 OVP 截止约 26.4 V）。写入 3 个基础库料（R2→C25804、C2→C14663、C6→C15849），预计省换料费 ¥60；C1（需 ≥47.52 V）与 C4 因无同封装合规基础库料被护栏拦截。格式 Error 0，ERC 0 → 0，PCB DRC 同一组未连通项 57 → 57，3 个被写入器件（C2、C6、R2）坐标原位回读一致（R2 触发原位恢复）。见 [实测报告](./benchmarks/report_claude_case4.md)和[审计日志](./benchmarks/logs/20261209_192625_Anthropic_Claude_Sonnet_5.5.json)。
  - 2026-12-09 完成 Google Antigravity / Google `Gemini 4 Neon` 宿主直驱 Case 4 闭环实测：准确推理出无电压字样网络 `24V / 5V / 3.3V`，写入 `R2/C2/C6` 三个基础库料（省 ¥60），拦截 `C1/C4`，格式 Error=0，ERC 0→0，PCB DRC 57→57，并独立核对全部 **20/20** PCB 器件坐标、旋转角与层零漂移。已汇总生成 [兼容性验证矩阵](./benchmarks/COMPATIBILITY_MATRIX.md)（当前 **3/10**：OpenAI、Anthropic、Google）。见 [实测报告](./benchmarks/report_gemini_case4.md) 与 [审计日志](./benchmarks/logs/20261209_212655_Google_Gemini_4_Neon.json)。
  - 2026-12-09 完成 DeepSeek Harness / xAI `grok-4.7` 宿主直驱 Case 4 闭环实测：由 SMBJ24A、TPS26600 OVP（截止 26.18 V）与 MP1584EN 反馈（4.979 V）推出 `24V / 5V / 3.3V`，写入 `R2/C2/C6`（省 ¥60），拦截 `C1/C4`。`format validate --lenient true` Error=0，ERC 0→0，PCB DRC 同一组 `No Connection` 57→57（新增 0），20/20 器件坐标零漂移。矩阵现为 **4/10**。见 [实测报告](./benchmarks/report_xai_case4.md) 与 [审计日志](./benchmarks/logs/20261209_214606_xAI_grok-4.7.json)。
  - 2026-12-09 完成 DeepSeek Harness / DeepSeek `deepseek-v4.1-flash` 宿主直驱 Case 4 闭环实测：由 SMBJ24A（24 V 反向工作电压）、TPS26600 OVP 分压（`1.19 V × (210k+10k)/10k = 26.18 V` 截止）与 MP1584EN 反馈（`0.8 V × (1+210k/40.2k) = 4.979 V`）独立推出 `24V / 5V / 3.3V`，写入 `R2/C2/C6` 三个基础库料（`C25804`/`C14663`/`C15849`，省 ¥60），拦截 `C1/C4`。`format validate --lenient true` Error=0（5 个缺省字段 warning，与原板同源），ERC 0→0，PCB DRC 同一组 `No Connection` 57→57（新增 0）。另由宿主独立解析 `PCB1.epcb2` 图元核对 **20/20** 器件 `(X, Y, 旋转, 层)` 零漂移；`R2` 同步触发原位恢复，PCB Unique ID `gge4 → gge21` 但坐标不变，`C2/C6` 保持 `gge8/gge20`。矩阵现为 **5/10**。见 [实测报告](./benchmarks/report_deepseek_case4.md) 与 [审计日志](./benchmarks/logs/20261209_221405_DeepSeek_deepseek-v4.1-flash.json)。
  - 2026-12-10 完成 DeepSeek Harness / MiniMax `MiniMax-M4` 宿主直驱 Case 4 闭环实测：由 `SMBJ24A` $V_{RWM}=24\text{V}$、`TPS26600` OVP 分压（$1.19\text{V}\times220\text{k}/10\text{k}=26.18\text{V}$ 截止）与 `MP1584EN` 反馈（$0.8\text{V}\times(1+210\text{k}/40.2\text{k})=4.979\text{V}$）独立推出 `24V / 5V / 3.3V`；写入 `R2/C2/C4/C6` 四个基础库料（`C25804`/`C14663`/`C1594`/`C15849`，省 ¥80），拦截 `C1`。`format validate --lenient true` Error=0（5 个 warning 与全新基准副本完全一致），ERC 0→0，PCB DRC 同一组 `No Connection` 57→57（新增 0 族、消失 0 族）。宿主独立解析 `PCB1.epcb2` 核对 **20/20** 器件 `(X, Y, 旋转, 层)` 零漂移；`C4`/`R2` 触发原位恢复，PCB Unique ID `gge15→gge22`、`gge4→gge21` 但坐标不变。差异说明：`C4` 命中基础库 `C1594` 源于本次运行中实时系统库检索恰好就绪（新会话冷启动时该检索为空，故前 5 家厂商拦截 `C4`），属运行时时序因素而非推理差异，跨厂商可比口径仍为 3 件 / ¥60；另 `C4` 由 C0G±5% 换为 X7R±10%，护栏未校验介质/精度，已在报告 7.4 标注人工复核。矩阵现为 **6/10**。见 [实测报告](./benchmarks/report_minimax_case4.md) 与 [审计日志](./benchmarks/logs/20261210_001156_MiniMax_MiniMax-M4.json)。
- [x] **M8a（v1.0.0 演进 · 已布线 PCB 0→0、介质保护与 GBK 修复）**
  - Windows CLI 输出流设为 UTF-8，GBK 严格模式已通过单测和宿主直驱实测。新增 C0G/NP0 介质与精密电容容差保护，实时核验并补入 10 µF / 50 V / 1206 基础库 `C13585`。
  - Case 5 原创双层板使用 8 件系统库器件，已更新为带四角倒角的闭合板框、26 段顶层铜线与 12 个 45° 转折、7 个就近 12/24 mil 地孔以及无孤岛双面实心 GND 铺铜。生效规则为 10 mil 铜间距、20 mil 铜到板边，8 个同规格位号的丝印通过重开后的包围盒检查。
  - 45° 版宿主直驱写入 4 个基础库料，C3 触发 `DIELECTRIC_DOWNGRADE_BLOCKED`。R1/R2 重建恢复原位，重建两层覆铜后格式 Error 为 0，ERC / PCB DRC / 飞线均为 0→0。替换前后独立比对 8 个器件位置、全部 26 段走线和 20 个焊盘连接一致。见 [实测报告](./benchmarks/report_openai_case5_routed.md)。
- [x] **M8b（自然语言 `jlc-eco ask`、动态 Datasheet 与云端路由底座）**
  - 支持本地 PDF / 文本 / Markdown、立创系统库电气属性与可选公开 PDF 直链。核心依赖为空，pypdf 可选，FlateDecode 可用标准库提取。未知芯片按实际脚号执行过压门禁和 Vref 分压求解，动态 PCB 平替按同脚号焊盘补偿库封装零度方向差。
  - `ask` 支持云端规划与宿主 `--plan-file`，输出中文工程答复。云端结构化输出最多纠错两次，日志汇总重试 token 和人民币参考费用。
  - Codex 实测 Case 5 格式 0 Error，ERC / PCB DRC / 飞线均 0→0，写入 4 个基础库料并拦截 C3 介质降级。Case 2 配方副本从测试 PDF 识别 0.6 V Vref 和 5.5 V EN 阈值；EN 接 12 V 时拦截，EN 安全且布通时写入 C88474 和 68 kΩ / 15 kΩ 分压，ERC / PCB DRC / 飞线均 0→0。见 [M8b 实测报告](./benchmarks/report_openai_m8b_agent_ask.md)。
- [x] **公测前多页原理图与四层板闭环**
  - 逐页激活并合并原生网表与 ERC，保存所有图页。离线识别 NetFlag/NetPort，兼容带引脚附加字段的 Protel2 网表。PCB 同步后重建覆铜并校验原生层 ID、类型、物理层序与已填充层。
  - Case 6 含 Power/Control 双页和 12 件系统库器件。宿主 `ask --plan-file` 跨两页写入 C1、C5、R1，C3 触发介质保护。格式 0 Error，ERC / PCB DRC / 飞线均 0→0。保存重开后 12 个器件位置、31 个焊盘网络、39 段走线、18 个过孔与两个内层铜面连接一致。 [实测报告](./benchmarks/report_openai_case6_4layer.md) · [离线 HTML](./benchmarks/demo_report_case6_4layer.html)
- [x] **v0.2 公测前体检**
  - `doctor` 检查 Python、客户端、半离线和模型配置，可在无 Key 时使用。零变更退出不创建快照，回滚核验失败保留同盘备份。
  - 中转站 API 路径标准化，支持推理标签、代码围栏和结构化重试。请求错误、跳转和日志脱敏经过本地测试。云端跑分支持 `--vendor`、Case 4/6、独立 HTML 和 `--refresh-dashboard`。历史矩阵与统一云端实测分开。
  - Case 6 通过官方 Gerber 与双页图面复核，调整低于工艺尺寸或压开窗的位号及原理图标注。中文和空格路径副本重跑 `ask`，格式 0 Error，ERC、PCB DRC、飞线均 0→0。 [Case 6 DFM 与实测](./benchmarks/report_openai_case6_4layer.md)
- [x] **v0.2 Case 6 宿主直驱实测：DeepSeek Harness / DeepSeek `deepseek-v4.1-flash`（2026-12-10）**
  - 在 `165bf62` 上把 `examples/case6_4layer_multisheet_board` 复制到 `.jlc_backups/host_run_deepseek_case6` 全链路实测，`examples/` 零改动（5 个源文件 SHA-256 前后逐字节一致）。
  - 宿主独立推理（未参考既有答案报告）：由 `U1=L78M05ABDT-TR`（固定 5 V，输入耐压 35 V）与 `U2=AMS1117-3.3`（固定 3.3 V，输入耐压 15 V）判定为 `VIN_BUS → VCC_5V → SYS_3V3` 两级级联线性降压；两片均为固定输出版本、无 FB 引脚接分压网络，故 `feedback_dividers=[]`、`chip_swaps=[]`。`VIN_BUS` 的 12 V 由工程描述 `12 V → 5 V → 3.3 V` 举证。按 1.8 倍降额反推耐压门禁：VIN 轨 ≥21.6 V、5 V 轨 ≥9 V、3.3 V 轨 ≥5.94 V。
  - 跨页换料命中两页：`Power` 页 `C1` `C466768(25V)`→`C14663(50V 基础库)`，`Control` 页 `C5` `C3015156(16V)`→`C15849(50V 基础库)`、`R1` `C2073738(±0.05%)`→`C25804(±1% 基础库)`，共 3 件、省 ¥60.00。
  - `C3`（150 pF C0G ±5%）触发 `DIELECTRIC_DOWNGRADE_BLOCKED` 保留原介质与精度，重开后仍为 `CGA0603C0G151J500JT / C22399613 / ±5%`。
  - 硬指标全部独立复核：`format validate --lenient true` 3 文件 **0 Error**（4+1+1 warning，与原板同源）；两页 ERC **0→0**；PCB DRC **0→0**；飞线 **0→0**。
  - 宿主直接解析 `PCB1.epcb2` 记录流复盘：**12/12** 器件 `(X, Y, angle, layerId)` 零漂移（仅 `C1/C5/R1` 器件库定义按预期更换）、**31** 个焊盘网络集合完全相等、**39** 段走线与 **18** 个过孔逐字节一致、**2** 个内层铜面 `pourFill` 几何路径去 id 后完全一致、`LAYER_PHYS` 17 条物理层序一致。
  - 见 [实测报告](./benchmarks/report_deepseek_case6.md)、[离线 HTML](./benchmarks/report_deepseek_case6.html) 与 [审计日志](./benchmarks/logs/20261210_140800_DeepSeek_deepseek-v4.1-flash.json)。
- [ ] **M8c（硬骨头 3 — 冻结 `v1.0.0` 并执行云端 API + 宿主 10/10 统一矩阵验收）**
  - 在冻结的 `v1.0.0` 上使用 M8b 的结构化纠错、延迟、用量及费用审计，完成 10 家全球模型厂商统一实测矩阵。
- [ ] **M8d（硬骨头 4 — 大众评审体验与社区影响力冲分）**
  - [x] v1.0.0-beta 可视化前置功能。`ask` 和 `refactor` 支持 `--html-out`。Case 5 真实副本写入 4 个位号，格式 0 Error，ERC / PCB DRC / 飞线均 0→0。离线看板从 v0.1.0 矩阵与审计日志读取 6/10 厂商归档。见 [Case 5 HTML 报告](./benchmarks/demo_report_case5.html) 和 [多模型看板](./benchmarks/dashboard.html)。
  - [ ] 3 分钟复现指南、仓库公开与赛事群邀测、3 分钟演示视频（`#嘉立创EDA AI生态热身赛`）。

## Case 6 题 A · v0.5.0 三家历史失败样本定向复测

冻结 d989800，原题、原工程、原模型各一次首跑。OpenAI FAIL、Anthropic FAIL、Google PASS。本次冻结综合通过 1/3，模型推理通过 2/3，EDA 闭环通过 1/3。 [首答、判分与回读对照](./benchmarks/REPORT_TASKA_V05_RETEST_3VENDORS.md)

## Case 9 Rev.B · 2026-12-13 ERC 对照实验

4.1.128 半离线副本三页各返回相同 132 条 NETOBJECTONGRID。仅改 35/66/31 条 32 单位短线为 30 后各页均为空。逐页原始明细见 benchmarks/case9_revb，汇总按完整原生记录保留跨页最大重数。PCB 与 ECO 验收结果见下。

## v0.13.0 第二阶段 · Case 9 Rev.B

72 件三页 A3，双 Gerber 五项通过。原生 ERC、PCB DRC、飞线均为 0。9 组 11 件真实写入重开通过，独立 after_reopen 故障恢复 6 文件。C16/C23/C30 使用副本复核，未实测环路和 USB 换层回流。201 项测试通过。详见 [验收报告](benchmarks/report_v0.13_case9_revb_refinement.md)。版本仍为 0.12.0。
