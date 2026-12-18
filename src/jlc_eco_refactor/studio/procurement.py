"""Deterministic board trials. Inputs are local snapshots, never live searches.

One row per fitted ref: {ref, sku, attrs, role?, qty?}. attrs uses LCSC property
names. quotes[sku] follows catalog.parse_product with a numeric catalog count.
Pass sensitive_role from the project topology when available. PCB pad names
can veto a suggestion but cannot establish that an ECO is safe. Candidates
are official getByLcscIds/search records. Costs are decimal CNY.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import math
import re

from ..electrical_solver import (parse_capacitance_farads, parse_resistance_ohms,
                                 parse_resistor_power_w, polarized_capacitor)
from .parts import _library_items

BASIC, EXTENDED = 'Basic Part', 'Extended Part'
SKU = re.compile(r'C(?!99000)[1-9][0-9]{0,11}')
DIELECTRIC = {'C0G': 4, 'NP0': 4, 'X7R': 3, 'X7S': 3, 'X6S': 2, 'X5R': 1}
SENSITIVE = {'feedback_feedforward', 'crystal_load', 'startup_reset_rc', 'regulator_output_bulk'}


def _number(text, unit):
    match = re.fullmatch(r'±?(\d+(?:\.\d+)?)\s*' + unit, str(text).strip(), re.I)
    return Decimal(match[1]) if match else None


_SMD_PKG = re.compile(
    r'(?:(?:RES|CAP)[-_ ]?SMD[-_ ]?|[RC][-_ ]?)?(0201|0402|0603|0805|1206|1210|1812|2010|2512)'
    r'(?:[-_ ]?[RCL]|(?:\(\d{4}\)))?',
    re.I,
)


def normalize_smd_pkg(raw):
    m = _SMD_PKG.fullmatch(str(raw or '').strip())
    return m[1] if m else None


def _voltage(attrs):
    values = {_number(attrs[k], 'V(?:DC)?') for k in (
              'Voltage Rated', 'Voltage Rating', 'Rated Voltage', 'Voltage - Rated',
              'Maximum Working Voltage', 'Max Working Voltage', 'Working Voltage',
              'Voltage - Supply(Max)', 'Voltage-Supply(Max)', '额定电压', '耐压')
              if attrs.get(k)}
    return values.pop() if len(values) == 1 else None


def _spec(kind, attrs):
    package = normalize_smd_pkg(attrs.get('Supplier Footprint', ''))
    if not package:
        return None
    if not re.fullmatch(kind + r'(?:\?|\d+[A-Z]?)', attrs.get('Designator') or kind+'?'):
        return None
    parse = parse_capacitance_farads if kind == 'C' else parse_resistance_ohms
    value = parse(str(attrs.get('Value', '')))
    if value and math.isfinite(value):
        return kind, package, format(value, '.14g')


def protection(kind, attrs, role=''):
    if kind == 'C':
        if (polarized_capacitor(attrs) or attrs.get('Polarized') in (True, 'Yes', 'true')
                or re.search(r'polarized|tantalum|electrolytic|钽|电解', str(attrs.get('Type', '')), re.I)):
            return 'POLARIZED_CAP_PROTECTED'
        if role in SENSITIVE:
            return 'SENSITIVE_CAP_PROTECTED'
    else:
        tol = _number(attrs.get('Tolerance'), '%')
        if tol is None or tol < 1 or role in {'precision_ref', 'precision_resistor'}:
            return 'PRECISION_RESISTOR_PROTECTED'
        if role in {'feedback_divider', 'current_sense'} or (parse_resistance_ohms(attrs.get('Value', '')) or 0) <= 1:
            return 'SENSITIVE_RESISTOR_PROTECTED'


def envelope_issue(kind, sources, target):
    """Intersection of all constraints. Unknown evidence cannot win a merge."""
    spec = _spec(kind, target)
    if not spec or any(_spec(kind, a) != spec for a in sources):
        return 'PACKAGE_OR_VALUE_MISMATCH'
    old = [_number(a.get('Tolerance'), '%') for a in sources]
    tol = _number(target.get('Tolerance'), '%')
    if any(not t or t >= 100 for t in [*old, tol]):
        return 'TOLERANCE_UNVERIFIED'
    if tol > min(old):
        return 'TOLERANCE_DOWNGRADE_BLOCKED'
    if kind == 'C':
        if protection(kind, target):
            return 'POLARIZED_CAP_PROTECTED'
        ranks = [DIELECTRIC.get(a.get('Temperature Coefficient')) for a in [*sources, target]]
        if not all(ranks) or ranks[-1] < max(ranks[:-1]):
            return 'DIELECTRIC_DOWNGRADE_BLOCKED'
    else:
        if issue := protection(kind, target):
            return issue

        def watts(a):
            return parse_resistor_power_w(a.get('Power(Watts)') or a.get('Power (Watts)')
                                          or a.get('Power Rating') or a.get('Power') or '')
        for a in sources:
            if watts(a) and (watts(target) or 0) < watts(a):
                return 'RESISTOR_POWER_DOWNGRADE'
    volts = [_voltage(a) for a in sources]
    rating = _voltage(target)
    if not all(volts) or not rating or rating < max(volts):
        return 'VOLTAGE_DOWNGRADE_OR_UNVERIFIED'


def _positive(n):
    return type(n) is int and n > 0


def _line(code, demand, q, attrs):
    moq, step, stock = q.get('moq'), q.get('step'), q.get('count')
    result = dict(code=code, demand=demand, moq=moq, step=step,
                  count=0 if q.get('stock') == '无货' and not q.get('issue') else stock,
                  buy=None, price=None, amount=None, ready=False, time=q.get('time'))
    if (q.get('code', code) != code or q.get('issue') or not _positive(moq) or not _positive(step)
            or any(q.get(k) and attrs.get(a) and q[k] != attrs.get(a) for k, a in
                   [('model', 'Manufacturer Part'), ('package', 'Supplier Footprint')])):
        return result
    buy = (max(moq, demand) + step - 1) // step * step
    result['buy'] = buy
    raw_tiers = q.get('tiers') or []
    tiers = [t for t in raw_tiers if _positive(t.get('low')) and t['low'] <= buy
             and (t.get('high') is None or _positive(t['high']) and buy <= t['high'])]
    if len(tiers) == 1:
        raw_price = tiers[0].get('price')
    elif not raw_tiers and q.get('reference') is not None:
        raw_price = q.get('reference')
    else:
        return result
    try:
        price = Decimal(str(raw_price))
    except InvalidOperation:
        return result
    if not price.is_finite() or not 0 < price <= 10**8:
        return result
    result.update(price=price, amount=price*buy,
                  ready=type(stock) is int and stock >= buy and q.get('stock') != '无货')
    return result


def _pad_issue(row):
    if 'pads' not in row:
        return None
    pads = row['pads']
    if (len(pads) != 2 or any(len(p) != 2 or not p[0] or not p[1] for p in pads)
            or pads[0][0] == pads[1][0] or pads[0][1] == pads[1][1]):
        return 'PIN_NET_UNVERIFIED'
    if any(re.search(r'(?:^|_)(?:FB|VFB|SW|COMP|SENSE|VREF|NRST|RST|RESET|BOOT|OSC|XTAL)(?:_|\d|$)',
                     net, re.I) for _, net in pads):
        return 'SENSITIVE_NET_PROTECTED'


def trial(rows, quotes, *, boards=1, mode='hand_solder', candidates=(), feeder_fee=20, shortages_only=False):
    """Suggest same-spec merges, then reprice the full BOM (one stock pool per SKU)."""
    if type(shortages_only) is not bool:
        raise ValueError('INVALID_PRESET')
    if mode not in ('hand_solder', 'jlc_smt') or not _positive(boards):
        raise ValueError('INVALID_MODE_OR_BOARD_COUNT')
    try:
        rate = Decimal(str(feeder_fee)) if mode == 'jlc_smt' else Decimal(0)
    except InvalidOperation:
        raise ValueError('INVALID_FEEDER_FEE') from None
    if not rate.is_finite() or rate < 0:
        raise ValueError('INVALID_FEEDER_FEE')
    parts, groups, assigned, quantities, blocked = {}, defaultdict(list), {}, {}, {}
    by_spec = defaultdict(set)

    def register(sku, attrs):
        # Instance metadata (reference, IDs, position) differs across the same SKU.
        keys = ('Value', 'Supplier Footprint', 'Tolerance', 'Temperature Coefficient', 'JLCPCB Part Class',
                'Manufacturer Part', 'Manufacturer', 'Type', 'Power(Watts)', 'Power Rating')
        existing = parts.setdefault(sku, attrs)
        if _voltage(existing) != _voltage(attrs) or any((existing.get(k) or '') != (attrs.get(k) or '') for k in keys):
            raise ValueError('CONFLICTING_LIBRARY_IDENTITY')

    for row in rows:
        if row.get('bom', True) is not True:
            continue
        ref, sku, a, qty = row['ref'], row['sku'], row['attrs'], row.get('qty', 1)
        if (not ref or ref in assigned or not _positive(qty) or not SKU.fullmatch(sku)
                or a.get('Supplier Part', sku) != sku
                or row.get('conflict') or row.get('fitNote')):
            raise ValueError('AMBIGUOUS_BOM_IDENTITY')
        register(sku, a)
        assigned[ref], quantities[ref] = sku, qty * boards
        if not re.fullmatch(r'[CR]\d+[A-Z]?', ref):
            continue
        issue = protection(ref[0], a, row.get('sensitive_role') or row.get('role')) or _pad_issue(row)
        spec = _spec(ref[0], a)
        if (issue or not spec or row.get('polarized') or row.get('precision')
                or row.get('sensitive') or row.get('review_required')):
            blocked[ref] = issue or 'PROTECTED_OR_UNVERIFIED'
        else:
            groups[spec].append(ref)
            by_spec[spec].add(sku)
    library = _library_items(candidates)
    for sku, (_, a) in library.items():
        kind = a.get('Designator')
        if kind not in ('C?', 'R?'):
            continue
        register(sku, a)
        by_spec[_spec(kind[0], a)].add(sku)

    def totals(mapping):
        demand = Counter()
        for ref, sku in mapping.items():
            demand[sku] += quantities[ref]
        return demand

    def line(sku, n):
        return _line(sku, n, quotes.get(sku, {}), parts[sku])

    before = totals(assigned)
    changes, rejected = {}, []
    for spec, refs in sorted(groups.items()):
        if shortages_only:
            # Keep every stocked or unknown line fixed, including existing target demand.
            def short(sku):
                q = quotes.get(sku, {})
                if q.get('issue') or q.get('code', sku) != sku:
                    return False
                offer = line(sku, before[sku])
                stock = offer['count']
                return q.get('stock') == '无货' or (type(stock) is int and 0 <= stock < (offer['buy'] or before[sku]))
            refs = [r for r in refs if short(assigned[r])]
            if not refs:
                continue
        sources = {assigned[r] for r in refs}
        need = sum(quantities[r] for r in refs)
        pool = by_spec[spec]
        if len(pool) < 2:
            continue
        remaining = {sku: before[sku] for sku in pool}
        for ref in refs:
            remaining[assigned[ref]] -= quantities[ref]
        options = []
        for sku in sorted(pool):
            a = parts[sku]
            cls = a.get('JLCPCB Part Class')
            if cls not in (BASIC, EXTENDED):
                continue
            issue = envelope_issue(spec[0], [parts[s] for s in sorted(sources)], a)
            offer = line(sku, remaining[sku] + need)
            if issue or not offer['ready']:
                rejected.append(dict(refs=sorted(refs), target=sku, code=issue or 'STOCK_OR_PRICE_UNVERIFIED'))
                continue
            # Compare the entire affected basket, including protected instances.
            retained = [line(s, remaining[s]) for s in sorted(pool - {sku}) if remaining[s]]
            if not all(item['ready'] for item in retained):
                continue
            cost = offer['amount'] + sum(item['amount'] for item in retained)
            options.append((mode == 'jlc_smt' and cls != BASIC, cost, sku not in sources, sku))
        if options:
            target = min(options)[-1]
            for ref in sorted(refs):
                if assigned[ref] != target:
                    changes[ref] = assigned[ref] = target
    after = totals(assigned)
    original = [line(s, before[s]) for s in sorted(before)]
    proposed = [line(s, after[s]) for s in sorted(after)]

    def amount(lines):
        return sum(r['amount'] for r in lines) if all(r['ready'] for r in lines) else None

    def extended(demand):
        return {s for s in demand if parts[s].get('JLCPCB Part Class') == EXTENDED}

    changed = before.keys() ^ after.keys()
    known = all(parts[s].get('JLCPCB Part Class') in (BASIC, EXTENDED) for s in changed)
    delta = len(extended(after)) - len(extended(before)) if known else None
    fee = Decimal(0) if not rate else rate * delta if known else None
    old, new = amount(original), amount(proposed)
    return dict(mode=mode, targets=changes, blocked=blocked, rejected=rejected,
                before=original, after=proposed, material_before_cny=old, material_after_cny=new,
                total_delta_cny=new-old+fee if None not in (old, new, fee) else None,
                extended_delta=delta, feeder_delta_cny=fee,
                smt_stock_verified=False, stock_note='商城库存快照 ≠ 已核验 SMT 贴片仓可用库存')
