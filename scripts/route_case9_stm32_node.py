"""Route a placed Case 9 copy with EDA Pro's native router and optional fixed copper."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

from build_case6 import JS_PROJECT
from build_demo_projects import REPO_ROOT
from case9_stm32_design import DIFFERENTIAL_PAIRS as PAIR_ENDPOINTS
from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir


OUTER_LAYERS = (1, 2)
PLANES = ((15, "GND"), (16, "SYS_3V3"))
PAIR_RULES = {
    "USB": {"width": 6, "gap": 7, "guard": 9},
    "CAN": {"width": 9, "gap": 12, "guard": 10},
    "RS485": {"width": 9, "gap": 12, "guard": 10},
}
DIFFERENTIAL_PAIRS = tuple(
    {"name": name, "p": legs[0][0], "n": legs[1][0], **PAIR_RULES[name]}
    for name, legs in PAIR_ENDPOINTS.items()
)


def make_engine_config(pairs=DIFFERENTIAL_PAIRS, *, skip_nets=()):
    """Keep routed layers and generated positive-plane polygons separate."""
    return {
        "grid": {"pitch": 5},
        "rules": {"clearance": 10, "padClearance": 10, "edge": 20, "holeToHole": 11.811, "width": 8,
                  "via": {"d": 24, "h": 12}, "viaInPadMin": 10000, "viaPadGap": 10},
        # 4.1.128 sorts model layers by ID and requires the last one to be signal.
        # Layer 16 satisfies that worker check; every actual route class below
        # excludes it. The original 3V3 pour remains on layer 16.
        "layers": [{"id": 1, "use": "signal", "dir": "H"},
                   {"id": 2, "use": "signal", "dir": "V"},
                   {"id": 15, "use": "plane", "net": "GND"},
                   {"id": 16, "use": "signal"}],
        # The original plane boundaries were explicitly authored by the builder.
        "pours": [],
        "classes": [
            {"name": "BUCK_HOT_LOOP", "nets": ["DCDC_SW", "SW_BST"], "width": 24,
             "layers": [1], "priority": 40, "neck": 24},
            {"name": "POWER", "nets": ["VIN_12V", "VIN_*", "SYS_3V3", "AUX_1V8"], "width": 24,
             "neck": 10, "priority": 25, "layers": [1, 2]},
            {"name": "HSE", "nets": ["OSC_IN", "OSC_OUT", "HSE_*", "XTAL_*"], "width": 8,
             "layers": [1], "priority": 20, "neck": 6},
            {"name": "OUTER_ONLY", "nets": ["*"], "layers": [1, 2], "width": 8, "neck": 6},
        ],
        "extraPairs": [{k: pair[k] for k in ("name", "p", "n")} for pair in pairs],
        "pairClasses": [{"pairs": [pair["name"]], "width": pair["width"], "gap": pair["gap"],
                         "guard": pair["guard"], "layers": [1]} for pair in pairs],
        "pair": {"twist": False, "skew": 15},
        "cost": {"shortRun": 14, "turn45": 7},
        "corner": {"chamfer": 15},
        "rounds": 6,
        "skipNets": list(skip_nets),
        "keepExisting": True,
    }


JS_BOARD = JS_PROJECT + r"""
await openCanvas(board.pcb.uuid);
const stack = (await eda.pcb_Layer.getStackup()).layers
  .filter(layer => layer.kind === 'copper').map(layer => layer.layerId);
if (stack.join() !== '1,15,16,2') throw new Error('Unexpected copper stack: ' + stack);
const outline = (await eda.pcb_PrimitivePolyline.getAll()).filter(p => p.getState_Layer() === 11);
if (outline.length !== 1) throw new Error('Expected one existing native board outline');

async function copperSummary() {
  const byNet = {};
  for (const line of await eda.pcb_PrimitiveLine.getAll()) {
    const net = line.getState_Net();
    if (!net) continue;
    const layer = line.getState_Layer();
    if (layer !== 1 && layer !== 2) throw new Error('Signal route on inner copper: ' + net);
    const start = [line.getState_StartX(), line.getState_StartY()];
    const end = [line.getState_EndX(), line.getState_EndY()];
    const length = Math.hypot(end[0] - start[0], end[1] - start[1]);
    const width = line.getState_LineWidth();
    const stats = byNet[net] ??= {lengthMil: 0, segments: 0, widthsMil: [], layers: []};
    stats.lengthMil += length;
    stats.segments++;
    if (!stats.widthsMil.includes(width)) stats.widthsMil.push(width);
    if (!stats.layers.includes(layer)) stats.layers.push(layer);
  }
  const vias = (await eda.pcb_PrimitiveVia.getAll()).length;
  return {byNet, vias};
}

async function pourSummary() {
  const pours = await eda.pcb_PrimitivePour.getAll();
  const items = pours.map(p => ({
    id: p.getState_PrimitiveId(), layer: p.getState_Layer(), net: p.getState_Net(),
    name: p.getState_PourName(), islands: p.getState_PreserveSilos(),
  })).sort((a, b) => a.layer - b.layer);
  if (items.length !== 2 || items[0].layer !== 15 || items[0].net !== 'GND'
      || items[1].layer !== 16 || items[1].net !== 'SYS_3V3' || items.some(p => p.islands)) {
    throw new Error('Expected native island-free GND and SYS_3V3 pours: ' + JSON.stringify(items));
  }
  return items;
}

async function padCenters() {
  const pads = [];
  for (const part of await eda.pcb_PrimitiveComponent.getAll()) {
    const ref = part.getState_Designator();
    for (const pad of await part.getAllPins()) {
      pads.push({key: ref + '.' + pad.getState_PadNumber(), net: pad.getState_Net(),
        x: pad.getState_X(), y: pad.getState_Y()});
    }
  }
  return pads;
}
"""


JS_INSPECT = JS_BOARD + r"""
return {stack, pours: await pourSummary(), copper: await copperSummary(), pads: await padCenters()};
"""


JS_START = JS_BOARD + r"""
const {pairs, mode, options, seeds} = __CLI__.args;
const pours = await pourSummary();
const before = await copperSummary();
const pads = await padCenters();
const counts = {};
const padIndex = {};
for (const pad of pads) {
  if (pad.net) counts[pad.net] = (counts[pad.net] ?? 0) + 1;
  (padIndex[pad.key] ??= []).push(pad);
}
for (const {name, p, n} of pairs) {
  if (p === n || (counts[p] ?? 0) < 2 || (counts[n] ?? 0) < 2) {
    throw new Error('Missing connected pads for differential pair ' + name + ': ' + p + '/' + n);
  }
}
const known = await eda.pcb_Drc.getAllDifferentialPairs();
if (!known || typeof known !== 'object') throw new Error('Could not read native differential pair definitions');
for (const {name, p, n} of pairs) {
  const previous = Object.values(known).find(pair => pair?.name === name);
  if (previous && (previous.positiveNet !== p || previous.negativeNet !== n)) {
    throw new Error('Existing differential pair disagrees: ' + name);
  }
  if (!previous && await eda.pcb_Drc.createDifferentialPair(name, p, n) !== true) {
    throw new Error('Could not create native differential pair ' + name);
  }
}

function point(spec, net) {
  if (typeof spec === 'string') {
    const matches = padIndex[spec] ?? [];
    if (matches.length !== 1 || matches[0].net !== net) {
      throw new Error('Ambiguous, missing, or wrong-net seed pad: ' + spec + ' expected ' + net);
    }
    return [matches[0].x, matches[0].y];
  }
  if (!Array.isArray(spec) || spec.length !== 2 || !spec.every(Number.isFinite)) {
    throw new Error('Invalid seed coordinate: ' + JSON.stringify(spec));
  }
  return spec;
}

const segments = [];
const holes = [];
for (const {net, layer, width, points} of (seeds.routes ?? [])) {
  if (!counts[net] || ![1, 2].includes(layer) || !Number.isFinite(width) || width <= 0
      || !Array.isArray(points) || points.length < 2) {
    throw new Error('Invalid fixed route on ' + net);
  }
  const chain = points.map(spec => point(spec, net));
  let previous;
  for (let i = 1; i < chain.length; i++) {
    const a = chain[i - 1], b = chain[i];
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const great = Math.max(Math.abs(dx), Math.abs(dy));
    const small = Math.min(Math.abs(dx), Math.abs(dy));
    if (great < 5 || (small > 1e-6 && Math.abs(great - small) > 1e-6)) {
      throw new Error('Short or non-45-degree seed segment ' + JSON.stringify({net, a, b}));
    }
    if (previous) {
      const cross = previous[0] * dy - previous[1] * dx;
      const dot = previous[0] * dx + previous[1] * dy;
      if (Math.abs(Math.atan2(cross, dot)) > Math.PI / 4 + 1e-6) {
        throw new Error('Disallowed seed corner ' + JSON.stringify({net, a, b}));
      }
    }
    segments.push([net, layer, ...a, ...b, width]);
    previous = [dx, dy];
  }
}
for (const {net, at, hole = 12, diameter = 24} of (seeds.vias ?? [])) {
  if (!counts[net] || !(hole >= 12) || !(diameter >= hole + 10)
      || !Number.isFinite(hole) || !Number.isFinite(diameter)) {
    throw new Error('Invalid fixed via on ' + net);
  }
  holes.push([net, ...point(at, net), hole, diameter]);
}
for (const args of holes) {
  if (!await eda.pcb_PrimitiveVia.create(...args, 0, null, null, true)) {
    throw new Error('Failed to create fixed via on ' + args[0]);
  }
}
for (const args of segments) {
  if (!await eda.pcb_PrimitiveLine.create(...args, true)) {
    throw new Error('Failed to create fixed line on ' + args[0]);
  }
}
const job = mode === 'manual' ? null : await eda.pcb_Document.startAutoRouting(options);
if (mode !== 'manual' && !job?.jobId) throw new Error('Native router did not return a job ID');
return {job, stack, pours, before, seededSegments: segments.length, seededVias: holes.length};
"""


JS_STATUS = r"""
const {id} = __CLI__.args;
const status = await eda.pcb_Document.getAutoJobStatus(id);
if (!status) throw new Error('Native router job not found');
return status;
"""


JS_LOG = r"""
const {id} = __CLI__.args;
const log = await eda.pcb_Document.getAutoJobLog(id);
return {progress: log?.progress, logs: (log?.logs ?? []).slice(-24)};
"""


JS_CANCEL = r"""
return await eda.pcb_Document.cancelAutoJob(__CLI__.args.id);
"""


JS_FINISH = JS_BOARD + r"""
async function readPcbDrc() {
  const wasInactive = await eda.pcb_Document.getCalculatingRatlineStatus() === 'inactive';
  if (wasInactive && await eda.pcb_Document.startCalculatingRatline() !== true) {
    throw new Error('Could not start native ratline calculation');
  }
  try {
    const drc = await eda.pcb_Drc.checkDetailed();
    if (!Array.isArray(drc?.violations)) throw new Error('Could not read native DRC');
    const ratlines = [];
    let cursor;
    const seen = new Set();
    while (true) {
      const page = await eda.pcb_Document.getRatlines({cursor});
      if (!Array.isArray(page?.items) || typeof page.hasMore !== 'boolean') {
        throw new Error('Could not read native ratline details');
      }
      ratlines.push(...page.items);
      if (!page.hasMore) return {violations: drc.violations, ratlineCount: ratlines.length, ratlines};
      cursor = page.nextCursor;
      if (!cursor || seen.has(cursor)) throw new Error('Invalid native ratline cursor');
      seen.add(cursor);
    }
  } finally {
    if (wasInactive) await eda.pcb_Document.stopCalculatingRatline();
  }
}

const {pours, saveIncomplete} = __CLI__.args;
if (JSON.stringify(await pourSummary()) !== JSON.stringify(pours)) {
  throw new Error('Native router changed the authored plane identities');
}
const filled = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
if (!Array.isArray(filled) || filled.length !== 2) {
  throw new Error('Expected both authored inner copper planes to rebuild');
}
const audit = await readPcbDrc();
const copper = await copperSummary();
const saveAllowed = saveIncomplete || (audit.violations.length === 0 && audit.ratlineCount === 0);
const saved = saveAllowed && await eda.pcb_Document.save() === true;
if (saveAllowed && !saved) throw new Error('Could not save routed PCB');
return {copper, audit, saved, fillCount: filled.length};
"""


def route_session(bridge, session, *, mode="fast", seeds=None, pairs=DIFFERENTIAL_PAIRS,
                  timeout=420, save_incomplete=False):
    """Run the job in an existing disposable editor session and return raw diagnostics."""
    if mode not in {"fast", "completion", "manual"}:
        raise ValueError(f"Unknown router mode: {mode}")
    seeds = seeds or {}
    skip = seeds.get("skip_nets", [])
    if not isinstance(skip, list) or not all(isinstance(net, str) for net in skip):
        raise ValueError("skip_nets must be an array of exact network names")
    if mode == "manual" and not (seeds.get("routes") or seeds.get("vias")):
        raise ValueError("Manual routing requires explicit seed geometry")
    if mode == "fast":
        options = {"optimization": 2, "existingPrimitiveMode": "keep",
                   "engineConfig": make_engine_config(pairs, skip_nets=skip)}
    else:
        options = {"optimization": 1, "cornerStyle": 0, "existingPrimitiveMode": "keep",
                   "layers": list(OUTER_LAYERS), "ignoreNets": skip}
    def start(seed_batch):
        return bridge.invoke_js(session, JS_START, {"pairs": pairs, "mode": mode,
                                                   "options": options, "seeds": seed_batch}, timeout_ms=180000)

    if mode == "manual":
        # Keep each Windows --args-json invocation well below the command-line size limit.
        batches = []
        for key in ("vias", "routes"):
            rows = seeds.get(key, [])
            batches.extend({key: rows[index:index + 48]} for index in range(0, len(rows), 48))
        started = start(batches[0])
        for batch in batches[1:]:
            status = start(batch)
            for key in ("seededSegments", "seededVias"):
                started[key] += status[key]
    else:
        started = start(seeds)
    result = {"mode": mode, "configuration": options, **started}
    if started["job"] is not None:
        job = {"id": started["job"]["jobId"]}
        deadline = time.monotonic() + timeout
        try:
            while True:
                status = bridge.invoke_js(session, JS_STATUS, job)
                if status["state"] in {"failed", "completed", "canceled"}:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Native router timed out at {status['progress']} percent")
                time.sleep(3)
        except (Exception, KeyboardInterrupt):
            bridge.invoke_js(session, JS_CANCEL, job)
            raise
        result["status"] = status
        result["job_log"] = bridge.invoke_js(session, JS_LOG, job)
        if status["state"] != "completed":
            return result
    result["write"] = bridge.invoke_js(session, JS_FINISH, {"pours": started["pours"],
                                                           "saveIncomplete": save_incomplete}, timeout_ms=180000)
    return result


def route_case9(project, *, bridge=None, mode="fast", seeds=None, pairs=DIFFERENTIAL_PAIRS,
                timeout=420, save_incomplete=False, inspect=False):
    """Only open a work copy and keep editor session ownership explicit."""
    directory, _ = resolve_eprj3_dir(project)
    if not directory.is_relative_to((REPO_ROOT / ".jlc_backups").resolve()):
        raise ValueError("Routing needs a disposable project inside the repository's .jlc_backups")
    bridge = bridge or LcedaCliBridge()
    session, owned = bridge.open_project_session(directory)
    if not owned:
        raise RuntimeError("Close the existing project editor before routing this copy")
    try:
        if inspect:
            return bridge.invoke_js(session, JS_INSPECT, timeout_ms=120000)
        return route_session(bridge, session, mode=mode, seeds=seeds, pairs=pairs,
                             timeout=timeout, save_incomplete=save_incomplete)
    finally:
        if not bridge.close_session(session):
            raise RuntimeError("Could not close the Case 9 routing session")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--mode", choices=("fast", "completion", "manual"), default="fast")
    parser.add_argument("--seeds", type=Path, help="JSON object with routes, vias and optional skip_nets")
    parser.add_argument("--pairs", type=Path, help="JSON list of explicit differential route classes")
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument("--inspect", action="store_true", help="Read placed pad centers and copper without routing")
    parser.add_argument("--save-incomplete", action="store_true", help="Save incomplete work copies for diagnosis")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    pairs = json.loads(args.pairs.read_text(encoding="utf-8-sig")) if args.pairs else DIFFERENTIAL_PAIRS
    seeds = json.loads(args.seeds.read_text(encoding="utf-8-sig")) if args.seeds else None
    result = route_case9(args.project, mode=args.mode, seeds=seeds, pairs=pairs,
                         timeout=args.timeout, save_incomplete=args.save_incomplete, inspect=args.inspect)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if args.inspect or result.get("write", {}).get("saved") else 1


if __name__ == "__main__":
    raise SystemExit(main())
