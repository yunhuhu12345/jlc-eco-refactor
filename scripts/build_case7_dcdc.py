"""Generate the original Case 7 two-layer buck board in a fresh directory."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from build_demo_projects import (
    JS_BOARD_CLEARANCE, JS_BUILDER, JS_OPEN_CASE5, LCSC_SYS_LIB_UUID,
    REPO_ROOT, LcedaCliBridge, create_blank_project,
)

NAME = "case7_routed_dcdc_chip_swap"
DESCRIPTION = "12 V to 3.3 V buck, three pin-compatible regulator variants"

# Reference, official LCSC part, schematic X/Y, physical pin connections.
PARTS = (
    ("U1", "C49375221", 620, 515, ("SW_BST", "GND", "DCDC_FB", "EN_3V3", "VIN_12V", "DCDC_SW")),
    ("R1", "C25967", 1130, 530, ("VOUT_3V3", "DCDC_FB")),
    ("R2", "C25804", 1130, 390, ("DCDC_FB", "GND")),
    ("R3", "C22967", 240, 380, ("VIN_12V", "EN_3V3")),
    ("R4", "C25804", 240, 235, ("EN_3V3", "GND")),
    ("R5", "C23138", 1330, 390, ("VOUT_3V3", "GND")),
    ("C1", "C466768", 240, 675, ("VIN_12V", "GND")),
    ("C2", "C13585", 240, 845, ("VIN_12V", "GND")),
    ("C3", "C12891", 1130, 735, ("VOUT_3V3", "GND")),
    ("C4", "C14663", 620, 705, ("SW_BST", "DCDC_SW")),
    ("C5", "C13585", 420, 845, ("VIN_12V", "GND")),
    ("C6", "C13585", 600, 845, ("VIN_12V", "GND")),
    ("C7", "C13585", 780, 845, ("VIN_12V", "GND")),
    ("C8", "C12891", 1320, 735, ("VOUT_3V3", "GND")),
    ("L1", "C207840", 875, 515, ("DCDC_SW", "VOUT_3V3")),
    ("J1", "C124375", 45, 675, ("VIN_12V", "GND")),
    ("J2", "C124378", 1510, 530, ("VOUT_3V3", "GND", "DCDC_FB", "EN_3V3")),
)
SPEC = {
    "parts": [dict(designator=ref, lcsc=sku, x=x, y=y) for ref, sku, x, y, _ in PARTS],
    "pinNets": {ref: {str(n): net for n, net in enumerate(nets, 1)} for ref, _, _, _, nets in PARTS},
    "strictPins": True,
    "systemLibrary": LCSC_SYS_LIB_UUID,
}

JS_CASE7_SCHEMATIC = JS_BUILDER.replace(
    "const devItems = await eda.lib_Device.getByLcscIds(lcscList, systemLibrary);",
    """const devItems = [];
for (const lcsc of lcscList) {
  const devices = await eda.lib_Device.getByLcscIds([lcsc], systemLibrary);
  const item = devices?.find(d => d.libraryUuid === systemLibrary
    && d.otherProperty?.['Supplier Part']?.toUpperCase() === lcsc);
  if (!item) throw new Error('No unique system-library part ' + lcsc + ': '
    + JSON.stringify(devices?.map(d => [d.libraryUuid, d.otherProperty?.['Supplier Part']])));
  devItems.push(item);
}""",
)

JS_PLACE = JS_OPEN_CASE5 + JS_BOARD_CLEARANCE + r"""
await openReady(board.pcb.uuid);
const top = 1, bottom = 2, silk = 3;
const {config} = await eda.pcb_Drc.getCurrentRuleConfiguration();
boardClearance(activeSpacing(config), true);
if (await eda.pcb_Drc.overwriteCurrentRuleConfiguration(config) !== true) {
  throw new Error('Case 7 spacing rule was not saved');
}
const placement = {
  U1: [760, 580, 0], L1: [620, 320, 270],
  C1: [645, 607.54, 90], C2: [270, 642.7, 90], C5: [365, 642.7, 90],
  C6: [460, 642.7, 90], C7: [555, 642.7, 90], C4: [753, 450, 180],
  C3: [895, 258, 90], C8: [1040, 258, 90],
  R1: [958, 592, 90], R2: [1040, 725, 0], R3: [275, 840, 0],
  R4: [435, 840, 0], R5: [1175, 275, 90],
  J1: [145, 630, 90], J2: [1420, 350, 90],
};
const pads = new Map();
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = c.getState_Designator();
  const [x, y, rotation] = placement[ref];
  if (!(await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {x, y, rotation, layer: top}))) {
    throw new Error('Cannot place ' + ref);
  }
}
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  for (const p of await c.getAllPins()) {
    const ref = c.getState_Designator() + '.' + p.getState_PadNumber();
    const box = await eda.pcb_Primitive.getPrimitivesBBox([p]);
    pads.set(ref, {xy: [p.getState_X(), p.getState_Y()], net: p.getState_Net(), box});
  }
}
"""

JS_ROUTE = JS_PLACE + r"""
function pin(ref, net) {
  const pad = pads.get(ref);
  if (!pad || pad.net !== net) throw new Error('Wrong PCB pin net ' + ref + ': ' + net);
  return pad.xy;
}
function polygon(x0, y0, x1, y1, cut) {
  return eda.pcb_MathPolygon.createPolygon([
    x0 + cut, y0, 'L', x1 - cut, y0, x1, y0 + cut, x1, y1 - cut, x1 - cut, y1,
    x0 + cut, y1, x0, y1 - cut, x0, y0 + cut, x0 + cut, y0,
  ]);
}
const widths = {VIN_12V: 24, DCDC_SW: 22, VOUT_3V3: 24, GND: 22, DCDC_FB: 10, EN_3V3: 10, SW_BST: 10};
async function route(net, layer, points) {
  for (let i = 1; i < points.length; i++) {
    const [a, b] = [points[i - 1], points[i]];
    const [dx, dy] = [Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])];
    if (dx < 1e-6 && dy < 1e-6) continue;
    if (Math.min(dx, dy) > 1e-6 && Math.abs(dx - dy) > 1e-6) {
      throw new Error('Non-octilinear trace ' + JSON.stringify({net, a, b}));
    }
    if (!(await eda.pcb_PrimitiveLine.create(net, layer, ...a, ...b, widths[net]))) {
      throw new Error('Cannot route ' + net);
    }
  }
}
function dogleg(a, b, first, bend) {
  // Two 135° turns around the specified orthogonal corner.
  const corner = first === 'x' ? [b[0], a[1]] : [a[0], b[1]];
  const cut = Math.min(bend, Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
  const inset = p => corner.map((v, i) => v + Math.sign(p[i] - v) * cut);
  return [a, inset(a), inset(b), b];
}
function across(a, b, middle) {
  // Horizontal on each side of the diagonal, irrespective of the travel direction.
  const shift = Math.sign(b[0] - a[0]) * Math.abs(b[1] - a[1]);
  if ((middle - a[0]) * shift < 0 || (b[0] - middle - shift) * shift < 0) {
    throw new Error('Diagonal does not fit ' + JSON.stringify({a, b, middle}));
  }
  return [a, [middle, a[1]], [middle + shift, b[1]], b];
}
async function via(net, xy) {
  if (!(await eda.pcb_PrimitiveVia.create(net, ...xy, 12, 24))) {
    throw new Error('Cannot place via ' + net);
  }
}

if (!(await eda.pcb_PrimitivePolyline.create('', 11, polygon(45, 60, 1615, 1045, 45), 1))) {
  throw new Error('Cannot create board outline');
}

const vin = 'VIN_12V', sw = 'DCDC_SW', out = 'VOUT_3V3', ground = 'GND';
const en = 'EN_3V3', fb = 'DCDC_FB', bst = 'SW_BST';
const input = ['J1.1', 'C2.1', 'C5.1', 'C6.1', 'C7.1', 'C1.1', 'U1.5'];
for (let i = 1; i < input.length; i++) {
  const a = pin(input[i - 1], vin), b = pin(input[i], vin);
  await route(vin, top, across(a, b, (a[0] + b[0]) / 2));
}

const coilIn = pin('L1.1', sw);
await route(sw, top, dogleg(pin('U1.6', sw), [coilIn[0] + 24, coilIn[1] + 13], 'x', 28));
const bootSw = pin('C4.2', sw);
await route(sw, top, [bootSw, [coilIn[0] + 16, bootSw[1]]]);
await route(bst, top, dogleg(pin('U1.1', bst), pin('C4.1', bst), 'y', 40));

const output = ['L1.2', 'C3.1', 'C8.1', 'R5.1', 'J2.1'];
for (let i = 1; i < output.length; i++) {
  const a = pin(output[i - 1], out), b = pin(output[i], out);
  await route(out, top, across(a, b, (a[0] + b[0]) / 2));
}
const senseStart = [pin('C3.1', out)[0] - 20, pin('C3.1', out)[1] - 14];
const senseVia = [senseStart[0] - 25, senseStart[1] - 25];
const senseEnd = [pin('R1.1', out)[0], pin('R1.1', out)[1] - 37];
await route(out, top, [senseStart, senseVia]);
await via(out, senseVia);
await via(out, senseEnd);
await route(out, top, [senseEnd, pin('R1.1', out)]);
await route(out, bottom, dogleg(senseVia, senseEnd, 'y', 64));

const fbPin = pin('R1.2', fb);
await route(fb, top, across(pin('U1.3', fb), fbPin, 887));
await route(fb, top, dogleg([fbPin[0], fbPin[1] + 11], pin('R2.1', fb), 'y', 31));
const fbTest = pin('J2.3', fb);
await route(fb, top, across([fbPin[0] + 8, fbPin[1]], fbTest, 1090));

const enablePin = pin('U1.4', en), enableVia = [enablePin[0], 682];
const dividerVia = [338, 806], testEnableVia = [1330, 570];
await route(en, top, [enablePin, enableVia]);
const divider = pin('R3.2', en), lower = pin('R4.1', en);
await route(en, top, across(divider, lower, (divider[0] + lower[0]) / 2));
// Use distinct landing points within the R3.2 pad instead of a 90° trace tee.
await route(en, top, dogleg([divider[0] - 8, divider[1] - 10], dividerVia, 'y', 20));
await route(en, top, dogleg(testEnableVia, pin('J2.4', en), 'x', 56));
for (const xy of [enableVia, dividerVia, testEnableVia]) await via(en, xy);
await route(en, bottom, across(dividerVia, enableVia, 573));
await route(en, bottom, across(enableVia, testEnableVia, 1120));

const enableFeed = [220, pin('R3.1', vin)[1]];
await route(vin, top, [enableFeed, pin('R3.1', vin)]);
await via(vin, enableFeed);
await route(vin, bottom, dogleg(pin('J1.1', vin), enableFeed, 'x', 25));

const groundOffsets = {
  'C1.2': [0, 52], 'C2.2': [0, 62], 'C5.2': [0, 62], 'C6.2': [0, 62], 'C7.2': [0, 62],
  'C3.2': [0, 60], 'C8.2': [0, 60], 'R2.2': [56, 0], 'R4.2': [56, 0],
  'R5.2': [0, 52], 'U1.2': [53, 0],
};
for (const [ref, [dx, dy]] of Object.entries(groundOffsets)) {
  const p = pin(ref, ground), target = [p[0] + dx, p[1] + dy];
  await via(ground, target);
  await route(ground, top, [p, target]);
}

const labelPositions = {
  U1: [788, 690], L1: [508, 345], C1: [696, 755], C2: [270, 499], C5: [365, 499],
  C6: [460, 499], C7: [553, 897], C4: [760, 390], C3: [797, 294], C8: [1095, 418],
  R1: [1027, 578], R2: [1040, 799], R3: [275, 900], R4: [440, 900],
  R5: [1250, 275], J1: [144, 772], J2: [1420, 115],
};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = c.getState_Designator();
  const [x, y] = labelPositions[ref];
  const attrs = await eda.pcb_PrimitiveAttribute.getAll(c.getState_PrimitiveId(), silk);
  const label = attrs.find(a => a.getState_Key() === 'Designator');
  if (!label || !(await eda.pcb_PrimitiveAttribute.modify(label.getState_PrimitiveId(), {
    x, y, rotation: 0, alignMode: 5, fontSize: 64, lineWidth: 6, keyVisible: false, valueVisible: true,
  }))) throw new Error('Cannot place designator ' + ref);
}
for (const [x, y, label] of [
  [820, 970, '12 V TO 3.3 V BUCK'], [873, 522, '1'],
  [151, 484, '12V +'], [145, 853, 'GND'],
  [1526, 200, '3V3'], [1526, 300, 'GND'], [1526, 400, 'FB'], [1526, 500, 'EN'],
]) {
  if (!(await eda.pcb_PrimitiveString.create(silk, x, y, label, undefined, 64, 6, 5, 0))) {
    throw new Error('Cannot place silk ' + label);
  }
}
for (const layer of [top, bottom]) {
  if (!(await eda.pcb_PrimitivePour.create(ground, layer, polygon(69, 84, 1591, 1021, 35),
      'solid', false, 'GND', 1, 10))) throw new Error('Cannot create GND pour');
}
const regions = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
if (!Array.isArray(regions) || regions.length !== 2) throw new Error('Both copper pours must build');
if (await eda.pcb_Document.save() !== true) throw new Error('Case 7 PCB was not saved');
return {viaCount: Object.keys(groundOffsets).length + 6};
"""


def build(project: Path) -> None:
    bridge = LcedaCliBridge()
    bridge.doctor()
    bridge.ensure_half_offline_mode()
    if project.exists():
        raise FileExistsError(project)
    create_blank_project(project, DESCRIPTION)
    session, created = bridge.open_project_session(project)
    try:
        placed = bridge.invoke_js(session, JS_CASE7_SCHEMATIC, SPEC, timeout_ms=120000)
        if placed.get("placed") != len(PARTS):
            raise RuntimeError("Schematic components differ from Case 7 BOM")
        result = bridge.invoke_js(session, JS_ROUTE, timeout_ms=120000)
        print(json.dumps(result, ensure_ascii=False))
    finally:
        if created:
            bridge.close_session(session, destroy=True)
    reports = bridge.validate_eprj3_sources(project)
    if not reports or not all(row.get("ok", True) and row["errors"] == 0 for row in reports):
        raise RuntimeError(f"Case 7 format errors: {reports}")
    session, created = bridge.open_project_session(project)
    try:
        info = bridge.inspect_full_project(session)
        drc = info["drc"]
    finally:
        if created:
            bridge.close_session(session, destroy=True)
    if drc.sch_error_count or drc.pcb_violation_count or drc.pcb_ratline_count:
        raise RuntimeError(f"Case 7 failed after reopening: {drc}")
    print(f"{len(reports)} files, {len(info['components'])} parts, ERC/PCB DRC/ratlines all zero")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / ".jlc_backups" / "generated_examples")
    build((parser.parse_args().out_dir / NAME).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
