"""Independent checks on physical circuit evidence and user-authorized scope."""
from dataclasses import dataclass
import math
import re

from .electrical_solver import CHIP_KNOWLEDGE, parse_resistance_ohms, parse_capacitance_farads
from .llm_router import infer_net_voltage_from_name


@dataclass(frozen=True)
class Authorization:
    allowed_designators: set[str]
    excluded_designators: set[str]
    explicit_chip_target_pairs: dict[str, str]
    allowed_output_changes: dict[str, float]
    write_intent: bool

    def check(self, ref, target=None):
        if (not self.write_intent or ref in self.excluded_designators
                or (self.allowed_designators and ref not in self.allowed_designators)):
            raise ValueError(f'WRITE_SCOPE_DENIED 超出授权范围 {ref}')
        if target and self.explicit_chip_target_pairs.get(ref) != target:
            raise ValueError(f'CHIP_TARGET_MISMATCH {ref} {target}')


def protection_groups(components, sensitive):
    """Resolve supported exclusions from live library fields and local topology only."""
    from .electrical_solver import parse_tolerance_pct, polarized_capacitor
    groups = {}
    def add(name, ref):
        groups.setdefault(name, set()).add(ref.upper())
    roles = {'crystal_load': '晶振负载', 'feedback_feedforward': '反馈前馈',
             'compensation': '环路补偿电容', 'startup_reset_rc': '复位电容',
             'regulator_output_bulk': '稳压输出电容'}
    for ref, info in sensitive.items():
        if info['sensitive_role'] in roles:
            add(roles[info['sensitive_role']], ref)
        add('有待人工复核的敏感件', ref)
    from . import pin_to_pin_swap as ptp
    fb_net = re.compile(r'(?:^|_)(?:FB|VFB|FEEDBACK)(?:_|\d|$)', re.I)
    xtal_net = re.compile(r'(?:^|_)(?:XTAL|OSC_IN|OSC_OUT|XIN|XOUT)(?:_|\d|$)', re.I)
    for c in components:
        ref = c.designator.upper()
        if re.fullmatch(r'R\d+[A-Z]?', ref):
            tol = parse_tolerance_pct(c.tolerance)
            if tol is None or tol < 1:
                add('精密电阻', ref)
            r_nets = [str(n) for n in c.pin_nets.values() if n]
            if any(fb_net.search(n) for n in r_nets):
                add('反馈分压电阻', ref)
            if len(r_nets) == 2 and all(xtal_net.search(n) for n in r_nets):
                add('晶振偏置电阻', ref)
        if ref.startswith('C') and polarized_capacitor(c.raw_properties, c.footprint):
            add('钽电容', ref)  # conservatively include all polarized capacitors
        if re.fullmatch(r'(U|IC)\d+[A-Z]?', ref):
            props = {**c.raw_properties, 'Manufacturer Part': c.manufacturer_part or c.raw_properties.get('Manufacturer Part', '')}
            cat = ptp.category(props, c.pin_names.values())
            desc = ' '.join(str(props.get(k,'')) for k in ('Description','LCSC Part Name','Manufacturer Part')).upper()
            if cat == ptp.MCU or re.search('CPU内核|MCU|微控制器', desc):
                add('主控', ref)
            if cat == ptp.CAN or ('CAN' in desc.replace('-', '') and '收发器' in desc):
                add('CAN收发器', ref)
            if cat == ptp.RS or ('RS485' in desc.replace('-', '') and '收发器' in desc):
                add('RS485收发器', ref)
            if c.supplier_part == 'C58756':  # Same exclusion as the Buck swap gate.
                add('恒流 LED 驱动', ref)
            elif re.search(r'CH340|CH341|CH343|CP210\d|FT232|PL2303|USB转串口|USB.*UART', desc):
                add('USB转串口', ref)
            elif re.search(r'TUSB320|CH224\w?|TPS65\d+|AXP\d+|IP53\d\d|BQ25\d+|FE1\.1|VL817|SL2\.1|USB\s*HUB|PD协议|LM66200|理想二极管|电子保险丝|PMIC', desc):
                add('专用协议/电源管理', ref)
    return groups


_CHIP_PAIR = re.compile(
    r'\b((?:IC|U)\d+[A-Z]?)\b\s*(?:平替为|替换为|更换为|换成|换为|改用|改为|替换成|平替成|→|->|:|：|WITH|TO)'
    r'\s*(?:LCSC\s*[:：]?\s*)?\b(C\d{2,})\b', re.ASCII)


def authorize(question, digest, *, groups=None):
    text = question.upper().strip()
    known = {c['designator'].upper() for c in digest['components']}
    pairs, changes = {}, {}
    for clause in re.split(r'[，,;；。\n]', text):
        for ref, part in _CHIP_PAIR.findall(clause):
            if part in known:
                raise ValueError('CHIP_TARGET_MISMATCH：目标与板上位号同名')
            if ref in pairs and pairs[ref] != part:
                raise ValueError('CHIP_TARGET_MISMATCH')
            pairs[ref] = part
        change = re.search(r'(?:输出|VOUT|OUTPUT)\s*(?:改为|设为|CHANGE TO|=)\s*(\d+(?:\.\d+)?)\s*V', clause)
        refs = re.findall(r'\b(?:IC|U)\d+[A-Z]?\b', clause, re.ASCII)
        if change and len(refs) == 1:
            changes[refs[0]] = float(change[1])
    token = r'\b(?:R|C|L|D|Q|U|IC|J|CN|FB|Y|X|P|LED|TP|SW|F)\d+[A-Z]?\b'
    refs = set(re.findall(token, text, re.ASCII)) - set(pairs.values())
    if refs - known:
        raise ValueError(f'目标位号不在工程中 {sorted(refs-known)}')
    excluded = set()
    # Unsupported ranges, conditional operations and class-only restrictions
    # must never expand to a board-wide write.
    ambiguous = re.search(r'\b[A-Z]+\d+\s*[-~至到–]\s*[A-Z]*\d+|(?:只|仅)(?:替换|优化|更换|处理)?(?:电容|电阻|芯片)|\bONLY\s+(?:REPLACE\s+)?(?:CAPACITORS|RESISTORS)|\bIF\b|如果|仅当', text, re.ASCII)
    if not refs and re.search(r'\b[A-Z]+\d+[A-Z]?\b', text, re.ASCII):
        ambiguous = True
    protect = r'DO NOT|DON.T|NEVER|EXCEPT|EXCLUDE|KEEP|保留|排除|除外|禁止|不要|不改|不动|不替换|保护|不允许|不得|跳过|别换|勿改|不换|\bNOT\b'
    groups = groups or {}
    for clause in re.split(r'[;；。\n]', text):
        clause = re.sub(r'^\s*(有待人工复核的敏感件)继续保留\s*$', r'保留\1', clause)
        marker = re.search(protect, clause)
        if not marker:
            continue
        tail = clause[marker.end():].strip()
        direct = set(re.findall(token, tail, re.ASCII))
        excluded.update(direct)
        if not tail and re.findall(token, clause, re.ASCII):
            excluded.update(re.findall(token, clause, re.ASCII))
            continue
        # A known reference must not hide an unknown class in a mixed list.
        tail = re.sub(r'CAN\s*和\s*RS-?485\s*收发器', 'CAN收发器、RS485收发器', tail)
        tail = tail.replace('晶振负载电容','晶振负载').replace('反馈前馈电容','反馈前馈')
        tail = re.sub(r'^(?:REPLACE|SWAP)\s+', '', tail)
        items = [v for v in re.split(r'[、,，及和\s]+', tail) if v]
        if not items:
            ambiguous = True
        for item in items:
            if item in direct:
                continue
            if groups.get(item):
                excluded.update(groups[item])
            else:
                ambiguous = True
    board = re.search(r'全板|整板|全部|所有|\bALL\b', text)
    limit = re.search(r'(?:仅|只|\bONLY\b)\s*(?:替换|更换|处理|REPLACE|修改|优化)?\s*((?:[A-Z]+\d+[A-Z]?)(?:[、,和及 ]+[A-Z]+\d+[A-Z]?)*)', text)
    allowed = refs - excluded if not board or limit else set()
    if limit:
        allowed = set(re.findall(token, limit[1], re.ASCII)) - excluded
    write = bool(re.search(r'替换|更换|平替|换成|降本|省钱|换料|优化|COSTDOWN|REPLACE|SWAP|→|->', text))
    if (ambiguous or re.search(r'(?:只|仅)(?:需)?(?:看|查|检查|核查|评估|分析|审计|预览)|INSPECT.ONLY|DRY.RUN|不写入|禁止写入|不要写入|除非|\bUNLESS\b', text)
            or (not allowed and (excluded and not board or limit))
            or (not refs and re.search(r'仅|只|\bONLY\b', text))
            or (re.search(protect, text) and not excluded)):
        write = False
    return Authorization(allowed, excluded, pairs, changes, write)


def voltage_span(nets, evidence):
    if len(nets) != 2:
        return None
    bounds = []
    for net in nets:
        row = evidence.get(net, {})
        upper = row.get('confirmed_upper_v')
        if upper is None or not math.isfinite(upper):
            return None
        low = row.get('confirmed_lower_v')
        bounds.append(sorted((0 if low is None else low, upper)))
    a, b = bounds
    return max(abs(a[1]-b[0]), abs(b[1]-a[0]))


def arm_value(component):
    if not (re.fullmatch(r'R\d+[A-Z]?', component.designator, re.I)
            and re.fullmatch(r'(?:RES[_-]?)?R?(?:0201|0402|0603|0805|1206|1210|2010|2512)(?:[_-].*)?', component.footprint, re.I)
            and len(component.pin_nets) == 2):
        return None
    kind = ' '.join(str(component.raw_properties.get(k, '')) for k in ('Category','Type','Description','LCSC Part Name'))
    if re.search(r'磁珠|电感|电容|电位器|二极管|ferrite|capacitor|inductor|diode|potentiometer', kind, re.I):
        return None
    value = parse_resistance_ohms(component.value)
    return value if value and math.isfinite(value) and value > 0 else None


def divider_target(ic, top, bottom, parts, fb, out, user, proposal, evidence):
    def reject(code='DIVIDER_TOPOLOGY_UNVERIFIED'):
        raise ValueError(code)
    rt, rb = arm_value(top), arm_value(bottom)
    if not rt or not rb or fb == out or infer_net_voltage_from_name(fb) == 0 or set(top.pin_nets.values()) != {fb, out}:
        reject()
    other = set(bottom.pin_nets.values()) - {fb}
    if fb not in bottom.pin_nets.values() or len(other) != 1 or infer_net_voltage_from_name(next(iter(other))) != 0:
        reject()
    spec = CHIP_KNOWLEDGE.get(ic.supplier_part)
    names = {str(i): name for i, name in enumerate(spec.pin_functions, 1)} if spec else ic.pin_names
    pins = {names.get(pin, pin).upper(): net for pin, net in ic.pin_nets.items()}
    if list(ic.pin_nets.values()).count(fb) != 1 or pins.get('FB', pins.get('VFB')) != fb:
        reject()
    paths = {pins.get('OUT'), pins.get('VOUT')}
    sw = pins.get('SW', pins.get('LX'))
    for part in parts:
        nets = set(part.pin_nets.values())
        if sw and sw in nets and len(nets) == len(part.pin_nets) == 2 and re.fullmatch(r'L\d+[A-Z]?', part.designator, re.I):
            if not re.search(r'磁珠|ferrite|bead', str(part.raw_properties), re.I):
                paths.update(nets - {sw})
        if fb not in nets or part in (ic, top, bottom):
            continue
        if re.fullmatch(r'C\d+[A-Z]?', part.designator, re.I) and parse_capacitance_farads(part.value):
            continue
        if re.fullmatch(r'(J|CN|TP)\d+', part.designator, re.I):
            continue  # exposed connector/test point, no on-board shunt
        reject()
    if not out or out not in paths:
        reject()
    original = spec.vref_v * (1 + rt / rb) if spec and spec.vref_v else None
    if original is None and user is None:
        reject('ORIGINAL_VOUT_UNVERIFIED')
    row = evidence.get(out, {})
    limit = row.get('confirmed_upper_v')
    minimum = row.get('confirmed_lower_v')
    nominal = infer_net_voltage_from_name(out)
    target = user if user is not None else original
    if user is None and nominal and math.isclose(nominal, original, rel_tol=.01):
        target = nominal
    for value in (target, proposal, row.get('inferred_v') if user is None else None):
        if value is None:
            continue
        if not math.isfinite(value) or value <= 0:
            reject('TARGET_VOUT_CONFLICT')
        if (limit is not None and value > limit) or (minimum is not None and value < minimum):
            reject('OUTPUT_RAIL_LIMIT_EXCEEDED')
        if not math.isclose(value, target, rel_tol=.01):
            reject('TARGET_VOUT_CONFLICT')
    return target


def verify_write(parts, actions, devices, evidence, dividers, user_targets, *, dynamic=None):
    """Recompute from live source and freshly fetched parts, never from plan verdicts."""
    from .electrical_solver import find_chip_pin_overvoltages, verify_candidate_safety, verify_resistor_stress
    from .datasheet_extractor import normalize_pin

    by_ref = {p.designator: p for p in parts}
    targets = {a.designator: a for a in actions}
    if len(targets) != len(actions):
        raise ValueError('AMBIGUOUS_ACTION')
    arm_deltas = {}
    limits = {n: r['confirmed_upper_v'] for n, r in evidence.items() if r.get('confirmed_upper_v') is not None}
    for action in actions:
        ref = action.designator
        if sum(p.designator == ref for p in parts) != 1:
            raise ValueError(f'AMBIGUOUS_ACTION {ref}')
        src = by_ref[ref]
        if action.role != 'regulator_chip_swap':
            continue
        old = CHIP_KNOWLEDGE.get(src.supplier_part)
        new = CHIP_KNOWLEDGE.get(action.new_supplier_part) or (dynamic or {}).get(ref)
        props = devices[action.new_supplier_part]['otherProperty']
        from . import pin_to_pin_swap as ptp
        old_pkg = ptp.package({'Supplier Footprint': src.footprint})
        new_pkg = ptp.package(props)
        if not src.footprint or old_pkg != new_pkg:
            raise ValueError('PACKAGE_INCOMPATIBLE')
        pins = tuple(normalize_pin(name) for name in old.pin_functions) if old else tuple(
            normalize_pin(src.pin_names.get(str(i+1), '')) for i in range(len(src.pin_names)))
        if not new or not pins or pins != tuple(new.pin_functions) or not action.align_pcb_pads:
            raise ValueError('PINOUT_INCOMPATIBLE')
        for index, name in enumerate(pins, 1):
            if name in ('VIN', 'EN'):
                net = src.pin_nets.get(str(index), src.pin_nets.get(name))
                if not (net in limits and 0 <= limits[net] < 1000 and any(
                        p.name == name and p.absolute_max_v for p in new.pin_limits)):
                    raise ValueError('PIN_LIMIT_MISSING')
        if find_chip_pin_overvoltages(new, src.pin_nets, limits):
            raise ValueError('PIN_LIMIT_EXCEEDED')
        rows = [d for d in dividers if d['regulator'] == ref]
        if not rows and old and old.vref_v == new.vref_v and ref not in user_targets:
            continue
        if len(rows) != 1 or not new.vref_v:
            raise ValueError('DIVIDER_TOPOLOGY_UNVERIFIED')
        row, = rows
        top, bottom = (by_ref[row[k]] for k in ('r_top_designator', 'r_bot_designator'))
        fb = src.pin_nets[str(pins.index('FB') + 1)]
        out, = set(top.pin_nets.values()) - {fb}
        target = divider_target(src, top, bottom, parts, fb, out, user_targets.get(ref), row['target_vout_v'], evidence)
        rt, rb = (parse_resistance_ohms(targets[r.designator].new_value) for r in (top, bottom))
        if not rt or not rb or not (rt > 0 and rb > 0):
            raise ValueError('DIVIDER_OUTPUT_UNVERIFIED')
        actual = new.vref_v * (1 + rt / rb)
        if (actual < (evidence.get(out, {}).get('confirmed_lower_v') or 0)
                or not math.isclose(actual, row['actual_vout_v']) or abs(actual/target - 1) >= .01
                or not math.isclose(new.vref_v, row['new_vref_v']) or actual > limits.get(out, math.inf)):
            raise ValueError('DIVIDER_OUTPUT_UNVERIFIED')
        for r, drop in ((top, actual-new.vref_v), (bottom, new.vref_v)):
            if r.designator in arm_deltas or targets[r.designator].role != 'feedback_divider':
                raise ValueError('DIVIDER_TOPOLOGY_UNVERIFIED')
            arm_deltas[r.designator] = drop
    for a in actions:
        if a.role in ('regulator_chip_swap', 'pin_to_pin_swap'):
            continue
        src = by_ref[a.designator]
        props = devices[a.new_supplier_part]['otherProperty']
        package = re.search(r'(?<!\d)(0201|0402|0603|0805|1206|1210|2010|2512)(?!\d)', src.footprint)
        kind = 'capacitor' if re.fullmatch(r'C\d+[A-Z]?', src.designator, re.I) else 'resistor'
        delta = arm_deltas.get(a.designator, voltage_span(list(src.pin_nets.values()), evidence))
        if len(set(src.pin_nets.values())) != 2 or delta is None or not package or a.role == 'current_sense':
            raise ValueError(f'SUPPLY_OR_PACKAGE_UNVERIFIED {a.designator}')
        if kind == 'resistor' and not re.fullmatch(r'R\d+[A-Z]?', src.designator, re.I):
            raise ValueError('UNSUPPORTED_DEVICE')
        check = verify_candidate_safety(component_kind=kind, role=a.role, rail_voltage_v=delta,
                                        expected_footprint=package[1], original_props=src.raw_properties,
                                        expected_value_str=a.new_value if a.designator in arm_deltas else src.value,
                                        candidate_props=props)
        if check.passed and kind == 'resistor':
            check = verify_resistor_stress(parse_resistance_ohms(a.new_value), delta, props)
        if not check.passed:
            raise ValueError(f'{a.designator} {check.code}: {check.reason}')
