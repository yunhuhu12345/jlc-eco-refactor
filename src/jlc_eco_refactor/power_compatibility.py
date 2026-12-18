"""First-order buck checks using board nets and published electrical characteristics."""
from __future__ import annotations

import math
import re

from .electrical_solver import (CHIP_KNOWLEDGE, _part_tolerance, parse_capacitance_farads,
                                parse_resistance_ohms, parse_tolerance_pct)

PASS, BLOCK, REVIEW = "PASS", "BLOCK", "REVIEW_REQUIRED"


def _window(spec, resistors, tolerances):
    if (not spec or not spec.vref_25c_v or not all(resistors)
            or any(t is None or not 0 <= t < 100 for t in tolerances)):
        return None
    low, _, high = spec.vref_25c_v
    rt, rb = resistors
    t, b = (v / 100 for v in tolerances)
    return [low * (1 + rt * (1-t) / (rb * (1+b))), high * (1 + rt * (1+t) / (rb * (1-b)))]


def _inductance(coil):
    units = {"": 1, "m": 1e-3, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "n": 1e-9}
    values = set()
    for raw in (coil.value, coil.raw_properties.get("Inductance"), coil.raw_properties.get("LCSC Part Name")):
        for number, prefix in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([nµμum]?)H(?![a-zA-Z])", raw or ""):
            values.add(float(number) * units[prefix])
    return values.pop() if len(values) == 1 else None


def _state(conflict, complete):
    return BLOCK if conflict else PASS if complete else REVIEW


def passive_power_issue(component, parts):
    """An isolated purchase lock cannot authorize a feedback or switch-node ECO."""
    from .datasheet_extractor import normalize_pin
    nets = set(component.pin_nets.values())
    for chip in parts:
        if not re.fullmatch(r'(?:U|IC)\d+[A-Z]?', chip.designator, re.I):
            continue
        spec = CHIP_KNOWLEDGE.get(chip.supplier_part)
        for pin, net in chip.pin_nets.items():
            if net not in nets:
                continue
            labels = {normalize_pin(chip.pin_names.get(pin, ''))}
            if spec and pin.isdigit() and 1 <= int(pin) <= len(spec.pin_functions):
                labels.add(spec.pin_functions[int(pin)-1])
            if labels & {'FB', 'VFB', 'FEEDBACK', 'SW', 'LX', 'PH', 'COMP'}:
                return 'POWER_COMPATIBILITY_BLOCK'


def evaluate(parts, actions, devices, evidence, divider):
    """Evaluate one regulator from live components and the actual selected library values."""
    by_ref = {p.designator: p for p in parts}
    replacements = {a.designator: devices[a.new_supplier_part]["otherProperty"] for a in actions}
    ref = divider["regulator"]
    chip = by_ref[ref]
    sku = next(a.new_supplier_part for a in actions if a.designator == ref)
    old, new = CHIP_KNOWLEDGE.get(chip.supplier_part), CHIP_KNOWLEDGE.get(sku)
    checks, summary = {}, []

    def add(key, status, formula, conclusion, **inputs):
        checks[key] = dict(status=status, formula=formula, conclusion=conclusion, **inputs)
        summary.append(f"{ref} {status} · {conclusion}")

    old_pins = old.pin_functions if old else ()
    new_pins = new.pin_functions if new else ()
    pins = [{"pin": str(i+1), "old": old_pins[i] if i < len(old_pins) else None,
             "new": new_pins[i] if i < len(new_pins) else None, "net": chip.pin_nets.get(str(i+1))}
            for i in range(max(len(old_pins), len(new_pins)))]
    nets = {p["new"]: p["net"] for p in pins}
    add("pinout_compatibility", _state(old and new and old_pins != new_pins, old and new and pins),
        "old[pin] = new[pin]", f"按物理脚号比较 {chip.supplier_part} → {sku}，共 {len(pins)} 脚", pins=pins)
    pkg = replacements[ref].get("Supplier Footprint")
    from . import pin_to_pin_swap as ptp
    old_pkg = ptp.package({"Supplier Footprint": chip.footprint})
    new_pkg = ptp.package({"Supplier Footprint": pkg or ""})
    mismatch = bool(chip.footprint and pkg and old_pkg != new_pkg)
    dims_3d = ptp.compare_3d_dimensions(chip.raw_properties, replacements[ref])
    dim_note = f"；3D 尺寸 {dims_3d['summary']}" if dims_3d["summary"] else ""
    add("footprint_and_pad_contact", BLOCK if mismatch else REVIEW,
        "同号焊盘中心偏移 ≤10 mil，重叠 ≥50%，铜线端点余量 ≥1 mil",
        f"{chip.footprint} → {pkg}，按同号焊盘补偿旋转，等待保存重开核验{dim_note}",
        contacts=[], dimensions_3d=dims_3d)
    limits = []
    for name in ("VIN", "EN", "FB"):
        item = next((p for p in new.pin_limits if p.name == name), None) if new else None
        rail = evidence.get(nets.get(name), {})
        upper = rail.get("confirmed_upper_v")
        operating, absolute = (item.operating_max_v, item.absolute_max_v) if item else (None, None)
        conflict = upper is not None and any(upper > v for v in (operating, absolute) if v is not None)
        limits.append(dict(name=name, pin=item.number if item else None, net=nets.get(name),
                           operating_max_v=operating, absolute_max_v=absolute, upper_v=upper,
                           source=rail.get("source"), status=_state(conflict, upper is not None and absolute is not None)))
    add("pin_voltage_limits", _state(any(p['status'] == BLOCK for p in limits),
                                     all(p['status'] == PASS for p in limits)),
        "声明上界 ≤ 已知推荐上限及绝对最大值", "VIN / EN / FB 逐脚上界，空值表示缺少证据", pins=limits)

    arms = [by_ref[divider[k]] for k in ("r_top_designator", "r_bot_designator")]
    original = [parse_resistance_ohms(p.value) for p in arms]
    chosen = [parse_resistance_ohms(replacements[p.designator].get("Value", "")) for p in arms]
    before_tol = [_part_tolerance(p.raw_properties) or parse_tolerance_pct(p.tolerance) for p in arms]
    after_tol = [_part_tolerance(replacements[p.designator]) for p in arms]
    target = divider["target_vout_v"]
    actual = new.vref_v * (1 + chosen[0]/chosen[1]) if new and new.vref_v and all(chosen) else None
    error = abs(actual/target - 1)*100 if actual and target else None
    add("nominal_vout_error", _state(error is not None and error >= 1, error is not None),
        "Vout=Vref·(1+Rt/Rb), |Vout/target−1| < 1%",
        f"名义输出 {actual:.3f} V，误差 {error:.4f}%" if error is not None else "名义输出证据不足",
        resistors_ohm=chosen, target_v=target, actual_v=actual, error_pct=error, vref_v=new.vref_v if new else None)
    outputs = set(arms[0].pin_nets.values()) - {nets.get("FB")}
    out = next(iter(outputs)) if len(outputs) == 1 else None
    rail = evidence.get(out, {})
    ceiling, floor = rail.get("confirmed_upper_v"), rail.get("confirmed_lower_v")
    before, after = _window(old, original, before_tol), _window(new, chosen, after_tol)
    exceeds = after and ((ceiling is not None and after[1] > ceiling) or (floor is not None and after[0] < floor))
    def window_text(w):
        return f"[{w[0]:.4f}, {w[1]:.4f}] V" if w else "未知"
    limit_text = "未声明上界" if ceiling is None else f"上界 {ceiling} V"
    add("worst_case_vout_window", _state(exceeds, before and after and ceiling is not None),
        "25°C Vref_min/max·[1+Rt·(1∓tt)/(Rb·(1±tb))]，仅直流分压误差",
        f"25°C 窗口 {window_text(before)} → {window_text(after)}，{out or '输出轨'} {limit_text}",
        old_window_v=before, new_window_v=after, rail=out, upper_v=ceiling, lower_v=floor, source=rail.get("source"),
        old_resistors_ohm=original, new_resistors_ohm=chosen, old_tol_pct=before_tol, new_tol_pct=after_tol,
        old_vref_v=old.vref_25c_v if old else None, new_vref_v=new.vref_25c_v if new else None)

    coils = [p for p in parts if re.fullmatch(r"L\d+[A-Z]?", p.designator, re.I) and out and nets.get("SW")
             and len(p.pin_nets) == 2 and set(p.pin_nets.values()) == {nets["SW"], out}
             and not re.search(r"磁珠|ferrite|bead", str(p.raw_properties), re.I)]
    inductance = _inductance(coils[0]) if len(coils) == 1 else None
    supply = evidence.get(nets.get("VIN"), {})
    vin = supply.get("nominal_hint_v")
    frequencies = [s.switching_hz if s else None for s in (old, new)]
    def ripple(v):
        if inductance and all(frequencies) and v and target and 0 < target < v:
            return [target*(1-target/v)/(inductance*f) for f in frequencies]
    currents = ripple(vin)
    ratio = currents[1]/currents[0] if currents else None
    change = (f"纹波 {currents[0]:.3f} → {currents[1]:.3f} A，{ratio:.2f}×" if currents else "电感、工况或频率证据不足")
    add("switching_freq_and_inductor_ripple", REVIEW, "CCM ΔIL≈Vo·(1−Vo/Vin)/(L·fs)，同目标电压比较",
        change + "，须核对 Isat、峰值负载并实测纹波和瞬态", inductors=[p.designator for p in coils],
        inductance_h=inductance, switching_hz=frequencies, vin_hint_v=vin, target_v=target, ripple_pp_a=currents,
        ratio=ratio, vin_upper_v=supply.get("confirmed_upper_v"), ripple_at_upper_a=ripple(supply.get("confirmed_upper_v")))

    caps = [p for p in parts if re.fullmatch(r"C\d+[A-Z]?", p.designator, re.I) and len(p.pin_nets) == 2
            and out and nets.get("FB") and set(p.pin_nets.values()) == {out, nets["FB"]}]
    capacitances = [parse_capacitance_farads(p.value) for p in caps]
    cff = sum(capacitances) if caps and all(capacitances) else None
    zeros = [1/(2*math.pi*r*cff) for r in (original[0], chosen[0])] if cff and original[0] and chosen[0] else None
    names = ", ".join(p.designator for p in caps)
    msg = (f"{names} 前馈零点 {zeros[0]/1000:.0f} → {zeros[1]/1000:.0f} kHz，须台架核验环路补偿"
           if zeros else "未识别可计算的并联前馈支路，核对补偿网络")
    add("feedforward_compensation_shift", REVIEW, "fz≈1/(2π·Rt·ΣCff)", msg,
        capacitors=[p.designator for p in caps], total_f=cff, zero_hz=zeros, top_ohm=[original[0], chosen[0]])
    add("loop_dynamic_stability", REVIEW, "无环路增益或相位裕量实测数据", "须台架实测启动、纹波、负载阶跃与温升，未做 SPICE 仿真")
    return {"regulator": ref, "sources": [s.source if s and s.source else None for s in (old, new)],
            "checks": checks, "summary": summary,
            "status": BLOCK if any(row["status"] == BLOCK for row in checks.values()) else REVIEW}


def attach_contacts(result, equivalence, placements):
    ref = result["regulator"]
    rows = [row for row in equivalence.get("chip_contacts", []) if row["ref"] == ref]
    placement = next((row for row in placements if row["designator"] == ref), None)
    pins = result["checks"]["pinout_compatibility"]["pins"]
    if (not equivalence.get("verified") or not placement or not rows or len(rows) != len(pins)
            or {str(r["pin"]) for r in rows} != {p["pin"] for p in pins}):
        return
    before, after = (placement[k]["rotation"] for k in ("before", "after"))
    msg = f"旋转 {before}° → {after}°，重开后 {len(rows)} 脚接触通过"
    result["checks"]["footprint_and_pad_contact"].update(status=PASS, conclusion=msg, contacts=rows,
                                                        rotation_deg=[before, after])
    result["summary"][1] = f"{ref} PASS · {msg}"
