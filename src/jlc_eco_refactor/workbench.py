"""Generate a standalone, offline selection editor from a verified frozen plan."""
from __future__ import annotations

from base64 import b64encode
from collections import defaultdict
from hashlib import sha256
from importlib.resources import files
import json
import math
from pathlib import Path

from .approval import action_key, select_groups
from .electrical_solver import JLC_EXTENDED_FEEDER_FEE_CNY
from .eprj3_parser import ProjectSnapshot, load_eprj3_project, parse_v3_log_stream
from .electrical_guard import protection_groups
from .review_advice import review_summary
from .review import _read, make_selection
from .workbench_history import history


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _layout(model):
    """Draw saved PCB geometry (top/bottom sides, rounded/arc outlines). Never synthesize footprints."""
    from .studio.session import geometry as pcb_geometry
    candidates = []
    for pcb_file in model.pcb_files:
        docs = parse_v3_log_stream(pcb_file.read_text(encoding='utf-8-sig'))
        boards = [d for d in docs if d.doc_type == 'PCB']
        if len(boards) != 1:
            continue
        if any(k == 'COMPONENT' for k, _ in boards[0].records):
            candidates.append((docs, boards[0]))
    if len(candidates) != 1:
        return None
    docs, board = candidates[0]
    geom = pcb_geometry(board)
    if not geom['outline']:
        return None
    outline_xy = geom['outline']
    footprints = {d.doc_uuid: d.records for d in docs if d.doc_type == 'FOOTPRINT'}
    rows = board.records
    attrs = defaultdict(dict)
    traces, vias, labels, parts = [], [], [], []
    layers = 0
    for (kind, _), (_, r) in rows.items():
        if kind == 'LAYER' and r.get('use', True) and r.get('layerType') in ('TOP','BOTTOM','SIGNAL','PLANE'):
            layers += 1
        elif kind == 'ATTR':
            attrs[r['parentId']][r['key']] = r.get('value')
        elif kind == 'LINE' and r.get('layerId') in (1,2):
            row = [r['layerId'], r.get('startX'), r.get('startY'), r.get('endX'), r.get('endY'), r.get('width')]
            if all(type(v) in (float, int) and math.isfinite(v) for v in row):
                traces.append(row)
        elif kind == 'VIA':
            row = [r.get('centerX'), r.get('centerY'), r.get('viaDiameter'), r.get('holeDiameter')]
            if all(type(v) in (float, int) and math.isfinite(v) for v in row):
                vias.append(row)
        elif kind == 'STRING' and r.get('layerId') == 3 and r.get('text'):
            vals = (r.get('x'), r.get('y'), r.get('angle', 0), r.get('fontSize', 40))
            if all(type(v) in (float, int) and math.isfinite(v) for v in vals):
                labels.append([vals[0], vals[1], str(r['text']), vals[2], vals[3]])
    seen = set()
    bottom_refs = []
    for (kind, uid), (_, comp) in rows.items():
        if kind != 'COMPONENT':
            continue
        ref = attrs[uid].get('Designator') or (comp.get('attrs') or {}).get('Designator')
        side = comp.get('layerId')
        if not ref or ref in seen or side not in (1, 2):
            return None
        seen.add(ref)
        if side == 2:
            bottom_refs.append(ref)
        pads = []
        fp_id = attrs[uid].get('Footprint') or (comp.get('attrs') or {}).get('Footprint')
        for (primitive, _), (_, pad) in footprints.get(fp_id, {}).items():
            if primitive != 'PAD':
                continue
            shape = pad.get('defaultPad') or {}
            if shape.get('padType') not in ('RECT','OVAL','ELLIPSE'):
                continue
            row = [pad.get('centerX'), pad.get('centerY'), shape.get('width'), shape.get('height'),
                   pad.get('padAngle', 0), shape['padType'], (pad.get('hole') or {}).get('width', 0)]
            if all(type(v) in (float, int) and math.isfinite(v) for v in row[:5] + row[6:]):
                pads.append(row)
        pos = (comp.get('x'), comp.get('y'), comp.get('angle', 0))
        if not all(type(v) in (float, int) and math.isfinite(v) for v in pos):
            return None
        parts.append([ref, pos[0], pos[1], pos[2], pads])
    # Geometry enters SVG attributes. Reject non-numeric source values before templating.
    if not all(type(v) in (float, int) and math.isfinite(v) for v in outline_xy):
        return None
    result = dict(outline=outline_xy, traces=traces, vias=vias, labels=labels, parts=parts, layers=layers)
    if bottom_refs:
        result['bottom_refs'] = sorted(bottom_refs)
    return result


def workbench_data(plan, project=None, receipt=None, after_project=None):
    select_groups(plan, preview=True)
    bom = {tuple(key): tuple(value) for key, value in plan['board_bom']}
    if len(bom) != len(plan['board_bom']):
        raise ValueError('整板 BOM 含重复记录')
    groups, acknowledgements = [], {}
    pin_checks = {}
    references = set()
    for group in plan['approval_groups']:
        actions = group['actions']
        for action in actions:
            ref = action['designator']
            if ref in references:
                raise ValueError('冻结动作存在重复位号')
            references.add(ref)
            if action['role'] == 'pin_to_pin_swap':
                proof = action['review_evidence']
                pin_checks[ref] = [dict(**p, net=action['pin_nets'].get(p['number'], '未连接')) for p in proof['pins']]
            if bom.get(action_key(action)) != (action['old_supplier_part'], action['old_part_class']):
                raise ValueError('冻结动作与整板 BOM 不匹配')
        reviews = [a['designator'] for a in actions if a.get('review_required')]
        if reviews:
            # Preserve Python number formatting inside the exact evidence hashed by load_selection.
            data, _ = make_selection(plan, [group['group_id']], reviews=reviews)
            for ref, ack in data['acknowledged_reviews'].items():
                acknowledgements[ref] = _canonical(ack)
        groups.append({k: group[k] for k in ('group_id','kind','actions','divider','power_compatibility') if k in group})
    layout = model = None
    protections = {}
    if after_project and not receipt:
        raise ValueError("实改工程需要 --receipt 回执")
    if project:
        snapshot = ProjectSnapshot(project)
        if snapshot.compute_tree_digest() != plan['project_sha256'] or snapshot.manifest_path.name != plan['project_manifest']:
            raise ValueError('STALE_PROJECT_PLAN：工程与审批单不匹配')
        model = load_eprj3_project(project)
        layout = _layout(model)
        resolved = protection_groups(model.components, plan.get('sensitive_capacitors', {}))
        protections = {key: sorted(value) for key, value in resolved.items()}
        if snapshot.compute_tree_digest() != plan['project_sha256']:
            raise ValueError('STALE_PROJECT_PLAN：生成期间工程已变化')
    retained = [row for category, rows in plan.get('protected_and_skipped', {}).items()
                if category != '已写入' and isinstance(rows, list)
                for row in rows if isinstance(row, str)]
    diff = history(plan, receipt, model, after_project, _layout) if receipt else None
    if project and snapshot.compute_tree_digest() != plan['project_sha256']:
        raise ValueError('STALE_PROJECT_PLAN：对比期间原工程发生变化')
    return dict(pin_checks=pin_checks, advice=review_summary(plan), locked='locked_targets' in plan, retained=retained, name=plan['project_name'], plan=plan['plan_sha256'], project=plan['project_sha256'],
                query=plan.get('scope_question') or '', bom=plan['board_bom'], groups=groups, acks=acknowledgements,
                sensitive=plan.get('sensitive_capacitors', {}), risks=plan.get('intercepted_risks', []),
                fee=JLC_EXTENDED_FEEDER_FEE_CNY, layout=layout, diff=diff, protections=protections)


def generate(approval_file, project, output, receipt=None, after_project=None):
    output = Path(output)
    if output.suffix.lower() != '.html' or output.resolve() == Path(approval_file).resolve():
        raise ValueError('请选择独立的 .html 输出文件')
    if project and output.resolve().is_relative_to(ProjectSnapshot(project).project_dir.resolve()):
        raise ValueError('工作台必须保存在工程目录之外')
    if after_project and output.resolve().is_relative_to(ProjectSnapshot(after_project).project_dir.resolve()):
        raise ValueError('工作台必须保存在实改工程目录之外')
    data = workbench_data(_read(approval_file), project, receipt, after_project)
    template = files(__package__).joinpath('workbench.html').read_text(encoding='utf-8')
    script = template.split('<script>', 1)[1].split('</script>', 1)[0]
    digest = b64encode(sha256(script.encode('utf-8')).digest()).decode('ascii')
    template = template.replace('@@SCRIPT_HASH@@', digest)
    payload = _canonical(data).replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    with output.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(template.replace('@@WORKBENCH@@', payload))
