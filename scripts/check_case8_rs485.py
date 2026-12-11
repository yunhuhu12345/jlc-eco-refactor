"""Audit saved Case 8 geometry and export the four-layer manufacturing data."""

from __future__ import annotations

import argparse
import base64
from collections import defaultdict, deque
from dataclasses import asdict
from itertools import combinations, pairwise
import json
import math
from pathlib import Path
from zipfile import ZipFile

from build_case6 import JS_PROJECT, read_case6_copper
from check_case7_gerber import JS_GERBER_GEOMETRY, audit_gerber, read_layer
from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir

EPSILON = 1e-5
POWER_NETS = {"VIN_12V", "DCDC_SW", "SYS_3V3", "AUX_1V8", "GND"}
PAIRS = (
    ("RS485_A", "U3", "6", "J2", "1"),
    ("RS485_B", "U3", "7", "J2", "2"),
)

JS_EXPORT = JS_PROJECT + r"""
for (const page of board.schematic.page) await openSchematicPage(page);
await openCanvas(board.pcb.uuid);
""" + JS_GERBER_GEOMETRY


def track_point(p):
    return tuple(round(v, 4) for v in p)


def routing_audit(board: dict) -> dict:
    """Check angles in saved copper, tracking independent net/layer graphs."""
    graphs = defaultdict(lambda: defaultdict(set))
    shortest = math.inf
    for net, layer, width, p, q in board["traces"]:
        a, b = track_point(p), track_point(q)
        dx, dy = (abs(x - y) for x, y in zip(a, b))
        distance = math.dist(a, b)
        shortest = min(shortest, distance)
        if distance < EPSILON or min(dx, dy) > EPSILON and not math.isclose(dx, dy, abs_tol=0.0002):
            raise ValueError(f"Non-octilinear saved trace on {net}: {a} → {b}")
        if net in POWER_NETS and width < 20:
            raise ValueError(f"Power trace below 20 mil on {net}: {width}")
        graphs[net, layer][a].add(b)
        graphs[net, layer][b].add(a)

    turns = right = acute = other = jitter = 0
    for graph in graphs.values():
        for center, adjacent in graph.items():
            length = {pt: math.dist(pt, center) for pt in adjacent}
            for a, b in combinations(adjacent, 2):
                cosine = sum((a[i] - center[i]) * (b[i] - center[i]) for i in (0, 1)) / (length[a] * length[b])
                if math.isclose(cosine, -math.sqrt(0.5), abs_tol=EPSILON):
                    turns += 1
                elif math.isclose(cosine, -1.0, abs_tol=EPSILON):
                    continue
                elif math.isclose(cosine, 0, abs_tol=EPSILON):
                    right += 1
                elif cosine > 0:
                    acute += 1
                else:
                    other += 1
        for chain in unbranched_paths(graph):
            jitter += count_short_reversals(chain)

    return {
        "trace_count": len(board["traces"]), "vias": len(board["vias"]),
        "min_segment_mil": shortest, "standard_45": turns, "right_angles": right,
        "acute_angles": acute, "other_angles": other, "short_reversals": jitter,
    }


def unbranched_paths(graph):
    visited = set()
    # Visit branches first and then any remaining closed loops.
    for start in sorted(graph, key=lambda p: len(graph[p]) == 2):
        for first in graph[start]:
            edge = frozenset((start, first))
            if edge in visited:
                continue
            path = [start, first]
            visited.add(edge)
            while len(graph[path[-1]]) == 2:
                child, = graph[path[-1]] - {path[-2]}
                edge = frozenset((path[-1], child))
                if edge in visited:
                    break
                path.append(child)
                visited.add(edge)
            yield path


def count_short_reversals(points):
    """Find two short opposing diagonal offsets separated only by axial travel."""
    count = 0
    for axis in (0, 1):
        previous = None
        for a, b in pairwise(points):
            forward = b[axis] - a[axis]
            offset = b[1 - axis] - a[1 - axis]
            if abs(offset) < EPSILON:
                if previous and forward * previous[0] <= 0:
                    previous = None
                continue
            if abs(forward) < EPSILON or abs(offset) > 30:
                previous = None
                continue
            if previous and forward * previous[0] > 0 and math.isclose(offset, -previous[1], abs_tol=0.1):
                count += 1
            previous = (forward, offset)
    return count


def path_between(edges, start, finish):
    graph = defaultdict(set)
    for p, q in edges:
        a, b = track_point(p), track_point(q)
        graph[a].add(b)
        graph[b].add(a)
    start, finish = track_point(start), track_point(finish)
    queue, reached = deque([start]), {start: None}
    while queue and finish not in reached:
        p = queue.popleft()
        for q in graph[p] - reached.keys():
            reached[q] = p
            queue.append(q)
    if finish not in reached:
        raise ValueError("No direct routed backbone between RS-485 physical pads")
    result = [finish]
    while reached[result[-1]] is not None:
        result.append(reached[result[-1]])
    return list(reversed(result))


def differential_audit(board, geometry):
    paths = []
    for net, source, pad, target, terminal in PAIRS:
        tracks = [(a, b) for n, layer, _, a, b in board["traces"] if n == net and layer == 1]
        p = geometry["parts"][source]["pads"][pad]["at"]
        q = geometry["parts"][target]["pads"][terminal]["at"]
        paths.append(path_between(tracks, p, q))
    a, b = paths
    pitch = [round(q[1] - p[1], 4) for p, q in zip(a, b)]
    if len(a) != len(b) or len(a) != 4 or pitch != [50, 50, 100, 100]:
        raise ValueError(f"RS-485 pair spacing or routing topology changed: {paths}")
    if any(abs(p[0] - q[0]) > EPSILON for p, q in zip(a, b)):
        raise ValueError(f"RS-485 breakout x-coordinates differ: {paths}")
    center = [(p[1] + q[1]) / 2 for p, q in zip(a, b)]
    if max(center) - min(center) > EPSILON:
        raise ValueError(f"RS-485 routes are not mirrored: {paths}")
    lengths = [sum(math.dist(p, q) for p, q in pairwise(path)) for path in paths]
    return {"layer": 1, "reference": "Inner1 GND", "lengths_mil": lengths,
            "mismatch_mil": abs(lengths[0] - lengths[1]), "center_spacing_mil": pitch,
            "paths": paths}


def audit_reference_corridor(source: str, pair: dict) -> dict:
    """Sample the two track widths on the actual Inner1 positive copper Gerber."""
    _, _, ring = read_layer(source, conservative_region_bounds=False)
    if source.count("G36*") != 1 or not ring or ring[0] != ring[-1]:
        raise ValueError("Case 8 expects a single closed Inner1 ground region")

    def inside(x, y):
        return sum((a[1] > y) != (b[1] > y)
                   and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                   for a, b in pairwise(ring)) % 2 == 1

    # The final 50 mil contains the intentional plated connector antipads.
    # Everywhere upstream check trace centre and both edges every 5 mil.
    samples = 0
    for path in pair["paths"]:
        end = path[-1][0] - 50
        for (x0, y0), (x1, y1) in pairwise(path):
            for x in range(math.floor(x0) + 1, math.floor(min(x1, end)) + 1, 5):
                y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
                for offset in (-4, 0, 4):
                    if not inside(x * 0.0254, (y + offset) * 0.0254):
                        raise ValueError(f"Missing Inner1 GND under RS-485 at ({x}, {y + offset:g}) mil")
                    samples += 1
    if not samples:
        raise ValueError("No RS-485 reference samples were checked")
    return {"samples_in_ground": samples, "step_mil": 5, "connector_antipad_exclusion_mil": 50}


def checked_export(project: Path, output: Path) -> dict:
    directory, _ = resolve_eprj3_dir(project)
    if output.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Gerber output must stay outside the source project")
    bridge = LcedaCliBridge()
    fmt = bridge.validate_eprj3_sources(directory)
    if not fmt or any(not report["ok"] or report["errors"] for report in fmt):
        raise ValueError("Case 8 format check failed")
    sid, created = bridge.open_project_session(directory)
    try:
        live = bridge.inspect_full_project(sid)
        drc = live["drc"]
        if drc.sch_error_count or drc.pcb_violation_count or drc.pcb_ratline_count:
            raise ValueError(f"Case 8 failed ERC, PCB DRC or connectivity: {drc}")
        geometry = bridge.invoke_js(sid, JS_EXPORT, timeout_ms=120000)
    finally:
        if created:
            bridge.close_session(sid)

    raw = read_case6_copper(directory)
    routing = routing_audit(raw)
    if any(routing[k] for k in ("right_angles", "acute_angles", "other_angles", "short_reversals")):
        raise ValueError(f"Case 8 geometry regression: {routing}")
    pair = differential_audit(raw, geometry)
    copper = {(p["layer"], p["net"]) for p in geometry["pours"]}
    if copper != {(15, "GND"), (16, "SYS_3V3")} or any(
        p["islands"] or p["positiveRegions"] != 1 for p in geometry["pours"]
    ):
        raise ValueError(f"Unexpected inner-plane continuity: {geometry['pours']}")

    output.mkdir(parents=True, exist_ok=True)
    archive = output / "case8-gerber.zip"
    archive.write_bytes(base64.b64decode(geometry.pop("gerber"), validate=True))
    with ZipFile(archive) as gerber:
        inner = sorted({Path(name).suffix[1:] for name in gerber.namelist() if "inner" in name.casefold()
                        and "layer" in name.casefold()})
        print("Gerber inner-layer suffixes", inner)
        if inner != ["G1", "G2"]:
            raise ValueError("Both inner copper Gerbers must be present")
        ground_file, = [name for name in gerber.namelist() if name.endswith(".G1")]
        pair["reference_coverage"] = audit_reference_corridor(gerber.read(ground_file).decode("utf-8"), pair)
    (output / "geometry.json").write_text(json.dumps(geometry, indent=2, ensure_ascii=False), encoding="utf-8")
    result = audit_gerber(archive, geometry, copper_layers=("GTL", *inner, "GBL"))
    (output / "dfm_measurements.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    for key, minimum in (("copper_to_edge_mm", 0.5), ("silk_to_mask_mm", 0.15),
                         ("mask_web_mm", 0.10), ("min_drawn_text_height_mm", 1.0),
                         ("min_drill_mm", 0.3)):
        if result[key] < minimum:
            raise ValueError(f"Case 8 Gerber DFM: {key}={result[key]:.5f} mm, need {minimum} mm")
    result.update({
        "routing": routing, "rs485": pair, "pours": geometry["pours"], "format_files": len(fmt),
        "format_errors": 0, "drc": asdict(drc), "inner_gerber_extensions": inner,
        "schematic_nets": live["nets"],
        "bom": {c["designator"]: c["properties"].get("Supplier Part") for c in live["components"]},
    })
    (output / "dfm.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("project", type=Path)
    args.add_argument("--out-dir", required=True, type=Path)
    options = args.parse_args()
    result = checked_export(options.project, options.out_dir)
    print(json.dumps({key: val for key, val in result.items()
                      if key not in {"schematic_nets", "bom", "text_heights_mm"}}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
