"""Read-only evidence for the workbench. No approval state is imported into the editor."""
import math
from pathlib import Path

from .eco_equivalence import Board
from .eprj3_parser import ProjectSnapshot, load_eprj3_project, parse_v3_log_stream
from .refactor_agent import result_summary
from .report_export import read_receipt
from .review import make_selection


def _verified_history(plan, report):
    audit = report.llm_audit
    if any(audit.get(k) != plan[k] for k in ('plan_sha256', 'project_sha256')):
        raise ValueError('STALE_RECEIPT：回执与冻结计划或工程不匹配')
    summary = result_summary(report)
    checkpoint = report.gate_checkpoints.get('after_reopen', {})
    eq = checkpoint.get('equivalence', {})
    if (summary['status'] != 'committed' or checkpoint.get('observed') is not True
            or eq.get('verified') is not True or audit.get('selection_mode') != 'selection_file'):
        raise ValueError('UNVERIFIED_RECEIPT：需要选择单执行成功且重开等价验证通过的回执')
    if any(checkpoint.get('drc', {}).get(key) != values[1] or values[1] is None
           for key, values in summary['gates'].items()):
        raise ValueError('INVALID_RECEIPT：重开门禁缺失或与结果不一致')
    direct = [key for key, sources in audit['approval_sources'].items() if f'selection_group:{key}' in sources]
    _, selected = make_selection(plan, direct, audit['selected_skus'], audit['acknowledged_reviews'])
    recomputed = selected.audit()
    for key in ('selection_sha256', 'approved_group_ids', 'acknowledged_reviews', 'approval_sources'):
        if recomputed[key] != audit[key]:
            raise ValueError('STALE_RECEIPT：审批选择或复核记录不一致')
    expected = {a['designator']: a for g in selected.groups for a in g['actions']}
    if len(expected) != len(report.verified_actions) or set(expected) != {a.designator for a in report.verified_actions}:
        raise ValueError('STALE_RECEIPT：实改范围不一致')
    for action in report.verified_actions:
        frozen = expected[action.designator]
        for field in ('page_name', 'schematic_name', 'role', 'old_supplier_part', 'new_supplier_part', 'pin_nets'):
            if getattr(action, field) != frozen['target_lcsc_id' if field == 'new_supplier_part' else field]:
                raise ValueError('STALE_RECEIPT：实改物料不一致')
    if any(type(eq[k]) is not int or eq[k] < 0 for k in ('components', 'pad_nets')):
        raise ValueError('INVALID_RECEIPT：器件与焊盘计数无效')
    expected_pins = {(ref, pin) for ref, action in expected.items()
                     if action['role'] in ('regulator_chip_swap','pin_to_pin_swap') for pin in action['pin_nets']}
    nc = {(ref,p['number']) for ref,a in expected.items() if a['role'] == 'pin_to_pin_swap'
          for p in a['review_evidence']['pins'] if p['function']=='NC' and not a['pin_nets'].get(p['number'])}
    expected_pins.update(nc)
    contacts = eq['chip_contacts']
    if len(contacts) != len(expected_pins) or {(r['ref'], r['pin']) for r in contacts} != expected_pins:
        raise ValueError('INVALID_RECEIPT：缺失或重复的芯片接触记录')
    for row in contacts:
        unused = (row['ref'],row['pin']) in nc
        if (row['ref'] not in expected or row.get('no_connect',False) is not unused
                or bool(row['endpoint_margins_mil']) == unused or
                not all(type(x) in (float, int) and math.isfinite(x) for x in
                        [row['shift_mil'], row['overlap'], *row['endpoint_margins_mil']])):
            raise ValueError('INVALID_RECEIPT：接触记录不完整')
        if (not 0 <= row['shift_mil'] <= 10 or not .5 <= row['overlap'] <= 1
                or (not unused and min(row['endpoint_margins_mil']) < 1)):
            raise ValueError('INVALID_RECEIPT：接触数据与通过记录矛盾')
    for rotation in report.pcb_placement_checks:
        if any(type(rotation[k]['rotation']) not in (float, int) or not math.isfinite(rotation[k]['rotation'])
               for k in ('before', 'after')):
            raise ValueError('INVALID_RECEIPT：旋转字段无效')
    if any(n is not None and type(n) is not int for values in summary['gates'].values() for n in values):
        raise ValueError('INVALID_RECEIPT：门禁数据无效')
    return dict(refs=list(expected), selection=audit['selection_sha256'], gates=summary['gates'],
                count=eq['components'], nets=eq['pad_nets'], contacts=eq['chip_contacts'],
                rotations=[dict(ref=p['designator'], before=p['before']['rotation'], after=p['after']['rotation'])
                           for p in report.pcb_placement_checks if p['padRotationCompensated']])


def _align_file(board, file):
    # Board keys include the absolute path. For two single-PCB snapshots normalize
    # only that path, keeping document UUID, layers, primitive identities and nets.
    def aligned(key):
        return (file, *key[1:]) if isinstance(key, tuple) else file
    for field in ('placement', 'untouched', 'chips', 'endpoints', 'pads', 'copper'):
        values = getattr(board, field)
        setattr(board, field, {aligned(key): value for key, value in values.items()})
    board.fills = {aligned(key) for key in board.fills}


def _pcb_inventory(path):
    docs = parse_v3_log_stream(path.read_text(encoding='utf-8'))
    board, = [d for d in docs if d.doc_type == 'PCB']
    skus = {d.doc_uuid: r.get('attributes', {}).get('Supplier Part')
            for d in docs if d.doc_type == 'DEVICE'
            for (kind, _), (_, r) in d.records.items() if kind == 'META'}
    attrs = {}
    for (kind, _), (_, r) in board.records.items():
        if kind == 'ATTR':
            attrs.setdefault(r['parentId'], {})[r['key']] = r.get('value')
    return {attrs[uid]['Designator']: skus.get(attrs[uid].get('Device'))
            for kind, uid in board.records if kind == 'COMPONENT'}


def history(plan, receipt, original, after_project, layout_reader):
    report, _ = read_receipt(Path(receipt))
    result = _verified_history(plan, report)
    if not after_project:
        return result
    if original is None:
        raise ValueError('对比工程需要 --project 原工程')
    snapshot = ProjectSnapshot(after_project)
    digest = snapshot.compute_tree_digest()
    updated = load_eprj3_project(after_project)
    if (len(original.pcb_files) != 1 or len(updated.pcb_files) != 1
            or original.pcb_files[0].name != updated.pcb_files[0].name
            or snapshot.manifest_path.name != plan['project_manifest']):
        raise ValueError('需要同一工程的单 PCB 副本')
    old_skus = _pcb_inventory(original.pcb_files[0])
    new_skus = _pcb_inventory(updated.pcb_files[0])
    if {ref for ref in old_skus.keys() | new_skus.keys() if old_skus.get(ref) != new_skus.get(ref)} != set(result['refs']):
        raise ValueError('STALE_RECEIPT：PCB 料号变化范围与回执不一致')
    for action in report.verified_actions:
        if (old_skus.get(action.designator) != action.old_supplier_part or
                new_skus.get(action.designator) != action.new_supplier_part):
            raise ValueError(f'STALE_RECEIPT：{action.designator} 的 PCB 物料与回执不符')
    board_args = (report.verified_actions, plan['preserve_pours'])
    before = Board.capture(original.pcb_files, *board_args)
    after = Board.capture(updated.pcb_files, *board_args)
    _align_file(after, original.pcb_files[0])
    if before.verify(after) != report.gate_checkpoints['after_reopen']['equivalence']:
        raise ValueError('STALE_RECEIPT：副本焊盘或接触数据与回执不一致')
    new_layout = layout_reader(updated)
    if not new_layout or snapshot.compute_tree_digest() != digest:
        raise ValueError('副本几何不可用或读取期间发生变化')
    picture, = before.picture([], after)['boards']
    rotations = {p['ref']: [p['before'], p['after']] for p in result['rotations']}
    for chip in picture['chips']:
        if chip['angles'][0] != chip['angles'][1] and rotations.get(chip['ref']) != chip['angles']:
            raise ValueError('STALE_RECEIPT：芯片角度与回执不一致')
        if any(type(v) not in (float, int) or not math.isfinite(v) for pad in chip['pads']
               for row in (pad['before'], pad['after'], *pad['ends']) for v in row):
            raise ValueError('INVALID_RECEIPT：无效的几何数据')
    result.update(afterLayout=new_layout, chips=picture['chips'], afterDigest=digest)
    return result
