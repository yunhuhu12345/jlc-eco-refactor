"""Construct Case 9 in a fresh .eprj3 directory on the EDA scratch drive."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from build_case6 import JS_PROJECT
from build_demo_projects import JS_BOARD_CLEARANCE, REPO_ROOT, create_blank_project
from case9_stm32_design import BOARD_SIZE_MIL, MODULES, NAME, PAGES, PARTS, PORTS
from jlc_eco_refactor.cli_bridge import LCSC_SYS_LIB_UUID, LcedaCliBridge


JS_DRAWING_HELPER = r"""
const a3Library = '0819f05c4eef4c71ace90d822a990e87';
const a3Name = 'Drawing-Symbol_A3';

async function installA3(source) {
  const added = await eda.sch_SourcePrimitiveComponent.add({...source, x:0, y:0,
    libraryUuid:a3Library, name:a3Name, designator:'SHEET1'});
  if (!added?.ok) throw new Error('Native A3 sheet installation failed: ' + source.pageName);
}

async function setPageTitle(page, pageNumber) {
  await openSchematicPage(page);
  let current;
  for (let attempt = 0; attempt < 16; attempt++) {
    await eda.dmt_Project.waitForReady();
    current = await eda.dmt_Schematic.getSchematicPageInfo(page.uuid);
    if (Object.keys(current?.titleBlockData ?? {}).length) break;
    await new Promise(resolve => eda.sys_Timer.setTimeoutTimer('case9-title-' + attempt, 250, resolve));
  }
  const values = {
    Company: 'JLC ECO Refactor', 'Part Number': 'ECO-009', Version: 'A',
    'Page Size': 'A3', '@Project Name': 'Case 9 STM32 Dual Bus',
    '@Page Name': page.name, '@Page No': pageNumber, '@Page Count': 3,
  };
  const data = current?.titleBlockData ?? {};
  const fields = Object.fromEntries(Object.entries(values)
    .filter(([key]) => Object.hasOwn(data, key))
    .map(([key, value]) => [key, {showTitle:false, showValue:false, value}]));
  if (!Object.keys(fields).length ||
      !await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, fields)) {
    throw new Error('Native title-block fields did not apply: ' + page.name + ' ' + Object.keys(data));
  }
  const frame = (await eda.sch_PrimitiveComponent.getAll()).find(c => c.getState_ComponentType() === 'sheet');
  if (!frame) throw new Error('Native A3 component missing after source save');
  for (const attr of await eda.sch_PrimitiveAttribute.getAll(frame.getState_PrimitiveId())) {
    if (attr.getState_Key() === 'Designator') {
      await eda.sch_PrimitiveAttribute.modify(attr.getState_PrimitiveId(), {keyVisible:false,valueVisible:false});
    }
  }
  if (!await eda.sch_Document.save()) throw new Error('Native title save failed: ' + page.name);
  return fields;
}
"""

JS_NOTES = JS_PROJECT + r"""
const {modules} = __CLI__.args;
const result = {};
for (const page of board.schematic.page) {
  await openSchematicPage(page);
  const ids = [], rectangles = [];
  for (const [x, y, w, h, title, lines] of modules[page.name]) {
    const r = await eda.sch_PrimitiveRectangle.create(x, y, w, h, 0, 0, '#415669', 'none', 2, 1, 'None', null);
    if (!r || r.getState_LineType() !== 1) throw new Error('Dashed frame failed: ' + title);
    rectangles.push(r.getState_PrimitiveId());
    for (const [index, value] of [title, ...lines].entries()) {
      const label = await eda.sch_PrimitiveText.create(x + 18, y - 13 - index * 22, value, 0,
        '#243849', 'Microsoft YaHei', index ? 11 : 17, !index, false, false, 1);
      if (!label) throw new Error('Annotation failed: ' + value);
      ids.push(label.getState_PrimitiveId());
    }
  }
  if (!await eda.sch_Document.save()) throw new Error('Native sheet save failed: ' + page.name);
  result[page.name] = {ids, rectangles};
}
return result;
"""

JS_BUILD = JS_PROJECT + JS_DRAWING_HELPER + r"""
const {parts, ports, systemLibrary} = __CLI__.args;
const codes = [...new Set(parts.map(p => p[2]))];
const devices = [];
for (let offset = 0; offset < codes.length; offset += 10) {
  devices.push(...await eda.lib_Device.getByLcscIds(codes.slice(offset, offset+10), systemLibrary));
}
const returned = new Set(devices.map(d => d.otherProperty?.['Supplier Part']));
for (const code of codes.filter(c => !returned.has(c))) {
  devices.push(...await eda.lib_Device.getByLcscIds([code], systemLibrary));
}
const library = new Map(devices.filter(d => d.libraryUuid === systemLibrary)
  .map(d => [d.otherProperty?.['Supplier Part'], d]));
const missing = codes.filter(code => !library.has(code));
if (missing.length) throw new Error('Official system library items missing: ' + missing.join(', '));
const report = {};
for (const [index, page] of board.schematic.page.entries()) {
  const source = {projectId: project.uuid, schematicName: board.schematic.name, pageName: page.name};
  await installA3(source);
  const markers = [];
  const geometry = {};
  for (const [, ref, code, [x, y], , nets] of parts.filter(p => p[0] === page.name)) {
    const dev = library.get(code);
    const added = await eda.sch_SourcePrimitiveComponent.add({...source, libraryUuid: systemLibrary,
      name: dev.name, designator: ref, x, y});
    if (!added?.ok) throw new Error('Cannot add ' + ref + ': ' + JSON.stringify(added));
    const pinSource = {...source, primitiveId: added.value.primitiveId};
    const read = await eda.sch_SourcePin.getGeometry(pinSource);
    if (!read?.ok || !read.value.length) throw new Error('Physical pins unreadable: ' + ref);
    geometry[ref] = read.value.map(p => [p.pinNumber, p.pinName ?? p.name, p.x, p.y, p.side]);
    for (const p of read.value) {
      const tag = ref + '.' + p.pinNumber;
      const net = nets[p.pinNumber];
      if (!net) throw new Error('No engineered pin mapping for ' + tag + ' (' + JSON.stringify(geometry[ref]) + ')');
      if (net === '__NC__') {
        if (!(await eda.sch_SourcePin.setNoConnect({...pinSource, pinId:p.pinId, noConnect:true}))?.ok) {
          throw new Error('Cannot mark unused physical pin ' + tag);
        }
        continue;
      }
      const angle = ({left:180, right:0, top:90, bottom:270})[p.side];
      if (angle === undefined) throw new Error('Unknown pin direction: ' + tag);
      const px = Number(p.x), py = Number(p.y);
      const marker = net === 'GND' ? 'Ground' : ports[tag];
      const offset = marker ? 45 : 32;
      const end = [px + offset * Math.round(Math.cos(angle*Math.PI/180)),
                   py + offset * Math.round(Math.sin(angle*Math.PI/180))];
      const wire = await eda.sch_SourcePrimitiveWire.add({...source,
        line:[[px,py],end], ...(marker ? {} : {net})});
      if (!wire?.ok) throw new Error('Cannot connect ' + tag + ' (' + net + ')');
      if (marker) markers.push({marker, net, end, angle});
    }
  }
  if (!(await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid}))?.ok) {
    throw new Error('Source writes did not persist: ' + page.name);
  }
  await openSchematicPage(page);
  for (const {marker, net, end, angle} of markers) {
    const rotation = (angle + {Ground:90, OUT:0, IN:180}[marker]) % 360;
    const item = marker === 'Ground'
      ? await eda.sch_PrimitiveComponent.createNetFlag(marker, net, ...end, rotation)
      : await eda.sch_PrimitiveComponent.createNetPort(marker, net, ...end, rotation);
    if (!item) throw new Error('Cannot create cross-page marker ' + page.name + ': ' + net);
  }
  report[page.name] = {title:await setPageTitle(page, index+1), geometry};
}
return {pages:report, library:Object.fromEntries([...library].map(([code,d]) => [code,{
  name:d.name, class:d.otherProperty?.['JLCPCB Part Class'], footprint:d.otherProperty?.['Supplier Footprint'],
}]))};
"""

JS_INIT_PCB = JS_PROJECT + r"""
for (const page of board.schematic.page) await openSchematicPage(page);
await openCanvas(board.pcb.uuid);
if (!await eda.pcb_Document.importChanges(board.schematic.uuid, true)) {
  throw new Error('Native PCB netlist import failed');
}
if (!await eda.pcb_Layer.setTheNumberOfCopperLayers(4)) throw new Error('Four-layer setup failed');
if (!await eda.pcb_Document.save()) throw new Error('The four-layer PCB did not save');
return true;
"""

JS_PLACE = JS_PROJECT + JS_BOARD_CLEARANCE + r"""
const {parts,size} = __CLI__.args;
await openCanvas(board.pcb.uuid);
const ids = (await eda.pcb_Layer.getStackup()).layers.filter(l => l.kind === 'copper').map(l => l.layerId);
if (ids.join() !== '1,15,16,2') throw new Error('Wrong copper stack: ' + ids);
for (const [layer, name] of [[15,'Inner1 GND'],[16,'Inner2 3V3']]) {
  if (!await eda.pcb_Layer.modifyLayer(layer,{name})) throw new Error('Could not name inner layer: ' + name);
}
const {config} = await eda.pcb_Drc.getCurrentRuleConfiguration();
const spacing = activeSpacing(config);
boardClearance(spacing, true);
const row = spacing.row.indexOf('SMD Pad'), column = spacing.column.indexOf('SMD Pad');
if (row < 0 || column < 0 || !spacing.tables['1']?.content?.[row]) {
  throw new Error('Missing 1 oz top SMD-pad clearance table');
}
// Stock 0.5 mm-pitch footprints clear JLC's 0.15 mm different-net pad limit.
spacing.tables['1'].content[row][column] = 0.1524;
const routeRow = spacing.row.indexOf('Track'), routeColumn = spacing.column.indexOf('Track');
if (routeRow < 0 || routeColumn < 0) throw new Error('Missing outer trace clearance table');
spacing.tables['1'].content[routeRow][routeColumn] = 0.2032;
spacing.tables['1'].content[row][routeColumn] = 0.2032;
if (!await eda.pcb_Drc.overwriteCurrentRuleConfiguration(config)) throw new Error('Rule save failed');

const placements = new Map(parts.map(p => [p[1],p[4]]));
const components = await eda.pcb_PrimitiveComponent.getAll();
if (components.length !== parts.length) throw new Error('PCB footprint count ' + components.length);
for (const c of components) {
  const [x,y,rotation] = placements.get(c.getState_Designator());
  if (!await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {x,y,rotation,layer:1})) {
    throw new Error('Placement failed: ' + c.getState_Designator());
  }
}
const [w,h] = size;
const chamfer = 50;
const outline = [[chamfer,0],[w-chamfer,0],[w,chamfer],[w,h-chamfer],
                 [w-chamfer,h],[chamfer,h],[0,h-chamfer],[0,chamfer],[chamfer,0]];
const poly = points => eda.pcb_MathPolygon.createPolygon([...points[0],'L',...points.slice(1).flat()]);
if (!await eda.pcb_PrimitivePolyline.create('', 11, poly(outline), 1)) {
  throw new Error('Closed chamfered outline could not be created');
}
const margin = 24, innerCut = 44, corner = margin + innerCut;
const inner = [[corner,margin],[w-corner,margin],[w-margin,corner],
               [w-margin,h-corner],[w-corner,h-margin],[corner,h-margin],
               [margin,h-corner],[margin,corner],[corner,margin]];
for (const [net, layer] of [['GND',15],['SYS_3V3',16]]) {
  if (!await eda.pcb_PrimitivePour.create(net,layer,poly(inner),'solid',false,net,1,10)) {
    throw new Error('Native inner copper outline could not be created: ' + net);
  }
}
const pads = {};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = c.getState_Designator();
  pads[ref] = {};
  for (const p of await c.getAllPins()) {
    pads[ref][p.getState_PadNumber()] = {at:[p.getState_X(),p.getState_Y()],net:p.getState_Net(),
      box:await eda.pcb_Primitive.getPrimitivesBBox([p])};
  }
}
if (!await eda.pcb_Document.save()) throw new Error('PCB placement did not save');
return {pads,outline};
"""


def make_text_schema_complete(project: Path, pages: dict) -> None:
    """Supply the canonical no-strikeout value omitted by the 4.1.128 writer."""
    for page, row in pages.items():
        path = project / "sch" / "Schematic1" / f"{page}.esch2"
        ids = set(row["ids"])
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        for index, line in enumerate(lines):
            if '"TEXT"' not in line:
                continue
            outer, inner = line.split("||", 1)
            head = json.loads(outer)
            if head.get("type") != "TEXT" or head.get("id") not in ids:
                continue
            ids.remove(head["id"])
            body = json.loads(inner.rstrip().removesuffix("|"))
            if "strikeout" not in body:
                body["strikeout"] = None
                lines[index] = outer + "||" + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|\n"
        if ids:
            raise ValueError(f"Annotation IDs did not persist on {page}: {sorted(ids)}")
        path.write_text("".join(lines), encoding="utf-8", newline="\n")


def configure_fabrication(pcb: Path, *, usb_mask_already_set=False) -> None:
    """Record the JLC04161H-3313 materials and the local solder-mask allowances."""
    stack = {
        1: (0.035, None, None, 1000), 361: (0.0994, "3313", 4.1, 1001),
        15: (0.0152, None, None, 1002), 362: (1.265, "FR4", 4.6, 1003),
        16: (0.0152, None, None, 1004), 363: (0.0994, "3313", 4.1, 1005),
        2: (0.035, None, None, 9000),
    }
    mask = {"C84681": ("16", 0.75), "C2671345": ("3", 0.75)}
    if not usb_mask_already_set:
        mask["C165948"] = (None, 1.5)
    lines = pcb.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    records = []
    document_type = document_id = ""
    footprints = {}
    for index, line in enumerate(lines):
        if not line.startswith("{") or "||" not in line:
            continue
        outer, inner = line.split("||", 1)
        header = json.loads(outer)
        kind = header["type"]
        if kind not in {"DOCHEAD", "META", "PAD", "LAYER_PHYS"} and document_type != "PCB":
            continue
        if kind in {"DOCHEAD", "META", "PAD", "LAYER_PHYS"}:
            payload = json.loads(inner.rstrip().removesuffix("|"))
        else:
            payload = {}
        if kind == "DOCHEAD":
            document_type, document_id = payload["docType"], payload["uuid"]
        if kind == "META" and document_type == "DEVICE":
            attributes = payload["attributes"]
            sku = attributes.get("Supplier Part")
            if sku in mask:
                footprints[attributes["Footprint"]] = sku
        records.append((index, outer, header, payload, document_type, document_id))

    def encode(outer, payload):
        return outer + "||" + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "|\n"

    def physical_layer(layer_id):
        mm, material, permittivity, order = stack[layer_id]
        return dict(material=material, thickness=round(mm / 0.0254, 6), permittivity=permittivity,
                    lossTangent=0, isKeepIsland=True, zIndex=order)

    observed = {}
    updated_layers = set()
    last_layer = None
    highest_ticket = max(header.get("ticket") or 0 for _, _, header, _, doc, _ in records if doc == "PCB")
    for index, outer, header, payload, doc, doc_id in records:
        if header["type"] == "PAD" and doc == "FOOTPRINT" and doc_id in footprints and payload["layerId"] == 1:
            sku = footprints[doc_id]
            pin, expansion = mask[sku]
            if pin is None or payload["num"] == pin:
                payload["topSolderExpansion"] = expansion
                lines[index] = encode(outer, payload)
                observed[sku] = observed.get(sku, 0) + 1
        if header["type"] == "LAYER_PHYS" and doc == "PCB":
            last_layer = index
            layer_id = json.loads(header["id"])[-1]
            if layer_id in stack:
                lines[index] = encode(outer, physical_layer(layer_id))
                updated_layers.add(layer_id)
    if observed != {sku: 12 if pin is None else 1 for sku, (pin, _) in mask.items()} or last_layer is None:
        raise ValueError(f"Unexpected Case 9 footprint or physical layer records: {observed}")
    for layer_id in sorted(stack.keys() - updated_layers):
        last_layer += 1
        highest_ticket += 1
        header = dict(type="LAYER_PHYS", ticket=highest_ticket,
                      id=json.dumps(["LAYER_PHYS", layer_id], separators=(",", ":")))
        lines.insert(last_layer, encode(json.dumps(header, separators=(",", ":")), physical_layer(layer_id)))
    pcb.write_text("".join(lines), encoding="utf-8", newline="\n")


def _closed_invoke(bridge: LcedaCliBridge, project: Path, js: str, args: dict) -> dict:
    session, created = bridge.open_project_session(project)
    try:
        return bridge.invoke_js(session, js, args, timeout_ms=240000)
    finally:
        if created and not bridge.close_session(session):
            raise RuntimeError(f"EDA session did not close for {project.name}")


def build(project: Path, evidence: Path) -> None:
    scratch = (REPO_ROOT / ".jlc_backups").resolve()
    if not project.resolve().is_relative_to(scratch) or not evidence.resolve().is_relative_to(scratch):
        raise ValueError("Build Case 9 in a new directory under .jlc_backups")
    if project.exists():
        raise FileExistsError(project)
    bridge = LcedaCliBridge()
    bridge.doctor()
    bridge.ensure_half_offline_mode()
    create_blank_project(project, "Controlled 12 V STM32 CAN and RS-485 acquisition node", pages=PAGES)
    # Reserve the lower native title block on the A3 sheets.
    def page_y(y):
        return round((210 + 0.86 * (y - 75)) / 5) * 5

    positioned = [(page, ref, code, (x, page_y(y)), pcb, pins)
                  for page, ref, code, (x, y), pcb, pins in PARTS]
    modules = {page: [(x, page_y(y), w, page_y(y)-page_y(y-h), title, notes)
                      for x, y, w, h, title, notes in rows] for page, rows in MODULES.items()}
    pages = _closed_invoke(bridge, project, JS_BUILD, {
        "parts": positioned, "ports": PORTS, "systemLibrary": LCSC_SYS_LIB_UUID,
    })
    decoration = _closed_invoke(bridge, project, JS_NOTES, {"modules": modules})
    for name, evidence_row in decoration.items():
        pages["pages"][name].update(evidence_row)
    make_text_schema_complete(project, pages["pages"])
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "schematic.json").write_text(json.dumps(pages, ensure_ascii=False, indent=2), encoding="utf-8")
    _closed_invoke(bridge, project, JS_INIT_PCB, {})
    placement = _closed_invoke(bridge, project, JS_PLACE, {"parts": PARTS, "size": BOARD_SIZE_MIL})
    configure_fabrication(project / "pcb" / "PCB1.epcb2")
    (evidence / "placement.json").write_text(json.dumps(placement, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    build((args.out_dir / NAME).resolve(), (args.out_dir / "build_evidence").resolve())


if __name__ == "__main__":
    main()
