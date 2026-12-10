"""在本地目录生成原创嘉立创 .eprj3 验收样例，保留仓库中的评审基准工程。"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from jlc_eco_refactor.cli_bridge import LcedaCliBridge, LCSC_SYS_LIB_UUID  # noqa: E402

JS_BUILDER = r"""
const { parts, pinNets, strictPins, systemLibrary } = __CLI__.args;
const sleep = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('boot_' + Math.random(), ms, r));
let proj;
let board;
for (let i = 0; i < 40; i++) {
  await eda.dmt_Project.waitForReady();
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  board = proj?.data?.find(d => d.itemType === 'Board' && d.schematic?.page?.length && d.pcb?.uuid);
  if (board) break;
  await sleep(250);
}
if (!board) throw new Error('无法加载 D 盘种子工程中的原理图与 PCB');
const projectId = proj.uuid;
const sch = board.schematic;
const page = sch.page[0];
const pcb = board.pcb;

// 批量查询所需立创 C 编号器件
const lcscList = [...new Set(parts.map(p => p.lcsc))];
const devItems = await eda.lib_Device.getByLcscIds(lcscList, systemLibrary);
const devByLcsc = {};
for (const d of (devItems || [])) {
  const sp = d.otherProperty?.['Supplier Part'];
  if (sp && d.libraryUuid === systemLibrary) devByLcsc[sp.toUpperCase()] = d;
}

const primByDes = {};
for (const p of parts) {
  const dev = devByLcsc[p.lcsc.toUpperCase()];
  if (!dev) throw new Error('未在立创系统库找到器件: ' + p.lcsc);
  const addRes = await eda.sch_SourcePrimitiveComponent.add({
    projectId,
    schematicName: sch.name,
    pageName: page.name,
    libraryUuid: dev.libraryUuid,
    name: dev.name,
    x: p.x,
    y: p.y,
    designator: p.designator
  });
  if (!addRes || !addRes.ok) {
    throw new Error('放置器件失败 ' + p.designator + ': ' + JSON.stringify(addRes));
  }
  primByDes[p.designator] = addRes.value.primitiveId;
}

// 读取各器件引脚精确坐标并为每个指定引脚拉出带网络名的标准引出导线（保证电气连接清晰且零重叠）
for (const [des, netMap] of Object.entries(pinNets)) {
  const primitiveId = primByDes[des];
  if (!primitiveId) continue;
  const geomRes = await eda.sch_SourcePin.getGeometry({
    projectId,
    schematicName: sch.name,
    pageName: page.name,
    primitiveId
  });
  if (!geomRes || !geomRes.ok) throw new Error('读取器件引脚失败: ' + des);
  const pins = geomRes.value || [];
  const unusedKeys = new Set(Object.keys(netMap));

  for (const pin of pins) {
    const keyNum = String(pin.pinNumber ?? pin.number ?? '');
    const keyName = String(pin.pinName ?? pin.name ?? '');
    const mapKey = Object.hasOwn(netMap, keyNum) ? keyNum : keyName;
    const targetNet = netMap[mapKey];
    if (strictPins && !targetNet) throw new Error('缺少引脚定义: ' + des + '.' + keyNum + ' ' + keyName);
    unusedKeys.delete(mapKey);
    if (targetNet === '__NC__') {
      const nc = await eda.sch_SourcePin.setNoConnect({
        projectId,
        schematicName: sch.name,
        pageName: page.name,
        primitiveId,
        pinId: pin.pinId,
        noConnect: true
      });
      if (!nc?.ok) throw new Error('设置空脚失败 ' + des + '.' + keyNum + ': ' + JSON.stringify(nc));
      continue;
    }
    if (!targetNet) continue;

    const px = Number(pin.x);
    const py = Number(pin.y);
    const side = String(pin.side || 'right').toLowerCase();
    let ex = px + 40;
    let ey = py;
    if (side.includes('left')) { ex = px - 40; ey = py; }
    else if (side.includes('top') || side.includes('up')) { ex = px; ey = py + 40; }
    else if (side.includes('bottom') || side.includes('down')) { ex = px; ey = py - 40; }

    const wRes = await eda.sch_SourcePrimitiveWire.add({
      projectId,
      schematicName: sch.name,
      pageName: page.name,
      line: [[px, py], [ex, ey]],
      net: targetNet
    });
    if (!wRes || !wRes.ok) {
      throw new Error('创建引出导线失败 ' + des + '.' + keyNum + ': ' + JSON.stringify(wRes));
    }
  }
  if (strictPins && unusedKeys.size) {
    throw new Error('器件不存在给定脚号: ' + des + ' ' + Array.from(unusedKeys).join(', '));
  }
}

const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId });
if (!persisted?.ok) throw new Error('原理图源数据写入失败');

// 打开原理图与 PCB 同步导入封装并保存落盘
const sTab = await eda.dmt_EditorControl.openDocument(page.uuid);
if (sTab) await eda.dmt_EditorControl.waitForDocumentReady(sTab);
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 25000 });
await eda.sch_Document.save();

if (pcb && pcb.uuid) {
  const pTab = await eda.dmt_EditorControl.openDocument(pcb.uuid);
  if (pTab) await eda.dmt_EditorControl.waitForDocumentReady(pTab);
  await eda.pcb_Document.importChanges(undefined, true);
  await eda.pcb_Document.save();
}

await eda.sch_SourceDocument.waitForPersistReady({ projectId });

return {placed: Object.keys(primByDes).length};
"""


JS_OPEN_CASE5 = r"""
const sleep = ms => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('case5_wait', ms, resolve));
let board;
for (let attempt = 0; attempt < 40; attempt++) {
  await eda.dmt_Project.waitForReady();
  const project = await eda.dmt_Project.getCurrentProjectInfo();
  board = project?.data?.find(item => item.itemType === 'Board' && item.pcb?.uuid);
  if (board) break;
  await sleep(250);
}
if (!board?.schematic?.page?.[0]) throw new Error('Case 5 原理图或 PCB 未就绪');
async function openReady(uuid) {
  const tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab)) {
    throw new Error('Case 5 文档加载失败: ' + uuid);
  }
}
"""

JS_ROUTE_CASE5 = JS_OPEN_CASE5 + r"""
await openReady(board.pcb.uuid);
const top = 1, bottom = 2, boardOutline = 11;

// All dimensions are in mil. J1 is along the lower edge, with the LDO and
// decoupling capacitors above it and the monitor divider in the lower right.
const placement = {
  J1: [350, 200, 0], U1: [555, 530, 0],
  C1: [560, 660, 0], C2: [812, 615, 0], C3: [910, 250, 0], C4: [875, 530, 180],
  R1: [755, 350, 0], R2: [900, 350, 0],
};
const components = await eda.pcb_PrimitiveComponent.getAll();
if (components.length !== Object.keys(placement).length) throw new Error('PCB 封装数量不符');
for (const c of components) {
  const [x, y, rotation] = placement[c.getState_Designator()];
  const moved = await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {x, y, rotation, layer: top});
  if (!moved) throw new Error('PCB 布局失败: ' + c.getState_Designator());
}
const pads = new Map();
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const [x, y, rotation] = placement[c.getState_Designator()];
  if (Math.abs(c.getState_X() - x) > 1e-6 || Math.abs(c.getState_Y() - y) > 1e-6
      || c.getState_Rotation() !== rotation || c.getState_Layer() !== top) {
    throw new Error('PCB 布局坐标回读不符: ' + c.getState_Designator());
  }
  for (const p of await c.getAllPins()) {
    const terminal = c.getState_Designator() + '.' + p.getState_PadNumber();
    pads.set(terminal, {x: p.getState_X(), y: p.getState_Y(), net: p.getState_Net()});
  }
}
function pin(name, net) {
  const p = pads.get(name);
  if (p?.net !== net) throw new Error('焊盘网络不符: ' + name + ' / ' + net);
  return [p.x, p.y];
}
function rectangle(x1, y1, x2, y2) {
  const polygon = eda.pcb_MathPolygon.createPolygon([x1, y1, 'L', x2, y1, x2, y2, x1, y2, x1, y1]);
  if (!polygon) throw new Error('矩形轮廓无效');
  return polygon;
}
const outline = await eda.pcb_PrimitivePolyline.create('', boardOutline, rectangle(110, 80, 1100, 760), 1);
if (!outline) throw new Error('板框创建失败');

async function trace(net, width, ...points) {
  for (let i = 1; i < points.length; i++) {
    const [x1, y1] = points[i - 1], [x2, y2] = points[i];
    if (x1 === x2 && y1 === y2) continue;
    if (x1 !== x2 && y1 !== y2) throw new Error('走线不是正交线段: ' + net);
    if (!await eda.pcb_PrimitiveLine.create(net, top, x1, y1, x2, y2, width)) {
      throw new Error('布线失败: ' + net);
    }
  }
}

const vin = 'VIN_5V';
const vinIn = pin('J1.1', vin), vinLdo = pin('U1.3', vin), vinCap = pin('C1.1', vin);
await trace(vin, 20, vinIn, [vinIn[0], vinLdo[1]], vinLdo);
await trace(vin, 16, vinCap, [vinCap[0], vinLdo[1]]);

const out = 'VOUT_3V3';
const outJ = pin('J1.3', out), outLdo = pin('U1.2', out), outTab = pin('U1.4', out);
const outBulk = pin('C4.1', out), outBypass = pin('C2.1', out), divider = pin('R1.1', out);
await trace(out, 20, outJ, [outJ[0], outTab[1]], outTab, outLdo, outBulk);
await trace(out, 16, outBypass, [outBypass[0], outBulk[1]], outBulk);
await trace(out, 12, divider, [outJ[0], divider[1]]);

const mon = 'MON';
const monJ = pin('J1.4', mon), monUpper = pin('R1.2', mon);
const monLower = pin('R2.1', mon), monCap = pin('C3.1', mon);
await trace(mon, 12, monJ, [monUpper[0], monJ[1]], monUpper, monLower);
await trace(mon, 12, monCap, [monUpper[0], monCap[1]]);

const ground = 'GND', returnX = 1030, returnBottom = 115, returnTop = 711;
const groundJ = pin('J1.2', ground), groundIn = pin('C1.2', ground), groundBypass = pin('C2.2', ground);
await trace(ground, 20, groundJ, [groundJ[0], returnBottom], [returnX, returnBottom],
  [returnX, returnTop], [groundIn[0], returnTop], groundIn);
await trace(ground, 16, groundBypass, [groundBypass[0], returnTop]);
for (const terminal of ['U1.1', 'C4.2', 'C3.2', 'R2.2']) {
  const p = pin(terminal, ground);
  await trace(ground, 16, p, [returnX, p[1]]);
}
for (const [x, y] of [[groundJ[0], returnBottom], [returnX, 670]]) {
  if (!await eda.pcb_PrimitiveVia.create(ground, x, y, 16, 32)) throw new Error('GND 过孔创建失败');
}

const pourBoundary = rectangle(126, 96, 1084, 744);
for (const layer of [top, bottom]) {
  const pour = await eda.pcb_PrimitivePour.create(ground, layer, pourBoundary, 'solid', false, 'GND', 1, 10);
  if (!pour) throw new Error('GND 铺铜边框创建失败: ' + layer);
}
const regions = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
if (!Array.isArray(regions) || regions.length !== 2) throw new Error('GND 双层覆铜未生成');
if (await eda.pcb_Document.save() !== true) throw new Error('Case 5 PCB 保存失败');
return {poured: regions.length};
"""

JS_VERIFY_CASE5 = JS_OPEN_CASE5 + r"""
await openReady(board.schematic.page[0].uuid);
const consistent = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 25000});
if (!consistent?.ok) throw new Error('Case 5 原理图未同步');
const erc = await eda.sch_Drc.check(true, false, true);
if (!Array.isArray(erc)) throw new Error('未返回 Case 5 ERC 明细');

await openReady(board.pcb.uuid);
if (await eda.pcb_Document.getCalculatingRatlineStatus() === 'inactive') {
  if (await eda.pcb_Document.startCalculatingRatline() !== true) throw new Error('飞线计算未启动');
}
const drc = await eda.pcb_Drc.checkDetailed();
const rats = await eda.pcb_Document.getRatlines();
if (!Array.isArray(drc?.violations) || !Array.isArray(rats?.items) || typeof rats.hasMore !== 'boolean') {
  throw new Error('未返回 Case 5 PCB DRC 或飞线明细');
}
const outline = await eda.pcb_PrimitivePolyline.getAll(undefined, 11);
const lines = await eda.pcb_PrimitiveLine.getAll();
const pours = await eda.pcb_PrimitivePour.getAll('GND');
const filledLayers = [];
for (const pour of pours) {
  const fill = await pour.getCopperRegion();
  if (fill?.getState_PourFills()?.length) filledLayers.push(pour.getState_Layer());
}
const stackup = await eda.pcb_Layer.getStackup();
return {
  erc: erc.filter(e => e.type === 'error' || e.type === 'fatalError'),
  violations: drc.violations,
  ratlines: rats.items,
  moreRatlines: rats.hasMore,
  outlineCount: outline.length,
  traceCount: lines.length,
  traceNets: [...new Set(lines.map(line => line.getState_Net()))].sort(),
  topOnly: lines.every(line => line.getState_Layer() === 1),
  groundPours: pours.map(p => p.getState_Layer()).sort(),
  filledLayers: filledLayers.sort(),
  copperLayers: stackup.layers.filter(layer => layer.kind === 'copper').map(layer => layer.layerId),
};
"""


DEMO_SPECS = [
    {
        "projectName": "case1_multirail_costdown",
        "description": "正常场景1：含24V/5V/3.3V三供电轨且未显式标耐压的扩展库阻容控制板（基础库安全降本验证）",
        "parts": [
            {"designator": "C1", "lcsc": "C466768", "x": 200, "y": 500},   # 100nF 0603 Extended Part (挂 24V 高压轨)
            {"designator": "C2", "lcsc": "C466768", "x": 450, "y": 500},   # 100nF 0603 Extended Part (挂 5V VBUS 轨)
            {"designator": "C3", "lcsc": "C3015156", "x": 700, "y": 500},  # 1uF 0603 Extended Part (挂 3.3V 逻辑轨)
            {"designator": "R1", "lcsc": "C2073738", "x": 200, "y": 280},  # 10k 0603 Extended Part (挂 3.3V 上拉)
            {"designator": "R2", "lcsc": "C2904521", "x": 450, "y": 280},  # 4.7k 0603 Extended Part (挂 I2C 3.3V 上拉)
        ],
        "pinNets": {
            "C1": {"1": "VIN_24V", "2": "GND"},
            "C2": {"1": "VBUS_5V", "2": "GND"},
            "C3": {"1": "VCC_3V3", "2": "GND"},
            "R1": {"1": "VCC_3V3", "2": "MCU_NRST"},
            "R2": {"1": "VCC_3V3", "2": "I2C_SDA"},
        },
    },
    {
        "projectName": "case2_dcdc_chip_swap",
        "description": "MSEUP3458VIR1 12 V 转 3.3 V，按物理脚号兼容 MT2492 与分压联动平替",
        "strictPins": True,
        "parts": [
            {"designator": "U1", "lcsc": "C49375221", "x": 520, "y": 515},  # MSEUP3458VIR1, 0.8 V FB
            {"designator": "R1", "lcsc": "C25967", "x": 980, "y": 535},  # 31.6 kΩ, 1%
            {"designator": "R2", "lcsc": "C2073738", "x": 980, "y": 365},  # 10 kΩ
            {"designator": "R3", "lcsc": "C22967", "x": 165, "y": 380},  # 27 kΩ, EN divider
            {"designator": "R4", "lcsc": "C25804", "x": 165, "y": 220},  # 10 kΩ, EN divider
            {"designator": "C1", "lcsc": "C466768", "x": 170, "y": 580},  # 100 nF VIN bypass
            {"designator": "C2", "lcsc": "C13585", "x": 170, "y": 745},  # 10 µF, 50 V VIN bulk
            {"designator": "C3", "lcsc": "C12891", "x": 980, "y": 710},  # 22 µF, 25 V output
            {"designator": "C4", "lcsc": "C14663", "x": 520, "y": 700},  # 100 nF between BS and SW
            {"designator": "L1", "lcsc": "C207840", "x": 760, "y": 515},  # 4.7 µH
        ],
        "pinNets": {
            "U1": {"1": "SW_BST", "2": "GND", "3": "DCDC_FB", "4": "EN_3V3", "5": "VIN_12V", "6": "DCDC_SW"},
            "R1": {"1": "VOUT_3V3", "2": "DCDC_FB"},
            "R2": {"1": "DCDC_FB", "2": "GND"},
            "R3": {"1": "VIN_12V", "2": "EN_3V3"},
            "R4": {"1": "EN_3V3", "2": "GND"},
            "C1": {"1": "VIN_12V", "2": "GND"},
            "C2": {"1": "VIN_12V", "2": "GND"},
            "C3": {"1": "VOUT_3V3", "2": "GND"},
            "C4": {"1": "SW_BST", "2": "DCDC_SW"},
            "L1": {"1": "DCDC_SW", "2": "VOUT_3V3"},
        },
    },
    {
        "projectName": "case3_guardrail_intercept",
        "description": "异常场景3：24V高压轨 0402 22uF 无合规基础库耐压拦截 + 异封装(SOT-23-6 vs SOIC-8)替换安全护栏验证",
        "parts": [
            {"designator": "C1", "lcsc": "C907955", "x": 240, "y": 460},   # 22uF 0402 2.5V Extended Part (误挂于 24V 高压轨！)
            {"designator": "U1", "lcsc": "C558426", "x": 540, "y": 460},   # SOT-23-6 稳压芯片 (将请求异封装替换为 SOIC-8 MP1584EN C454188)
            {"designator": "R1", "lcsc": "C2073738", "x": 820, "y": 460},  # 10k 0603 Extended Part (可正常替换项，验证部分拦截部分放行)
        ],
        "pinNets": {
            "C1": {"1": "VIN_24V", "2": "GND"},
            "U1": {
                "1": "__NC__",
                "2": "GND",
                "3": "FB_NODE",
                "4": "VIN_24V",
                "5": "VIN_24V",
                "6": "SW_NODE",
            },
            "R1": {"1": "VCC_3V3", "2": "GND"},
        },
    },
    {
        "projectName": "case4_industrial_power_mcu",
        "description": "工业输入保护、降压、固定输出 LDO 与 MCU 供电的拓扑推理验收板",
        "strictPins": True,
        "parts": [
            {"designator": "D1", "lcsc": "C224017", "x": 185, "y": 940},  # SMBJ24A
            {"designator": "U4", "lcsc": "C544399", "x": 435, "y": 750},  # TPS26600PWPR eFuse
            {"designator": "R1", "lcsc": "C22952", "x": 180, "y": 610},  # OVP upper 210 kΩ
            {"designator": "R2", "lcsc": "C2073738", "x": 180, "y": 430},  # OVP lower 10 kΩ
            {"designator": "R3", "lcsc": "C25819", "x": 435, "y": 500},  # ILIM 47 kΩ
            {"designator": "U1", "lcsc": "C454188", "x": 860, "y": 730},  # MP1584EN
            {"designator": "C1", "lcsc": "C77092", "x": 665, "y": 1000},  # 10 µF, 50 V
            {"designator": "C2", "lcsc": "C466768", "x": 855, "y": 1000},  # Bootstrap 100 nF, 25 V
            {"designator": "L1", "lcsc": "C380182", "x": 1100, "y": 890},  # 15 µH
            {"designator": "D2", "lcsc": "C8678", "x": 1100, "y": 675},  # SS34 Schottky
            {"designator": "R4", "lcsc": "C22952", "x": 1100, "y": 465},  # FB upper 210 kΩ
            {"designator": "R5", "lcsc": "C12447", "x": 1100, "y": 285},  # FB lower 40.2 kΩ
            {"designator": "R6", "lcsc": "C25803", "x": 660, "y": 530},  # FREQ 100 kΩ
            {"designator": "R7", "lcsc": "C25803", "x": 660, "y": 375},  # COMP 100 kΩ
            {"designator": "C4", "lcsc": "C22399613", "x": 660, "y": 225},  # COMP 150 pF C0G
            {"designator": "C3", "lcsc": "C12891", "x": 1310, "y": 890},  # Buck output and LDO input 22 µF
            {"designator": "U2", "lcsc": "C6186", "x": 1470, "y": 645},  # AMS1117-3.3
            {"designator": "C5", "lcsc": "C11376", "x": 1470, "y": 1030},  # LDO output 22 µF tantalum
            {"designator": "U3", "lcsc": "C616039", "x": 1520, "y": 380},  # ATtiny202
            {"designator": "C6", "lcsc": "C3015156", "x": 1320, "y": 420},  # MCU bypass 1 µF
        ],
        "pinNets": {
            "D1": {"1": "PWR_IN", "2": "GND"},
            "U4": {
                "1": "PWR_IN", "2": "PWR_IN", "3": "GND", "4": "__NC__", "5": "OVP_SENSE",
                "6": "GND", "7": "__NC__", "8": "GND", "9": "GND", "10": "__NC__", "11": "IN_LIMIT",
                "12": "__NC__", "13": "__NC__", "14": "__NC__", "15": "PWR_PROT", "16": "PWR_PROT", "17": "GND",
            },
            "R1": {"1": "PWR_IN", "2": "OVP_SENSE"},
            "R2": {"1": "OVP_SENSE", "2": "GND"},
            "R3": {"1": "IN_LIMIT", "2": "GND"},
            "U1": {
                "1": "SW_NODE", "2": "__NC__", "3": "COMP_NODE", "4": "BUCK_FB",
                "5": "GND", "6": "FREQ_SET", "7": "PWR_PROT", "8": "BOOTSTRAP", "9": "GND",
            },
            "C1": {"1": "PWR_PROT", "2": "GND"},
            "C2": {"1": "BOOTSTRAP", "2": "SW_NODE"},
            "L1": {"1": "SW_NODE", "2": "MID_RAIL"},
            "D2": {"1": "SW_NODE", "2": "GND"},
            "R4": {"1": "MID_RAIL", "2": "BUCK_FB"},
            "R5": {"1": "BUCK_FB", "2": "GND"},
            "R6": {"1": "FREQ_SET", "2": "GND"},
            "R7": {"1": "COMP_NODE", "2": "COMP_RC"},
            "C4": {"1": "COMP_RC", "2": "GND"},
            "C3": {"1": "MID_RAIL", "2": "GND"},
            "U2": {"1": "GND", "2": "SYS_VDD", "3": "MID_RAIL", "4": "SYS_VDD"},
            "C5": {"1": "SYS_VDD", "2": "GND"},
            "U3": {
                "1": "SYS_VDD", "2": "__NC__", "3": "__NC__", "4": "__NC__",
                "5": "__NC__", "6": "MCU_UPDI", "7": "__NC__", "8": "GND",
            },
            "C6": {"1": "SYS_VDD", "2": "GND"},
        },
    },
    {
        "projectName": "case5_routed_drc0_board",
        "description": "5 V 转 3.3 V 双层线性电源板，带独立 RC 电压监视输出",
        "strictPins": True,
        "parts": [
            {"designator": "J1", "lcsc": "C124378", "x": 180, "y": 540},  # 5 V / GND / 3.3 V / MON
            {"designator": "U1", "lcsc": "C6186", "x": 500, "y": 540},    # AMS1117-3.3
            {"designator": "C1", "lcsc": "C466768", "x": 320, "y": 340},  # VIN bypass
            {"designator": "C2", "lcsc": "C3015156", "x": 680, "y": 340}, # VOUT bypass
            {"designator": "C3", "lcsc": "C22399613", "x": 920, "y": 340}, # MON 150 pF C0G
            {"designator": "C4", "lcsc": "C11376", "x": 680, "y": 540},   # VOUT 22 µF tantalum
            {"designator": "R1", "lcsc": "C2073738", "x": 920, "y": 540},  # MON divider 10 kΩ
            {"designator": "R2", "lcsc": "C2904521", "x": 1100, "y": 540}, # MON divider 4.7 kΩ
        ],
        "pinNets": {
            "J1": {"1": "VIN_5V", "2": "GND", "3": "VOUT_3V3", "4": "MON"},
            "U1": {"1": "GND", "2": "VOUT_3V3", "3": "VIN_5V", "4": "VOUT_3V3"},
            "C1": {"1": "VIN_5V", "2": "GND"},
            "C2": {"1": "VOUT_3V3", "2": "GND"},
            "C3": {"1": "MON", "2": "GND"},
            "C4": {"1": "VOUT_3V3", "2": "GND"},
            "R1": {"1": "VOUT_3V3", "2": "MON"},
            "R2": {"1": "MON", "2": "GND"},
        },
    },
]


def write_blank_document(
    path: Path,
    doc_type: str,
    doc_uuid: str,
    client: str,
    timestamp: int,
    metadata: dict[str, object],
) -> None:
    """写入 V3 源文件的文档头和 META，由 EDA 初始化其余内容。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {
        "docType": doc_type, "client": client, "uuid": doc_uuid,
        "updateTime": timestamp, "version": str(timestamp), "editVersion": "4.1.126", "user": {},
    }
    records = (
        ({"type": "DOCHEAD", "ticket": 1}, header),
        ({"type": "META", "ticket": 2, "id": "META"}, metadata),
    )
    source = "".join(
        f"{json.dumps(outer, ensure_ascii=False)}||{json.dumps(inner, ensure_ascii=False)}|\n"
        for outer, inner in records
    )
    path.write_text(source, encoding="utf-8")


def create_blank_project(project: Path, description: str) -> None:
    """创建含一页原理图和一张 PCB 的全新目录工程。"""
    project.mkdir(parents=True)
    board, schematic, page, pcb, client = (uuid4().hex[:16] for _ in range(5))
    now = datetime.now()
    timestamp = int(now.timestamp() * 1000)
    date = now.strftime("%Y-%m-%d %H:%M:%S")
    version = {"version": str(timestamp), "updateTime": timestamp, "source": ""}
    # 使用仓库内原创基准的工程设置。文档、图元和工作区从空白创建。
    template = REPO_ROOT / "examples/case2_dcdc_chip_swap/case2_dcdc_chip_swap.eprj3"
    manifest = json.loads(template.read_text(encoding="utf-8"))
    manifest.update(
        name=project.name, content=description, created_at=date, updated_at=date, default_sheet=page,
    )
    manifest["config"]["defaultSheet"] = page
    manifest["profile"].update(
        boards={board: {"uuid": board, "title": "Board1", "zIndex": 1}},
        schematics={schematic: {"uuid": schematic, "name": "Schematic1", "board": board, **version}},
        sheets={page: {"uuid": page, "title": "P1", "schematic_uuid": schematic, "zIndex": 1, **version}},
        pcbs={pcb: {"uuid": pcb, "title": "PCB1", "board": board, "parent_uuid": "", **version}},
        panels={},
    )
    (project / f"{project.name}.eprj3").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    write_blank_document(
        project / "sch/Schematic1/Schematic1.ecfg", "SCH", schematic, client, timestamp,
        {"title": "Schematic1", "source": "", "board": board, "zIndex": None},
    )
    write_blank_document(
        project / "sch/Schematic1/P1.esch2", "SCH_PAGE", page, client, timestamp,
        {"title": "P1", "schematic": schematic, "source": "", "zIndex": 1},
    )
    write_blank_document(
        project / "pcb/PCB1.epcb2", "PCB", pcb, client, timestamp,
        {"title": "PCB1", "parent": "", "source": "", "board": board, "zIndex": None},
    )

def verify_case5(bridge: LcedaCliBridge, project: Path) -> None:
    """用全新会话检查实际落盘的已布线样例。"""
    session, created = bridge.open_project_session(project)
    try:
        result = bridge.invoke_js(session, JS_VERIFY_CASE5, timeout_ms=90000)
    finally:
        if created:
            bridge.close_session(session, destroy=True)
    if (
        result["erc"] or result["violations"] or result["ratlines"] or result["moreRatlines"]
        or result["outlineCount"] != 1 or result["groundPours"] != [1, 2]
        or result["filledLayers"] != [1, 2] or result["copperLayers"] != [1, 2]
        or not result["topOnly"] or result["traceNets"] != ["GND", "MON", "VIN_5V", "VOUT_3V3"]
    ):
        raise RuntimeError("Case 5 未通过落盘检查: " + json.dumps(result, ensure_ascii=False))
    print(f'Case 5 落盘回读: ERC Error=0，PCB DRC=0，飞线=0，{result["traceCount"]} 段顶层走线，双面 GND 铺铜。')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    choices = {spec["projectName"]: spec for spec in DEMO_SPECS}
    parser.add_argument("--case", choices=choices, required=True)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / ".jlc_backups/generated_examples")
    args = parser.parse_args()
    spec = choices[args.case]
    project = (args.out_dir / args.case).resolve()
    if project.exists():
        parser.error(f"工程目录已存在，请选择空的新目录：{project}")

    bridge = LcedaCliBridge()
    bridge.doctor()
    bridge.ensure_half_offline_mode()
    create_blank_project(project, spec["description"])
    session_id, created = bridge.open_project_session(project)
    try:
        result = bridge.invoke_js(
            session_id, JS_BUILDER,
            call_args={**spec, "systemLibrary": LCSC_SYS_LIB_UUID},
            timeout_ms=120000,
        )
        if result["placed"] != len(spec["parts"]):
            raise RuntimeError("构建的器件数与清单不一致")
        if args.case == "case5_routed_drc0_board":
            bridge.invoke_js(session_id, JS_ROUTE_CASE5, timeout_ms=120000)
        reports = bridge.validate_eprj3_sources(project)
    finally:
        if created:
            bridge.close_session(session_id, destroy=True)

    if args.case == "case5_routed_drc0_board":
        verify_case5(bridge, project)
    print(f"已构建 {project.as_posix()}，{len(reports)} 个源文件通过格式校验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
