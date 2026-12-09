# SPEC.md — 技术架构与模块接口契约（多模型协同基准文档）

> **致所有接力开发的 AI 模型**：在修改任何代码前，请先阅读本文件与 `STATE.md`。本项目严格对齐已通过审核的《拓扑感知基础库降本与芯片平替智能体》立项承诺，所有设计以 **100% 可复现闭环、零破坏原工程、零外部重依赖** 为第一准则。

## 1. 立项四大核心能力映射

1. **电路拓扑电气边界推理 (`eprj3_parser.py` + `llm_router.py`)**
   - 解析 `.eprj3` 下的 `.esch2` V3 双 JSON 日志流（`<outer>||<inner>|`）及通过 CLI 提取跨页网表。
   - 压缩生成低 Token 开销的电路拓扑摘要（节点连接关系、网络名、位号、封装、当前值与立创 `C编号`）。
   - 由大模型输出严格结构化 JSON：各供电网络真实电压（`rail_voltages`）及各无源/有源器件角色与电气约束（`component_roles`）。
2. **嘉立创 SMT 基础库安全降本替换 (`electrical_solver.py` + `cli_bridge.py`)**
   - 确定性降额核验：电容额定耐压须 $\ge \max(1.8 \times V_{\text{rail}}, V_{\text{rail}} + 3\text{V})$（高压轨如 24V 强制 $\ge 50\text{V}$ 常用基础库档位）；精密反馈分压电阻精度须 $\le 1\%$。
   - 调用 `eda.lib_Device.search(..., LCSC_SYS_LIB)` 与 `getByLcscIds`，严格筛选 `JLCPCB Part Class == "Basic Part"` 且同封装（`Supplier Footprint` 一致）的合规器件，计算节省的扩展库换料费（¥20/种）。
3. **芯片国产平替与外围参数联动重构 (`electrical_solver.py` + `refactor_agent.py`)**
   - 针对 Pin-to-Pin 或兼容封装的 DCDC/LDO 平替（如原芯片 $V_{\text{ref1}} = 0.8\text{V}$ 替换为国产基础库/优选芯片 $V_{\text{ref2}} = 0.6\text{V}$）。
   - Python 确定性求解器从 E24/E96 嘉立创基础库常用阻值表中搜索最优 $(R_{\text{top}}, R_{\text{bot}})$ 组合，使 $V_{\text{out}} = V_{\text{ref2}} \cdot (1 + R_{\text{top}} / R_{\text{bot}})$ 相对目标输出电压误差 $< 1.0\%$，协同替换主芯片与外围分压反馈电阻。
4. **异常拦截与事务回滚护栏 (`eprj3_parser.py` + `cli_bridge.py`)**
   - 写入前创建 `.eprj3` 完整事务快照（`ProjectSnapshot`）。
   - 遇到：① 高压轨无同封装合规耐压基础库器件；② 异封装/引脚不兼容芯片替换请求 —— 自动拦截违规写入，输出人工改版建议清单。
   - 写入使用 `eda.sch_SourcePrimitiveComponent.replace`（保持 `Unique ID` 不变，保护 PCB 封装关联），写后执行 `waitForPersistReady` + `lceda-pro format validate` + `waitForAllDocsConsistent` + `sch_Drc.check` / `pcb_Drc.checkDetailed`。若新增任何 Error 级 DRC 违规，自动触发快照回滚。

## 2. 目录结构契约

```text
jlc-eco-refactor/
├── pyproject.toml                  # 零第三方强制依赖，纯 Python >=3.10 标准库即可运行
├── SPEC.md                         # 架构与接口契约（本文件）
├── STATE.md                        # 实时开发进度看板（每次 Commit 更新）
├── README.md                       # 中文交付文档（含 #嘉立创EDA AI生态热身赛 话题与验收表）
├── .env.example                    # 多厂商模型与中转网关环境变量模板
├── skills/
│   └── jlc-eco-refactor/
│       └── SKILL.md                # 标准 Agent Skill 封装（支持 Antigravity / Claude Code 等挂载）
├── src/
│   └── jlc_eco_refactor/
│       ├── __init__.py
│       ├── eprj3_parser.py         # .eprj3 V3 日志流解析、拓扑摘要提取、事务快照与回滚
│       ├── electrical_solver.py    # 单位归一化、耐压降额判定、E24/E96 分压网络精确求解、SMT 降本核算
│       ├── cli_bridge.py           # lceda-pro V4.1.126+ 桥接封装（系统库检索、Source 替换、format validate、无头 DRC）
│       ├── llm_router.py           # 10 家全球模型厂商统一兼容路由器 + JSON 提取防呆 + 实测证据日志落盘
│       ├── refactor_agent.py       # 端到端重构闭环编排器与 Markdown 审计报告生成
│       └── cli.py                  # `jlc-eco` 命令行入口（analyze / refactor / benchmark / validate）
├── examples/                       # 3 个原创 100% 版权纯净的 .eprj3 验收测试工程
├── benchmarks/                     # 多模型同一任务实测验证记录输出目录
├── scripts/
│   ├── build_demo_projects.py      # 调用 lceda-pro 自动构建 3 个标准 .eprj3 验收测试工程
│   └── run_benchmark.py            # 一键批量实测多家大模型并生成兼容性验证报告
└── tests/                          # Python 单元测试套件
```

## 3. V4.1.126 CLI 实测铁律（严禁违背）

1. **立创官方系统库 UUID**：固定为 `"0819f05c4eef4c71ace90d822a990e87"`；禁用 `batchSearchDevices`（V4.1.126 存在 `result.lists` Beta Bug），一律使用 `eda.lib_Device.search(keyword, LCSC_SYS_LIB, ...)` + `eda.lib_Device.getByLcscIds([...])`。
2. **Windows 管道捕获**：调用 `lceda-pro` 必须通过管道捕获 `stdout`（Python `subprocess.run(..., capture_output=True)`），长 JS 脚本一律写临时文件通过 `--code-file` 传入，路径统一使用正斜杠 `/`。
3. **双链路一致性等待**：`sch_SourcePrimitiveComponent.replace` 写入后，磁盘校验前必调 `sch_SourceDocument.waitForPersistReady`，画布网表与 DRC 检查前必调 `openDocument` + `waitForDocumentReady` + `sch_Document.waitForAllDocsConsistent`。
