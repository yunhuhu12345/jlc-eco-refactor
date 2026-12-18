"""Bound file/project sessions. Only disposable copies enter the native ECO pipeline."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tempfile

from ..approval import fingerprint, plan_seal, _unique_fields
from ..cli_bridge import LcedaCliBridge
from ..eco_equivalence import Board
from ..eprj3_parser import ProjectSnapshot, resolve_eprj3_dir, parse_v3_log_stream
from ..llm_router import LlmRouter
from ..refactor_agent import EcoRefactorAgent, result_summary, parse_chip_swap_arg
from ..report_export import save_receipt, export_reports, write_artifact
from ..review_advice import review_summary
from ..review import load_selection, make_selection
from ..workbench import generate
from ..workbench_history import _pcb_inventory
from . import planning, procurement
from .catalog import Catalog, catalog_ids, query_board
from .parts import eligible_sources, alternatives, lookup_links, identify_model, restock, review_parts


def rail_limits(text):
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, sep, value = line.rpartition('=')
        name = name.strip()
        if not name or not sep or name in result:
            raise ValueError('供电上界应每行写一个网络，格式 NET=V，不可重复。')
        try:
            voltage = float(value.strip())
        except ValueError:
            raise ValueError(f'{name} 的上界应填写数字，单位为 V。') from None
        if not 0 < abs(voltage) < 1000:
            raise ValueError('供电上界无效，请填写确切工作电压上界。')
        result[name] = voltage
    return result


def check_board(root, live, page=None):
    pages = [page] if page is not None else list((root / 'pcb').rglob('*.epcb2'))
    if len(pages) != 1 or not list((root / 'sch').rglob('*.esch2')):
        raise ValueError('当前联动模式需要一个 PCB 文档及其原理图。多板工程可使用独立盘点。')
    positions = Board.capture(pages, []).placement
    inventory = _pcb_inventory(pages[0])
    if (not live['rows'] or len(positions) != len(live['rows'])
            or len({p['ref'] for p in live['rows']}) != len(positions)):
        raise ValueError('PCB 数量或器件数量发生变化，请保存后重新启动。')
    for part in live['rows']:
        ref = part['ref']
        pos = positions.get((pages[0], live['id'], ref))
        if not pos or (inventory.get(ref) or '') != part['sku']:
            raise ValueError(f'{ref} 与磁盘 PCB 身份或料号不一致，请保存后重新启动。')
        if (part['layer'] != pos[2] or not all(type(part.get(k)) in (int, float) and math.isfinite(part[k])
                                             for k in ('x', 'y', 'angle'))
                or not math.isclose(part['x'], pos[0], rel_tol=0, abs_tol=1e-6)
                or not math.isclose(part['y'], pos[1], rel_tol=0, abs_tol=1e-6)
                or abs(math.remainder(part['angle']-pos[3], 360)) > 1e-6):
            raise ValueError(f'{ref} 的位置、层或角度与磁盘不符，请保存后重新启动。')


PASSIVE_FIELDS = ('Supplier Part', 'JLCPCB Part Class', 'Manufacturer Part', 'Value', 'Supplier Footprint', 'Footprint', 'Tolerance', 'Temperature Coefficient', 'Voltage Rated', 'Voltage Rating', 'Voltage-Supply(Max)', 'Power(Watts)', 'Operating Temperature', 'Type')


def passive_facts(path, scan, *, docs=None):
    """Saved PCB facts for read-only screening. Never used to authorize changes."""
    if docs is None:
        docs = parse_v3_log_stream(path.read_text(encoding='utf-8-sig'))
    board, = [d for d in docs if d.doc_type == 'PCB']
    if board.doc_uuid != scan['id']:
        return []
    devices, attrs, pads, conflicts = {}, {}, {}, set()
    footprints = {}
    for doc in docs:
        if doc.doc_type == 'FOOTPRINT':
            for (kind, _), (_, value) in doc.records.items():
                if kind == 'META':
                    m = re.fullmatch(r'([a-f0-9]{32})\|0819f05c4eef4c71ace90d822a990e87',str(value.get('source')))
                    footprints[doc.doc_uuid] = m[1] if m and doc.doc_uuid not in footprints else ''
        if doc.doc_type == 'DEVICE':
            for (kind, _), (_, value) in doc.records.items():
                if kind == 'META':
                    if doc.doc_uuid in devices:
                        return []
                    devices[doc.doc_uuid] = value.get('attributes') or {}
    for (kind, uid), (_, value) in board.records.items():
        if kind == 'ATTR':
            parent, key = value['parentId'], value['key']
            fields = attrs.setdefault(parent, {})
            if key in fields and fields[key] != value.get('value'):
                conflicts.add(parent)
            fields[key] = value.get('value')
        elif kind == 'PAD_NET':
            try:
                pad_id = json.loads(uid)
            except ValueError:
                continue
            if not isinstance(pad_id, list) or len(pad_id) != 4 or pad_id[0] != 'PAD_NET':
                continue
            _, parent, pin, _ = pad_id
            pads.setdefault(parent, []).append([str(pin), str(value.get('padNet') or '').strip()])
    live = {row['ref']:row for row in scan['rows']}
    result = []
    for (kind, uid), (_, component) in board.records.items():
        if kind != 'COMPONENT':
            continue
        a = {**(component.get('attrs') or {}), **attrs.get(uid,{})}
        ref = str(a.get('Designator') or '').strip().upper()
        if not re.fullmatch(r'[RC][0-9]+',ref) or ref not in live:
            continue
        d = devices.get(a.get('Device'), {})
        specs = {k:d[k].strip() if isinstance(d.get(k),str) else '' for k in PASSIVE_FIELDS}
        code = specs['Supplier Part']
        if not code or live[ref]['sku'] != code:
            continue
        conflict = uid in conflicts or any(a.get(k) is not None and str(a[k]).strip()!=specs[k] for k in PASSIVE_FIELDS)
        result.append(dict(ref=ref, sku=code, attrs=specs, libraryFP=footprints.get(specs['Footprint'],''), conflict=conflict, pads=sorted(pads.get(uid,[]))))
    return result


class SessionError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.status = code, status


def _check_entry(path):
    if path.name.rstrip(' .').casefold() == 'models.local.json':
        raise SessionError('PRIVATE_FILE', '工程或输入路径包含私有配置。')
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise SessionError('UNSAFE_LINK', '拒绝使用链接或目录联接。')


def checked_path(path):
    path = Path(path).absolute()
    for p in (*reversed(path.parents), path):
        _check_entry(p)
    return path


def source_digest(root):
    def fail(exc):
        raise exc
    for folder, dirs, files in os.walk(checked_path(root), onerror=fail):
        for name in dirs + files:
            _check_entry(Path(folder)/name)
    return ProjectSnapshot(root).compute_tree_digest()


def owner_of(page):
    for parent in page.parents:
        if parent.name.casefold() == 'pcb':
            root = parent.parent
            if root != root.parent and len(list(root.glob('*.eprj3'))) == 1:
                return root
            break
    return None


def board_seal(uuid, rows):
    return fingerprint([uuid, sorted([r[k] for k in ('ref', 'sku', 'x', 'y', 'layer', 'angle')] for r in rows)])


def project_index(root, manifest, pcb):
    profile = json.loads(manifest.read_text(encoding='utf-8-sig')).get('profile', {})
    boards = profile.get('pcbs', {})
    board = boards.get(pcb, {}).get('board')
    same_board = [k for k, v in boards.items() if isinstance(v, dict) and v.get('board') == board]
    if pcb not in boards or boards[pcb].get('uuid') != pcb or not board or same_board != [pcb]:
        raise SessionError('BOARD_MISMATCH', '工程索引与 PCB 页 UUID 不符。')
    schemas = {key for key, sch in profile.get('schematics', {}).items()
               if sch.get('board') == board and sch.get('uuid') == key}
    sheets = {key for key, sheet in profile.get('sheets', {}).items()
              if sheet.get('schematic_uuid') in schemas and sheet.get('uuid') == key}
    pages = []
    for path in (root/'sch').rglob('*.esch2'):
        docs = parse_v3_log_stream(path.read_text(encoding='utf-8-sig'))
        pages.extend(doc for doc in docs if doc.doc_type == 'SCH_PAGE')
    matched = [p for p in pages if p.doc_uuid in sheets]
    if (not sheets or len(matched) != len(sheets) or {p.doc_uuid for p in matched} != sheets
            or not any(k == 'COMPONENT' for p in matched for k, _ in p.records)):
        raise SessionError('SCHEMATIC_MISMATCH', '缺少有效原理图或原理图与工程不匹配。')
    return profile.get('uuid') or manifest.stem


def trial(job, request):
    """Only quotes and library candidates come from the client, never the source BOM."""
    job.fresh()
    if set(request) - {'mode', 'boards', 'feeder_fee', 'quotes', 'candidates', 'shortages_only'}:
        raise SessionError('INVALID_TRIAL', '试算只接收采购参数、行情和候选快照。')
    if getattr(job, 'ambiguous', False):
        raise SessionError('AMBIGUOUS_BOARD', '板页存在冲突的器件属性。')
    facts = {p['ref']: p for p in job.passives}
    rows, missing = [], []
    for row in job.all_rows:
        if not row['bom']:
            continue
        if not procurement.SKU.fullmatch(row['sku']):
            missing.append(row['ref'])
            continue
        ref = row['ref']
        if ref in facts:
            rows.append(facts[ref])
        else:
            cls = {'基础库': procurement.BASIC, '扩展库': procurement.EXTENDED}.get(row['cls'], '')
            extra = {'Supplier Part': row['sku'], 'JLCPCB Part Class': cls}
            if row.get('model'):
                extra['Manufacturer Part'] = row['model']
            if row.get('pkg'):
                extra['Supplier Footprint'] = row['pkg']
            rows.append(dict(ref=ref, sku=row['sku'], attrs=extra))
    options = dict(request)
    quotes = options.pop('quotes', {})
    result = procurement.trial(rows, quotes, **options)
    result.update(board_sha256=job.board_sha256, unpriced_refs=missing)
    if missing:
        result.update(material_before_cny=None, material_after_cny=None, total_delta_cny=None)
    # Money is calculated in Decimal. Convert only at the HTTP boundary.
    return json.loads(json.dumps(result, default=float, allow_nan=False))


INVENTORY_FIELDS = frozenset(PASSIVE_FIELDS + (
    'Designator', 'Device', 'DeviceName', 'Add into BOM', 'Manufacturer', 'Brand', '品牌',
    '制造商', '厂商', '制造商型号', '型号', 'MPN', 'Category', '分类', '器件类别', 'Name',
    'Origin Footprint', 'Package', '封装', 'LCSC Part Name', 'Function', 'Description', '描述'))


def inventory_log(path):
    """Keep ticket history and tombstones, omit copper, models and unrelated attributes."""
    lines, polygons = [], []
    doc = None
    def select(data, keys):
        return {k: v for k, v in data.items() if k in keys}
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            head, sep, body = line.partition('||')
            if not sep:
                raise ValueError('PCB 文件格式不完整。')
            header = select(json.loads(head), ('type', 'id', 'ticket'))
            kind = header['type']
            if kind in ('DOCHEAD', 'DOCTYPE'):
                data = select(json.loads(body.strip().removesuffix('|')), ('docType','type','uuid','docUuid'))
                doc = data.get('docType') or data.get('type')
                if doc == 'PCB':
                    page_index = len(lines)
            elif kind == 'DELETE_DOC' and doc:
                doc = data = None
            elif (doc in ('DEVICE','FOOTPRINT') and kind == 'META') or (
                    doc == 'PCB' and kind in ('COMPONENT','ATTR','PAD_NET','LAYER','POLY')):
                raw = body.strip().removesuffix('|').strip()
                data = json.loads(raw) if raw else None
                if data is not None and data != '':
                    if kind == 'LAYER':
                        data = select(data, ('layerId', 'layerType', 'use'))
                    elif kind == 'POLY':
                        data = select(data, ('layerId', 'path'))
                    elif kind == 'META':
                        data = select(data, ('attributes','source','tags','title'))
                        data['attributes'] = select(data.get('attributes') or {}, INVENTORY_FIELDS)
                    elif kind == 'COMPONENT':
                        data = select(data, ('attrs','x','y','angle','layerId'))
                        data['attrs'] = select(data.get('attrs') or {}, INVENTORY_FIELDS)
                    elif kind == 'ATTR':
                        # Keep a superseding record even if its new key is irrelevant.
                        data = select(data, ('parentId','key','value')) if data.get('key') in INVENTORY_FIELDS else None
                    else:
                        data = select(data, ('padNet',))
            else:
                continue
            if kind == 'POLY':
                if data and isinstance(data.get('path'), list) and len(data['path']) > 8192:
                    data['path'] = None
                polygons.append((header, data))
            else:
                lines.append(json.dumps(header)+'||'+json.dumps(data)+'|')
    if polygons:
        docs = parse_v3_log_stream('\n'.join(lines))
        boards = [d for d in docs if d.doc_type == 'PCB']
        if len(boards) == 1:
            layers = outline_layers(boards[0])
            # A newer revision on another layer must supersede an old outline.
            ids = {h['id'] for h, d in polygons if d and d.get('layerId') in layers}
            lines[page_index+1:page_index+1] = [json.dumps(h)+'||'+json.dumps(
                d if d and d.get('layerId') in layers else None)+'|' for h, d in polygons if h['id'] in ids]
    return '\n'.join(lines)


def outline_layers(pcb):
    return {v.get('layerId') for (k, _), (_, v) in pcb.records.items()
            if k == 'LAYER' and v.get('layerType') == 'OUTLINE' and v.get('layerId') is not None} or {11}


def _arc_points(x1, y1, x2, y2, deg):
    if not (math.isfinite(deg) and 0 < abs(deg) < 360):
        return None
    dx, dy = x2 - x1, y2 - y1
    chord = math.hypot(dx, dy)
    if chord < 1e-9:
        return [(x2, y2)]
    rad = math.radians(deg)
    tan_half = math.tan(rad / 2)
    if abs(tan_half) < 1e-9:
        return None
    d = chord / 2
    h = d / tan_half
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    cx, cy = mx - dy / chord * h, my + dx / chord * h
    r = math.hypot(x1 - cx, y1 - cy)
    a0 = math.atan2(y1 - cy, x1 - cx)
    steps = max(4, min(24, math.ceil(abs(deg) / 15)))
    pts = [(cx + r * math.cos(a0 + rad * k / steps), cy + r * math.sin(a0 + rad * k / steps))
           for k in range(1, steps)]
    pts.append((x2, y2))
    return pts


def _rect_points(x, y, w, h, rot_deg, radius):
    if w <= 0 or h <= 0 or radius < 0:
        return None
    r = min(radius, w / 2, h / 2)
    pts = []
    if r <= 1e-6:
        pts = [(0.0, 0.0), (w, 0.0), (w, -h), (0.0, -h), (0.0, 0.0)]
    else:
        corners = [
            (w - r, -r, 90, 0),
            (w - r, -h + r, 0, -90),
            (r, -h + r, -90, -180),
            (r, -r, 180, 90),
        ]
        for cx, cy, start, end in corners:
            for k in range(7):
                ang = math.radians(start + (end - start) * k / 6)
                pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        pts.append(pts[0])
    rad = math.radians(rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    return [(x + px * c - py * s, y + px * s + py * c) for px, py in pts]


def geometry(pcb):
    layers = outline_layers(pcb)
    paths = [v.get('path') for (k, _), (_, v) in pcb.records.items()
             if k == 'POLY' and v.get('layerId') in layers]
    if len(paths) != 1:
        return dict(outline=None, outline_reason='MULTIPLE_OUTLINES' if paths else 'NO_OUTLINE')
    path = paths[0]
    if not isinstance(path, list) or not path:
        return dict(outline=None, outline_reason='UNSUPPORTED_PATH')
    num = lambda v: type(v) in (int, float) and math.isfinite(v)
    points = None
    if path[0] == 'R' and len(path) == 7 and all(num(v) for v in path[1:]):
        points = _rect_points(*path[1:])
    elif len(path) >= 5 and num(path[0]) and num(path[1]):
        points = [(float(path[0]), float(path[1]))]
        i = 2
        while i < len(path):
            cmd = path[i]
            if cmd == 'L':
                i += 1
                if i + 1 >= len(path) or not (num(path[i]) and num(path[i + 1])):
                    points = None
                    break
                while i + 1 < len(path) and num(path[i]) and num(path[i + 1]):
                    points.append((float(path[i]), float(path[i + 1])))
                    i += 2
            elif cmd == 'ARC' and i + 3 < len(path) and all(num(v) for v in path[i + 1:i + 4]):
                seg = _arc_points(points[-1][0], points[-1][1], float(path[i + 2]), float(path[i + 3]), float(path[i + 1]))
                if not seg:
                    points = None
                    break
                points.extend(seg)
                i += 4
            else:
                points = None
                break
    if not points or len(points) < 4:
        return dict(outline=None, outline_reason='UNSUPPORTED_PATH')
    if math.hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1]) > 0.1:
        return dict(outline=None, outline_reason='OPEN_OR_DEGENERATE')
    points[-1] = points[0]
    if abs(sum(x * b - y * a for (x, y), (a, b) in zip(points, points[1:]))) < 1e-6:
        return dict(outline=None, outline_reason='OPEN_OR_DEGENERATE')
    xy = [round(v, 4) for pt in points for v in pt]
    return dict(outline=xy, outline_reason=None)


class FileInventory:
    """Read-only .epcb2 launch. Never opens EDA or creates an ECO agent."""
    def __init__(self, path, output=None, *, decision_file=None, _bind=True):
        self.manifest = checked_path(path).resolve(strict=True)
        self.output = output
        self.decision_file = decision_file
        if self.manifest.suffix.lower() != '.epcb2' or not self.manifest.is_file():
            raise ValueError('请选择已保存的 .epcb2 板页。')
        self.digest = self.fingerprint()
        # Retain only inventory records. The web view uses the same scanner as
        # the extension. Independently derive the server's query allowlist here.
        self.inventory_log = inventory_log(self.manifest)
        docs = parse_v3_log_stream(self.inventory_log)
        pcbs = [d for d in docs if d.doc_type == 'PCB']
        if len(pcbs) != 1 or not pcbs[0].doc_uuid:
            raise ValueError('一个 .epcb2 文件需要包含一张 PCB。')
        pcb = pcbs[0]
        self.layers = sum(k == 'LAYER' and v.get('layerType') in ('TOP', 'BOTTOM', 'SIGNAL', 'PLANE')
                          and v.get('use', True) is True for (k, _), (_, v) in pcb.records.items())
        devices = {}
        for doc in docs:
            if doc.doc_type != 'DEVICE':
                continue
            for (kind, _), (_, meta) in doc.records.items():
                if kind == 'META':
                    if doc.doc_uuid in devices:
                        raise ValueError('器件库记录身份不唯一。')
                    devices[doc.doc_uuid] = meta.get('attributes') or {}
        attrs, conflicts = {}, set()
        for (kind, _), (_, item) in pcb.records.items():
            if kind != 'ATTR':
                continue
            parent, key = item['parentId'], item['key']
            fields = attrs.setdefault(parent, {})
            if key in fields and fields[key] != item.get('value'):
                if key == 'Designator':
                    raise ValueError('同一器件存在多个位号。')
                conflicts.add(parent)
            fields[key] = item.get('value')
        rows = []
        self.all_rows = []
        self.properties = {}
        self.ambiguous = False
        self.identities = {}
        self.model_rows = {}
        seen = set()
        for (kind, uid), (_, item) in pcb.records.items():
            if kind != 'COMPONENT':
                continue
            a = {**(item.get('attrs') or {}), **attrs.get(uid,{})}
            ref = str(a.get('Designator') or '').strip().upper()
            if not ref or ref in seen:
                raise ValueError('位号空缺或重复，无法可靠配对。')
            seen.add(ref)
            link = json.loads(a['DeviceName']).get('uuid') if a.get('DeviceName') else None
            d = devices.get(a.get('Device') or link, {})
            bom = a.get('Add into BOM')
            if bom is None:
                bom = d.get('Add into BOM')
            fitted = bom is True or str(bom).strip().lower() == 'yes'
            orig = str(d.get('Supplier Part') or '').strip().upper()
            code = orig if a.get('Supplier Part') is None else str(a['Supplier Part']).strip().upper()
            conflict = (uid in conflicts or (link and a.get('Device') and link != a['Device'])
                        or (re.fullmatch(r'C[1-9][0-9]{0,11}', orig) and orig != code))
            cls = a.get('JLCPCB Part Class', d.get('JLCPCB Part Class'))
            self.all_rows.append(dict(ref=ref, sku=code, bom=fitted, x=item.get('x'), y=item.get('y'),
                                      layer=item.get('layerId'), angle=item.get('angle'),
                                      cls={'Basic Part':'基础库','Extended Part':'扩展库'}.get(cls, ''),
                                      value=d.get('Value') or '', name=d.get('LCSC Part Name') or ''))
            self.properties[ref] = {**d, **{k: v for k, v in a.items() if k in PASSIVE_FIELDS}}
            if conflict:
                self.ambiguous = True
                continue
            if not fitted:
                continue
            def identity(*keys):
                return next((x[k].strip() for x in (a,d) for k in keys
                             if isinstance(x.get(k),str) and x[k].strip()), '')
            self.identities[ref] = dict(model=identity('Manufacturer Part','制造商型号','MPN','型号'),
                                        brand=identity('Manufacturer','Brand','品牌','制造商','厂商'),
                                        pkg=identity('Supplier Footprint','Origin Footprint','Package','封装'))
            self.all_rows[-1].update(self.identities[ref])
            # System-library identification is separate from the priced BOM allowlist.
            known = bool(re.fullmatch(r'C[1-9][0-9]{0,11}', code))
            info = self.identities[ref]
            if info['model'] and info['model'].lower() not in ('n/a', 'none', 'null', 'undefined'):
                self.model_rows[ref] = dict(ref=ref, sku=code if known else '', bom=True, **info)
            if known:
                rows.append(dict(ref=ref, sku=code, bom=True))
        self.scan = dict(id=pcb.doc_uuid,rows=rows, **geometry(pcb))
        self.catalog = Catalog(catalog_ids(self.manifest))
        self.passives = passive_facts(self.manifest, self.scan, docs=docs)
        self.sources = eligible_sources(self.scan, self.passives)
        self.board_sha256 = board_seal(pcb.doc_uuid, self.all_rows)
        self.owner = owner_of(self.manifest) if _bind else None
        self.owner_error = None
        try:
            self.owner_digest = source_digest(self.owner) if self.owner else None
        except SessionError as exc:
            self.owner_error = exc
        self.fresh()

    def fingerprint(self):
        h = sha256()
        with self.manifest.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024*1024), b''):
                h.update(chunk)
        return h.hexdigest()

    def fresh(self):
        checked_path(self.manifest)
        if not self.manifest.is_file() or self.fingerprint() != self.digest:
            raise SessionError('BOARD_CHANGED', '板页已变化，请重新启动。')

    def upgrade(self, request, *, bridge=None):
        if set(request) - {'pcb', 'board_sha256', 'confirmed'}:
            raise SessionError('UPGRADE_PATH_FORBIDDEN', '只能升级当前板页所属工程。', 403)
        self.fresh()
        if (request.get('pcb', self.scan['id']) != self.scan['id']
                or request.get('board_sha256', self.board_sha256) != self.board_sha256
                or board_seal(self.scan['id'], self.all_rows) != self.board_sha256):
            raise SessionError('BOARD_MISMATCH', '板页身份或器件指纹不一致。')
        if self.owner_error:
            raise self.owner_error
        if not self.owner or owner_of(self.manifest) != self.owner:
            raise SessionError('PROJECT_NOT_FOUND', '未找到板页所属的唯一 .eprj3 工程。')
        job = Job.saved(self.owner, self.output or self.owner.parent/'.jlc_backups'/'cunjin',
                        bridge=bridge, decision_file=self.decision_file, page=self.manifest)
        if job.board_sha256 != self.board_sha256 or job.page != self.manifest:
            raise SessionError('BOARD_MISMATCH', '工程与当前板页不匹配。')
        if job.digest != self.owner_digest:
            raise SessionError('PROJECT_CHANGED', '盘点后工程文件已变化。')
        return job


class Job:
    """A saved project, optionally paired with a live editor for additional freshness checks."""
    demo = False
    _source_digest = staticmethod(source_digest)
    _load_selection = staticmethod(load_selection)

    @classmethod
    def saved(cls, project, output, **options):
        return cls(options.pop('bridge', None), {'path': project}, output, **options)

    def __init__(self, bridge, session, output, *, decision_file=None, router=None, page=None):
        self.session = self.editor = session.get('sessionId')
        self.root, self.manifest = resolve_eprj3_dir(checked_path(session['path']))
        self.output = None if self.demo else checked_path(output).resolve()
        if self.output and self.output.is_relative_to(self.root):
            raise SessionError('OUTPUT_INSIDE_PROJECT', '输出须在工程外。')
        if len(list(self.root.glob('*.eprj3'))) != 1:
            raise SessionError('AMBIGUOUS_PROJECT', '请选择只含一个工程的目录。')
        self.digest = source_digest(self.root)
        pages = list((self.root/'pcb').rglob('*.epcb2'))
        if page is not None:
            target = checked_path(page).resolve(strict=True)
            if not target.is_relative_to((self.root/'pcb').resolve()) or target not in [p.resolve() for p in pages]:
                raise SessionError('BOARD_MISMATCH', '所选板页不属于当前工程。')
            self.page = target
        elif len(pages) == 1:
            self.page, = pages
        else:
            profile = json.loads(self.manifest.read_text(encoding='utf-8-sig')).get('profile', {})
            bound_uuids = {k for k, v in profile.get('pcbs', {}).items() if isinstance(v, dict) and v.get('board')}
            matched = []
            for p in pages:
                try:
                    inv = FileInventory(p, _bind=False)
                except ValueError:
                    continue
                if inv.scan['id'] in bound_uuids and inv.all_rows:
                    matched.append(p)
            if len(matched) != 1:
                raise SessionError('BOARD_MISMATCH', '当前工程包含多个 PCB，请拖入目标 .epcb2 板页后绑定。')
            self.page, = matched
        disk = FileInventory(self.page, _bind=False)
        if disk.ambiguous:
            raise SessionError('AMBIGUOUS_BOARD', '板页存在冲突的器件属性。')
        project = project_index(self.root, self.manifest, disk.scan['id'])
        self.board_sha256, self.all_rows = disk.board_sha256, disk.all_rows
        self.bridge = bridge
        self.scan = (self.read() if self.session else
                     dict(id=disk.scan['id'], name=self.page.stem, projectId=project, rows=self.all_rows))
        try:
            check_board(self.root, self.scan, page=self.page)
        except (ValueError, KeyError, TypeError) as exc:
            raise SessionError('BOARD_MISMATCH', '板页位号、料号或放置数据与工程不符。') from exc
        self.layers = disk.layers
        self.properties = disk.properties
        self.geometry = {k: disk.scan[k] for k in ('outline', 'outline_reason')}
        self.passives = disk.passives
        self.sources = eligible_sources(self.scan, self.passives)
        self.catalog = disk.catalog
        if self.session:
            self.catalog.resolve = lambda codes: lookup_links(self.bridge, self.session, codes)
        elif self.bridge:
            def _lazy_resolve(codes):
                norm = {self.root.resolve().as_posix().lower(), self.manifest.resolve().as_posix().lower()}
                for sess in self.bridge.list_sessions():
                    p = str(sess.get('path') or '').replace('\\', '/').lower()
                    if sess.get('status') == 'alive' and p in norm:
                        return lookup_links(self.bridge, str(sess['sessionId']), codes)
                return {}
            self.catalog.resolve = _lazy_resolve
        self.decision_file, self.router = decision_file, router
        self.pending = self.result = self.approval_token = None
        self.agent = None
        self.fresh()

    def read(self):
        script = Path(__file__).resolve().parents[3]/'scripts'/'studio_scan.js'
        code = script.read_text(encoding='utf8').split('if (typeof module')[0]
        return self.bridge.invoke_js(self.session, code + '\nreturn await pcbScan.live(eda);')

    def fresh(self):
        try:
            if (not self.editor or self.read() == self.scan) and self._source_digest(self.root) == self.digest:
                return
        except (OSError, ValueError):
            self.pending = self.approval_token = None
            raise SessionError('PROJECT_CHANGED', '工程已移走或无法安全读取。', 409) from None
        self.pending = self.approval_token = None
        raise SessionError('PROJECT_CHANGED', '工程或当前 PCB 已变化，请保存并重新启动。', 409)

    def duplicate(self, path):
        self.fresh()
        if not checked_path(path).resolve().is_relative_to(self.output):
            raise SessionError('OUTPUT_CHANGED', '输出目录已变化。')
        shutil.copytree(self.root, path, symlinks=True)
        if source_digest(path) != self.digest:
            raise SessionError('PROJECT_CHANGED', '复制期间工程内容变化，已停止。', 409)

    def plan(self, text='', swap='', *, use_ai=False, locked_targets=None, by='auto',
             question=None, cloud=None, progress=None, proposal_refs=None):
        if type(use_ai) is not bool or not isinstance(swap, str) or (locked_targets is not None and
                (use_ai or swap or not isinstance(locked_targets, dict) or not locked_targets)):
            raise SessionError('INVALID_PLAN_MODE', '锁料、芯片平替和 AI 授权参数冲突。')
        if use_ai and not self.decision_file and self.router is None and cloud is None:
            raise SessionError('AI_NOT_CONFIGURED', '请在启动时指定受控决策文件或配置审查路由。')
        if not isinstance(text, (dict, str)):
            raise SessionError('INVALID_LIMITS', '供电上界须为网络映射或 NET=V 文本。')
        if isinstance(text, dict):
            if any(not k.strip() or type(v) not in (int, float) or not 0 < abs(v) < 1000 for k, v in text.items()):
                raise SessionError('INVALID_LIMITS', '请提供明确的网络与电压上界。')
            limits = text
        else:
            limits = rail_limits(text)
        if swap and not re.fullmatch(r'(?:U|IC)\d+[A-Z]?:C\d+(?::vref=\d+(?:\.\d+)?(?:,vout=\d+(?:\.\d+)?)?)?',swap):
            raise ValueError('芯片目标格式为 U位号:C编号，可附加 :vref=数值,vout=数值。')
        self.pending = self.result = self.approval_token = None
        self.fresh()
        checked_path(self.output).mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix='ECO-', dir=self.output))
        before = folder/'before'
        self.duplicate(before)
        self.bridge = self.bridge or LcedaCliBridge()
        router = (cloud(folder/'audit') if cloud else self.router or LlmRouter(log_dir=folder/'audit'))
        self.agent = EcoRefactorAgent(bridge=self.bridge, router=router)
        if progress:
            self.agent.progress = progress
        if locked_targets is not None:
            plan = planning.plan_targets(before, locked_targets, rail_limits=limits, by=by, agent=self.agent)
            mode = 'locked'
        else:
            decision = checked_path(self.decision_file) if use_ai and self.decision_file and not cloud else None
            plan = self.agent.plan(before, question=question, use_offline_heuristic=not use_ai, decision_file=decision,
                                   rail_limits=limits, chip_swaps=[parse_chip_swap_arg(swap)] if swap and not cloud else [],
                                   preserve_pours=not (swap or proposal_refs), proposal_refs=proposal_refs)
            mode = 'archive' if decision else 'ai' if use_ai else 'offline'
        if plan['project_sha256'] != self.digest or plan['plan_sha256'] != plan_seal(plan):
            raise SessionError('INVALID_APPROVAL', '审批单指纹或盘点工程不符。')
        self.fresh()
        # Replanning even identical content must retire the old selection.
        plan['session_nonce'] = secrets.token_hex(16)
        plan['plan_sha256'] = seal = plan_seal(plan)
        groups, risks = plan['approval_groups'], plan['intercepted_risks']
        reviews = [a for g in groups for a in g['actions'] if a.get('review_required')]
        power = {g['power_compatibility']['regulator']: g['power_compatibility']
                 for g in groups if g.get('power_compatibility')}
        regular = [g['group_id'] for g in groups if not any(a.get('review_required') for a in g['actions'])]
        selection = make_selection(plan, groups=regular)[0] if regular else None
        approval = folder/'approval.json'
        write_artifact(approval, json.dumps(plan, ensure_ascii=False, indent=2))
        generate(approval, before, folder/'review.html')
        self.review_hash = sha256((folder/'review.html').read_bytes()).digest()
        self.approval_token = secrets.token_hex(32)
        self.pending = (folder, seal, sha256(approval.read_bytes()).digest())
        return dict(mode=mode, groups=len(groups), risks=risks, plan=seal, project_sha256=self.digest,
                    plan_sha256=seal, approval_groups=groups, intercepted_risks=risks, power_compatibility=power,
                    pending_reviews=reviews, review_summary=review_summary(plan), locked_targets=plan.get('locked_targets'), selection=selection,
                    board_bom=plan['board_bom'], sku_bundles=plan['sku_bundles'],
                    approval_token=self.approval_token)

    def diagnose(self, request, *, experiments=False):
        from .diagnostics import inspect_board
        if set(request) - {'limits'}:
            raise SessionError('READ_ONLY', '诊断只接受供电上界。')
        self.fresh()
        limits = request.get('limits', '')
        if isinstance(limits, str):
            limits = rail_limits(limits)
        if not isinstance(limits, dict) or any(type(v) not in (int, float) or not 0 < abs(v) < 1000
                                              for v in limits.values()):
            raise SessionError('INVALID_LIMITS', '供电上界无效。')
        result = inspect_board(self, limits, experiments)
        self.fresh()
        return result

    def snapshot(self):
        self.fresh()
        return self.verified_map if self.result and self.result.get('verified') else {'verified': False}

    def review_page(self):
        folder = self.pending[0]
        content = checked_path(folder/'review.html').read_bytes()
        if sha256(content).digest() != self.review_hash:
            raise SessionError('REVIEW_CHANGED', '审批页面已变化。', 409)
        return content.decode('utf8'), self.approval_token

    def review_prices(self, request):
        if not self.pending:
            raise SessionError('PLAN_EXPIRED', '方案已失效或已消费。', 409)
        if set(request) != {'confirmed'} or request.get('confirmed') is not True:
            raise SessionError('CONFIRMATION_REQUIRED', '请先确认查询变动料号的立创商城公开单价。')
        folder, _, approval_digest = self.pending
        approval = checked_path(folder/'approval.json')
        raw = approval.read_bytes()
        if sha256(raw).digest() != approval_digest:
            self.pending = self.approval_token = None
            raise SessionError('APPROVAL_CHANGED', '审批单已变化，请重新规划。', 409)
        plan = json.loads(raw.decode('utf-8'))
        codes = sorted({
            str(code).strip().upper()
            for g in plan.get('approval_groups', [])
            for a in g.get('actions', [])
            for code in (a.get('old_supplier_part'), a.get('target_lcsc_id'))
            if code and re.fullmatch(r'C[1-9][0-9]{0,11}', str(code).strip(), re.I)
        })
        if not codes:
            return dict(items=[], limited=False)
        from .catalog import CatalogLimited
        items, limited = [], False
        for code in codes:
            try:
                res = self.catalog.fetch([code])
                items.extend(res.get('items', []))
            except CatalogLimited:
                limited = True
                items.append(dict(code=code, issue='商城限流，请稍后重试'))
                break
        return dict(items=items, limited=limited)

    def _authorize(self, payload, data):
        token = payload.get('approval_token')
        if not isinstance(token, str) or not token.isascii() or not secrets.compare_digest(token, self.approval_token):
            raise SessionError('INVALID_TOKEN', '请使用当前审批令牌。', 403)
        if (data.get('project_sha256') != self.digest or payload.get('project_sha256', self.digest) != self.digest
                or payload.get('selection_sha256', data.get('selection_sha256')) != data.get('selection_sha256')):
            raise SessionError('INVALID_SELECTION', '选择单或工程指纹不符。')

    def apply(self, payload):
        if not self.pending:
            raise SessionError('PLAN_EXPIRED', '方案已失效或已消费。', 409)
        folder, seal, approval_digest = self.pending
        choice = payload['selection']
        if isinstance(choice, dict):
            choice = json.dumps(choice, ensure_ascii=False, allow_nan=False)
        data = json.loads(choice, object_pairs_hook=_unique_fields)
        if not isinstance(data, dict):
            raise SessionError('INVALID_SELECTION', '选择单必须是 JSON 对象。')
        if data.get('plan_sha256') != seal or payload.get('plan_sha256', seal) != seal:
            raise SessionError('PLAN_EXPIRED', '已更换方案，请重新审阅。', 409)
        if payload.get('confirmed') is not True:
            raise SessionError('CONFIRMATION_REQUIRED', '请明确确认写入新副本。')
        self._authorize(payload, data)
        approval = checked_path(folder/'approval.json')
        if sha256(approval.read_bytes()).digest() != approval_digest:
            self.pending = self.approval_token = None
            raise SessionError('APPROVAL_CHANGED', '审批单已变化，请重新规划。', 409)
        selected = checked_path(folder/'selection.json')
        try:
            with tempfile.TemporaryDirectory(dir=folder) as staging:
                candidate = Path(staging)/'selection.json'
                write_artifact(candidate, choice)
                decision = self._load_selection(approval, candidate)
        except ValueError as exc:
            raise SessionError('INVALID_SELECTION', str(exc)) from exc
        if not decision.groups or decision.plan['plan_sha256'] != seal:
            raise SessionError('INVALID_SELECTION', '选择单无效或未选择任何组。')
        self.fresh()
        write_artifact(selected, choice)
        after = folder/'after'
        self.pending = self.approval_token = None
        self.duplicate(after)
        self.fresh()
        if (sha256(checked_path(approval).read_bytes()).digest() != approval_digest
                or checked_path(selected).read_bytes() != choice.encode()):
            raise SessionError('APPROVAL_CHANGED', '审批单或选择单已变化，请重新规划。', 409)
        report = self.agent.apply(after, approval, selection_file=selected)
        status = result_summary(report)
        receipt = folder/'receipt.json'
        status.update(folder=str(folder), source_unchanged=False)
        try:
            save_receipt(receipt,report,'')
            export_reports(report,argparse.Namespace(html_out=folder/'report.html',bom_diff_out=folder/'bom_diff.csv'))
            if status['status']=='committed':
                generate(approval,folder/'before',folder/'verified.html',receipt,after)
                from ..pcb_map import _detail
                self.verified_map = dict(verified=True, pcb_map=report.pcb_map,
                    written_targets={a.designator: a.new_supplier_part for a in report.verified_actions},
                    contacts_html=''.join(_detail(chip) for page in report.pcb_map.get('boards', [])
                                          for chip in page['chips']))
                status['verified'] = True
        except Exception as exc:
            status['export_error'] = str(exc)
        try:
            status['source_unchanged'] = source_digest(self.root) == self.digest
        except (OSError, ValueError) as exc:
            status['source_error'] = str(exc)
        self.result = status
        return status


class DemoJob(Job):
    """Read the packaged design with the normal project parser, without an editor or output."""
    demo = True

    def __init__(self):
        project = Path(__file__).resolve().parents[3] / 'examples' / 'case9_revb_4layer_stm32_dual_bus_node'
        super().__init__(None, {'path': project}, None)

    @staticmethod
    def reject(*args, **kwargs):
        raise SessionError('DEMO_READ_ONLY', '当前为免 EDA 只读演示模式，不会改板或扣费。'
                           '真实写板请启动本机嘉立创 EDA Pro 半离线模式并运行 scripts/CunJin.cmd。', 403)

    plan = apply = duplicate = reject


@contextmanager
def library(job, request):
    if isinstance(job, DemoJob):
        job.reject()
    if not isinstance(job, Job) or job.session or not {'identify', 'source', 'restock', 'reviewPart'} & request.keys():
        yield
        return
    job.fresh()
    checked_path(job.output).mkdir(parents=True, exist_ok=True)
    job.bridge = job.bridge or LcedaCliBridge()
    with tempfile.TemporaryDirectory(dir=job.output) as tmp:
        copy = Path(tmp)/'library'
        job.duplicate(copy)
        sid, created = job.bridge.open_project_session(copy, headless=True)
        job.session = sid
        try:
            yield
        finally:
            job.session = None
            if created:
                job.bridge.close_session(sid)


def catalog_request(job, request, *, native=False, chunked=False):
    file_only = isinstance(job, FileInventory)
    paired = native or 'pcb' in request or 'project' in request or chunked
    if not file_only and paired and (request.get('pcb') != job.scan['id']
                                     or request.get('project') != job.scan['projectId']):
        raise ValueError('连接地址与当前 PCB 不匹配。')
    with library(job, request):
        if ('restock' in request or 'reviewPart' in request):
            if file_only and paired:
                raise ValueError('请重新连接当前 PCB。')
            result = review_parts(job, request) if 'reviewPart' in request else restock(job, request, PASSIVE_FIELDS)
        elif file_only and set(request) == {'identify','confirmed'}:
            result = identify_model(job, request)
            job.fresh()
        elif file_only:
            if set(request) - {'codes','confirmed','productId'}:
                raise ValueError('单板模式只支持当前文件的料号查价。')
            result=query_board(job, job.catalog, request)
            job.fresh()
        else:
            if request.get('factsOnly') is True:
                if not paired or set(request) != {'factsOnly','project','pcb'}:
                    raise ValueError('请重新连接当前 PCB。')
                job.fresh()
                result={'passives':job.passives}
                if 'sources' in vars(job):
                    result['sources']=list(job.sources)
            elif 'identify' in request:
                result=identify_model(job,request)
            elif 'source' in request:
                result=alternatives(job,request,PASSIVE_FIELDS)
            else:
                result=query_board(job,job.catalog,request)
    return result
