"""Place Case 9 top legends using native text boxes and real Gerber mask apertures."""

from __future__ import annotations

import argparse
import base64
from collections import defaultdict
from io import BytesIO
from itertools import pairwise, product
import json
import math
from pathlib import Path
from zipfile import ZipFile

from build_case6 import JS_PROJECT, read_case6_copper
from check_case7_gerber import read_mask_openings
from check_case8_rs485 import JS_EXPORT
from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir


FONT_MIL = 65
STROKE_MIL = 6
PAD_GAP_MIL = 8
EDGE_GAP_MIL = 15
REPO = Path(__file__).resolve().parents[1]
LEGENDS = (
    ("USB", "J2", None, "below"), ("+12V", "J1", "1", "right"), ("GND", "J1", "2", "right"),
    ("SWD", "J3", None, "below"), ("BOOT", "J4", None, "above"), ("RESET", "J8", None, "above"),
    ("RS485", "J5", None, "above"), ("A", "J5", "1", "left"), ("B", "J5", "2", "left"),
    ("G", "J5", "3", "left"), ("CAN", "J6", None, "above"), ("L", "J6", "1", "left"),
    ("H", "J6", "2", "left"), ("G", "J6", "3", "left"), ("ADC", "J7", None, "above"),
    ("IN", "J7", "1", "left"), ("G", "J7", "2", "left"), ("1V8", "J7", "3", "left"),
)

JS_SILK = JS_PROJECT + r"""
await openCanvas(board.pcb.uuid);
const topSilk = 3;
const opts = __CLI__.args;
const box = p => eda.pcb_Primitive.getPrimitivesBBox([p]);
const create = (text,x,y) => eda.pcb_PrimitiveString.create(
  topSilk, x, y, text, undefined, opts.font, opts.stroke, 5, 0, false, 0, false, false
);
async function readStrings() {
  const lines = [];
  for (const s of await eda.pcb_PrimitiveString.getAll(topSilk)) {
    lines.push({id:s.getState_PrimitiveId(), text:s.getState_Text(), at:[s.getState_X(),s.getState_Y()],
                box:await box(s), height:s.getState_FontSize(), stroke:s.getState_LineWidth()});
  }
  return lines;
}
"""


JS_MEASURE = JS_SILK + r"""
const existing = await readStrings();
if (existing.some(s=>opts.texts.includes(s.text))) throw new Error('A Case 9 legend already exists');
const labels = {};
for (const text of opts.texts) {
  const scratch = await create(text,0,0);
  if (!scratch) throw new Error('Could not measure ' + text);
  try {
    labels[text] = await box(scratch);
  } finally {
    if (!await eda.pcb_PrimitiveString.delete(scratch.getState_PrimitiveId())) {
      throw new Error('Could not remove print metric probe for ' + text);
    }
  }
}
return {labels, existing};
"""


JS_PLACE = JS_SILK + r"""
const added = [];
const changed = [];
const selected = new Set(opts.hiddenRefs);
try {
  for (const {text,at} of opts.labels) {
    const item = await create(text,...at);
    if (!item) throw new Error('Could not create ' + text);
    added.push(item.getState_PrimitiveId());
  }
  for (const part of await eda.pcb_PrimitiveComponent.getAll()) {
    if (!selected.has(part.getState_Designator())) continue;
    const attrs = await eda.pcb_PrimitiveAttribute.getAll(part.getState_PrimitiveId(),topSilk);
    for (const attr of attrs) {
      if (attr.getState_Key() !== 'Designator' || !attr.getState_ValueVisible()) continue;
      const id = attr.getState_PrimitiveId();
      if (!await eda.pcb_PrimitiveAttribute.modify(id,{valueVisible:false})) {
        throw new Error('Could not hide old ref ' + part.getState_Designator());
      }
      changed.push(id);
    }
  }
  const items = (await readStrings()).filter(s=>added.includes(s.id));
  if (items.length !== opts.labels.length) throw new Error('Silkscreen readback count mismatch');
  if (!await eda.pcb_Document.save()) throw new Error('Silkscreen save failed');
  return {created:items,hiddenAttributes:changed.length};
} catch (error) {
  if (added.length) await eda.pcb_PrimitiveString.delete(added);
  for (const id of changed) await eda.pcb_PrimitiveAttribute.modify(id,{valueVisible:true});
  throw error;
}
"""


def _box(dict_box):
    return tuple(dict_box[key] for key in ("minX", "minY", "maxX", "maxY"))


def _gap(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return math.hypot(dx, dy)


def _move(box, x, y):
    return (box[0] + x, box[1] + y, box[2] + x, box[3] + y)


def _center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _body(pads):
    rectangles = [_box(pad["bbox"]) for pad in pads.values() if pad.get("bbox")]
    return (min(p[0] for p in rectangles), min(p[1] for p in rectangles),
            max(p[2] for p in rectangles), max(p[3] for p in rectangles))


def _side_positions(body, metric):
    bx, by = _center(body)
    mx, my = _center(metric)
    return {
        "above": (bx - mx, body[3] - metric[1] + PAD_GAP_MIL + 2),
        "below": (bx - mx, body[1] - metric[3] - PAD_GAP_MIL - 2),
        "right": (body[2] - metric[0] + PAD_GAP_MIL + 2, by - my),
        "left": (body[0] - metric[2] - PAD_GAP_MIL - 2, by - my),
    }


def _mask_obstacles(encoded):
    with ZipFile(BytesIO(base64.b64decode(encoded, validate=True))) as archive:
        path, = [name for name in archive.namelist() if name.endswith(".GTS")]
        masks = read_mask_openings(archive.read(path).decode("utf-8"))
    return [tuple(value / 0.0254 for value in mask.bounds()) for mask in masks]


def _outline(project):
    path, = read_case6_copper(project)["outlines"]
    if path[2] != "L" or path[:2] != path[-2:]:
        raise ValueError("The Case 9 board outline must be a closed convex path")
    vertices = [tuple(path[:2]), *zip(path[3::2], path[4::2])]
    signed_area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairwise(vertices))
    if signed_area == 0:
        raise ValueError("The Case 9 board outline has no area")
    return vertices if signed_area > 0 else vertices[::-1]


def _fits_outline(box, edges):
    low_x, low_y, high_x, high_y = box
    for a, b in edges:
        dx, dy = b[0] - a[0], b[1] - a[1]
        for x, y in product((low_x, high_x), (low_y, high_y)):
            if (dx * (y - a[1]) - dy * (x - a[0])) / math.hypot(dx, dy) < EDGE_GAP_MIL:
                return False
    return True


class _Obstacles:
    def __init__(self, boxes):
        self.cells = defaultdict(list)
        for box in boxes:
            self.add(box)

    @staticmethod
    def _bins(box, margin):
        x0, y0, x1, y1 = box
        return product(range(math.floor((x0 - margin) / 100), math.floor((x1 + margin) / 100) + 1),
                       range(math.floor((y0 - margin) / 100), math.floor((y1 + margin) / 100) + 1))

    def add(self, box):
        for key in self._bins(box, 0):
            self.cells[key].append(box)

    def fits(self, box):
        return all(_gap(box, obstacle) >= PAD_GAP_MIL
                   for key in self._bins(box, PAD_GAP_MIL) for obstacle in self.cells.get(key, ()))


def plan_silkscreen(geometry, metrics, mask, outline):
    """Pick collision-free stroke envelopes and report any unplaced references."""
    bodies = {ref: _body(part["pads"]) for ref, part in geometry["parts"].items()}
    obstacles = _Obstacles([*mask, *bodies.values(), *(_box(row["box"]) for row in metrics["existing"])])
    edges = list(pairwise(outline))
    for net, x, y, hole, diameter in geometry["vias"]:
        radius = max(hole, diameter) / 2
        obstacles.add((x - radius, y - radius, x + radius, y + radius))
    grid = sorted(product(range(-240, 241, 8), repeat=2), key=lambda p: (p[0] ** 2 + p[1] ** 2, *p))
    labels, hidden, unplaced = [], [], []
    rows = [*LEGENDS, *((ref, ref, None, None) for ref in sorted(bodies))]
    for text, ref, pin, preferred in rows:
        body = _box(geometry["parts"][ref]["pads"][pin]["bbox"]) if pin else bodies[ref]
        metric = _box(metrics["labels"][text])
        positions = _side_positions(body, metric)
        options = ([positions.pop(preferred)] if preferred else []) + list(positions.values())
        choice = None
        for dx, dy in grid:
            for bx, by in options:
                x, y = round(bx + dx, 4), round(by + dy, 4)
                bounds = _move(metric, x, y)
                if _fits_outline(bounds, edges) and obstacles.fits(bounds):
                    choice = dict(text=text, ref=ref, pin=pin, at=[x, y], bounds=bounds)
                    break
            if choice:
                break
        if choice:
            obstacles.add(choice["bounds"])
            labels.append(choice)
            if preferred is None:
                hidden.append(ref)
        elif preferred is None:
            unplaced.append(ref)
        else:
            raise ValueError(f"No safe location for required connector legend {ref}:{text}")
    return dict(labels=labels, hiddenRefs=hidden, unplaced_refs=unplaced)


def apply_silkscreen(project, output, *, bridge=None):
    directory, _ = resolve_eprj3_dir(project)
    backups = (REPO / ".jlc_backups").resolve()
    if (not directory.resolve().is_relative_to(backups)
            or not output.resolve().is_relative_to(backups)
            or output.resolve().is_relative_to(directory.resolve())):
        raise ValueError("Use isolated D-drive .jlc_backups paths, with report outside the project")
    outline = _outline(directory)
    bridge = bridge or LcedaCliBridge()
    sid, created = bridge.open_project_session(directory)
    if not created:
        raise RuntimeError("Close the project editor before measuring and writing Case 9 silkscreen")
    settings = dict(font=FONT_MIL, stroke=STROKE_MIL)
    try:
        geometry = bridge.invoke_js(sid, JS_EXPORT, timeout_ms=180000)
        mask = _mask_obstacles(geometry.pop("gerber"))
        texts = sorted(set(geometry["parts"]) | {text for text, *_ in LEGENDS})
        metrics = bridge.invoke_js(sid, JS_MEASURE, {**settings, "texts": texts}, timeout_ms=180000)
        plan = plan_silkscreen(geometry, metrics, mask, outline)
        applied = bridge.invoke_js(sid, JS_PLACE, {**settings, **plan}, timeout_ms=180000)
    finally:
        bridge.close_session(sid)
    sid, created = bridge.open_project_session(directory)
    if not created:
        raise RuntimeError("Silkscreen could not be verified in a fresh editor session")
    try:
        after = bridge.invoke_js(sid, JS_SILK + "\nreturn await readStrings();", settings)
    finally:
        bridge.close_session(sid)

    expected = {(label["text"], *label["at"]): label for label in plan["labels"]}
    observed = {(row["text"], *[round(value, 4) for value in row["at"]]): row for row in after}
    if not expected.keys() <= observed.keys():
        raise ValueError("Silkscreen placement was not retained on reopening")
    rows = [observed[key] for key in expected]
    post_boxes = [_box(row["box"]) for row in rows]
    clearance = min(_gap(box, aperture) for box in post_boxes for aperture in mask)
    if clearance < PAD_GAP_MIL - 0.001 or not all(_fits_outline(box, list(pairwise(outline))) for box in post_boxes):
        raise ValueError(f"Reopened legend moved outside clearance limits: {clearance:.4f} mil to mask")
    result = {**plan, "readback": rows, "hidden_attributes": applied["hiddenAttributes"],
              "mask_openings": len(mask), "measured_bbox_mask_lower_bound_mm": clearance * 0.0254,
              "nominal_font_mil": FONT_MIL, "stroke_mil": STROKE_MIL}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = apply_silkscreen(args.project, args.out)
    print(json.dumps({k: v for k, v in result.items() if k not in {"labels", "readback"}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
