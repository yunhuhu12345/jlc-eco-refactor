"""Build the two-sheet Case 6 test board from official system-library parts."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from build_demo_projects import JS_BOARD_CLEARANCE, REPO_ROOT, create_blank_project
from jlc_eco_refactor.cli_bridge import (
    LCSC_SYS_LIB_UUID,
    LcedaCliBridge,
    _JS_OPEN_CANVAS,
    _JS_READ_PCB_DRC,
)
from jlc_eco_refactor.eprj3_parser import parse_v3_log_stream


CASE_NAME = "case6_4layer_multisheet_board"
PARTS = [
    # page, reference, LCSC part, schematic X/Y, PCB X/Y/rotation, physical pin nets
    ("Power", "J1", "C124378", 200, 575, [220, 540, 90],
     {"1": "VIN_BUS", "2": "GND", "3": "VCC_5V", "4": "GND"}),
    ("Power", "U1", "C58069", 480, 575, [610, 520, 180],
     {"1": "VIN_BUS", "3": "VCC_5V", "4": "GND"}),
    ("Power", "U2", "C6186", 770, 575, [1000, 530, 0],
     {"1": "GND", "2": "SYS_3V3", "3": "VCC_5V", "4": "SYS_3V3"}),
    ("Power", "C1", "C466768", 335, 390, [365, 680, 0], {"1": "VIN_BUS", "2": "GND"}),
    ("Power", "C2", "C15849", 610, 390, [795, 710, 0], {"1": "VCC_5V", "2": "GND"}),
    ("Power", "C4", "C11376", 910, 390, [960, 845, 0], {"1": "SYS_3V3", "2": "GND"}),
    ("Power", "C6", "C13585", 190, 390, [365, 820, 0], {"1": "VIN_BUS", "2": "GND"}),
    ("Control", "R1", "C2073738", 420, 650, [1230, 570, 0], {"1": "SYS_3V3", "2": "CTRL"}),
    ("Control", "J2", "C124378", 650, 590, [1460, 580, 90],
     {"1": "SYS_3V3", "2": "GND", "3": "CTRL", "4": "GND"}),
    ("Control", "C3", "C22399613", 420, 480, [1280, 760, 0], {"1": "CTRL", "2": "GND"}),
    ("Control", "C5", "C3015156", 260, 480, [1160, 720, 0], {"1": "SYS_3V3", "2": "GND"}),
    ("Control", "R2", "C22962", 180, 650, [1160, 345, 0], {"1": "SYS_3V3", "2": "GND"}),
]

JS_PROJECT = _JS_OPEN_CANVAS + r"""
let project, board;
for (let i = 0; i < 40; i++) {
  await eda.dmt_Project.waitForReady();
  project = await eda.dmt_Project.getCurrentProjectInfo();
  board = project?.data?.find(item => item.itemType === 'Board' && item.pcb?.uuid && item.schematic?.page?.length);
  if (board) break;
  await new Promise(resolve => eda.sys_Timer.setTimeoutTimer('case6-init-' + i, 250, resolve));
}
if (!board) throw new Error('Case 6 board was not loaded');
"""


JS_BUILD = JS_PROJECT + r"""
const {parts, systemLibrary} = __CLI__.args;
const {schematic} = board;
const devices = await eda.lib_Device.getByLcscIds([...new Set(parts.map(p => p[2]))], systemLibrary);
const library = new Map(devices.filter(d => d.libraryUuid === systemLibrary)
  .map(d => [d.otherProperty?.['Supplier Part'], d]));

for (const page of schematic.page) {
  const pageParts = parts.filter(part => part[0] === page.name);
  const source = {projectId: project.uuid, schematicName: schematic.name, pageName: page.name};
  const markers = [];
  for (const [, ref, lcsc, x, y, , pinNets] of pageParts) {
    const device = library.get(lcsc);
    if (!device) throw new Error('Missing official system-library part ' + lcsc);
    const added = await eda.sch_SourcePrimitiveComponent.add({
      ...source, libraryUuid: systemLibrary, name: device.name, designator: ref, x, y
    });
    if (!added?.ok) throw new Error('Could not place ' + ref + ': ' + JSON.stringify(added));
    const geometry = await eda.sch_SourcePin.getGeometry({...source, primitiveId: added.value.primitiveId});
    if (!geometry?.ok || geometry.value.length !== Object.keys(pinNets).length) {
      throw new Error('Unexpected pin map for ' + ref + ': ' + JSON.stringify(geometry));
    }
    for (const pin of geometry.value) {
      const net = pinNets[pin.pinNumber];
      if (!net) throw new Error('Missing Case 6 connection for ' + ref + '.' + pin.pinNumber);
      const side = {left: 180, right: 0, top: 90, bottom: 270}[pin.side];
      if (side === undefined) throw new Error('Unknown pin side ' + pin.side);
      const x = Number(pin.x), y = Number(pin.y);
      const angle = side * Math.PI / 180;
      // Stagger nearby ground symbols and the 3.3 V output port.
      const length = { 'J1.2': 65, 'J1.4': 85, 'J2.2': 65, 'J2.4': 85, 'U2.1': 80, 'U2.4': 65 }[
        ref + '.' + pin.pinNumber
      ] ?? 35;
      const end = [x + length * Math.round(Math.cos(angle)), y + length * Math.round(Math.sin(angle))];
      const out = ref === 'U2' && pin.pinNumber === '4';
      const input = ref === 'R1' && pin.pinNumber === '1';
      const marker = net === 'GND' ? 'Ground' : out ? 'OUT' : input ? 'IN' : '';
      const wire = await eda.sch_SourcePrimitiveWire.add({
        ...source, line: [[x, y], end], ...(marker ? {} : {net})
      });
      if (!wire?.ok) throw new Error('Could not wire ' + ref + '.' + pin.pinNumber + ': ' + JSON.stringify(wire));
      if (marker) markers.push({marker, net, end, side});
    }
  }
  const persisted = await eda.sch_SourceDocument.waitForPersistReady({projectId: project.uuid});
  if (!persisted?.ok) throw new Error(JSON.stringify(persisted));
  await openSchematicPage(page);
  for (const {marker, net, end, side} of markers) {
    const rotation = ((side + {Ground: 90, OUT: 0, IN: 180}[marker]) % 360);
    const result = marker === 'Ground'
      ? await eda.sch_PrimitiveComponent.createNetFlag(marker, net, ...end, rotation)
      : await eda.sch_PrimitiveComponent.createNetPort(marker, net, ...end, rotation);
    if (!result) throw new Error('Could not place net marker ' + net);
  }
  if (await eda.sch_Document.save() !== true) throw new Error('Could not save ' + page.name);
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({projectId: project.uuid});
if (!persisted?.ok) throw new Error(JSON.stringify(persisted));
for (const page of schematic.page) await openSchematicPage(page);
await openCanvas(board.pcb.uuid);
if (await eda.pcb_Document.importChanges(undefined, true) !== true) throw new Error('PCB sync failed');
if (await eda.pcb_Layer.setTheNumberOfCopperLayers(4) !== true) throw new Error('Four-layer setup failed');
if (await eda.pcb_Document.save() !== true) throw new Error('Could not save PCB stack setting');
return {projectId: project.uuid};
"""


JS_ROUTE = JS_PROJECT + _JS_READ_PCB_DRC + JS_BOARD_CLEARANCE + r"""
const {parts} = __CLI__.args;
for (const page of board.schematic.page) await openSchematicPage(page);
await openCanvas(board.pcb.uuid);
if (await eda.pcb_Document.importChanges(board.schematic.uuid, true) !== true) {
  throw new Error('PCB netlist sync failed');
}
const topo = (await eda.pcb_Layer.getStackup()).layers.filter(layer => layer.kind === 'copper');
if (topo.map(layer => layer.layerId).join() !== '1,15,16,2') throw new Error('Unexpected copper stack');
const top = 1, bottom = 2, ground = 15, power = 16;
const {config} = await eda.pcb_Drc.getCurrentRuleConfiguration();
boardClearance(activeSpacing(config), true);
if (await eda.pcb_Drc.overwriteCurrentRuleConfiguration(config) !== true) {
  throw new Error('Could not update PCB clearance rules');
}
for (const [layer, name] of [[ground, 'Inner1 GND'], [power, 'Inner2 3V3']]) {
  if (!await eda.pcb_Layer.modifyLayer(layer, {name})) throw new Error('Could not name inner layer ' + layer);
}
const layout = new Map(parts.map(part => [part[1], part[5]]));
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = c.getState_Designator();
  if (!layout.has(ref)) throw new Error('Unexpected component ' + ref);
  const [x, y, rotation] = layout.get(ref);
  if (!await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {x, y, rotation, layer: 1})) {
    throw new Error('Could not place PCB component ' + ref);
  }
}
const components = await eda.pcb_PrimitiveComponent.getAll();
const pads = new Map();
for (const component of components) {
  for (const pad of await component.getAllPins()) {
    const key = component.getState_Designator() + '.' + pad.getState_PadNumber();
    pads.set(key, {x: pad.getState_X(), y: pad.getState_Y(), net: pad.getState_Net()});
  }
}
for (const [, ref, , , , , nets] of parts) {
  for (const [number, net] of Object.entries(nets)) {
    const key = ref + '.' + number;
    if (pads.get(key)?.net !== net) throw new Error('PCB terminal network mismatch: ' + key);
  }
}
function pad(key) {
  const {x, y} = pads.get(key);
  return [x, y];
}

const designators = {
  J1: [125, 540], U1: [610, 740], U2: [990, 725], C1: [350, 715],
  C2: [690, 765], C4: [926, 875], C6: [365, 875],
  R1: [1240, 490], J2: [1515, 580], C3: [1290, 810], C5: [1215, 660], R2: [1260, 320]
};
for (const component of components) {
  const ref = component.getState_Designator();
  const [x, y] = designators[ref];
  const attrs = await eda.pcb_PrimitiveAttribute.getAll(component.getState_PrimitiveId(), 3);
  const label = attrs.find(a => a.getState_Key() === 'Designator');
  if (!label || !await eda.pcb_PrimitiveAttribute.modify(label.getState_PrimitiveId(), {
    x, y, rotation: 0, fontSize: 60, lineWidth: 7, valueVisible: true
  })) throw new Error('Could not place silkscreen designator ' + ref);
}

function chamferedPolygon(l, b, r, t, cut) {
  return eda.pcb_MathPolygon.createPolygon([
    l + cut, b, 'L', r - cut, b, r, b + cut, r, t - cut, r - cut, t,
    l + cut, t, l, t - cut, l, b + cut, l + cut, b
  ]);
}
if (!await eda.pcb_PrimitivePolyline.create('', 11, chamferedPolygon(105, 235, 1600, 950, 55), 1)) {
  throw new Error('Could not create the chamfered PCB outline');
}

async function route(net, layer, width, points) {
  for (let i = 1; i < points.length; ++i) {
    const [x1, y1] = points[i - 1], [x2, y2] = points[i];
    const dx = Math.abs(x1 - x2), dy = Math.abs(y1 - y2);
    if (dx < 1e-6 && dy < 1e-6) continue;
    if (dx > 1e-6 && dy > 1e-6 && Math.abs(dx - dy) > 1e-6) {
      throw new Error('Non-45-degree segment on ' + net + ': ' + JSON.stringify(points.slice(i - 1, i + 1)));
    }
    if (!await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, width)) {
      throw new Error('Could not route ' + net);
    }
  }
}

async function via(net, [x, y]) {
  if (!await eda.pcb_PrimitiveVia.create(net, x, y, 12, 24, 0)) {
    throw new Error('Could not place ' + net + ' via');
  }
}

const vin = 'VIN_BUS', vcc = 'VCC_5V', sys = 'SYS_3V3', gnd = 'GND', ctrl = 'CTRL';
const [inputX, inputY] = pad('C1.1'), [bulkX, bulkY] = pad('C6.1');
const [regX, regY] = pad('U1.1');
await route(vin, top, 26, [pad('J1.1'), [290, 460], [290, inputY - (inputX - 290)], pad('C1.1')]);
await route(vin, top, 26, [pad('C1.1'), [inputX, bulkY - (inputX - bulkX)], pad('C6.1')]);
await route(vin, top, 26, [pad('J1.1'), [220, 375], [267, 328], [regX - (regY - 328), 328], pad('U1.1')]);

const [outX] = pad('U1.3'), [capX, capY] = pad('C2.1');
const supplyVia = [capX, capY + 55];
await route(vcc, top, 26, [pad('U1.3'), [outX, capY - (capX - outX)], pad('C2.1'), supplyVia]);
await via(vcc, supplyVia);
const [, ldoY] = pad('U2.3'), ldoVia = [1179, ldoY];
await route(vcc, top, 26, [pad('U2.3'), ldoVia]);
await via(vcc, ldoVia);
await route(vcc, bottom, 26, [pad('J1.3'), [290, 660], [supplyVia[0] - (supplyVia[1] - 660), 660], supplyVia]);
await route(vcc, bottom, 26, [supplyVia, [ldoVia[0] - (supplyVia[1] - ldoY), supplyVia[1]], ldoVia]);

const [pullX, pullY] = pad('R1.2'), [fltX, fltY] = pad('C3.1');
const [, ioY] = pad('J2.3');
await route(ctrl, top, 12, [pad('R1.2'), [1340, pullY], [1340 + ioY - pullY, ioY], pad('J2.3')]);
await route(ctrl, top, 12, [pad('R1.2'), [fltX, pullY + pullX - fltX], [fltX, fltY]]);

const fanouts = {
  GND: {
    'C1.2': [0, 45], 'C2.2': [52, 0], 'C3.2': [44, 0], 'C4.2': [-76, 0],
    'C5.2': [0, 47], 'C6.2': [65, 0], 'U1.4': [0, 190], 'U2.1': [59, 0], 'R2.2': [45, 0]
  },
  SYS_3V3: {
    'U2.2': [63, 0], 'U2.4': [0, -180], 'C4.1': [70, 0], 'C5.1': [0, 56],
    'R1.1': [-37, 0], 'R2.1': [-35, 0]
  }
};
for (const [net, terminals] of Object.entries(fanouts)) {
  for (const [ref, [dx, dy]] of Object.entries(terminals)) {
    const [x, y] = pad(ref);
    const location = [x + dx, y + dy];
    await route(net, top, net === sys ? 26 : 16, [[x, y], location]);
    await via(net, location);
  }
}
await via(gnd, [pad('U1.4')[0], 370]);
await route(gnd, top, 16, [pad('U1.4'), [pad('U1.4')[0], 370]]);

const region = chamferedPolygon(128, 258, 1577, 927, 45);
for (const [net, layer] of [[gnd, ground], [sys, power]]) {
  if (!await eda.pcb_PrimitivePour.create(net, layer, region, 'solid', false, net, 0, 10)) {
    throw new Error('Could not place inner copper for ' + net);
  }
}
const rebuilt = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
if (rebuilt.length !== 2) throw new Error('Both inner planes must have copper');
if (await eda.pcb_Document.save() !== true) throw new Error('Could not save routed PCB');
return await readPcbDrc();
"""


def read_case6_copper(project: Path) -> dict:
    """Summarize saved routing and connectivity without depending on primitive IDs."""
    documents = parse_v3_log_stream((project / "pcb/PCB1.epcb2").read_text(encoding="utf-8"))
    pcb = next(doc for doc in documents if doc.doc_type == "PCB")
    designators = {}
    components = {}
    pad_nets = {}
    traces = []
    vias = []
    outlines = []
    pours = {}
    poured = {}
    for (kind, uid), (_, item) in pcb.records.items():
        if kind == "ATTR" and item.get("key") == "Designator":
            designators[item["parentId"]] = item["value"]
        elif kind == "COMPONENT":
            components[uid] = [item[key] for key in ("x", "y", "angle", "layerId")]
        elif kind == "PAD_NET":
            _, parent, number, _ = json.loads(uid)
            pad_nets[parent, number] = item["padNet"]
        elif kind == "LINE":
            start = [item["startX"], item["startY"]]
            end = [item["endX"], item["endY"]]
            traces.append([item["netName"], item["layerId"], item["width"], *sorted((start, end))])
        elif kind == "VIA":
            vias.append([item[key] for key in
                         ("netName", "centerX", "centerY", "holeDiameter", "viaDiameter", "viaType",
                          "ruleName", "unusedInnerLayers")])
        elif kind == "POLY" and item["layerId"] == 11:
            outlines.append(item["path"])
        elif kind == "POUR":
            pours[uid] = {key: item[key] for key in ("netName", "layerId", "keepIsland", "path")}
        elif kind == "POURED":
            poured[json.loads(uid)[1]] = item["pourFill"]

    regions = sorted(
        [{**pour, "filled_geometry": sorted(
            json.dumps({k: v for k, v in shape.items() if k != "id"}, sort_keys=True)
            for shape in poured.get(uid, [])
        )} for uid, pour in pours.items()],
        key=lambda pour: pour["layerId"],
    )
    return {
        "placements": {designators[uid]: coords for uid, coords in components.items()},
        "pad_nets": {f"{designators[uid]}.{number}": net for (uid, number), net in pad_nets.items()
                     if uid in components},
        "traces": sorted(traces),
        "vias": sorted(vias),
        "outlines": outlines,
        "planes": regions,
    }


def verify_case6(bridge: LcedaCliBridge, project: Path) -> dict:
    """Verify both saved pages, the physical stack, and each routed connection."""
    formats = bridge.validate_eprj3_sources(project)
    session, created = bridge.open_project_session(project)
    try:
        live = bridge.inspect_full_project(session)
        # inspect_full_project finishes on the active PCB.
        stack = bridge.invoke_js(session, JS_BOARD_CLEARANCE + """
const {config} = await eda.pcb_Drc.getCurrentRuleConfiguration();
boardClearance(activeSpacing(config), false);
const stack = await eda.pcb_Layer.getStackup();
return stack.layers.filter(layer => layer.kind === 'copper').map(l => [l.layerId, l.layerName]);
""")
    finally:
        if created:
            bridge.close_session(session, destroy=True)
    drc = live["drc"]
    if any((drc.sch_error_count, drc.sch_warn_count, drc.pcb_violation_count, drc.pcb_ratline_count)):
        raise RuntimeError(f"Case 6 failed saved ERC/DRC/ratline check: {drc}")

    expected_pages = {ref: page for page, ref, *_ in PARTS}
    if {c["designator"]: c["pageName"] for c in live["components"]} != expected_pages:
        raise RuntimeError("Case 6 schematic pages or components are incomplete")
    expected_pads = {f"{ref}.{pin}": net for _, ref, _, _, _, _, nets in PARTS for pin, net in nets.items()}
    live_pads = {pad: net for net, pads in live["nets"].items() for pad in pads}
    saved = read_case6_copper(project)
    if live_pads != expected_pads or saved["pad_nets"] != expected_pads:
        raise RuntimeError("Case 6 schematic, PCB and intended pin nets differ")
    if [layer for layer, _ in stack] != [1, 15, 16, 2]:
        raise RuntimeError(f"Unexpected saved physical stack: {stack}")
    if [(p["layerId"], p["netName"]) for p in saved["planes"]] != [(15, "GND"), (16, "SYS_3V3")]:
        raise RuntimeError("Expected two assigned inner copper planes")
    if any(not p["filled_geometry"] or p["keepIsland"] for p in saved["planes"]):
        raise RuntimeError("Expected both inner planes to be filled with islands removed")
    if len(saved["outlines"]) != 1:
        raise RuntimeError("Expected a single board outline")
    outline = saved["outlines"][0]
    if len(outline) != 19 or outline[2] != "L" or outline[:2] != outline[-2:]:
        raise RuntimeError("Expected one closed eight-sided outline")
    outline_points = [outline[:2], *zip(outline[3::2], outline[4::2])]
    diagonal = 0
    for (x1, y1), (x2, y2) in zip(outline_points, outline_points[1:]):
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx and dy:
            if abs(dx - dy) > 1e-6:
                raise RuntimeError("Expected 45-degree outline chamfers")
            diagonal += 1
    if diagonal != 4:
        raise RuntimeError("Expected four outline chamfers")

    rays = defaultdict(list)
    for net, layer, width, start, end in saved["traces"]:
        width_expected = 12 if net == "CTRL" else 16 if net == "GND" else 26
        if width != width_expected:
            raise RuntimeError(f"Unexpected {net} trace width: {width}")
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = math.hypot(dx, dy)
        if length < 1e-6 or min(abs(dx), abs(dy), abs(abs(dx) - abs(dy))) > 1e-6:
            raise RuntimeError(f"Non-45-degree segment: {net} {start} → {end}")
        for point, sign in ((start, 1), (end, -1)):
            rays[(layer, net, *point)].append((sign * dx / length, sign * dy / length))

    bends = 0
    for vertex, directions in rays.items():
        if len(directions) == 2:
            (ax, ay), (bx, by) = directions
            cosine = ax * bx + ay * by
            if cosine > -math.sqrt(0.5) + 1e-6:
                raise RuntimeError(f"Right or acute trace angle at {vertex}")
            bends += cosine > -1 + 1e-6
    if not bends or {line[1] for line in saved["traces"]} != {1, 2}:
        raise RuntimeError("Expected chamfered routing on both outer layers")
    return {**saved, "stack": stack, "bends": bends,
            "format_errors": sum(item["errors"] for item in formats),
            "format_warnings": sum(item["warnings"] for item in formats),
            "parts": {c["designator"]: c["properties"].get("Supplier Part") for c in live["components"]}}



def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / ".jlc_backups/generated_examples")
    args = parser.parse_args()
    project = (args.out_dir / CASE_NAME).resolve()
    bridge = LcedaCliBridge()
    bridge.doctor()
    bridge.ensure_half_offline_mode()
    create_blank_project(project, "12 V → 5 V → 3.3 V 双页四层控制供电", pages=("Power", "Control"))
    session, created = bridge.open_project_session(project)
    try:
        bridge.invoke_js(session, JS_BUILD, call_args={"parts": PARTS, "systemLibrary": LCSC_SYS_LIB_UUID},
                         timeout_ms=120000)
    finally:
        if created:
            bridge.close_session(session, destroy=True)

    # Reopen the saved source so PCB import consumes the final native two-page netlist.
    session, created = bridge.open_project_session(project)
    try:
        result = bridge.invoke_js(session, JS_ROUTE, call_args={"parts": PARTS}, timeout_ms=120000)
        if result["violations"] or result["ratlineCount"]:
            raise RuntimeError("Routed PCB failed DRC: " + json.dumps(result, ensure_ascii=False))
    finally:
        if created:
            bridge.close_session(session, destroy=True)
    verified = verify_case6(bridge, project)
    print(f"{project} | {len(verified['traces'])} traces | {verified['bends']} 45-degree bends | "
          f"{len(verified['vias'])} vias | ERC/DRC/ratlines = 0/0/0")


if __name__ == "__main__":
    main()
