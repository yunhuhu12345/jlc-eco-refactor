"""Audit the routed Case 9 PCB and its native four-layer Gerber export."""

from __future__ import annotations

import argparse
import base64
from collections import defaultdict
from dataclasses import asdict
import heapq
from itertools import combinations, pairwise
import json
import math
from pathlib import Path
from zipfile import ZipFile

from build_case6 import read_case6_copper
from case9_stm32_design import BOARD_SIZE_MM, DIFFERENTIAL_PAIRS, PAGES
from check_case7_gerber import Shape, audit_gerber, read_layer, shape_gap
from check_case8_rs485 import JS_EXPORT, track_point, unbranched_paths
from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir


PAIRS = tuple(DIFFERENTIAL_PAIRS)
MIL_TO_MM = 0.0254
EPSILON = 1e-4
MIN_DFM_MM = {
    "copper_to_edge_mm": 0.50,
    "mask_web_mm": 0.10,
    "silk_to_mask_mm": 0.15,
    "min_drawn_text_height_mm": 1.0,
    "min_drill_mm": 0.30,
}
def design_config():
    return {"pairs": {name: {
        "nets": [net for net, _, _ in legs],
        "source_pads": [source.rsplit(".", 1) for _, source, _ in legs],
        "target_pads": [target.rsplit(".", 1) for _, _, target in legs],
        "max_skew_mil": 20,
        "min_gap_mil": 6,
        "antipad_exclusions_mil": [0, 0 if name == "USB" else 50],
    } for name, legs in DIFFERENTIAL_PAIRS.items()}}


def _on_segment(point, a, b):
    x, y = point
    return (
        min(a[0], b[0]) - EPSILON <= x <= max(a[0], b[0]) + EPSILON
        and min(a[1], b[1]) - EPSILON <= y <= max(a[1], b[1]) + EPSILON
        and abs((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]))
        <= EPSILON * math.dist(a, b)
    )


def _trace_graph(segments, anchors=()):
    """Split tracks at bonded pads, vias, and real same-net tee points."""
    nodes = set(anchors) | {point for _, a, b in segments for point in (a, b)}
    graph = defaultdict(dict)
    for width, a, b in segments:
        points = sorted((p for p in nodes if _on_segment(p, a, b)), key=lambda p: math.dist(a, p))
        for p, q in pairwise(points):
            if q in graph[p]:
                raise ValueError(f"Overlapping same-net trace on {p} → {q}")
            graph[p][q] = graph[q][p] = width
    return graph


def _angle_cosine(center, a, b):
    return sum((a[i] - center[i]) * (b[i] - center[i]) for i in (0, 1)) / (
        math.dist(center, a) * math.dist(center, b)
    )


def _separation(a, b):
    return shape_gap(Shape((a[1], a[2]), a[0] / 2), Shape((b[1], b[2]), b[0] / 2))


def _short_reversals(points):
    """Count nearby, opposing short bevels along one direction of travel."""
    count = 0
    for axis in (0, 1):
        previous = None
        separation = 0
        for a, b in pairwise(points):
            forward, offset = b[axis] - a[axis], b[1 - axis] - a[1 - axis]
            if abs(offset) < EPSILON:
                if previous and forward * previous[0] > 0:
                    separation += abs(forward)
                else:
                    previous = None
                continue
            if abs(forward) < EPSILON or abs(offset) > 25:
                previous = None
                continue
            if previous and separation < 50 and forward * previous[0] > 0 and offset * previous[1] < 0:
                count += 1
            previous, separation = (forward, offset), 0
    return count


def routing_audit(board, geometry, *, min_track_width_mil=6, min_track_clearance_mil=6, power_widths_mil=None):
    """Check ordinary bends separately from the copper junctions and pad/via entries."""
    if not board["traces"]:
        raise ValueError("No saved Case 9 trace segments")
    routes = defaultdict(list)
    anchors = defaultdict(set)
    for part in geometry["parts"].values():
        layer = part["at"][3]
        for pad in part["pads"].values():
            anchors[pad["net"], layer].add(track_point(pad["at"]))
    for net, x, y, *_ in board["vias"]:
        for layer in (1, 15, 16, 2):
            anchors[net, layer].add(track_point((x, y)))

    report = dict(trace_count=len(board["traces"]), vias=len(board["vias"]), standard_45=0, right_angles=0,
                  acute_angles=0, other_angles=0, short_reversals=0, branch_junctions=0,
                  pad_or_via_junctions=0, acute_junction_pairs=0)
    power_widths_mil = power_widths_mil or {}
    for net, layer, width, p, q in board["traces"]:
        a, b = track_point(p), track_point(q)
        dx, dy = (abs(x - y) for x, y in zip(a, b))
        if a == b or min(dx, dy) > EPSILON and abs(dx - dy) > 2 * EPSILON:
            raise ValueError(f"Invalid ordinary track geometry on {net}: {a} → {b}")
        minimum_width = max(min_track_width_mil, power_widths_mil.get(net, 0))
        if width + EPSILON < minimum_width:
            raise ValueError(f"Track neck-down on {net}: {width:g} mil < {minimum_width:g} mil at {a}")
        routes[net, layer].append((width, a, b))

    by_layer = defaultdict(list)
    for key, segments in routes.items():
        net, layer = key
        by_layer[layer].extend((net, segment) for segment in segments)
        graph = _trace_graph(segments, anchors[key])
        for center, adjacent in graph.items():
            if len(adjacent) < 2:
                continue
            if len(adjacent) > 2 or center in anchors[key]:
                metric = "branch_junctions" if len(adjacent) > 2 else "pad_or_via_junctions"
                report[metric] += 1
                report["acute_junction_pairs"] += sum(
                    _angle_cosine(center, a, b) > EPSILON for a, b in combinations(adjacent, 2)
                )
                continue
            cosine = _angle_cosine(center, *adjacent)
            if math.isclose(cosine, -1, abs_tol=EPSILON):
                continue
            if math.isclose(cosine, -math.sqrt(0.5), abs_tol=EPSILON):
                report["standard_45"] += 1
            elif math.isclose(cosine, 0, abs_tol=EPSILON):
                report["right_angles"] += 1
            elif cosine > 0:
                report["acute_angles"] += 1
            else:
                report["other_angles"] += 1
        # The shared path walker needs sets rather than edge widths.
        report["short_reversals"] += sum(_short_reversals(points)
                                        for points in unbranched_paths({p: set(q) for p, q in graph.items()}))

    for layer, layer_routes in by_layer.items():
        intervals = []
        for net, route in layer_routes:
            width, a, b = route
            radius = width / 2
            intervals.append((min(a[0], b[0]) - radius, max(a[0], b[0]) + radius,
                              min(a[1], b[1]) - radius, max(a[1], b[1]) + radius, net, route))
        intervals.sort()
        for i, (_, x_max, y_min, y_max, net, route) in enumerate(intervals):
            for j in range(i + 1, len(intervals)):
                x2_min, _, y2_min, y2_max, other, other_route = intervals[j]
                if x2_min > x_max + min_track_clearance_mil:
                    break
                if net == other or max(y2_min - y_max, y_min - y2_max) > min_track_clearance_mil:
                    continue
                gap = _separation(route, other_route)
                if gap + EPSILON < min_track_clearance_mil:
                    raise ValueError(f"Layer {layer}: {net}/{other} copper gap {gap:g} mil at {route[1]}")
    widths = [width for segments in routes.values() for width, _, _ in segments]
    report["min_track_width_mil"] = min(widths)
    report["checked_inter_net_track_clearance_mil"] = min_track_clearance_mil
    report["min_segment_mil"] = min(math.dist(a, b) for segments in routes.values() for _, a, b in segments)
    return report


def _backbone(segments, start, finish):
    graph = _trace_graph(segments, (start, finish))
    queue, distances, previous = [(0, start)], {start: 0}, {}
    while queue:
        dist, point = heapq.heappop(queue)
        if point == finish:
            break
        if dist > distances[point]:
            continue
        for neighbor in graph.get(point, {}):
            new_dist = dist + math.dist(point, neighbor)
            if new_dist < distances.get(neighbor, math.inf):
                distances[neighbor], previous[neighbor] = new_dist, point
                heapq.heappush(queue, (new_dist, neighbor))
    if finish not in previous:
        raise ValueError(f"No Top routing from physical pad {start} to {finish}")
    points = [finish]
    while points[-1] != start:
        points.append(previous[points[-1]])
    return [(graph[a][b], a, b) for a, b in pairwise(reversed(points))]


def _parallel_spacings(leg_a, leg_b):
    for _, a, b in leg_a:
        length = math.dist(a, b)
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        for _, c, d in leg_b:
            vc = ((c[0] - a[0]) * ux + (c[1] - a[1]) * uy, (c[0] - a[0]) * uy - (c[1] - a[1]) * ux)
            vd = ((d[0] - a[0]) * ux + (d[1] - a[1]) * uy, (d[0] - a[0]) * uy - (d[1] - a[1]) * ux)
            overlap = min(length, max(vc[0], vd[0])) - max(0, min(vc[0], vd[0]))
            if overlap > 1e-4 and abs(vc[1] - vd[1]) < EPSILON:
                yield abs(vc[1])


def differential_audit(board, geometry, name, settings):
    """Measure physically identified Top-layer backbones without fixed route orientation."""
    nets = settings["nets"]
    if not len(nets) == len(set(nets)) == len(settings["source_pads"]) == len(settings["target_pads"]) == 2:
        raise ValueError(f"{name}: pair needs two unique nets and two endpoint pairs")
    legs = []
    for net, source, target in zip(nets, settings["source_pads"], settings["target_pads"]):
        endpoints = [geometry["parts"][ref]["pads"][str(pin)] for ref, pin in (source, target)]
        if any(pad["net"] != net for pad in endpoints):
            raise ValueError(f"{name}: endpoint physical pin net different from {net}")
        ms = [(width, track_point(a), track_point(b)) for n, l, width, a, b in board["traces"] if n == net and l == 1]
        legs.append(_backbone(ms, *(track_point(pad["at"]) for pad in endpoints)))

    lengths = [sum(math.dist(a, b) for _, a, b in leg) for leg in legs]
    skew = abs(lengths[0] - lengths[1])
    gap = min(_separation(a, b) for a in legs[0] for b in legs[1])
    pitches = list(_parallel_spacings(*legs))
    if skew > settings["max_skew_mil"] + EPSILON or gap + EPSILON < settings["min_gap_mil"] or not pitches:
        raise ValueError(f"{name}: skew {skew:.4f} mil, min gap {gap:.4f} mil, parallel runs {len(pitches)}")
    return dict(layer=1, reference="Inner1 GND", lengths_mil=lengths, mismatch_mil=skew, min_edge_gap_mil=gap,
                parallel_center_spacing_mil=[min(pitches), max(pitches)],
                widths_mil=[sorted({w for w, _, _ in leg}) for leg in legs], tracks=legs,
                antipad_exclusions_mil=settings.get("antipad_exclusions_mil", [0, 0]))


def audit_reference_corridor(source, name, pair, *, step_mil=2):
    """Verify the emitted G1 region under both route centres and both trace edges."""
    _, _, polygon = read_layer(source, conservative_region_bounds=False)
    if source.count("G36*") != 1 or "%LPC*%" in source or not polygon or polygon[0] != polygon[-1]:
        raise ValueError("Case 9 expects one closed, positive G1 region without exporter-level clear polarity")
    bins = defaultdict(list)
    bin_height = 0.254
    for (ax, ay), (bx, by) in pairwise(polygon):
        if ay != by:
            for index in range(math.floor(min(ay, by) / bin_height), math.floor(max(ay, by) / bin_height) + 1):
                bins[index].append((ax, ay, bx, by))

    def inside(x, y):
        return sum((ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay)
                   for ax, ay, bx, by in bins[math.floor(y / bin_height)]) % 2 == 1

    start_exclusion, end_exclusion = pair["antipad_exclusions_mil"]
    if not (0 <= start_exclusion <= 50 and 0 <= end_exclusion <= 50):
        raise ValueError(f"{name}: terminal antipad exemption must be between 0 and 50 mil")
    samples = []
    for length, tracks in zip(pair["lengths_mil"], pair["tracks"]):
        covered = total = 0
        for width, a, b in tracks:
            segment = math.dist(a, b)
            first = max(0, start_exclusion - total)
            last = min(segment, length - end_exclusion - total)
            total += segment
            if last <= first:
                continue
            dx, dy = (b[0] - a[0]) / segment, (b[1] - a[1]) / segment
            count = max(1, math.ceil((last - first) / step_mil))
            for i in range(count):
                offset = first + (last - first) * (i + 0.5) / count
                for lateral in (-width / 2, 0, width / 2):
                    x = (a[0] + offset * dx - lateral * dy) * MIL_TO_MM
                    y = (a[1] + offset * dy + lateral * dx) * MIL_TO_MM
                    if not inside(x, y):
                        raise ValueError(f"{name}: missing G1 reference at ({x:.5f}, {y:.5f}) mm")
                    covered += 1
        if not covered:
            raise ValueError(f"{name}: no reference samples")
        samples.append(covered)
    return dict(samples_per_leg=samples, step_mil=step_mil,
                terminal_antipad_exclusions_mil=[start_exclusion, end_exclusion])


def four_layer_materials(stackup):
    """Check the physically ordered JLC04161H-3313 stack in the reopened board."""
    expected = [(1, 0.035, None), (361, 0.0994, "3313"), (15, 0.0152, None),
                (362, 1.265, "FR4"), (16, 0.0152, None), (363, 0.0994, "3313"),
                (2, 0.035, None)]
    if stackup["unit"] != "mil":
        raise ValueError("Unexpected EDA physical stack unit")
    actual = [(entry["layerId"], entry["thickness"] * MIL_TO_MM, entry["material"])
              for entry in stackup["layers"] if entry["kind"] in {"copper", "dielectric"}]
    if len(actual) != len(expected) or any(
            a[0] != b[0] or abs(a[1] - b[1]) > 1e-5 or a[2] != b[2]
            for a, b in zip(actual, expected)):
        raise ValueError(f"Physical stack differs from JLC04161H-3313: {actual}")
    return [{"layer_id": layer, "thickness_mm": round(thickness, 5), "material": material}
            for layer, thickness, material in actual]


def checked_export(project, output, config, *, bridge=None):
    directory, _ = resolve_eprj3_dir(project)
    backups = Path(__file__).resolve().parents[1] / ".jlc_backups"
    if output.resolve().is_relative_to(directory.resolve()) or not output.resolve().is_relative_to(backups.resolve()):
        raise ValueError("Use a D-drive .jlc_backups output directory outside the source project")
    if set(config["pairs"]) != set(PAIRS):
        raise ValueError("Configure the USB, CAN and RS485 differential pairs")
    bridge = bridge or LcedaCliBridge()
    formats = bridge.validate_eprj3_sources(directory)
    if not formats or any(not item["ok"] or item["errors"] for item in formats):
        raise ValueError("Case 9 source format validation failed")
    sid, created = bridge.open_project_session(directory)
    try:
        info = bridge.inspect_full_project(sid)
        drc = info["drc"]
        if drc.sch_error_count or drc.pcb_violation_count or drc.pcb_ratline_count:
            raise ValueError(f"Case 9 failed ERC, PCB DRC or connectivity: {drc}")
        export_script = JS_EXPORT.replace("'case7',", "'case9',").replace(
            "return {gerber:", "const stackup=await eda.pcb_Layer.getStackup();\n"
            "const stack=stackup.layers.filter(layer=>layer.kind==='copper').map(layer=>layer.layerId);\n"
            "return {stack,stackup,gerber:",
        )
        geometry = bridge.invoke_js(sid, export_script, timeout_ms=180000)
    finally:
        if created:
            bridge.close_session(sid)

    if geometry["stack"] != [1, 15, 16, 2]:
        raise ValueError(f"Case 9 must use the native four-layer stack: {geometry['stack']}")
    materials = four_layer_materials(geometry["stackup"])
    pages = {component["pageName"] for component in info["components"]}
    if pages != set(PAGES) or not 64 <= len(geometry["parts"]) <= 75:
        raise ValueError(f"Case 9 schematic/PCB coverage changed: {sorted(pages)}, {len(geometry['parts'])} components")
    raw = read_case6_copper(directory)
    routing_options = {key: config[key] for key in ("min_track_width_mil", "min_track_clearance_mil",
                                                     "power_widths_mil") if key in config}
    routes = routing_audit(raw, geometry, **routing_options)
    if any(routes[k] for k in ("right_angles", "acute_angles", "other_angles",
                               "short_reversals", "acute_junction_pairs")):
        raise ValueError(f"Case 9 geometry gate failed: {routes}")
    pairs = {name: differential_audit(raw, geometry, name, settings) for name, settings in config["pairs"].items()}

    allowed_planes = {(15, "GND")} | {(16, net) for net in config.get("power_plane_nets", ["SYS_3V3"])}
    copper = {(p["layer"], p["net"]) for p in geometry["pours"]}
    if copper != allowed_planes or len(copper) != len(geometry["pours"]) or any(
            p["islands"] or p["positiveRegions"] != 1 for p in geometry["pours"]):
        raise ValueError(f"Unexpected or split native inner pours: {geometry['pours']}")

    output.mkdir(parents=True, exist_ok=True)
    archive = output / "case9-gerber.zip"
    archive.write_bytes(base64.b64decode(geometry.pop("gerber"), validate=True))
    with ZipFile(archive) as gerber:
        ground_file, = [name for name in gerber.namelist() if name.endswith(".G1")]
        ground = gerber.read(ground_file).decode("utf-8")
        for name, pair in pairs.items():
            pair["reference_coverage"] = audit_reference_corridor(ground, name, pair)
    result = audit_gerber(archive, geometry, copper_layers=("GTL", "G1", "G2", "GBL"),
                          support_mask_regions=True)
    if any(abs(a - b) > 0.1 for a, b in zip(result["board_mm"], BOARD_SIZE_MM)):
        raise ValueError(f"Case 9 Gerber board size mismatch: {result['board_mm']}")
    for metric, lower in MIN_DFM_MM.items():
        if result[metric] < lower:
            raise ValueError(f"Case 9 DFM failed: {metric} = {result[metric]:.5f} mm, need {lower:.2f} mm")
    result.update(dict(routing=routes, pairs=pairs, pours=geometry["pours"], format_files=len(formats),
                       format_errors=0, stack=geometry["stack"], materials=materials, drc=asdict(drc),
                       schematic_nets=info["nets"],
                       placements=raw["placements"], pad_nets=raw["pad_nets"], pages=sorted(pages),
                       bom={c["designator"]: c["properties"].get("Supplier Part") for c in info["components"]}))
    for name, data in (("geometry", geometry), ("dfm", result)):
        (output / f"{name}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--config", type=Path, help="Override the Case 9 pair net and physical pad configuration")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else design_config()
    result = checked_export(args.project, args.out_dir, config)
    quiet = {"bom", "pad_nets", "placements", "schematic_nets", "text_heights_mm", "drc"}
    summary = {k: v for k, v in result.items() if k not in quiet}
    summary["drc"] = {k: v for k, v in result["drc"].items() if k.endswith("_count")}
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
