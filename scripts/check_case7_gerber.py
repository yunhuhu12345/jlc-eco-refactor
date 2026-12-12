"""Export and measure Case 7's millimetre 4:5 Gerber package."""

from __future__ import annotations

import argparse
import base64
from collections import defaultdict
from dataclasses import asdict, dataclass
from itertools import combinations, pairwise
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

from build_demo_projects import JS_OPEN_CASE5, LcedaCliBridge
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir

Point = tuple[float, float]
OPERATION = re.compile(r"(?:G(0[123]))?X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*")
APERTURE = re.compile(r"%ADD(\d+)(C|R|O|RoundRect),([-\d.X]+)\*%")
POLYGON_MACRO = re.compile(r"^%AM(PolygonMacro\d+)\*4,1,(\d+),([+\-\d.,]+)\*%$", re.M)
MACRO_APERTURE = re.compile(r"^%ADD(\d+)(PolygonMacro\d+)\*%$", re.M)
ARC_STEP = math.pi / 90


@dataclass(frozen=True)
class Shape:
    points: tuple[Point, ...]
    radius: float = 0.0

    def edges(self):
        return pairwise((*self.points, self.points[0]))

    def bounds(self) -> tuple[float, float, float, float]:
        xs, ys = zip(*self.points)
        return min(xs) - self.radius, min(ys) - self.radius, max(xs) + self.radius, max(ys) + self.radius


def aperture_shape(center: Point, kind: str, values: list[float]) -> Shape:
    x, y = center
    if kind == "FixedPolygon":
        return Shape(tuple((x + px, y + py) for px, py in zip(values[::2], values[1::2])))
    if kind == "C" and len(values) == 1:
        return Shape((center,), values[0] / 2)
    if kind == "O" and len(values) == 2:
        width, height = values
        radius = min(width, height) / 2
        dx, dy = width / 2 - radius, height / 2 - radius
        return Shape(((x - dx, y - dy), (x + dx, y + dy)), radius)
    if kind == "RoundRect" and len(values) == 5:
        diameter, x1, y1, x2, y2 = values
        half_x, half_y = max(abs(x1), abs(x2)), max(abs(y1), abs(y2))
        radius = diameter / 2
    elif kind == "R" and len(values) == 2:
        half_x, half_y = (item / 2 for item in values)
        radius = 0.0
    else:
        raise ValueError(f"Unsupported Case 7 aperture {kind} {values}")
    return Shape(((x - half_x, y - half_y), (x + half_x, y - half_y),
                  (x + half_x, y + half_y), (x - half_x, y + half_y)), radius)


def arc_points(a: Point, b: Point, ij: Point, clockwise: bool) -> tuple[list[Point], float]:
    cx, cy = a[0] + ij[0], a[1] + ij[1]
    start = math.atan2(a[1] - cy, a[0] - cx)
    stop = math.atan2(b[1] - cy, b[0] - cx)
    turn = (stop - start) % math.tau
    if clockwise:
        turn = -((start - stop) % math.tau)
    if math.dist(a, b) < 1e-8:
        turn = -math.tau if clockwise else math.tau
    radius = math.hypot(*ij)
    steps = max(1, math.ceil(abs(turn) / ARC_STEP))
    points = [(cx + radius * math.cos(start + turn * i / steps),
               cy + radius * math.sin(start + turn * i / steps)) for i in range(1, steps)]
    return [a, *points, b], radius * (1 - math.cos(turn / steps / 2)) + 0.00002


def fixed_polygon_apertures(source: str):
    macros = {}
    for name, count, raw in POLYGON_MACRO.findall(source):
        coordinates = list(map(float, raw.split(",")))
        angle = coordinates.pop()
        if (angle != 0 or len(coordinates) != 2 * (int(count) + 1) or int(count) < 3
                or coordinates[:2] != coordinates[-2:]):
            raise ValueError(f"Unsupported fixed Gerber polygon {name}")
        macros[name] = coordinates[:-2]
    for code, macro in MACRO_APERTURE.findall(source):
        if macro not in macros:
            raise ValueError(f"Unsupported Gerber aperture macro {macro}")
        yield int(code), ("FixedPolygon", macros[macro])


def read_layer(source: str, *, conservative_region_bounds=True) -> tuple[list[Shape], list[Shape], list[Point]]:
    if "%FSLAX45Y45*%" not in source or "%MOMM*%" not in source:
        raise ValueError("Expected the default millimetre 4:5 Gerber format")
    apertures = {int(code): (kind, list(map(float, values.split("X"))))
                 for code, kind, values in APERTURE.findall(source)}
    apertures.update(fixed_polygon_apertures(source))
    shapes: list[Shape] = []
    text_shapes: list[Shape] = []
    copper_vertices: list[Point] = []
    current = (0.0, 0.0)
    aperture = None
    region = False
    text = False
    mode = "01"
    for raw in source.splitlines():
        line = raw.strip()
        if line in ("G04 Text Start*", "G04 Text End*"):
            text = line.endswith("Start*")
        elif line in ("G36*", "G37*"):
            region = line == "G36*"
        elif line.startswith("G54D"):
            code = int(line[4:-1])
            if code not in apertures:
                raise ValueError(f"Unsupported Gerber aperture D{code}")
            aperture = apertures[code]
        elif match := OPERATION.fullmatch(line):
            g, x, y, i, j, command = match.groups()
            mode = g or mode
            p = (int(x) / 1e5, int(y) / 1e5)
            if command == "1":
                curve, epsilon = ([current, p], 0.0) if mode == "01" else arc_points(
                    current, p, (int(i) / 1e5, int(j) / 1e5), mode == "02")
                if region:
                    copper_vertices.extend(curve)
                    if epsilon and conservative_region_bounds:
                        for px, py in curve:
                            copper_vertices.extend(((px - epsilon, py - epsilon), (px + epsilon, py + epsilon)))
                else:
                    if aperture is None or aperture[0] != "C":
                        raise ValueError("Unsupported non-circular stroke aperture")
                    strokes = [Shape((a, b), aperture[1][0] / 2 + epsilon) for a, b in pairwise(curve)]
                    shapes.extend(strokes)
                    if text:
                        text_shapes.extend(strokes)
            elif command == "3":
                if aperture is None:
                    raise ValueError("Flash with no aperture")
                shapes.append(aperture_shape(p, *aperture))
            current = p
        elif not (not line or line.startswith(("G04", "%", "G75", "M02"))):
            raise ValueError(f"Unrecognised Case 7 Gerber command {line}")
    return shapes, text_shapes, copper_vertices


def cross(a: Point, b: Point, p: Point) -> float:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def point_segment(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length_sq = dx * dx + dy * dy
    scale = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length_sq if length_sq else 0
    f = min(1, max(0, scale))
    return math.hypot(p[0] - a[0] - dx * f, p[1] - a[1] - dy * f)


def shape_gap(a: Shape, b: Shape) -> float:
    def contains(shape, p):
        if len(shape.points) < 3:
            return False
        signs = [cross(start, end, p) for start, end in shape.edges()]
        return min(signs) >= 0 or max(signs) <= 0

    if (any(contains(a, p) for p in b.points) or any(contains(b, p) for p in a.points)
        or any(cross(p, q, r) * cross(p, q, s) < 0 and cross(r, s, p) * cross(r, s, q) < 0
               for p, q in a.edges() for r, s in b.edges())):
        distance = 0.0
    else:
        distance = min(min(point_segment(p, x, y) for x, y in b.edges()) for p in a.points)
        distance = min(distance, min(min(point_segment(p, x, y) for x, y in a.edges()) for p in b.points))
    return distance - a.radius - b.radius


def bounds_gap(a: Shape, b: Shape) -> float:
    x0, y0, x1, y1 = a.bounds()
    u0, v0, u1, v1 = b.bounds()
    return math.hypot(max(0, x0 - u1, u0 - x1), max(0, y0 - v1, v0 - y1))


def read_mask_openings(source: str) -> list[Shape]:
    """Approximate each positive region by an individual conservative bounding box."""
    if "%LPC*%" in source:
        raise ValueError("Negative-mask Gerber polarity requires an explicit geometry audit")
    flashes, _, _ = read_layer(source)
    header = "%FSLAX45Y45*%\n%MOMM*%\n"
    regions = re.findall(r"^G36\*\s*(.*?)^G37\*", source, flags=re.M | re.S)
    if source.count("G36*") != len(regions) or source.count("G37*") != len(regions):
        raise ValueError("Unbalanced solder-mask Gerber regions")
    for region in regions:
        commands = [OPERATION.fullmatch(line.strip()) for line in region.splitlines() if line.strip()]
        if any(command is None for command in commands) or not commands:
            raise ValueError("Unsupported solder-mask region contour")
        if commands[0].group(6) != "2" or any(command.group(6) != "1" for command in commands[1:]):
            raise ValueError("Solder-mask region must be a single positive contour")
        if commands[0].group(2, 3) != commands[-1].group(2, 3):
            raise ValueError("Open solder-mask region contour")
        _, _, boundary = read_layer(header + "G36*\n" + region + "G37*")
        if not boundary:
            raise ValueError("Empty solder-mask region contour")
        x0, y0, x1, y1 = Shape(tuple(boundary)).bounds()
        flashes.append(Shape(((x0, y0), (x1, y0), (x1, y1), (x0, y1))))
    if not flashes:
        raise ValueError("Gerber solder-mask layer is empty")
    return flashes


def audit_gerber(archive: Path, geometry: dict, *, copper_layers=("GTL", "GBL"),
                 support_mask_regions: bool = False) -> dict:
    with ZipFile(archive) as gerber:
        def gerber_source(suffix):
            name, = [name for name in gerber.namelist() if name.endswith("." + suffix)]
            return gerber.read(name).decode("utf-8")

        def layer(suffix):
            return read_layer(gerber_source(suffix))

        board, _, _ = layer("GKO")
        edges = [shape.points for shape in board]
        if len(edges) != 8 or any(a[1] != b[0] for a, b in pairwise([*edges, edges[0]])):
            raise ValueError("Expected a single closed chamfered outline")
        contour = [a for a, _ in edges]
        low_x, low_y, high_x, high_y = Shape(tuple(contour)).bounds()
        dimension = [high_x - low_x, high_y - low_y]
        direction = math.copysign(1, cross(*edges[0], contour[3]))

        def edge_distance(p):
            return min(direction * cross(a, b, p) / math.dist(a, b) for a, b in edges)

        copper_clearance = math.inf
        for suffix in copper_layers:
            shapes, _, regions = layer(suffix)
            copper_clearance = min(copper_clearance, *(edge_distance(p) for p in regions))
            copper_clearance = min(copper_clearance, *(min(edge_distance(p) for p in s.points)
                                                      - s.radius for s in shapes))
        silk_clearance = mask_web = math.inf
        nearest_silk = None
        for silk_layer, mask_layer in (("GTO", "GTS"), ("GBO", "GBS")):
            silk, text, _ = layer(silk_layer)
            if support_mask_regions:
                mask = read_mask_openings(gerber_source(mask_layer))
            else:
                mask, _, regions = layer(mask_layer)
                if regions:
                    raise ValueError("The Case 7 mask audit expects individual openings")
            for a, b in combinations(mask, 2):
                if bounds_gap(a, b) <= mask_web:
                    mask_web = min(mask_web, shape_gap(a, b))
            for a in silk:
                for b in mask:
                    if bounds_gap(a, b) <= silk_clearance:
                        gap = shape_gap(a, b)
                        if gap < silk_clearance:
                            silk_clearance = gap
                            nearest_silk = [a.points, b.points]
            if silk_layer == "GTO":
                text_strokes = text

        # Match each EDA label box to actual exported text strokes. EDA's
        # configured font size is larger than the strokes of capital letters.
        heights = {}
        for label in geometry["silk"]:
            bb = label["bbox"]
            x0, y0, x1, y1 = [bb[k] * 0.0254 for k in ("minX", "minY", "maxX", "maxY")]
            candidates = [s for s in text_strokes if all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in s.points)]
            if not candidates:
                raise ValueError(f"No Gerber text strokes found within {label['text']} bounds")
            name = label["text"] + f"@{x0:.2f},{y0:.2f}"
            heights[name] = max(s.bounds()[3] for s in candidates) - min(s.bounds()[1] for s in candidates)

        drill_size = min(float(size) for name in gerber.namelist() if name.endswith(".DRL")
                         for size in re.findall(r"^T\d+C([\d.]+)", gerber.read(name).decode("utf-8"), re.M))

    return {
        "board_mm": dimension, "copper_to_edge_mm": copper_clearance, "mask_web_mm": mask_web,
        "silk_to_mask_mm": silk_clearance, "silk_to_mask_nearest": nearest_silk,
        "min_drawn_text_height_mm": min(heights.values()), "text_heights_mm": heights,
        "min_drill_mm": drill_size,
    }



JS_GERBER_GEOMETRY = r"""
const bbox = async p => await eda.pcb_Primitive.getPrimitivesBBox([p]);
const parts = {};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
    const ref=c.getState_Designator(), pads={};
    for (const p of await c.getAllPins()) pads[p.getState_PadNumber()] = {
      at:[p.getState_X(),p.getState_Y()], net:p.getState_Net(), bbox:await bbox(p),
    };
    parts[ref] = {at:[c.getState_X(),c.getState_Y(),c.getState_Rotation(),c.getState_Layer()],pads};
}
const tracks=(await eda.pcb_PrimitiveLine.getAll()).map(l=>[
    l.getState_Net(),l.getState_Layer(),l.getState_LineWidth(),l.getState_StartX(),
    l.getState_StartY(),l.getState_EndX(),l.getState_EndY()
]);
const vias=(await eda.pcb_PrimitiveVia.getAll()).map(v=>[
    v.getState_Net(),v.getState_X(),v.getState_Y(),v.getState_HoleDiameter(),v.getState_Diameter()
]);
const pours=[];
for (const pour of await eda.pcb_PrimitivePour.getAll()) {
    const fill = await pour.getCopperRegion();
    pours.push({layer:pour.getState_Layer(),net:pour.getState_Net(),islands:pour.getState_PreserveSilos(),
      positiveRegions:fill?.getState_PourFills()?.filter(shape => shape.fill).length});
}
const silk=[];
for (const a of (await eda.pcb_PrimitiveAttribute.getAll(undefined, 3))
    .filter(a=>a.getState_Key()==='Designator' && a.getState_ValueVisible())) {
    silk.push({text:a.getState_Value(),bbox:await bbox(a),size:a.getState_FontSize(),stroke:a.getState_LineWidth()});
}
for (const a of (await eda.pcb_PrimitiveString.getAll()).filter(a=>a.getState_Layer()===3)) {
    silk.push({text:a.getState_Text(),bbox:await bbox(a),size:a.getState_FontSize(),stroke:a.getState_LineWidth()});
}
const outline=(await eda.pcb_PrimitivePolyline.getAll(undefined, 11)).map(p=>p.getState_Polygon().getSource());
const gerber=await eda.pcb_ManufactureData.getGerberFile('case7', false, 'mm', undefined, undefined, undefined, [
    'Pad', 'Via', 'Track', 'Text', 'Image', 'Dimension', 'BoardOutline', 'BoardCutout', 'CopperFilled',
    'SolidRegion', 'FPCStiffener', 'Line', 'PlaneZone', 'ComponentProperty', 'TearDrop',
]);
if (!gerber) throw new Error('No Gerber archive');
const array=new Uint8Array(await gerber.arrayBuffer());
let binary='';
for (let i=0;i<array.length;i+=8192) binary+=String.fromCharCode(...array.subarray(i,i+8192));
return {gerber:btoa(binary),parts,tracks,vias,silk,pours,outline};
"""

JS_EXPORT = JS_OPEN_CASE5 + "\nawait openReady(board.pcb.uuid);\n" + JS_GERBER_GEOMETRY


def audit_layout(geometry: dict) -> dict:
    endpoints = defaultdict(list)
    routes = geometry["tracks"]
    for net, layer, width, x, y, end_x, end_y in routes:
        dx, dy = end_x - x, end_y - y
        length = math.hypot(dx, dy)
        if length < 1e-6 or min(abs(dx), abs(dy)) > 1e-6 and abs(abs(dx) - abs(dy)) > 1e-5:
            raise ValueError(f"Case 7 has a non-octilinear trace on {net}")
        if net in {"VIN_12V", "DCDC_SW", "VOUT_3V3", "GND"} and width < 20:
            raise ValueError(f"Power trace is less than 20 mil on {net}")
        endpoints[net, layer, round(x, 5), round(y, 5)].append((dx / length, dy / length))
        endpoints[net, layer, round(end_x, 5), round(end_y, 5)].append((-dx / length, -dy / length))
    turns = 0
    for endpoint, vectors in endpoints.items():
        for a, b in combinations(vectors, 2):
            cosine = a[0] * b[0] + a[1] * b[1]
            if math.isclose(cosine, -math.sqrt(0.5), abs_tol=1e-5):
                turns += 1
            elif not math.isclose(cosine, -1, abs_tol=1e-5):
                raise ValueError(f"Case 7 has an unchamfered trace junction at {endpoint}")
    pours = {p["layer"]: p for p in geometry["pours"]}
    if set(pours) != {1, 2} or any(p["islands"] or p["positiveRegions"] != 1 for p in pours.values()):
        raise ValueError("Case 7 needs one connected GND region on each side with islands removed")
    return {
        "tracks": len(routes), "bends_45": turns, "vias": len(geometry["vias"]),
        "ground_vias": sum(via[0] == "GND" for via in geometry["vias"]),
        "pad_nets": sum(len(part["pads"]) for part in geometry["parts"].values()),
        "positive_gnd_regions_by_layer": {layer: p["positiveRegions"] for layer, p in pours.items()},
    }


def export_checked(project: Path, output: Path) -> dict:
    directory, _ = resolve_eprj3_dir(project)
    if output.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Gerber output must be outside the project directory")
    bridge = LcedaCliBridge()
    reports = bridge.validate_eprj3_sources(directory)
    if not reports or any(not report["ok"] or report["errors"] for report in reports):
        raise ValueError("Case 7 source-format check failed")
    session, created = bridge.open_project_session(directory)
    try:
        info = bridge.inspect_full_project(session)
        drc = info["drc"]
        if drc.sch_error_count or drc.pcb_violation_count or drc.pcb_ratline_count:
            raise ValueError(f"Case 7 EDA check failed: {drc}")
        data = bridge.invoke_js(session, JS_EXPORT, timeout_ms=120000)
    finally:
        if created:
            bridge.close_session(session, destroy=True)

    output.mkdir(parents=True, exist_ok=True)
    archive = output / "case7-gerber.zip"
    archive.write_bytes(base64.b64decode(data.pop("gerber"), validate=True))
    result = audit_gerber(archive, data)
    result.update(audit_layout(data))
    result.update({
        "format_files": len(reports), "format_errors": sum(row["errors"] for row in reports),
        "drc": asdict(drc), "schematic_nets": info["nets"],
        "bom": {c["designator"]: c["properties"].get("Supplier Part") for c in info["components"]},
    })
    # Board acceptance limits. The source uses tighter 10 mil copper DRC.
    for key, minimum in (("copper_to_edge_mm", 0.5), ("silk_to_mask_mm", 0.15),
                         ("mask_web_mm", 0.10), ("min_drawn_text_height_mm", 1.0),
                         ("min_drill_mm", 0.3)):
        if result[key] < minimum:
            raise ValueError(f"Case 7 DFM failed: {key} = {result[key]:.5f} mm, need {minimum} mm")
    (output / "geometry.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    (output / "dfm.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory for disposable Gerber and measurement files")
    args = parser.parse_args()
    result = export_checked(args.project, args.out_dir)
    print(json.dumps({key: result[key] for key in (
        "board_mm", "copper_to_edge_mm", "mask_web_mm", "silk_to_mask_mm", "min_drawn_text_height_mm",
        "min_drill_mm", "tracks", "bends_45", "vias", "ground_vias", "pad_nets", "positive_gnd_regions_by_layer",
        "format_files", "format_errors", "drc",
    )}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
