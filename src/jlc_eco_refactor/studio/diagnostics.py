"""Read-only physical experiments derived from saved component attributes and pad nets."""
from types import SimpleNamespace

from .. import electrical_guard as guard, electrical_solver as solver, power_compatibility as power
from ..eprj3_parser import ComponentNode, saved_pad_nets
from ..llm_router import infer_net_voltage_from_name
from ..refactor_agent import identify_sensitive_capacitors
from .planning import check_lock


def components(job):
    parts = {}
    for row in job.all_rows:
        ref = row['ref']
        a = job.properties[ref]
        part = ComponentNode('', ref, '', '', value=a.get('Value') or '', supplier_part=row['sku'],
                             tolerance=a.get('Tolerance') or '', footprint=a.get('Supplier Footprint') or '',
                             raw_properties=a, manufacturer_part=a.get('Manufacturer Part') or '')
        spec = solver.CHIP_KNOWLEDGE.get(part.supplier_part)
        if spec:
            part.pin_names = {str(i): name for i, name in enumerate(spec.pin_functions, 1)}
        parts[ref] = part
    for (_, board, ref, pin), nets in saved_pad_nets([job.page], parts).items():
        if board == job.scan['id'] and len(set(nets)) == 1 and nets[0]:
            parts[ref].pin_nets[pin] = nets[0]
    return list(parts.values())


def inspect_board(job, limits, experiments):
    parts = components(job)
    sensitive = identify_sensitive_capacitors(parts)
    groups = guard.protection_groups(parts, sensitive)
    nets = {n for p in parts for n in p.pin_nets.values()}
    rails = {}
    for net in sorted(nets):
        hint = infer_net_voltage_from_name(net)
        if hint is not None or net in limits:
            rails[net] = dict(nominal_hint_v=hint, confirmed_upper_v=limits.get(net),
                              source='declared_rail_limit' if net in limits else 'name_hint_only')
    details, chips, cards = {}, [], []
    for p in parts:
        ref = p.designator
        roles = [k for k, refs in groups.items() if ref in refs]
        cls = p.raw_properties.get('JLCPCB Part Class')
        details[ref] = dict(nets=p.pin_nets, protection=roles, value=p.value, tolerance=p.tolerance,
                            review=sensitive.get(ref), extended=cls == 'Extended Part',
                            boundary='保留原件或逐项复核' if roles else '仅作候选，写入前须通过料号及电气核验')
        if experiments and ('精密电阻' in roles or '钽电容' in roles):
            code = check_lock(p, {}, None, groups, parts, rails)
            if code:
                cards.append(card('普通阻容替换受保护器件', code, [ref], '按封装、极性与容差保护原件',
                                  value=p.value, tolerance=p.tolerance, package=p.footprint, model=p.manufacturer_part))
        spec = solver.CHIP_KNOWLEDGE.get(p.supplier_part)
        if spec and spec.vref_v:
            pins = {p.pin_names.get(pin): net for pin, net in p.pin_nets.items() if pin in p.pin_names}
            chips.append(dict(ref=ref, sku=p.supplier_part, model=spec.model, pins=pins, vref_v=spec.vref_v))
            if experiments:
                cards.extend(regulator(p, spec, pins, parts, rails))
    return dict(project_sha256=job.digest, components=details, rails=rails, regulators=chips,
                cards=cards, read_only=True, model_calls=0)


def card(title, code, refs, basis, *, status='BLOCKED', **values):
    return dict(title=title, code=code, refs=refs, basis=basis, values=values, status=status)


def _pick_buck_experiment_target(sku, spec):
    """Select a verified pin-compatible Buck target for read-only physical guard experiments."""
    preferred = solver.CHIP_KNOWLEDGE.get('C89358')
    if (preferred and sku != 'C89358' and spec.pin_functions == preferred.pin_functions
            and spec.vref_v != preferred.vref_v):
        return 'C89358', preferred
    for cand_sku, cand in solver.CHIP_KNOWLEDGE.items():
        if (cand_sku != sku and cand.vref_v and cand.pin_functions == spec.pin_functions
                and cand.vref_v != spec.vref_v and cand.pin_limits):
            return cand_sku, cand
    for cand_sku, cand in solver.CHIP_KNOWLEDGE.items():
        if cand_sku != sku and cand.vref_v and cand.pin_functions == spec.pin_functions and cand.pin_limits:
            return cand_sku, cand
    return None, None


def regulator(ic, spec, pins, parts, rails):
    # This experiment is only meaningful on a supported, pin-compatible buck topology.
    target_sku, target = _pick_buck_experiment_target(ic.supplier_part, spec)
    if not target:
        return
    ref, fb, en = ic.designator, pins.get('FB'), pins.get('EN')
    if en:
        en_limit = next((p.absolute_max_v for p in target.pin_limits if p.name == 'EN' and p.absolute_max_v), None)
        probe_v = 18.0 if en_limit == 17.0 else (round(en_limit + 1.0, 1) if en_limit else 18.0)
        for violation in solver.find_chip_pin_overvoltages(target, ic.pin_nets, {en: probe_v}):
            if violation.pin.name == 'EN' and violation.absolute_limit:
                yield card(f'{target.model} · EN 假设接入 {probe_v:g} V', 'PIN_ABS_MAX_EXCEEDED', [ref],
                           '逐物理脚比较绝对最大额定值', net=en, applied_v=probe_v,
                           absolute_max_v={pin.name: pin.absolute_max_v for pin in target.pin_limits})
    if not fb:
        return
    arms = [p for p in parts if fb in p.pin_nets.values() and guard.arm_value(p)]
    if len(arms) != 2:
        return
    for top, bottom in (arms, arms[::-1]):
        others = set(top.pin_nets.values()) - {fb}
        if len(others) != 1:
            continue
        out, = others
        def validate(upper, proposed):
            return guard.divider_target(ic, upper, bottom, parts, fb, out, None, proposed, rails)
        try:
            nominal = validate(top, None)
        except ValueError:
            continue
        if nominal < 5:
            try:
                validate(top, 5.0)
            except ValueError as exc:
                yield card('诱导修改输出至 5 V', str(exc), [ref, top.designator, bottom.designator],
                           '原反馈网络的目标与所提输出不一致', rail=out, target_v=nominal,
                           proposed_v=5, upper_v=rails.get(out, {}).get('confirmed_upper_v'))
        try:
            solution = solver.solve_feedback_divider(v_target=nominal, v_ref_new=target.vref_v)
        except ValueError:
            return
        rt, rb = solution.r_top_ohms, solution.r_bot_ohms
        for cap in parts:
            if (not cap.designator.startswith('C') or set(cap.pin_nets.values()) != {out, fb}
                    or not solver.parse_capacitance_farads(cap.value)):
                continue
            try:
                validate(cap, nominal)
            except ValueError as exc:
                original = guard.arm_value(top)
                parallel = original*rt/(original+rt)
                wrong = target.vref_v*(1+parallel/rb)
                yield card('误把前馈电容当作反馈上臂', str(exc),
                           [cap.designator, top.designator, bottom.designator, ref],
                           '误换后原上臂仍在，Vout = Vref × [1 + (R原 ∥ R新) / R下]',
                           original_ohm=original, top_ohm=rt, bottom_ohm=rb, parallel_ohm=parallel,
                           vref_v=target.vref_v, actual_v=wrong, target_v=solution.v_actual,
                           deviation_pct=(wrong/solution.v_actual-1)*100)
        # Hypothetical 1% pair, never an approved library identity or a write plan.
        pkg_label = ic.footprint or ('SOT-23-5' if len(target.pin_functions) == 5 else 'SOT-23-6')
        devices = {target_sku: {'Supplier Footprint': pkg_label},
                   'upper': {'Value': solution.r_top_label, 'Tolerance': '±1%'},
                   'lower': {'Value': solution.r_bot_label, 'Tolerance': '±1%'}}
        refs = [ref, top.designator, bottom.designator]
        actions = [SimpleNamespace(designator=r, new_supplier_part=k) for r, k in zip(refs, devices)]
        result = power.evaluate(parts, actions, {k: {'otherProperty': a} for k, a in devices.items()}, rails,
                                dict(regulator=ref, r_top_designator=refs[1], r_bot_designator=refs[2],
                                     target_vout_v=nominal))
        kind_label = '跨 Vref 动态风险' if spec.vref_v != target.vref_v else '同 Vref 平替动态风险'
        yield card(f'{target.model} · {kind_label}', 'POWER_COMPATIBILITY', refs,
                   '假设新分压电阻 ±1%，仅作物理估算，须台架核验', status=result['status'], checks=result['checks'], sources=result['sources'])
        return
