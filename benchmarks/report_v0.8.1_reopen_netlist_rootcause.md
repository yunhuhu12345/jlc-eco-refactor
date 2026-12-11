# v0.8.1 Case 6 重开网表错误根因与稳定性验收

基线 `f4ba73d`，修复版 v0.8.1。嘉立创 EDA Pro 4.1.126 半离线，Windows MinGit 与 Python 3.13。使用本地确定性计划与独立 D 盘副本。 [v0.8 历史回归](./report_v0.8_sensitive_roles_and_sku_approval.md)

## 三轮冻结版现行

| 轮次 | 规划 s | 应用 s | 保存时 PCB DRC | 重开 PCB DRC | 事务 |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 35.37 | 51.22 | 0 | 1 | rolled_back |
| 2 | 63.30 | 53.25 | 0 | 1 | rolled_back |
| 3 | 35.53 | 50.09 | 0 | 0 | committed |


第 1 轮的 `PCB1 / Import Changes / Netlist Error` 在 `after_reopen` 出现，ERC 与飞线为 0。下方是原生违规对象的全部返回字段，外加桥接原先附带的板名和 UUID。原生对象未提供 `message`、`obj2`、`netName`。

```json
[
  {
    "ruleName": "Import Changes",
    "errorType": "Netlist Error",
    "layerIds": [],
    "position": {
      "x": 0,
      "y": 0
    },
    "obj1": "",
    "obj1Type": "Schematic Netlist",
    "obj2Type": "PCB Netlist",
    "explanation": "PCB and schematic netlist does not match. You can click on the rule name \"Import Changes\" to view the difference.",
    "globalIndex": "err0",
    "board": "e5f41798c1b74312",
    "boardName": "PCB1"
  }
]
```

## 对照 A · 同字节工程独立重开

从 EDA 重开返回后、回滚前复制磁盘现场。该快照与原 EDA 保存返回时的 5 个文件 SHA-256 一致。在另一个干净路径和新无头会话重开，板上再次得到同一错误，五个 SHA-256 仍一致。另做第 2 次原生 DRC，以及失败、成功快照的 PCB 交叉替换。工程和 PCB 就绪状态均为 `ready`。

| 样本 | 首次 DRC | 同会话读取 PCB 网表后 DRC | 文件未变 |
| --- | ---: | ---: | --- |
| 原失败快照 | 1 | 1 | 是 |
| 原成功快照 | 0 | 0 | 是 |
| 失败样本的原理图与清单 + 成功 PCB | 1 | 1 | 是 |
| 成功样本的原理图与清单 + 失败 PCB | 0 | 0 | 是 |

## 对照 B · 文件、物料与连接

| 文件 | 失败瞬间 SHA-256 | 成功运行 SHA-256 | 内容比较 |
| --- | --- | --- | --- |
| `case6_4layer_multisheet_board.eprj3` | `5cc1fcd1deff45c2f6169d135ef642cae985ea07a3281feee1dd20ee008fb5e4` | `70e12f40dc28c9e14cea97cae6d9e949915a9bd3b675fc0b054d8267c6c24979` | 仅 3 个节点的 version、updateTime 变动，共 6 字段 |
| `pcb/PCB1.epcb2` | `89c5cac114a0ce07280454506e3a04911bd094c0644c89f40f6a19ad809172e6` | `a8b042c45ab9fe3d759dcdd20376c755cdf05649fcb7e318a34d919ec6621a17` | C5 重建 ID、关联的焊盘/泪滴 ID、填铜图元 ID；31 个焊盘网络、位置与核心铜几何一致 |
| `sch/Schematic1/Control.esch2` | `8e40388d1f63a39c4f9e67b26c408126f999899647e03232874c70b37463ad0b` | `5e9957691cf3aa714b33b41fd120e2636a26b2e1d482d391dcbe811036ea143b` | DOCHEAD 版本、时间和 client 及临时图元删除记录不同；折叠后的有效记录相同 |
| `sch/Schematic1/Power.esch2` | `61ff5b5979a85e6d494c9e0e265fb7b3c90a6a5f73b189f6e0f591299190e780` | `61ff5b5979a85e6d494c9e0e265fb7b3c90a6a5f73b189f6e0f591299190e780` | 逐字节一致 |
| `sch/Schematic1/Schematic1.ecfg` | `995b6aa7ee48f741761466287cd8bc1d4df37e214d0b1cfe2be133a5b2b7c2a9` | `995b6aa7ee48f741761466287cd8bc1d4df37e214d0b1cfe2be133a5b2b7c2a9` | 逐字节一致 |

两份快照中，C5 的 Device UUID 都是 `4a2b7805aadb9602`，Unique ID 都是 `gge11`，脚 1 为 SYS_3V3、脚 2 为 GND。原理图与 PCB 的实时 JLCEDA 网表返回同样的料号与焊盘连接。失败样本却有以下 12 项 Channel ID 差异。成功样本同列一致。

| 位号 | 失败样本原理图 Channel ID | 失败样本 PCB Channel ID |
| --- | --- | --- |
| C1 | `$2I4` | `$1I4` |
| C2 | `$2I5` | `$1I5` |
| C3 | `$1I3` | `$2I3` |
| C4 | `$2I6` | `$1I6` |
| C5 | `$1I4` | `$2I4` |
| C6 | `$2I7` | `$1I7` |
| J1 | `$2I1` | `$1I1` |
| J2 | `$1I2` | `$2I2` |
| R1 | `$1I1` | `$2I1` |
| R2 | `$1I5` | `$2I5` |
| U1 | `$2I2` | `$1I2` |
| U2 | `$2I3` | `$1I3` |

## 单变量实验与修复

V4.1.126 从页的首条 META 生成内部页编号。创建 ticket 相等时，用 client 和页 UUID 确定顺序。此板 Power、Control 的首条 META.ticket 都是 2。基线两页继承同一个 DOCHEAD.client `7daf00b2a9829c19`，Power 在 Control 之前。保存 Control 时，源数据保存路径为该页生成新 DOCHEAD.client。若新值排在 Power 原有作者之前，独立重开后两页页编号反转，原理图网表重新计算的 Channel ID 与已同步 PCB 的 Channel ID 发生分歧。

| 单字段实验 | 变动 | 原生 PCB DRC | PCB 文件 |
| --- | --- | ---: | --- |
| 失败 Control 的 DOCHEAD.client 换成成功值 | `4d4c929beaa4b07f#api-place` → `a22558b03292189c#api-place` | 0 | 逐字节一致 |
| 成功 Control 的 DOCHEAD.client 换成失败值 | `a22558b03292189c#api-place` → `4d4c929beaa4b07f#api-place` | 1 | 逐字节一致 |
| 失败 Control 的初始 META.ticket 从 2 改为 3 | `2` → `3` | 0 | 逐字节一致 |
| 失败 Control 的初始 META.client 显式写回原始作者 | `继承 DOCHEAD` → `7daf00b2a9829c19` | 0 | 逐字节一致 |

官方 API 文档说明 `PCB_Document.save` 成功返回仍须核验磁盘。`SCH_SourceDocument.waitForPersistReady` 等落盘队列，`DMT_Project.waitForReady` 等工程树，`SCH_Document.waitForAllDocsConsistent` 等画布一致性。它们各自的就绪范围与本次创建记录归属不同。

补丁在保存前记录同一原理图内相同创建 ticket 的 META 原始 client。原生保存完成、旧会话关闭后，只给发生归属漂移的 META 记录补上其既有 client。保留原生新 DOCHEAD、时间戳、ticket、META 内容和所有 PCB 文件。然后执行格式校验和新会话的完整原生 DRC、ERC、BOM、引脚及飞线核验。

## 修复后十轮 Case 6

首轮从零个活动 EDA 编辑会话启动新的无头会话。十轮使用独立的原板副本，每轮完整执行 plan 和 apply。本表门禁顺序为 ERC / PCB DRC / 飞线。回滚列的横线表示本轮未回滚。

| 轮次 | 规划 s | 应用 s | 基线 | 保存 | 重开 | 回滚 | 保留 META 客户端 | 格式错误 | ECO |
| --- | ---: | ---: | --- | --- | --- | --- | ---: | ---: | --- |
| 01 | 34.81 | 46.20 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 02 | 32.79 | 44.81 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 03 | 34.15 | 44.29 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 04 | 35.25 | 46.77 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 05 | 34.38 | 45.45 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 06 | 33.94 | 45.67 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 07 | 34.20 | 46.61 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 08 | 33.42 | 45.53 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 09 | 34.10 | 43.92 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |
| 10 | 33.38 | 46.11 | 0/0/0 | 0/0/0 | 0/0/0 | — | 1 | 0 | C5 → C15849，¥20 |

十轮均为四份设计源文件格式 0 Error。每次只写入 C5，预计净省 ¥20.00。规划中位数 34.12 s，应用中位数 45.60 s。

## 真实不一致反例与 Pix

在独立 Case 6 副本真实写入并保存后，在重开前把 C5.1 的磁盘焊盘网络由 SYS_3V3 改为 GND，保留原理图网络。原生 DRC 返回新增违规，事务在 `after_reopen` 拦截，已写入结果为 0，恢复 5/5 文件 SHA-256。

```json
[
  {
    "ruleName": "copperThickness1oz",
    "errorType": "Safe Spacing",
    "layerIds": [
      1
    ],
    "position": {
      "x": 1132.4,
      "y": 720
    },
    "obj1": "d7166e3341f97749",
    "obj1Type": "Track",
    "obj2": "534ba11f0fc9e89ae15",
    "obj2Type": "SMD Pad",
    "explanation": "copperThickness1oz",
    "minDistance": 0,
    "clearance": 1,
    "globalIndex": "err0",
    "board": "e5f41798c1b74312",
    "boardName": "PCB1"
  },
  {
    "ruleName": "copperThickness1oz",
    "errorType": "Safe Spacing",
    "layerIds": [
      1
    ],
    "position": {
      "x": 1116.692,
      "y": 737.7165
    },
    "obj1": "534ba11f0fc9e89ae15",
    "obj1Type": "SMD Pad",
    "obj2": "aaad77cf5bb583ce",
    "obj2Type": "TearDrop",
    "explanation": "copperThickness1oz",
    "minDistance": 0,
    "clearance": 1,
    "globalIndex": "err1",
    "board": "e5f41798c1b74312",
    "boardName": "PCB1"
  },
  {
    "ruleName": "Common",
    "errorType": "No Connection",
    "layerIds": [
      1
    ],
    "position": {
      "x": 1132.44,
      "y": 720
    },
    "obj1": "534ba11f0fc9e89ae15",
    "obj1Type": "SMD Pad",
    "explanation": "Common",
    "globalIndex": "err3",
    "board": "e5f41798c1b74312",
    "boardName": "PCB1",
    "pad_identity": [
      "C5",
      "1",
      "GND"
    ]
  },
  {
    "ruleName": "Common",
    "errorType": "No Connection",
    "layerIds": [
      1
    ],
    "position": {
      "x": 1187.56,
      "y": 720
    },
    "obj1": "534ba11f0fc9e89ae14",
    "obj1Type": "SMD Pad",
    "explanation": "Common",
    "globalIndex": "err4",
    "board": "e5f41798c1b74312",
    "boardName": "PCB1",
    "pad_identity": [
      "C5",
      "2",
      "GND"
    ]
  },
  {
    "ruleName": "Import Changes",
    "errorType": "Netlist Error",
    "layerIds": [],
    "position": {
      "x": 0,
      "y": 0
    },
    "obj1": "",
    "obj1Type": "Schematic Netlist",
    "obj2Type": "PCB Netlist",
    "explanation": "PCB and schematic netlist does not match. You can click on the rule name \"Import Changes\" to view the difference.",
    "globalIndex": "err2",
    "board": "e5f41798c1b74312",
    "boardName": "PCB1"
  }
]
```

Pix 六层板按 `--only-sku C91701 --ack-review C3` 只写 C3 → C1653，预计净省 ¥20.00。13 份源文件 0 Error，ERC 0→0、PCB DRC 1→0、飞线 0→0，保铜和位置核验通过。

## 复现命令

从隔离副本执行，未修改本仓库样例与六层板基线。

```powershell
jlc-eco plan .jlc_backups/case6-copy --offline-heuristic --rail-max VIN_BUS=12.6 --out .jlc_backups/case6.approval.json
jlc-eco apply .jlc_backups/case6-copy --approval-file .jlc_backups/case6.approval.json --only-group basic-C5 --receipt-out .jlc_backups/case6.receipt.json
```
