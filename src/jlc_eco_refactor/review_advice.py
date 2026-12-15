"""Read-only recommendations derived from the frozen actions and complete board BOM."""
from collections import defaultdict

from .approval import estimated_diff

KEEP = {
    'feedback_feedforward': '前馈电容影响环路补偿，替换可能引起振荡，省下的费用不值得冒险。',
    'crystal_load': '负载电容影响晶振起振和频率精度，优先保留原件以免时钟不稳。',
    'startup_reset_rc': '电容偏差会改变上电和复位时序，优先保留原件以免启动异常。',
}
BULK = 'regulator_output_bulk'


def _change(a, specs):
    changes = []
    if specs.get('package'):
        changes.append('同封装 ' + specs['package'])
    elif '同封装' in a.get('reason', ''):
        changes.append('同封装')
    for label, old, new in [('介质', specs.get('old'), specs.get('new')),
                            ('标称容量', a.get('old_value'), a.get('target_value')),
                            ('耐压', a.get('old_voltage'), a.get('target_voltage'))]:
        if old and new:
            changes.append(label + (' ' + old if old == new else f' {old} → {new}'))
    return '，'.join(changes)


def review_summary(plan):
    bom = {tuple(key): tuple(value) for key, value in plan['board_bom']}
    ordinary, pending = [], defaultdict(list)
    for g in plan['approval_groups']:
        if (g.get('power_compatibility') or {}).get('status') == 'BLOCK':
            continue
        reviews = [a for a in g['actions'] if a.get('review_required')]
        if not reviews:
            ordinary.extend(g['actions'])
        for a in reviews:
            pending[(a['old_supplier_part'], a.get('sensitive_role'))].append(a)
    base = estimated_diff(bom, ordinary)
    fee = base['estimated_saved_feeder_fee_cny']
    groups = []
    for (sku, role), actions in pending.items():
        refs = [a['designator'] for a in actions]
        if actions[0]['role'] == 'pin_to_pin_swap':
            digital = role == 'programmable_adc_ic'
            label = '条件可换 · ' + ('须确认寄存器与固件驱动兼容' if digital else '硬件直替候选')
            scope = '静态库数据与拓扑核验通过，具备 Pin-to-Pin 候选资格。投产前仍需按手册与实物条件复核。'
            if digital:
                scope += '硬件条件满足后仍需确认寄存器与固件驱动兼容。'
            changes = {}
            for a in actions:
                proof = a['review_evidence']
                limits = '、'.join(f"{v['net']} 上界 {v['upper']:g} V（允许 {v['minimum']:g}–{v['maximum']:g} V）"
                                  for v in proof['supplies'])
                changes[a['designator']] = (f"{a['old_value']} → {a['target_value']} · {proof['package']} · "
                                             f"{len(proof['pins'])} 脚逐一匹配 · {limits}")
            groups.append(dict(sku=sku, refs=refs, role=role, label=label, extra_cny=0, changes=changes,
                               reason=scope + actions[0]['review_evidence']['review_conditions']))
            continue
        bulk = role == BULK
        # Only credit an independently selectable set, never a per-component fee.
        extra = estimated_diff(bom, ordinary + actions)['estimated_saved_feeder_fee_cny'] - fee if bulk else 0
        reason = KEEP.get(role, '先核对该位置的使用条件，再决定是否替换。')
        if bulk:
            reason = '请逐颗确认工作偏压下的有效容值、纹波、等效串联电阻和稳压器稳定性。'
        specs = plan.get('review_specs', {})
        changes = {a['designator']: _change(a, specs.get(a['designator'], {})) for a in actions}
        label = '条件可换' if bulk else '建议保留'
        if extra > 0:
            label += f' · 全选多省 ¥{extra:g}'
        elif bulk:
            label += ' · 全选无额外节省' if extra == 0 else f' · 全选增加 ¥{-extra:g}'
        groups.append(dict(sku=sku, refs=refs, role=role, label=label, reason=reason,
                           extra_cny=extra, changes=changes))
    missing, protected, unverified = [], [], []
    for risk in plan.get('intercepted_risks', []):
        if risk['code'] == 'SUPPLY_BOUND_MISSING':
            target = missing
        elif risk['code'] in ('DESIGNATOR_UNVERIFIED', 'SOURCE_SYMBOL_UNVERIFIED', 'SCHEMATIC_NET_BOUNDARY'):
            target = unverified
        else:
            target = protected
        target.append(risk['designator'])
    return dict(defaults=dict(refs=[a['designator'] for a in ordinary], components=len(ordinary),
                              skus=sorted({a['old_supplier_part'] for a in ordinary
                                           if a['old_part_class']=='Extended Part' and a['old_supplier_part']}),
                              eliminated=base['eliminated_skus'], fee_cny=fee),
                groups=groups, unverified=list(dict.fromkeys(unverified)),
                missing=list(dict.fromkeys(missing)), protected=list(dict.fromkeys(protected)))
