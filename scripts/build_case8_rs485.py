"""Build the original Case 8 two-sheet, four-layer RS-485 node with EDA Pro."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from build_case6 import JS_PROJECT
from build_demo_projects import JS_BOARD_CLEARANCE, REPO_ROOT, create_blank_project
from jlc_eco_refactor.cli_bridge import LCSC_SYS_LIB_UUID, LcedaCliBridge

NAME = "case8_4layer_industrial_rs485_node"
PRIMARY = "SYS_3V3"
AUX = "AUX_1V8"
POWER = "Power"
IO = "Interface_ADC"
# Page, reference, official stock code, schematic position, PCB position/rotation, physical pins.
PARTS = (
    (POWER, "J1", "C124375", [135, 700], [145, 940, 90], ("VIN_12V", "GND")),
    (POWER, "U1", "C49375221", [650, 590], [760, 890, 0], ("SW_BST", "GND", "DCDC_FB", "EN_3V3", "VIN_12V", "DCDC_SW")),
    (POWER, "U2", "C176944", [1400, 590], [1135, 845, 0], (PRIMARY, "GND", PRIMARY, "__NC__", AUX)),
    (POWER, "L1", "C207840", [910, 590], [620, 630, 270], ("DCDC_SW", PRIMARY)),
    (POWER, "R1", "C25967", [1040, 380], [958, 902, 90], (PRIMARY, "DCDC_FB")),
    (POWER, "R2", "C25804", [1040, 220], [1040, 1072, 0], ("DCDC_FB", "GND")),
    (POWER, "R3", "C22967", [215, 380], [275, 1150, 0], ("VIN_12V", "EN_3V3")),
    (POWER, "R4", "C25804", [215, 220], [435, 1150, 0], ("EN_3V3", "GND")),
    (POWER, "C1", "C466768", [340, 600], [645, 917.54, 90], ("VIN_12V", "GND")),
    (POWER, "C2", "C13585", [190, 915], [270, 952.7, 90], ("VIN_12V", "GND")),
    (POWER, "C4", "C14663", [650, 770], [753, 760, 180], ("SW_BST", "DCDC_SW")),
    (POWER, "C6", "C13585", [370, 915], [365, 952.7, 90], ("VIN_12V", "GND")),
    (POWER, "C7", "C13585", [550, 915], [460, 952.7, 90], ("VIN_12V", "GND")),
    (POWER, "C8", "C13585", [730, 915], [555, 952.7, 90], ("VIN_12V", "GND")),
    (POWER, "C9", "C87996", [940, 915], [895, 568, 90], (PRIMARY, "GND")),
    (POWER, "C10", "C11376", [1140, 915], [1155, 508.8, 180], (PRIMARY, "GND")),
    (POWER, "C11", "C50254", [1300, 910], [1097.6, 667, 270], (PRIMARY, "GND")),
    (POWER, "C12", "C50254", [1490, 910], [1160.3, 982, 0], (AUX, "GND")),
    (IO, "U3", "C2671345", [560, 680], [1490, 1005, 270], ("UART_RX", "DE_RE", "DE_RE", "UART_TX", "GND", "RS485_A", "RS485_B", PRIMARY)),
    (IO, "J2", "C124376", [1110, 680], [1890, 1055, 90], ("RS485_A", "RS485_B", "GND")),
    (IO, "J3", "C124381", [160, 660], [1500, 240, 0], ("UART_RX", "DE_RE", "UART_TX", "GND", PRIMARY, AUX, "ADC_OUT", "ADC_IN")),
    (IO, "R5", "C17437", [910, 500], [1790, 1005, 90], ("RS485_A", "RS485_B")),
    (IO, "R6", "C23138", [925, 875], [1740, 890, 90], (PRIMARY, "RS485_A")),
    (IO, "R7", "C23138", [1105, 875], [1740, 1120, 90], ("RS485_B", "GND")),
    (IO, "R8", "C2073738", [930, 275], [1820.3, 477, 180], ("ADC_IN", "ADC_OUT")),
    (IO, "R9", "C25804", [1120, 275], [1660, 592.1, 90], ("ADC_OUT", "GND")),
    (IO, "R10", "C25804", [440, 435], [1280, 887, 0], ("DE_RE", "GND")),
    (IO, "C3", "C22399613", [1310, 275], [1735, 590, 90], ("ADC_OUT", "GND")),
    (IO, "C5", "C3015156", [555, 915], [1668, 1132, 0], (PRIMARY, "GND")),
    (IO, "C14", "C1588", [1500, 275], [1810, 590, 90], ("ADC_OUT", "GND")),
)
PORTS = {"C10.1": "OUT", "C12.1": "OUT", "U3.8": "IN", "J3.6": "IN"}

JS_SCHEMATIC = JS_PROJECT + r"""
const {parts, ports, systemLibrary} = __CLI__.args;
const library = new Map();
for (const cid of new Set(parts.map(p => p[2]))) {
  const rows = await eda.lib_Device.getByLcscIds([cid], systemLibrary);
  const item = rows?.find(r => r.libraryUuid === systemLibrary && r.otherProperty?.['Supplier Part'] === cid);
  if (!item) throw new Error('System-library part missing: ' + cid);
  library.set(cid, item);
}
for (const page of board.schematic.page) {
  const source = {projectId: project.uuid, schematicName: board.schematic.name, pageName: page.name};
  const markers = [];
  for (const [, ref, cid, [x, y], , nets] of parts.filter(p => p[0] === page.name)) {
    const dev = library.get(cid);
    const added = await eda.sch_SourcePrimitiveComponent.add({
      ...source, libraryUuid: systemLibrary, name: dev.name, designator: ref, x, y,
    });
    if (!added?.ok) throw new Error('Cannot add ' + ref + ': ' + JSON.stringify(added));
    const pinSource = {...source, primitiveId: added.value.primitiveId};
    const pins = await eda.sch_SourcePin.getGeometry(pinSource);
    if (!pins?.ok || pins.value.length !== nets.length) throw new Error('Physical pins differ for ' + ref);
    for (const p of pins.value) {
      const net = nets[Number(p.pinNumber) - 1];
      const tag = ref + '.' + p.pinNumber;
      if (!net) throw new Error('Missing physical pin connection: ' + tag);
      if (net === '__NC__') {
        if (!(await eda.sch_SourcePin.setNoConnect({...pinSource, pinId: p.pinId, noConnect: true}))?.ok) {
          throw new Error('Cannot mark no-connect: ' + tag);
        }
        continue;
      }
      const angles = {left: 180, right: 0, top: 90, bottom: 270};
      const angle = angles[p.side];
      if (angle === undefined) throw new Error('Unknown symbol pin direction: ' + tag);
      const px = Number(p.x), py = Number(p.y);
      const marker = net === 'GND' ? 'Ground' : ports[tag];
      const offset = ({'J3.4': 85, 'J3.6': 50, 'U3.5': 55, 'U3.8': 60, 'U1.2': 65})[tag] ?? 35;
      const end = [px + offset * Math.round(Math.cos(angle * Math.PI / 180)),
        py + offset * Math.round(Math.sin(angle * Math.PI / 180))];
      const wire = await eda.sch_SourcePrimitiveWire.add({
        ...source, line: [[px, py], end], ...(marker ? {} : {net}),
      });
      if (!wire?.ok) throw new Error('Cannot wire ' + tag + ': ' + JSON.stringify(wire));
      if (marker) markers.push({marker, net, end, angle});
    }
  }
  if (!(await eda.sch_SourceDocument.waitForPersistReady({projectId: project.uuid}))?.ok) {
    throw new Error('Schematic source did not persist');
  }
  await openSchematicPage(page);
  for (const {marker, net, end, angle} of markers) {
    const rotation = (angle + {Ground: 90, OUT: 0, IN: 180}[marker]) % 360;
    const terminal = marker === 'Ground'
      ? await eda.sch_PrimitiveComponent.createNetFlag(marker, net, ...end, rotation)
      : await eda.sch_PrimitiveComponent.createNetPort(marker, net, ...end, rotation);
    if (!terminal) throw new Error('Cannot add net marker ' + net);
  }
  if (await eda.sch_Document.save() !== true) throw new Error('Cannot save ' + page.name);
}
for (const page of board.schematic.page) await openSchematicPage(page);
await openCanvas(board.pcb.uuid);
if (await eda.pcb_Document.importChanges(board.schematic.uuid, true) !== true) throw new Error('PCB import failed');
if (await eda.pcb_Layer.setTheNumberOfCopperLayers(4) !== true) throw new Error('Four-layer setup failed');
if (await eda.pcb_Document.save() !== true) throw new Error('PCB stack setting was not saved');
return {parts: parts.length};
"""

JS_PLACE = JS_PROJECT + JS_BOARD_CLEARANCE + r"""
const {parts} = __CLI__.args;
for (const page of board.schematic.page) await openSchematicPage(page);
await openCanvas(board.pcb.uuid);
if (await eda.pcb_Document.importChanges(board.schematic.uuid, true) !== true) {
  throw new Error('PCB netlist import did not complete in the reopened session');
}
const top = 1, bottom = 2, ground = 15, power = 16, silk = 3;
const ids = (await eda.pcb_Layer.getStackup()).layers.filter(l => l.kind === 'copper').map(l => l.layerId);
if (ids.join() !== '1,15,16,2') throw new Error('Unexpected Case 8 stack ' + ids);
const planeAvailable = await eda.pcb_Layer.modifyLayer(ground, {type: 'PLANE'});
if (planeAvailable) throw new Error('This verified Case 8 recipe expects the signal-layer fallback');
for (const [layer, name] of [[ground, 'Inner1 GND'], [power, 'Inner2 3V3']]) {
  if (!await eda.pcb_Layer.modifyLayer(layer, {name})) throw new Error('Cannot name inner layer ' + layer);
}
const {config} = await eda.pcb_Drc.getCurrentRuleConfiguration();
boardClearance(activeSpacing(config), true);
if (await eda.pcb_Drc.overwriteCurrentRuleConfiguration(config) !== true) throw new Error('Cannot save PCB clearance');
const placements = new Map(parts.map(p => [p[1], p[4]]));
const placed = await eda.pcb_PrimitiveComponent.getAll();
if (placed.length !== parts.length) throw new Error('Unexpected footprint count');
for (const c of placed) {
  const [x, y, rotation] = placements.get(c.getState_Designator());
  if (!(await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {x, y, rotation, layer: top}))) {
    throw new Error('Cannot place ' + c.getState_Designator());
  }
}
const pads = new Map();
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  for (const p of await c.getAllPins()) {
    pads.set(c.getState_Designator() + '.' + p.getState_PadNumber(), {
      xy: [p.getState_X(), p.getState_Y()], net: p.getState_Net(),
      box: await eda.pcb_Primitive.getPrimitivesBBox([p]),
    });
  }
}
"""

def create_and_populate(bridge: LcedaCliBridge, directory: Path) -> None:
    if directory.exists():
        raise FileExistsError(directory)
    create_blank_project(directory, "12 V RS-485 node with 3.3 V Buck and 1.8 V auxiliary LDO", pages=(POWER, IO))
    sid, created = bridge.open_project_session(directory)
    try:
        b = bridge.invoke_js(sid, JS_SCHEMATIC, {"parts": PARTS, "ports": PORTS, "systemLibrary": LCSC_SYS_LIB_UUID},
                             timeout_ms=180000)
        if b.get("parts") != len(PARTS):
            raise RuntimeError("Case 8 schematic did not complete")
    finally:
        if created:
            bridge.close_session(sid)

JS_ROUTE = JS_PLACE + r"""
function pin(ref, net) {
  const pad = pads.get(ref);
  if (!pad || pad.net !== net) throw new Error('Wrong physical pin net ' + ref + ': ' + pad?.net + ' != ' + net);
  return pad.xy;
}
function polygon(x0, y0, x1, y1, cut) {
  return eda.pcb_MathPolygon.createPolygon([
    x0 + cut, y0, 'L', x1 - cut, y0, x1, y0 + cut, x1, y1 - cut, x1 - cut, y1,
    x0 + cut, y1, x0, y1 - cut, x0, y0 + cut, x0 + cut, y0,
  ]);
}
const vin = 'VIN_12V', sys = 'SYS_3V3', aux = 'AUX_1V8', gnd = 'GND';
const fb = 'DCDC_FB', sw = 'DCDC_SW', bst = 'SW_BST', en = 'EN_3V3';
const ra = 'RS485_A', rb = 'RS485_B', drv = 'DE_RE', rx = 'UART_RX', tx = 'UART_TX';
const adc = 'ADC_OUT', raw = 'ADC_IN';
const widths = {[vin]: 24, [sys]: 24, [aux]: 22, [gnd]: 22, [sw]: 22, [ra]: 8, [rb]: 8};

async function trace(net, layer, chain) {
  for (let i = 1; i < chain.length; i++) {
    const [a, b] = [chain[i - 1], chain[i]];
    const dx = Math.abs(a[0] - b[0]), dy = Math.abs(a[1] - b[1]);
    if (Math.hypot(dx, dy) < 6 || (Math.min(dx, dy) > 1e-6 && Math.abs(dx - dy) > 1e-5)) {
      throw new Error('Short or non-octilinear ' + JSON.stringify({net, a, b}));
    }
    if (!(await eda.pcb_PrimitiveLine.create(net, layer, ...a, ...b, widths[net] || 10))) {
      throw new Error('Cannot create trace on ' + net);
    }
  }
}

function elbow(a, b, first, radius) {
  const corner = first === 'x' ? [b[0], a[1]] : [a[0], b[1]];
  const cut = Math.min(radius, Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
  const inset = p => corner.map((v, i) => v + Math.sign(p[i] - v) * cut);
  const path = [a, inset(a), inset(b), b];
  return path.filter((pt, i) => i === 0 || Math.hypot(pt[0] - path[i - 1][0], pt[1] - path[i - 1][1]) > 1e-6);
}
async function via(net, point) {
  if (!(await eda.pcb_PrimitiveVia.create(net, ...point, 12, 24))) throw new Error('Cannot create via on ' + net);
}
async function fan(net, start, target) {
  await via(net, target);
  await trace(net, top, [start, target]);
}

if (!(await eda.pcb_PrimitivePolyline.create('', 11, polygon(55, 50, 2025, 1428, 55), 1))) {
  throw new Error('Cannot create chamfered outline');
}

// Tight Buck input bus and power loop. A common axis passes through all five VIN bypass lands.
const input = ['J1.1', 'C2.1', 'C6.1', 'C7.1', 'C8.1', 'C1.1', 'U1.5'].map(ref => pin(ref, vin));
if (input.some((p, i) => Math.abs(p[1] - 890) > 0.15 || (i && p[0] <= input[i - 1][0]))) {
  throw new Error('Buck input lands are no longer aligned');
}
await trace(vin, top, [[input[0][0], 890], [input.at(-1)[0], 890]]);
const coilIn = pin('L1.1', sw);
await trace(sw, top, elbow(pin('U1.6', sw), [coilIn[0] + 24, coilIn[1] + 13], 'x', 28));
await trace(sw, top, [pin('C4.2', sw), [coilIn[0] + 16, pin('C4.2', sw)[1]]]);
await trace(bst, top, elbow(pin('U1.1', bst), pin('C4.1', bst), 'y', 40));
const coilOut = pin('L1.2', sys), output = pin('C10.1', sys);
await trace(sys, top, [coilOut, [output[0], coilOut[1]]]);
const outputTap = [pin('C9.1', sys)[0] + 20, pin('C9.1', sys)[1] + 10];
const feedbackUpper = pin('R1.1', sys);
await trace(sys, top, elbow(outputTap, feedbackUpper, 'x', feedbackUpper[0] - outputTap[0]));
await fan(sys, [output[0], output[1] + 12], [output[0], output[1] + 89]);
const fbPin = pin('U1.3', fb), fbEnd = pin('R1.2', fb);
await trace(fb, top, [fbPin, [fbEnd[0], fbPin[1]]]);
await trace(fb, top, elbow([fbEnd[0], fbEnd[1] + 10], pin('R2.1', fb), 'y', 70));

// EN divider supply approaches around J1. A bottom trace independently feeds the enable pin.
const divider = pin('R3.2', en), pullDown = pin('R4.1', en);
await trace(en, top, [[divider[0], 1150], [pullDown[0], 1150]]);
const divVia = [338, 1106], buckEnable = [pin('U1.4', en)[0], 992];
await via(en, divVia);
await trace(en, top, elbow([divider[0] - 8, 1140], divVia, 'y', 20));
await fan(en, pin('U1.4', en), buckEnable);
await trace(en, bottom, [divVia, [buckEnable[0] - 114, 1106], buckEnable]);
const feed = [209, 1150];
await fan(vin, [pin('R3.1', vin)[0], 1150], feed);
await trace(vin, bottom, elbow(pin('J1.1', vin), feed, 'x', 25));

// LDO input and enable reach the 3.3 V plane separately. Short adjacent vias close the local loops.
const ldoIn = pin('U2.1', sys), ldoInputCap = pin('C11.1', sys);
await trace(sys, top, [[ldoInputCap[0], ldoInputCap[1]], [ldoInputCap[0], ldoIn[1]]]);
await fan(sys, [ldoInputCap[0] - 9, ldoInputCap[1] - 8], [ldoInputCap[0] - 62, ldoInputCap[1] - 8]);
const ldoEnable = pin('U2.3', sys);
await fan(sys, ldoEnable, [ldoEnable[0], 743]);
const ldoOut = pin('U2.5', aux), outCap = pin('C12.1', aux);
await trace(aux, top, [ldoOut, [ldoOut[0], outCap[1]]]);
const auxVia = [1150, outCap[1] + 9];
await fan(aux, [outCap[0] + 10, auxVia[1]], auxVia);
await trace(aux, power, elbow(auxVia, pin('J3.6', aux), 'x', 425));

// Unbroken top-layer RS-485 pair over Inner1 reference. Identical 25 mil fan-out
// at the terminal stretches the chip's 50 mil pitch to the connector's 100 mil pitch.
const a0 = pin('U3.6', ra), b0 = pin('U3.7', rb), a1 = pin('J2.1', ra), b1 = pin('J2.2', rb);
const flare = 1817, spread = a0[1] - a1[1];
if (spread !== b1[1] - b0[1] || spread < 20 || Math.abs(spread - 25) > 1e-6) {
  throw new Error('Differential breakout is not symmetric');
}
await trace(ra, top, [a0, [flare, a0[1]], [flare + spread, a1[1]], a1]);
await trace(rb, top, [b0, [flare, b0[1]], [flare + spread, b1[1]], b1]);
pin('R5.1', ra);
pin('R5.2', rb);
const biasA = pin('R6.2', ra), biasB = pin('R7.1', rb);
await trace(ra, top, elbow([1784, 972], biasA, 'x', 50));
await trace(rb, top, elbow([1784, 1038], biasB, 'x', 50));
await fan(sys, pin('R6.1', sys), [pin('R6.1', sys)[0], 806]);
const vcc = pin('U3.8', sys), bypass = pin('C5.1', sys);
await trace(sys, top, elbow(vcc, bypass, 'x', 26));
await fan(sys, [bypass[0], bypass[1] + 9], [bypass[0], 1188]);

// Single-ended signals cross below the reference layers and stay out of the A/B corridor.
const uart1 = [1318, 1080], en1 = [1318, 1030], en2 = [1318, 980], uart2 = [1350, 930];
for (const [net, ref, p] of [[rx, 'U3.1', uart1], [drv, 'U3.2', en1],
    [drv, 'U3.3', en2], [tx, 'U3.4', uart2]]) await fan(net, pin(ref, net), p);
await trace(rx, bottom, [uart1, [1248, 1150], [1050, 1150], [1000, 1100], [1000, 520], [1150, 370], pin('J3.1', rx)]);
await trace(drv, bottom, [en1, en2, [1318, 961], [1250, 893], pin('J3.2', drv)]);
await trace(tx, bottom, [uart2, pin('J3.3', tx)]);
await fan(drv, [1250, pin('R10.1', drv)[1]], [1250, 839]);

const adcInput = pin('R8.1', raw), adcDivider = pin('R8.2', adc);
await trace(raw, top, [pin('J3.8', raw), [1850, adcInput[1]]]);
await trace(adc, top, elbow(pin('J3.7', adc), adcDivider, 'y', 43));
const filter = pin('C14.1', adc), filterY = filter[1];
const adcBranch = [adcDivider[0], adcDivider[1] + 10];
await trace(adc, top, elbow(adcBranch, [filter[0], filterY - 11], 'y', filter[0] - adcBranch[0]));
await trace(adc, top, [[pin('R9.1', adc)[0], filterY], filter]);

const groundVias = {
  'C1.2': [0, 44], 'C2.2': [0, 62], 'C6.2': [0, 62], 'C7.2': [0, 62], 'C8.2': [0, 62],
  'U1.2': [53, 0], 'C9.2': [0, 59],
  'U2.2': [0, 49], 'C11.2': [62, 0], 'C12.2': [0, 64], 'R2.2': [43, 0], 'R4.2': [52, 0],
  'U3.5': [52, 0], 'C5.2': [0, 52], 'R7.2': [0, 53], 'R10.2': [0, -52],
  'C3.2': [0, 51], 'C14.2': [0, 51], 'R9.2': [0, 50],
};
for (const [ref, [dx, dy]] of Object.entries(groundVias)) {
  const p = pin(ref, gnd);
  await fan(gnd, p, [p[0] + dx, p[1] + dy]);
}

const tantalumGround = pin('C10.2', gnd);
const tantalumVia = [1300, 430];
await via(gnd, tantalumVia);
await trace(gnd, top, elbow(tantalumGround, tantalumVia, 'y', 28));

// One uninterrupted ground reference over both functional zones. 3.3 V is distributed on Inner2.
for (const [net, layer] of [[gnd, ground], [sys, power]]) {
  if (!(await eda.pcb_PrimitivePour.create(net, layer, polygon(79, 74, 2001, 1404, 45),
      'solid', false, net, 1, 10))) throw new Error('Cannot create protected inner pour ' + net);
}
const regions = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
if (!Array.isArray(regions) || regions.length !== 2) throw new Error('Expected two connected inner copper zones');

const labels = {
  J1:[145,1088], U1:[790,1000], U2:[1240,790], L1:[503,666],
  R1:[1026,886], R2:[1035,1124], R3:[275,1210], R4:[435,1210],
  C1:[694,1061], C2:[270,811], C4:[760,700], C6:[365,811], C7:[460,811], C8:[553,1207],
  C9:[797,591], C10:[1150,411], C11:[995,645], C12:[1160,1045],
  U3:[1472,1180], J2:[1890,1238], J3:[1510,154], R5:[1832,858], R6:[1660,861], R7:[1810,1175],
  R8:[1837,422], R9:[1599,592], R10:[1380,832], C3:[1735,715], C5:[1686,1230], C14:[1840,673],
};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = c.getState_Designator();
  const [x, y] = labels[ref];
  const attrs = await eda.pcb_PrimitiveAttribute.getAll(c.getState_PrimitiveId(), silk);
  const a = attrs.find(item => item.getState_Key() === 'Designator');
  if (!a || !(await eda.pcb_PrimitiveAttribute.modify(a.getState_PrimitiveId(), {
    x, y, rotation: 0, alignMode: 5, fontSize: 64, lineWidth: 6, keyVisible: false, valueVisible: true,
  }))) throw new Error('Cannot place Case 8 silk ' + ref);
}
for (const [x, y, label] of [
  [750, 1340, '12V POWER'], [1560, 1340, 'RS-485 / ADC NODE'],
  [145, 803, '12V +'], [145, 1162, 'GND'], [1968, 955, 'A'], [1968, 1055, 'B'], [1968,1155,'G'],
  [1150,317,'RX'], [1250,317,'DE'], [1350,317,'TX'], [1450,317,'G'],
  [1550,317,'3V3'], [1650,317,'1V8'], [1750,317,'AO'], [1850,317,'AI'], [875,825,'1'],
]) {
  if (!(await eda.pcb_PrimitiveString.create(silk, x, y, label, undefined, 64, 6, 5, 0))) {
    throw new Error('Cannot add terminal legend ' + label);
  }
}
if (await eda.pcb_Document.save() !== true) throw new Error('Case 8 PCB save failed');
return {pours: regions.length};
"""



def build(project: Path) -> None:
    bridge = LcedaCliBridge()
    bridge.doctor()
    bridge.ensure_half_offline_mode()
    create_and_populate(bridge, project)
    sid, created = bridge.open_project_session(project)
    try:
        bridge.invoke_js(sid, JS_ROUTE, {"parts": PARTS}, timeout_ms=180000)
    finally:
        if created:
            bridge.close_session(sid)
    reports = bridge.validate_eprj3_sources(project)
    if not reports or any(not r["ok"] or r["errors"] for r in reports):
        raise RuntimeError("Case 8 source-format check failed")
    sid, created = bridge.open_project_session(project)
    try:
        info = bridge.inspect_full_project(sid)
        drc = info["drc"]
        if drc.sch_error_count or drc.pcb_violation_count or drc.pcb_ratline_count:
            raise RuntimeError(f"Case 8 failed after reopening: {drc}")
        if len(info["components"]) != len(PARTS):
            raise RuntimeError("Case 8 reopened with a different BOM")
    finally:
        if created:
            bridge.close_session(sid)
    print(f"{len(reports)} native source files, {len(PARTS)} parts, ERC/PCB DRC/ratlines all zero")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / ".jlc_backups" / "generated_examples")
    args = parser.parse_args()
    build((args.out_dir / NAME).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
