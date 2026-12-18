"""端到端硬件降本与芯片国产平替自动重构编排器 (`refactor_agent.py`).

完整闭环：
1. 环境预检 (`doctor` + `HALF_OFFLINE` 模式校验) -> 建立同盘 `.eprj3` 原子快照 (`ProjectSnapshot`)；
2. 打开无头会话读取完整图元、网表与基线 `ERC/DRC`；
3. 调用多模型路由器推理各供电轨电压、器件电气角色与反馈分压拓扑（附确定性下限交叉兜底）；
4. 规划嘉立创 SMT 基础库降本替换 + Pin-to-Pin 芯片跨 Vref 国产平替与分压电阻联动重算；
5. 拦截耐压不足或异封装风险并记录告警；对合规项执行 `sch_SourcePrimitiveComponent.replace` 原位无损替换；
6. 执行 `format validate` + `pcb_Document.importChanges(undefined, true)` + 前后 `ERC/DRC` 零恶化门禁（若恶化立即自动回滚！）；
7. 输出结构化结果与中文 Markdown 审计验收报告。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from contextlib import contextmanager
import re
from typing import Any

from jlc_eco_refactor import pin_to_pin_swap as ptp
from jlc_eco_refactor.eco_equivalence import Board, compare_schematic, violation_key
from jlc_eco_refactor.electrical_guard import authorize, divider_target, voltage_span, arm_value, verify_write
from jlc_eco_refactor.power_compatibility import BLOCK, attach_contacts, evaluate
from jlc_eco_refactor.approval import (
    ApprovalSelection, estimated_diff, fingerprint, group_actions, load_approval, plan_seal, select_groups, sku_bundles,
)
from jlc_eco_refactor.cli_bridge import (
    DrcSnapshot, LcedaCliBridge, open_inspected, capture_tied_page_meta_origins, expected_validation_files,
    format_validation_summary, restore_tied_page_meta_origins,
)
from jlc_eco_refactor.datasheet_extractor import DatasheetFacts, extract_datasheet, normalize_pin
from jlc_eco_refactor.electrical_solver import (
    CHIP_KNOWLEDGE,
    ChipKnowledge,
    ChipPinLimit,
    compute_required_capacitor_voltage, _capacitor_dielectric,
    estimate_smt_fee_savings,
    feeder_sku_summary,
    find_chip_pin_overvoltages,
    format_capacitance_label,
    format_resistance_label,
    parse_capacitance_farads,
    parse_resistance_ohms,
    parse_voltage_volts,
    solve_feedback_divider,
    SafetyCheckResult,
    verify_candidate_safety,
    verify_resistor_stress,
    polarized_capacitor,
)
from jlc_eco_refactor.eprj3_parser import (
    ComponentNode,
    ProjectSnapshot,
    saved_pad_identities,
    saved_teardrops,
    build_llm_topology_digest,
    prune_llm_topology_digest,
    LARGE_BOARD_COMPONENT_THRESHOLD,
    load_eprj3_project,
    resolve_eprj3_dir,
    merge_cli_topology_into_model,
    native_manifest_migration,
)
from jlc_eco_refactor.llm_router import (
    LlmRouter,
    infer_net_voltage_from_name, offline_topology,
    normalize_topology_decision,
    summarize_api_usage,
    validate_ask_plan,
)


@dataclass
class ChipSwapRequest:
    """芯片国产平替请求参数."""

    designator: str  # 如 "U1"
    target_lcsc_id: str  # 目标国产芯片立创编号，如 "C2837493"
    new_vref_v: float | None = None  # 若为可调电源芯片，新芯片的反馈基准电压 Vref (如 0.6)
    target_vout_v: float | None = None  # 可选显式指定输出电压；不传则由拓扑自动识别


@dataclass
class PlannedAction:
    """单个器件的拟替换动作."""

    designator: str
    schematic_name: str
    page_name: str
    primitive_id: str
    old_supplier_part: str
    old_part_class: str
    old_value: str
    old_voltage: str
    new_supplier_part: str
    new_part_class: str
    new_value: str
    new_voltage: str
    new_library_uuid: str
    new_device_name: str
    rail_voltage_v: float
    role: str
    reason: str
    pin_nets: dict[str, str] = field(default_factory=dict)
    align_pcb_pads: bool = False
    review_required: bool = False
    sensitive_role: str = ""
    review_evidence: dict[str, Any] = field(default_factory=dict)


_APPROVAL_TARGET_FIELDS = {
    "new_supplier_part": "target_lcsc_id", "new_part_class": "target_part_class",
    "new_value": "target_value", "new_voltage": "target_voltage",
}


def _frozen_action(action: PlannedAction, device: dict[str, Any]) -> dict[str, Any]:
    fields = {_APPROVAL_TARGET_FIELDS.get(key, key): value for key, value in asdict(action).items()}
    return {**fields, "target_library_sha256": fingerprint(device)}


def _approved_action(record: dict[str, Any]) -> PlannedAction:
    original_names = {value: key for key, value in _APPROVAL_TARGET_FIELDS.items()}
    try:
        names = {original_names.get(key, key): value for key, value in record.items()
                 if key != "target_library_sha256"}
        return PlannedAction(**names)
    except TypeError:
        raise ValueError("INVALID_APPROVAL_PLAN：动作字段无效") from None


@dataclass
class InterceptedRisk:
    """被安全护栏拦截的风险项（不执行破坏性写入，输出人工改版建议）."""

    designator: str
    code: str  # "DERATING_UNAVAILABLE" | "PACKAGE_INCOMPATIBLE" | "TARGET_NOT_FOUND"
    severity: str
    message: str
    recommendation: str


@dataclass
class RefactorReport:
    """单次工程重构完整运行报告."""

    project_name: str
    project_dir: str
    dry_run: bool
    rolled_back: bool
    llm_audit: dict[str, Any]
    rail_voltages: dict[str, float]
    planned_actions: list[PlannedAction] = field(default_factory=list)
    intercepted_risks: list[InterceptedRisk] = field(default_factory=list)
    divider_recalculations: list[dict[str, Any]] = field(default_factory=list)
    smt_savings: dict[str, Any] = field(default_factory=dict)
    before_drc: DrcSnapshot | None = None
    after_drc: DrcSnapshot | None = None
    format_validation: list[dict[str, Any]] = field(default_factory=list)
    pcb_placement_checks: list[dict[str, Any]] = field(default_factory=list)
    pcb_rebuilt_pour_count: int = 0
    datasheet_checks: dict[str, DatasheetFacts] = field(default_factory=dict)
    verified_actions: list[PlannedAction] = field(default_factory=list)
    coverage: dict[str, list[str]] = field(default_factory=dict)
    explanation_zh: str = ""
    approval_plan: dict[str, Any] | None = None
    power_compatibility: dict[str, Any] = field(default_factory=dict)
    rail_evidence: dict[str, dict[str, Any]] = field(default_factory=dict)
    export_failed: bool = False
    gate_checkpoints: dict[str, dict[str, Any]] = field(default_factory=dict)
    failure_diagnostic: dict[str, Any] = field(default_factory=dict)
    teardrop_changes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    net_boundaries: dict[str, Any] = field(default_factory=dict)
    resistor_stress: dict[str, dict[str, Any]] = field(default_factory=dict)
    pcb_map: dict[str, Any] = field(default_factory=dict)
    sensitive_capacitors: dict[str, dict[str, Any]] = field(default_factory=dict)


def parse_chip_swap_arg(spec: str) -> ChipSwapRequest:
    """解析命令行芯片平替参数，格式: `U1:C123456` 或 `U1:C123456:vref=0.6` 或 `U1:C123456:vref=0.6,vout=3.3`."""
    parts = [p.strip() for p in spec.split(":") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"无效的芯片平替参数 '{spec}'，期望格式如 U1:C123456:vref=0.6")
    des = parts[0].upper()
    lcsc = parts[1].upper()
    vref: float | None = None
    vout: float | None = None
    if len(parts) >= 3:
        for kv in parts[2].split(","):
            if "=" not in kv:
                continue
            k, v = kv.split("=", 1)
            k_low = k.strip().lower()
            if k_low == "vref":
                vref = float(v.strip().rstrip("vV"))
            elif k_low == "vout":
                vout = float(v.strip().rstrip("vV"))
    return ChipSwapRequest(designator=des, target_lcsc_id=lcsc, new_vref_v=vref, target_vout_v=vout)


def _ask_mentions(question: str, digest: dict[str, Any]) -> tuple[set[str], set[str]]:
    tokens = set(re.findall(r"(?<![A-Z0-9_])[A-Z]+\d+[A-Z]?(?![A-Z0-9_])", question.upper(), re.ASCII))
    designators = {str(c["designator"]).upper() for c in digest["components"]}
    references = tokens & designators
    targets = {token for token in tokens - references if re.fullmatch(r"C\d{2,}", token)}
    return references, targets


def declared_rail_limits(question, nets, supplied, *, minimums=None):
    """Accept named, explicit design conditions from the caller, never model guesses."""
    limits = dict(supplied or {})
    for net in nets:
        pattern = (r"(?<![A-Za-z0-9_])" + re.escape(net) +
                   r"(?![A-Za-z0-9_])\s*(?:外部)?\s*(?:稳压)?\s*(?:输入|供电)?\s*(?:为|=|:|：)?\s*"
                   r"(\d+(?:\.\d+)?)\s*V\s*(?:±|\+/-)\s*(\d+(?:\.\d+)?)\s*%")
        for nominal, tolerance in re.findall(pattern, question or "", re.I):
            upper = float(nominal) * (1 + float(tolerance) / 100)
            if net in limits and abs(upper - limits[net]) > 1e-6:
                raise ValueError(f"{net} 的外部输入规格相互冲突")
            limits[net] = round(upper, 9)
            if minimums is not None and float(tolerance) <= 100:
                minimums[net] = round(float(nominal) * (1 - float(tolerance) / 100), 9)
    if any(net not in nets or not 0 < abs(v) < 1000 for net, v in limits.items()):
        raise ValueError("供电上界必须对应实际网络，且绝对值须在 0～1000 V 之间")
    return limits


# Fixed-output library parts with reviewed output terminals and operating ceilings.
_FIXED_REGULATOR_OUTPUTS = {
    "C58069": ("L78M05ABDT-TR", "3", 5.2),
    "C6186": ("AMS1117-3.3", "2", 3.4),
}


def qualify_rail_limits(model, decision, question, supplied):
    minimums = {}
    limits = declared_rail_limits(question, model.nets, supplied, minimums=minimums)
    rails = decision.setdefault("rail_voltages", {})
    fixed = {}
    for component in model.components:
        spec = _FIXED_REGULATOR_OUTPUTS.get(component.supplier_part)
        if spec and component.manufacturer_part.upper() == spec[0]:
            net = component.pin_nets.get(spec[1])
            if net in model.nets:
                fixed.setdefault(net, []).append((component.designator, spec[2]))

    missing = set()
    evidence = {}
    for net, endpoints in model.nets.items():
        nominal = infer_net_voltage_from_name(net)
        external = (any(re.match(r"(?:J|P|CN)[0-9]+[.]", ep, re.I) for ep in endpoints)
                    or bool(re.search(r"VIN|VBUS|PWR_IN|VBAT", net, re.I)))
        proposed = rails.get(net)
        upper = None
        detail = None
        if nominal == 0:
            source, upper = "ground_reference", 0.0
        elif net in limits:
            source, upper = "declared_rail_limit", limits[net]
        elif len(fixed.get(net, [])) == 1:
            source = "regulator_output_verified"
            detail, upper = fixed[net][0]
        elif external or net in (decision.get("unknown_supply_nets") or []):
            source = "unverified_external" if external else "unknown_supply"
            missing.add(net)
            rails.pop(net, None)
        else:
            source = "model_inferred" if proposed is not None else "unverified"
        if upper is not None:
            rails[net] = upper
        evidence[net] = {
            "source": source, "nominal_hint_v": nominal, "confirmed_upper_v": upper,
            "confirmed_lower_v": 0.0 if source == "ground_reference" else minimums.get(net),
            "inferred_v": proposed, "regulator": detail,
        }
    decision["unverified_external_nets"] = missing
    decision["rail_evidence"] = evidence


def dc_resistor_delta(pin_nets, rail_evidence):
    """Find a bound on differential voltage, never subtract two upper limits."""
    if len(pin_nets) != 2 or not all(pin_nets.values()):
        return None
    a, b = pin_nets.values()
    if a == b:
        return 0.0
    bounds = [rail_evidence.get(net, {}) for net in (a, b)]
    upper_a, upper_b = (item.get("confirmed_upper_v") for item in bounds)
    if upper_a is None or upper_b is None:
        return None
    minimum_a, minimum_b = (item.get("confirmed_lower_v") for item in bounds)
    if upper_a == 0 or upper_b == 0:
        return max(abs(upper_a), abs(upper_b))
    if upper_a * upper_b < 0:
        return abs(upper_a - upper_b)
    if minimum_a is None or minimum_b is None:
        return None
    return max(abs(upper_a - minimum_b), abs(upper_b - minimum_a))


def feedback_resistor_deltas(components, decision):
    """Resolve existing feedback arms only with a known device and matching physical nets."""
    by_ref = {component.designator.upper(): component for component in components}
    result = {}
    for row in decision.get("feedback_dividers") or []:
        chip = by_ref.get(row.get("regulator_designator", "").upper())
        top = by_ref.get(row.get("r_top_designator", "").upper())
        bottom = by_ref.get(row.get("r_bot_designator", "").upper())
        if chip is None or top is None or bottom is None:
            continue
        spec = CHIP_KNOWLEDGE.get(chip.supplier_part)
        # Known feedback references for stress checks. This table does not authorize a chip swap.
        known_feedback = {"C141836": ("5", 0.6), "C2071044": ("1", 0.8)}
        known = known_feedback.get(chip.supplier_part)
        if known:
            pin, vref = known
        elif spec and spec.vref_v:
            pin = next((str(n) for n, label in enumerate(spec.pin_functions, 1) if label == "FB"), "")
            vref = spec.vref_v
        else:
            continue
        feedback, restored_output = row.get("fb_net"), row.get("vout_net")
        if not feedback or not restored_output or chip.pin_nets.get(pin) != feedback:
            continue
        if set(top.pin_nets.values()) != {feedback, restored_output} or len(bottom.pin_nets) != 2:
            continue
        other = set(bottom.pin_nets.values()) - {feedback}
        if feedback not in bottom.pin_nets.values() or len(other) != 1 or infer_net_voltage_from_name(next(iter(other))) != 0:
            continue
        top_r, bottom_r = map(arm_value, (top, bottom))
        if top_r and bottom_r:
            result[top.designator] = vref * top_r / bottom_r
            result[bottom.designator] = vref
    return result


def identify_sensitive_capacitors(components):
    """Use connected physical pins and nets before considering model-supplied roles."""
    feedback = {}
    outputs = {}
    resets = {}
    power_inputs = set()
    oscillators = {}
    inductors = [c for c in components if re.fullmatch(r"L\d+", c.designator, re.I)
                 and len(set(c.pin_nets.values())) == 2]
    for component in components:
        ref = component.designator.upper()
        if re.fullmatch(r"[XY]\d+", ref) and 2 <= len(component.pin_nets) <= 4:
            for pin, net in component.pin_nets.items():
                if net.upper() not in {"GND", "AGND", "PGND", "VSS", "DGND", "0", "0V"}:
                    oscillators[net] = f"{ref}.{pin}"
        if not re.fullmatch(r"(U|IC)\d+", ref):
            continue
        description = " ".join(str(component.raw_properties.get(key, "")) for key in
                               ("LCSC Part Name", "Description", "Function", "Topology", "Type"))
        regulator = component.supplier_part in CHIP_KNOWLEDGE or re.search(
            r"稳压器|线性稳压|降压型|升压型|低压差|低壓差|\bLDO\b|regulator|low.dropout|DC[-/]DC",
            description, re.I,
        )
        input_nets = {net for pin, net in component.pin_nets.items()
                      if normalize_pin(component.pin_names.get(pin, "")) in {"IN", "VIN", "VDD", "PVIN"}}
        power_inputs.update(input_nets)
        for pin, net in component.pin_nets.items():
            name = normalize_pin(component.pin_names.get(pin, ""))
            pin_id = f"{ref}.{pin} ({name})"
            if name in {"FB", "VFB", "FEEDBACK"}:
                feedback[net] = (ref, pin_id)
            if regulator and name in {"VOUT", "OUT", "VOUT1", "VOUT2"}:
                outputs[net] = (ref, pin_id)
            if name in {"SW", "LX", "PH"}:
                for coil in inductors:
                    coil_nets = set(coil.pin_nets.values())
                    if net in coil_nets and not coil_nets & input_nets:
                        outputs[next(iter(coil_nets - {net}))] = (ref, f"{pin_id} → {coil.designator}")
            if name in {"EN", "CHIPPU", "NRST", "RESET", "RESETN", "RST", "NRESET"}:
                resets[net] = pin_id
    resistors = {frozenset(c.pin_nets.values()) for c in components
                 if re.fullmatch(r"R\d+[A-Z]?", c.designator, re.I)}
    def _is_gnd(n: str) -> bool:
        u = n.upper()
        return u in {"GND", "AGND", "PGND", "VSS", "DGND", "0", "0V", "GNDA", "GNDD", "SGND", "CGND"} or bool(
            re.fullmatch(r"(?:[ADPSCE]?GND|VSS)(?:[_-]?(?:ISO|REF|SYS|PWR|USB|CAN|485|\d+))?", u)
        )
    fb_net_re = re.compile(r"(?:^|_)(?:FB|VFB|FEEDBACK)(?:_|\d|$)", re.I)
    comp_net_re = re.compile(r"(?:^|_)(?:COMP)(?:_|\d|$)", re.I)
    xtal_net_re = re.compile(r"(?:^|_)(?:XTAL|OSC_IN|OSC_OUT|XIN|XOUT)(?:_|\d|$)", re.I)
    rst_net_re = re.compile(r"(?:^|_)(?:CHIP_PU|NRST|NRESET|RST_N|RESET_N)(?:_|\d|$)", re.I)
    roles = {}
    for cap in components:
        if not re.fullmatch(r"C\d+[A-Z]?", cap.designator, re.I) or len(cap.pin_nets) != 2:
            continue
        nets = set(cap.pin_nets.values())
        if len(nets) != 2:
            continue
        anchors = nets & feedback.keys()
        for net in sorted(anchors):
            other = next(iter(nets - {net}))
            if other in outputs and outputs[other][0] == feedback[net][0] and frozenset(nets) in resistors:
                roles[cap.designator] = ("feedback_feedforward", [feedback[net][1], outputs[other][1]],
                                        "核对原厂前馈容值、公差、介质与闭环补偿要求。")
                break
        if cap.designator not in roles and frozenset(nets) in resistors and not any(_is_gnd(n) for n in nets):
            fb_hits = [n for n in sorted(nets) if fb_net_re.search(n)]
            if len(fb_hits) == 1:
                other = next(iter(nets - {fb_hits[0]}))
                roles[cap.designator] = ("feedback_feedforward", [f"net:{fb_hits[0]}", f"net:{other}"],
                                        "与反馈分压上臂并联的前馈电容，核对原厂前馈容值、公差、介质与闭环补偿要求。")
        if cap.designator not in roles and any(comp_net_re.search(n) for n in nets):
            comp_hits = [n for n in sorted(nets) if comp_net_re.search(n)]
            roles[cap.designator] = ("compensation", [f"net:{comp_hits[0]}"],
                                    "开关电源环路补偿网络电容，禁止随意替换容值与介质。")
        if cap.designator not in roles and any(_is_gnd(net) for net in nets):
            for net in sorted(nets):
                if _is_gnd(net):
                    continue
                if net in oscillators or xtal_net_re.search(net):
                    roles[cap.designator] = ("crystal_load", [oscillators.get(net, f"net:{net}")], "核对晶体负载容值、公差和板级寄生参数。")
                    break
                if (net in resets or rst_net_re.search(net)) and net not in power_inputs:
                    roles[cap.designator] = ("startup_reset_rc", [resets.get(net, f"net:{net}")], "核对启动和复位时序、容差及实际充放电时间。")
                    break
                if net in outputs and (parse_capacitance_farads(cap.value) or 0) >= 0.999e-6:
                    roles[cap.designator] = ("regulator_output_bulk", [outputs[net][1]],
                                            "按两颗具体料号复核工作偏压下的有效容值、纹波、ESR 和稳压器稳定性要求。")
                    break
    return {c.designator: {"review_required": True, "sensitive_role": roles[c.designator][0],
                            "anchors": roles[c.designator][1], "review_conditions": roles[c.designator][2],
                            "schematic_name": c.schematic_name, "page_name": c.page_name,
                            "pin_nets": c.pin_nets}
            for c in components if c.designator in roles}


def execution_scope(question, digest, *, groups=None):
    auth = authorize(question, digest, groups=groups)
    if not auth.write_intent:
        return "inspect_only", auth.allowed_designators
    if auth.allowed_designators:
        return "target_designators", auth.allowed_designators
    return "full_board", set()


def passive_kind(designator: str) -> str | None:
    match = re.fullmatch(r"([CR])\d+[A-Z]?", designator, re.I)
    if match:
        return "capacitor" if match[1].upper() == "C" else "resistor"
    return None


def live_bom(info):
    bom = {}
    for row in info["components"]:
        key = (row["schematicName"], row["pageName"], row["designator"])
        props = row["properties"]
        if key in bom:
            # Ambiguous references are excluded from planning. Keep their
            # independent BOM entries so pre/post diff can still protect them.
            key = (*key, row["primitiveId"])
        bom[key] = (props.get("Supplier Part", ""), props.get("JLCPCB Part Class", ""))
    return bom


class GateRegression(ValueError):
    def __init__(self, stage, message, differences):
        super().__init__(message)
        self.diagnostic = {"failure_stage": stage, "message": message, "differences": differences}


def multiset_difference(before, after, identity):
    def index(rows):
        result = {}
        for row in rows:
            result.setdefault(identity(row), []).append(row)
        return result

    old, new = index(before), index(after)
    return {
        "added": [row for key, entries in new.items() for row in entries[len(old.get(key, ())):]],
        "removed": [row for key, entries in old.items() for row in entries[len(new.get(key, ())):]],
    }


def check_drc_regression(before: DrcSnapshot, after: DrcSnapshot, *,
                         before_pads=None, after_pads=None, stage="after_save", require_same_counts=False):
    def sch_identity(row):
        fields = {key: value for key, value in row.items() if key not in {"id", "uuid", "primitives"}}
        fields["primitives"] = sorted(
            json.dumps(primitive, sort_keys=True) for primitive in row.get("primitives") or ()
        )
        return json.dumps(fields, sort_keys=True)

    def annotated(rows, pads):
        return [{**row, "pad_identity": pads.get((row.get("board"), row.get("obj1")))}
                if pads and row.get("obj1Type") in {"SMD Pad", "Through Hole Pad"} and not row.get("obj2")
                and (row.get("board"), row.get("obj1")) in pads else row for row in rows]

    differences = {
        "sch_errors": multiset_difference(before.sch_errors, after.sch_errors, sch_identity),
        "sch_warnings": multiset_difference(before.sch_warnings, after.sch_warnings, sch_identity),
        "pcb_violations": multiset_difference(annotated(before.pcb_violations, before_pads),
                                               annotated(after.pcb_violations, after_pads), violation_key),
        "ratlines_by_board": [{"board": board, "before": before.pcb_ratlines_by_board.get(board),
                               "after": after.pcb_ratlines_by_board.get(board)}
                              for board in sorted(before.pcb_ratlines_by_board.keys()
                                                  | after.pcb_ratlines_by_board.keys())
                              if before.pcb_ratlines_by_board.get(board) != after.pcb_ratlines_by_board.get(board)],
    }
    counts = {key: [getattr(before, key), getattr(after, key)] for key in
              ("sch_error_count", "pcb_violation_count", "pcb_ratline_count")
              if getattr(before, key) != getattr(after, key)}
    if (any(item["added"] for key, item in differences.items() if key != "ratlines_by_board")
        or any(new > old or require_same_counts for old, new in counts.values())
        or any(item["before"] is None or item["after"] is None or item["after"] > item["before"]
               for item in differences["ratlines_by_board"])):
        differences["counts"] = counts
        message = "出现新的 ERC/PCB DRC 项、飞线增加或重开门禁不一致"
        if "pcb_ratline_count" in counts:
            old, new = counts["pcb_ratline_count"]
            message += f"（飞线: {old}->{new}）"
        raise GateRegression(stage, message, differences)
    return differences


def reconcile(planned, applied, before, after):
    expected = {(a.schematic_name, a.page_name, a.designator): a.new_supplier_part for a in planned}
    actual = {(r["schematicName"], r["pageName"], r["designator"]): r["supplierPart"] for r in applied}
    if len(expected) != len(planned) or len(actual) != len(applied) or actual != expected:
        raise ValueError("写入回读与计划的图页、位号、目标料号不符")
    old, new = live_bom(before), live_bom(after)
    changed = {key: new[key][0] for key in old.keys() & new.keys() if old[key] != new[key]}
    added, removed = new.keys() - old.keys(), old.keys() - new.keys()
    if added or removed or changed != expected:
        mismatched = {key for key in expected.keys() | changed.keys() if expected.get(key) != changed.get(key)}
        differences = [
            {"schematic_name": key[0], "page_name": key[1], "designator": key[2],
             "expected_lcsc": expected.get(key, old.get(key, (None,))[0]),
             "readback_lcsc": new.get(key, (None,))[0]}
            for key in sorted(added | removed | mismatched)
        ]
        raise GateRegression("after_reopen", "整板 BOM 出现缺失、额外或错误改动", {"bom": differences})
    def nets_by_designator(info):
        grouped = {}
        for net, endpoints in info["nets"].items():
            for ep in endpoints:
                ref, _, pin = ep.rpartition(".")
                grouped.setdefault(ref, set()).add((pin, net))
        return grouped
    before_nets, after_nets = nets_by_designator(before), nets_by_designator(after)
    for a in planned:
        if new[a.schematic_name, a.page_name, a.designator][1] != a.new_part_class:
            raise ValueError(f"{a.designator} 回读物料类别不符")
        old_pins = before_nets.get(a.designator, set())
        if old_pins != after_nets.get(a.designator, set()) or (a.pin_nets and not old_pins):
            raise ValueError(f"{a.designator} 保存后引脚网络不符")


def _validate_ask_scope(
    plan: dict[str, Any], designators: set[str], references: set[str], targets: set[str],
) -> dict[str, Any]:
    validate_ask_plan(plan)
    for swap in plan["chip_swaps"]:
        designator, lcsc = swap["designator"].upper(), swap["target_lcsc_id"].upper()
        if designator not in designators:
            raise ValueError(f"工程中不存在平替位号 {designator}")
        if not references or not targets:
            raise ValueError(
                "芯片写入需要明确目标位号与 C 编号；用户未指定芯片平替目标时请将 chip_swaps 设为 []（基础库降本仅需 run_basic_costdown=true）"
            )
        if designator not in references:
            raise ValueError(f"平替位号 {designator} 超出用户明确提及的位号")
        if targets and lcsc not in targets:
            raise ValueError(f"平替料号 {lcsc} 超出用户明确提及的 C 编号")
    return plan


@contextmanager
def read_only_project(path):
    """The native editor can migrate legacy manifest metadata on open."""
    directory, manifest = resolve_eprj3_dir(path)
    original = manifest.read_bytes()
    if not isinstance(json.loads(original).get("config"), str):
        yield directory
        return
    with TemporaryDirectory(prefix=".jlc-legacy-read-", dir=directory.parent) as temporary:
        copied = Path(temporary) / directory.name
        shutil.copytree(directory, copied)
        yield copied


class EcoRefactorAgent:
    """面向 `.eprj3` 的拓扑感知降本与芯片平替主控智能体."""

    def __init__(
        self,
        bridge: LcedaCliBridge | None = None,
        router: LlmRouter | None = None,
    ) -> None:
        self.bridge = bridge or LcedaCliBridge()
        self.router = router or LlmRouter()
        self.progress = lambda stage: None
        self.plan_summary = {}

    def inspect_only(
        self,
        project_path: str | Path,
        *,
        headless: bool = True,
    ) -> dict[str, Any]:
        """仅提取 `.eprj3` 极简拓扑摘要 JSON（供 Google Antigravity / Claude Code 等 Agent 宿主直接阅读推理）."""
        self.bridge.doctor()
        self.bridge.ensure_half_offline_mode()
        with read_only_project(project_path) as readable:
            model = load_eprj3_project(readable)
            session_id, created_by_cli, live_info = open_inspected(self.bridge, model.project_dir, headless=headless)
            try:
                merge_cli_topology_into_model(
                    model, cli_components=live_info["components"], netlist_connections=live_info["nets"],
                )
                digest = build_llm_topology_digest(model)
                if live_info.get("net_boundaries"):
                    digest["net_boundaries"] = live_info["net_boundaries"]
                return digest
            finally:
                if created_by_cli:
                    self.bridge.close_session(session_id, destroy=True)

    def ask(
        self,
        project_path: str | Path,
        question: str,
        *,
        datasheet: str | Path | None = None,
        fetch_datasheet: bool = False,
        plan_file: str | Path | None = None,
        dry_run: bool = False,
        headless: bool = True,
        rail_limits: dict[str, float] | None = None,
        preserve_pours: bool = False,
    ) -> RefactorReport:
        """Plan a natural-language request and run it through the same transaction."""
        if not question.strip():
            raise ValueError("ask 需要非空的自然语言需求")
        return self.run(
            project_path, question=question, plan_file=plan_file, datasheet=datasheet,
            fetch_datasheet=fetch_datasheet, dry_run=dry_run, headless=headless, rail_limits=rail_limits,
            preserve_pours=preserve_pours,
        )

    def plan(self, project_path: str | Path, **kwargs) -> dict[str, Any]:
        with read_only_project(project_path) as readable:
            work = ProjectSnapshot(readable)
            original = work.manifest_path.read_bytes()
            report = self.run(readable, dry_run=True, freeze_approval=True, **kwargs)
            plan = report.approval_plan
            assert plan is not None
            if work.compute_tree_digest(legacy_manifest=original) != plan["project_sha256"]:
                raise ValueError("STALE_PROJECT_PLAN：规划期间工程文件发生变化，请重新规划")
        if ProjectSnapshot(project_path).compute_tree_digest() != plan["project_sha256"]:
            raise ValueError("STALE_PROJECT_PLAN：规划期间工程文件发生变化，请重新规划")
        return plan

    def apply(self, project_path: str | Path, approval_file: str | Path, *,
              approve_groups=(), approve_all: bool = False, only_groups=(),
              only_skus=(), ack_reviews=(), selection_file=None) -> RefactorReport:
        if selection_file is not None:
            from jlc_eco_refactor.review import load_selection
            if any((approve_groups, approve_all, only_groups, only_skus, ack_reviews)):
                raise ValueError("--selection-file 与其他审批参数互斥")
            selection = load_selection(approval_file, selection_file)
        else:
            selection = load_approval(approval_file, approve_groups, approve_all, only_ids=only_groups,
                                      only_skus=only_skus, ack_reviews=ack_reviews)
        directory, manifest = resolve_eprj3_dir(project_path)
        snapshot = ProjectSnapshot(directory)
        if (manifest.name != selection.plan["project_manifest"]
            or snapshot.compute_tree_digest() != selection.plan["project_sha256"]):
            raise ValueError("STALE_PROJECT_PLAN：工程文件已变化，请重新生成审批单")
        if not selection.groups:
            return RefactorReport(
                manifest.stem, directory.as_posix(), False, False, selection.audit(), {},
                explanation_zh="没有获批的审批组，实际写入 0 件。",
            )
        if "rail_evidence" not in selection.plan or selection.plan.get("resistor_stress_revision") != 1:
            raise ValueError("APPROVAL_REPLAN_REQUIRED：请用 v0.7 重新冻结供电与电阻应力证据")
        if selection.plan.get("sensitive_capacitor_revision") != 1:
            raise ValueError("APPROVAL_REPLAN_REQUIRED：请用 v0.8 重新识别敏感电容和介质温区")
        return self.run(project_path, frozen_selection=selection, preserve_pours=selection.plan["preserve_pours"])

    def run(
        self,
        project_path: str | Path,
        *,
        chip_swaps: list[ChipSwapRequest] | None = None,
        dry_run: bool = False,
        use_offline_heuristic: bool = False,
        decision_file: str | Path | None = None,
        question: str | None = None,
        plan_file: str | Path | None = None,
        datasheet: str | Path | None = None,
        fetch_datasheet: bool = False,
        headless: bool = True,
        rail_limits: dict[str, float] | None = None,
        preserve_pours: bool = False,
        freeze_approval: bool = False,
        proposal_refs: set[str] | None = None,
        frozen_selection: ApprovalSelection | None = None,
        locked_targets: tuple[dict[str, str], str] | None = None,
    ) -> RefactorReport:
        if proposal_refs and (not dry_run or not freeze_approval or not question or chip_swaps or plan_file or
                              use_offline_heuristic or decision_file or frozen_selection or locked_targets):
            raise ValueError('IC_PROPOSAL_PREVIEW_ONLY')
        proposals = {}
        if locked_targets is not None and (not dry_run or not freeze_approval or not use_offline_heuristic
                                           or chip_swaps or question or plan_file or frozen_selection):
            raise ValueError("LOCKED_PLAN_ONLY")
        if datasheet is not None and len({s.target_lcsc_id.upper() for s in chip_swaps or []}) > 1:
            raise ValueError("一份本地 --datasheet 应对应一个目标芯片料号")
        self.bridge.doctor()
        self.bridge.ensure_half_offline_mode()

        model = load_eprj3_project(project_path)
        snapshot = ProjectSnapshot(model.project_dir)
        keep_snapshot = False
        draft_sha = snapshot.compute_tree_digest() if freeze_approval else None
        legacy_manifest = None
        if not dry_run and isinstance(model.manifest.get("config"), str):
            legacy_manifest = model.manifest_path.read_bytes()
            snapshot.create()
        created_by_cli = False
        rolled_back = False
        verified = []
        try:
            session_id, created_by_cli, live_info = open_inspected(self.bridge, model.project_dir, headless=headless)
            project_id = str(live_info["projectId"])
            before_drc: DrcSnapshot = live_info["drc"]

            merge_cli_topology_into_model(
                model,
                cli_components=live_info["components"],
                netlist_connections=live_info["nets"],
            )
            user_targets = {}
            auth = None
            approved_records = []
            boundaries = live_info.get("net_boundaries", {})
            ambiguous = {ep.rpartition(".")[0].upper() for owners in boundaries.values()
                         for endpoints in owners.values() for ep in endpoints}
            from .electrical_guard import protection_groups
            sensitive = identify_sensitive_capacitors(model.components)
            exclusions = protection_groups(model.components, sensitive)
            resistor_stress = {}
            if frozen_selection is not None:
                resistor_stress = frozen_selection.plan.get("resistor_stress", {})
                approved_records = [action for group in frozen_selection.groups for action in group["actions"]]
                planned = [_approved_action(record) for record in approved_records]
                divider_logs = [group["divider"] for group in frozen_selection.groups if group["divider"] is not None]
                # The serialized rail map includes ceilings, not model setpoints.
                decision = {"rail_voltages": {}}
                frozen = frozen_selection.plan
                question = frozen.get("scope_question")
                if question:
                    digest = build_llm_topology_digest(model)
                    auth = authorize(question, digest, groups=exclusions)
                    # Only individually acknowledged, sealed proposals can supply a missing target.
                    proposed = frozen.get('ic_proposals', {})
                    mentions = _ask_mentions(question, digest)[0] if proposed else set()
                    for a in planned:
                        if (a.role == ptp.ROLE and a.designator in frozen_selection.acknowledged_reviews
                                and a.designator in mentions
                                and proposed.get(a.designator) == a.new_supplier_part
                                and a.designator not in auth.explicit_chip_target_pairs):
                            auth = replace(auth, explicit_chip_target_pairs={**auth.explicit_chip_target_pairs,
                                                                            a.designator: a.new_supplier_part})
                user_targets = frozen.get("explicit_output_targets", {})
                if auth and any(auth.allowed_output_changes.get(ref) != v for ref, v in user_targets.items()):
                    raise ValueError("TARGET_VOUT_CONFLICT")
                qualify_rail_limits(model, decision, question, frozen.get("declared_limits"))
                llm_audit = frozen_selection.audit()
                risks = [InterceptedRisk(**risk) for risk in frozen_selection.plan["intercepted_risks"]]
                datasheet_checks = {}
                explanation_zh = "仅执行审批单中已批准的冻结动作。"
                live_components = {(component.schematic_name, component.page_name, component.designator): component
                                   for component in model.components}
                for group in frozen_selection.groups:
                    if group["kind"] == "chip_swap_bundle" and group["divider"] is None:
                        chip = group["actions"][0]
                        old = CHIP_KNOWLEDGE.get(chip["old_supplier_part"])
                        target = CHIP_KNOWLEDGE.get(chip["target_lcsc_id"])
                        if target and (not old or old.vref_v != target.vref_v):
                            raise ValueError("INVALID_APPROVAL_PLAN：跨 Vref 平替不得缺少分压动作")
                if frozen_selection.selection_sha256:
                    frozen_bom = {tuple(k): tuple(v) for k, v in frozen["board_bom"]}
                    if live_bom(live_info) != frozen_bom:
                        raise ValueError("STALE_PROJECT_PLAN：实时整板 BOM 与选择单不一致")
                for sku in frozen_selection.selected_skus:
                    instances = {key for key, part in live_bom(live_info).items() if part == (sku, "Extended Part")}
                    approved = {(a.schematic_name, a.page_name, a.designator) for a in planned
                                if a.old_supplier_part == sku and a.old_part_class == "Extended Part"}
                    if not instances or approved != instances:
                        raise ValueError(f"SKU_BUNDLE_INCOMPLETE：{sku} 批准动作与实时整板 BOM 不一致")
                for action in planned:
                    if action.designator in sensitive and action.designator not in frozen_selection.acknowledged_reviews:
                        raise ValueError(f"CAPACITOR_REVIEW_REQUIRED：{action.designator} 实时拓扑需要复核")
                    if action.designator.upper() in ambiguous:
                        raise ValueError(f"SCHEMATIC_NET_BOUNDARY：{action.designator} 涉及独立原理图同名网络，请重新规划")
                    source = live_components.get((action.schematic_name, action.page_name, action.designator))
                    if (source is None or source.primitive_id != action.primitive_id
                        or source.supplier_part != action.old_supplier_part or source.pin_nets != action.pin_nets):
                        raise ValueError(f"STALE_PROJECT_PLAN：{action.designator} 实时器件或引脚与计划不符")
            else:
                self.progress('rails')
                digest = build_llm_topology_digest(model)
                if freeze_approval:
                    declared_rail_limits(question, model.nets, rail_limits)
                self.progress('analysis')
                library: dict[str, dict[str, Any]] = {}
                library_facts: dict[str, DatasheetFacts] = {}
                explanation_zh = ""
                run_basic_costdown = True
                auth = authorize(question, digest, groups=exclusions) if question else None
                scope, allowed = execution_scope(question, digest, groups=exclusions) if question else ("full_board", set())
                if scope == "inspect_only":
                    dry_run = True
                if proposal_refs:
                    supported = {c.designator for c in model.components if ptp.source_kind(c) in ptp.CHECKS
                                 and c.supplier_part not in CHIP_KNOWLEDGE}
                    mentions, targets = _ask_mentions(question, digest)
                    if targets or not proposal_refs <= (supported & mentions) or auth.allowed_output_changes:
                        raise ValueError('IC_PROPOSAL_SCOPE')
                    for ref in proposal_refs:
                        auth.check(ref)
                request_digest = None
                if (len(digest["components"]) > LARGE_BOARD_COMPONENT_THRESHOLD
                    and not (use_offline_heuristic or decision_file or plan_file)):
                    request_digest = prune_llm_topology_digest(
                        model, digest,
                        rail_limits=declared_rail_limits(question, model.nets, rail_limits),
                        target_designators=allowed | {item.designator for item in chip_swaps or []},
                        sensitive_designators=sensitive,
                    )
                if question is not None and not (freeze_approval and (decision_file is not None or use_offline_heuristic)):
                    decision, llm_audit, library, library_facts = self._plan_ask(
                        session_id, digest, question, plan_file, datasheet, fetch_datasheet,
                        request_digest=request_digest, proposal_refs=proposal_refs,
                    )
                    if proposal_refs:
                        proposals = {s['designator'].upper(): s['target_lcsc_id'].upper() for s in decision['chip_swaps']}
                        auth = replace(auth, explicit_chip_target_pairs=proposals)
                    for swap in decision["chip_swaps"]:
                        ref = swap["designator"].upper()
                        auth.check(ref, swap["target_lcsc_id"].upper())
                        if swap.get("target_vout_v") is not None and not any(
                            d["regulator_designator"].upper() == ref for d in decision.get("feedback_dividers", [])
                        ):
                            raise ValueError("ORIGINAL_VOUT_UNVERIFIED")
                        for row in decision.get("feedback_dividers", []):
                            if row["regulator_designator"].upper() == ref and swap.get("target_vout_v") is not None:
                                row["model_target"] = swap["target_vout_v"]
                    requested_swaps = [
                        ChipSwapRequest(
                            item["designator"].upper(), item["target_lcsc_id"].upper(),
                            item.get("new_vref_v"), auth.allowed_output_changes.get(item["designator"].upper()),
                        )
                        for item in decision["chip_swaps"]
                    ]
                    if freeze_approval and chip_swaps:
                        if requested_swaps:
                            raise ValueError("请在宿主计划与 --swap-chip 之间选择一个芯片平替来源")
                    else:
                        chip_swaps = requested_swaps
                    if datasheet is not None and len({s.target_lcsc_id for s in chip_swaps}) > 1:
                        raise ValueError("一份本地 --datasheet 应对应一个目标芯片料号")
                    run_basic_costdown = decision["run_basic_costdown"]
                    explanation_zh = decision["explanation_zh"]
                elif decision_file is not None:
                    raw_dec = json.loads(Path(decision_file).read_text(encoding="utf-8"))
                    decision, llm_audit = self._host_decision(raw_dec, digest)
                elif use_offline_heuristic:
                    decision, llm_audit = offline_topology(digest)
                else:
                    swap_desc = ", ".join(
                        f"{s.designator}->{s.target_lcsc_id}(vref={s.new_vref_v})" for s in (chip_swaps or [])
                    )
                    decision, llm_audit = self.router.analyze_topology(
                        digest,
                        extra_instruction=swap_desc,
                        use_offline_heuristic=use_offline_heuristic,
                        request_digest=request_digest,
                    )

                self.progress('guards')
                qualify_rail_limits(model, decision, question, rail_limits)
                decision["resistor_stress"] = resistor_stress
                decision["_physical_parts"] = model.components

                planned: list[PlannedAction] = []
                risks: list[InterceptedRisk] = []
                divider_logs: list[dict[str, Any]] = []
                handled_designators: set[str] = set()
                datasheet_checks: dict[str, DatasheetFacts] = {}

                reference_counts = Counter(c.designator.upper() for c in model.components)
                unbound = {row["designator"].upper() for row in live_info["components"]
                           if row.get("pinCoords") == []}
                in_scope = allowed if scope == "target_designators" else reference_counts.keys()
                if locked_targets is not None:
                    from .studio.planning import resolve_locks
                    resolved = resolve_locks(model.components, *locked_targets)
                    in_scope = set(resolved[0]) | set(resolved[1])
                for ref in sorted(set(in_scope) & unbound):
                    risks.append(InterceptedRisk(
                        ref, "SOURCE_SYMBOL_UNVERIFIED", "HIGH",
                        "原理图未取得器件引脚几何，可能缺少旧版符号绑定。",
                        "在 EDA 中补齐原符号绑定后再尝试替换。",
                    ))
                for ref in sorted(set(in_scope) & ambiguous):
                    risks.append(InterceptedRisk(
                        ref, "SCHEMATIC_NET_BOUNDARY", "HIGH",
                        "该位号接在独立原理图的同名网络上，已隔离网络并暂缓替换。",
                        "核对网络所属原理图，确认每个电源域和 PCB 归属。",
                    ))
                eligible = [c for c in model.components if reference_counts[c.designator.upper()] == 1
                            and c.designator.upper() not in unbound | ambiguous]
                for ref, count in reference_counts.items():
                    if count > 1 and (locked_targets is None or ref in in_scope):
                        risks.append(InterceptedRisk(ref, "DESIGNATOR_UNVERIFIED", "HIGH",
                                                     "位号跨器件重复，无法唯一归属网络及 PCB。", "重编位号后再试。"))

                self.progress('library')
                # 1. 处理显式指定的芯片国产平替 + 外围反馈分压电阻联动重构
                for req in chip_swaps or []:
                    if auth:
                        auth.check(req.designator.upper(), req.target_lcsc_id.upper())
                    if reference_counts[req.designator.upper()] > 1 or req.designator.upper() in unbound | ambiguous:
                        continue
                    if req.target_vout_v is not None:
                        user_targets[req.designator] = req.target_vout_v
                    self._plan_chip_swap(
                        pcb_files=model.pcb_files,
                        session_id=session_id,
                        components=eligible,
                        decision=decision,
                        req=req,
                        planned=planned,
                        risks=risks,
                        divider_logs=divider_logs,
                        handled_designators=handled_designators,
                        datasheet=datasheet,
                        fetch_datasheet=fetch_datasheet,
                        datasheet_checks=datasheet_checks,
                        library_device=library.get(req.target_lcsc_id),
                        prefetched_facts=library_facts.get(req.target_lcsc_id),
                    )

                decision["feedback_delta_v"] = feedback_resistor_deltas(eligible, decision)

                # 2. 处理全板无源扩展库器件的拓扑耐压/精度感知嘉立创基础库降本替换
                if locked_targets is not None:
                    from .studio.planning import plan_locks
                    planned, locked_devices, locks = plan_locks(
                        self, session_id, model.components, eligible, decision, exclusions,
                        sensitive, resolved, risks)
                elif run_basic_costdown:
                    self._plan_passive_basic_replacements(
                        session_id=session_id,
                        components=[c for c in eligible if (scope != "target_designators" or c.designator in allowed)
                                    and (not auth or c.designator not in auth.excluded_designators)],
                        decision=decision,
                        planned=planned,
                        risks=risks,
                        handled_designators=handled_designators,
                        sensitive=sensitive, resistor_stress=resistor_stress,
                    )

                if auth and auth.write_intent:
                    for action in planned:
                        auth.check(action.designator.upper())
                if freeze_approval and scope == "inspect_only":
                    planned.clear()
                    divider_logs.clear()
                if scope == "target_designators" and any(a.designator not in allowed for a in planned):
                    raise ValueError("写入计划波及授权范围外的位号")
            if frozen_selection is None and not dry_run:
                for action in planned:
                    if action.review_required:
                        risks.append(InterceptedRisk(
                            action.designator, "IC_REVIEW_REQUIRED" if action.role == ptp.ROLE else "CAPACITOR_REVIEW_REQUIRED", "HIGH",
                            f"{action.sensitive_role} 需要位置级人工复核。",
                            action.review_evidence["review_conditions"] + "请使用 plan → apply 确认复核。",
                        ))
                planned = [action for action in planned if not action.review_required]
            final_info = live_info
            after_drc = before_drc
            checkpoints = {stage: {"observed": False} for stage in
                           ("baseline", "after_save", "after_reopen", "after_rollback")}
            checkpoints["baseline"] = {"observed": True, "drc": asdict(before_drc)}
            pcb_map = {}
            failure_diagnostic = {}
            teardrop_changes = {}
            expected_files = expected_validation_files(model.project_dir)
            fmt_reports: list[dict[str, Any]] = []
            pcb_placement_checks: list[dict[str, Any]] = []
            pcb_rebuilt_pour_count = 0

            def power_checks(library):
                return {d["regulator"]: evaluate(model.components, planned, library, decision["rail_evidence"], d)
                        for d in divider_logs}

            power = {}
            if not dry_run and planned:
                if not created_by_cli:
                    raise ValueError("工程已在编辑器打开。请关闭该工程或在副本上执行写入，以便失败时安全回滚。")
                if preserve_pours and any(a.role in ("regulator_chip_swap", ptp.ROLE) for a in planned):
                    raise ValueError("保留原覆铜模式仅支持阻容换料")
                baseline = Board.capture(model.pcb_files, planned, preserve_pours)
                protected = set(sensitive) | (auth.excluded_designators if auth else set())
                pcb_map = baseline.picture(protected)
                teardrop_baseline = saved_teardrops(model.pcb_files) if preserve_pours else None
                drc_pads = saved_pad_identities(model.pcb_files) if before_drc.pcb_violations else None
                fresh = self.bridge.refresh_planned_library_devices(
                    session_id, sorted({a.new_supplier_part for a in planned})
                )
                for a in planned:
                    device = fresh[a.new_supplier_part]
                    props = device["otherProperty"]
                    if (device.get("name") != a.new_device_name or device.get("libraryUuid") != a.new_library_uuid
                        or props.get("JLCPCB Part Class") != a.new_part_class
                        or (a.role not in ("regulator_chip_swap", ptp.ROLE) and props.get("Value") != a.new_value)):
                        raise ValueError(f"TARGET_LIBRARY_DRIFT：{a.designator} 目标料库属性已变化，请重新规划")
                if frozen_selection is not None:
                    for record in approved_records:
                        device = fresh[record["target_lcsc_id"]]
                        if fingerprint(device) != record["target_library_sha256"]:
                            raise ValueError(f"TARGET_LIBRARY_DRIFT：{record['designator']} 官方库参数已变化")
                    current = (snapshot.compute_tree_digest(legacy_manifest=legacy_manifest) if legacy_manifest is not None
                               else snapshot.compute_tree_digest())
                    if current != frozen_selection.plan["project_sha256"]:
                        raise ValueError("STALE_PROJECT_PLAN：应用前工程文件发生变化")
                if auth:
                    for a in planned:
                        auth.check(a.designator, a.new_supplier_part if a.role in ("regulator_chip_swap", ptp.ROLE) else None)
                if frozen_selection and "locked_targets" in frozen_selection.plan:
                    from .studio.planning import check_lock
                    for a in planned:
                        c = live_components[a.schematic_name, a.page_name, a.designator]
                        issue = check_lock(c, fresh[a.new_supplier_part], a.role, exclusions,
                                           model.components, decision["rail_evidence"])
                        if issue:
                            raise ValueError(f"{issue} {a.designator}")
                for a in planned:
                    if a.role == ptp.ROLE:
                        if not frozen_selection or a.designator not in frozen_selection.acknowledged_reviews:
                            raise ValueError('IC_REVIEW_REQUIRED')
                        src = live_components[a.schematic_name, a.page_name, a.designator]
                        ptp.recheck(self.bridge, session_id, src, a, fresh[a.new_supplier_part],
                                    decision['rail_evidence'], baseline)
                verify_write(model.components, planned, fresh, decision["rail_evidence"], divider_logs,
                             user_targets, dynamic=decision.get("_verified_dynamic"))
                power = power_checks(fresh)
                for ref, result in power.items():
                    if result["status"] == BLOCK:
                        raise ValueError(f"POWER_COMPATIBILITY_BLOCK {ref} {result['summary']}")
                if snapshot.snapshot_dir is None:
                    snapshot.create()
                if frozen_selection is not None and snapshot.before_digest != frozen_selection.plan["project_sha256"]:
                    raise ValueError("STALE_PROJECT_PLAN：创建快照期间工程发生变化")
                replace_payload = [
                    {
                        "designator": act.designator,
                        "schematicName": act.schematic_name,
                        "pageName": act.page_name,
                        "primitiveId": act.primitive_id,
                        "libraryUuid": act.new_library_uuid,
                        "name": act.new_device_name,
                        "targetLcscId": act.new_supplier_part,
                        "pinNets": act.pin_nets,
                        "alignPcbPads": act.align_pcb_pads,
                        **({"noConnectPins": [p["number"] for p in act.review_evidence["pins"]
                                              if p["function"] == "NC" and not act.pin_nets.get(p["number"])]}
                           if act.role == ptp.ROLE else {}),
                    }
                    for act in planned
                ]
                failure_stage = "after_save"
                try:
                    page_meta_origins = capture_tied_page_meta_origins(model.schematic_files)
                    exec_res = self.bridge.execute_replacements_and_sync(
                        session_id=session_id,
                        project_id=project_id,
                        replacements=replace_payload,
                        sync_pcb=bool(model.pcb_files), rebuild_copper=not preserve_pours,
                    )
                    after_drc = exec_res["drc"]
                    checkpoints[failure_stage] = {"observed": True, "drc": asdict(after_drc)}
                    pcb_placement_checks = exec_res.get("pcb_placement_checks", [])
                    pcb_rebuilt_pour_count = exec_res.get("pcb_rebuilt_pour_count", 0)
                    if self.bridge.close_session(session_id, destroy=True) is not True:
                        raise ValueError("保存会话未关闭，无法复核磁盘工程")
                    created_by_cli = False
                    anchored_pages = restore_tied_page_meta_origins(page_meta_origins, model.project_dir)
                    if anchored_pages:
                        checkpoints[failure_stage]["page_order_anchors"] = anchored_pages
                    fmt_reports = self.bridge.validate_eprj3_sources(model.project_dir)
                    fmt = format_validation_summary(fmt_reports, expected_files)
                    checkpoints[failure_stage]["format"] = {**fmt, "files": fmt_reports}
                    if teardrop_baseline is not None:
                        teardrop_changes = multiset_difference(
                            teardrop_baseline, saved_teardrops(model.pcb_files),
                            lambda row: json.dumps(row, sort_keys=True),
                        )
                    updated_pads = saved_pad_identities(model.pcb_files) if after_drc.pcb_violations else None
                    check_drc_regression(before_drc, after_drc, before_pads=drc_pads, after_pads=updated_pads)
                    if not fmt["ok"]:
                        raise GateRegression(failure_stage, "源文件格式回读缺失或校验失败", fmt)
                    failure_stage = "after_reopen"
                    session_id, created_by_cli, readback = open_inspected(
                        self.bridge, model.project_dir, headless=headless, require_new=True)
                    reopened_drc = readback["drc"]
                    save_drc, after_drc = after_drc, reopened_drc
                    checkpoints[failure_stage] = {"observed": True, "drc": asdict(reopened_drc)}
                    reopened_pads = saved_pad_identities(model.pcb_files) if reopened_drc.pcb_violations else None
                    check_drc_regression(before_drc, reopened_drc, before_pads=drc_pads,
                                         after_pads=reopened_pads, stage=failure_stage)
                    check_drc_regression(save_drc, reopened_drc, before_pads=updated_pads,
                                         after_pads=reopened_pads, stage=failure_stage, require_same_counts=True)
                    reconcile(planned, exec_res["applied"], live_info, readback)
                    compare_schematic(live_info, readback, planned, fresh)
                    reopened = Board.capture(model.pcb_files, planned, preserve_pours)
                    checkpoints[failure_stage]["equivalence"] = baseline.verify(reopened)
                    pcb_map = baseline.picture(protected, reopened)
                    if teardrop_baseline is not None:
                        teardrop_changes = multiset_difference(
                            teardrop_baseline, saved_teardrops(model.pcb_files),
                            lambda row: json.dumps(row, sort_keys=True),
                        )
                    for result in power.values():
                        attach_contacts(result, checkpoints[failure_stage]["equivalence"], pcb_placement_checks)
                    verified = list(planned)
                    final_info = readback
                except Exception as exc:
                    failure_diagnostic = getattr(exc, "diagnostic", {
                        "failure_stage": failure_stage, "message": str(exc), "differences": {},
                    })
                    keep_snapshot = True
                    if created_by_cli:
                        created_by_cli = False
                        try:
                            released = self.bridge.close_session(session_id, destroy=True)
                        except Exception:
                            released = False
                        if released is not True:
                            raise RuntimeError(f"会话未确认释放，存在恢复风险，未覆盖磁盘，保留快照 {snapshot.snapshot_dir}") from exc
                    elif failure_stage == "after_reopen":
                        raise RuntimeError(f"重开会话归属不明，存在恢复风险，保留快照 {snapshot.snapshot_dir}") from exc
                    try:
                        if not snapshot.rollback():
                            raise RuntimeError("回滚后的工程校验不一致")
                    except (OSError, RuntimeError) as recovery:
                        raise RuntimeError(
                            f"写入失败：{exc}；回滚失败：{recovery}；已保留备份：{snapshot.snapshot_dir}"
                        ) from None
                    keep_snapshot = False
                    rolled_back = True
                    checkpoints["after_rollback"] = {
                        "observed": True, "evidence": "restored_source_sha256",
                        "project_sha256": snapshot.before_digest, "drc": asdict(before_drc),
                    }
                    risks.append(
                        InterceptedRisk(
                            designator="PROJECT",
                            code="TRANSACTION_ROLLED_BACK",
                            severity="CRITICAL",
                            message=f"写入或闭环核验未通过，已自动回滚保持原 .eprj3 完好: {exc}",
                            recommendation="请检查目标替代物料引脚定义与版图间距约束后重试。",
                        )
                    )
            else:
                fmt_reports = self.bridge.validate_eprj3_sources(model.project_dir)
                checkpoints["baseline"]["format"] = {
                    **format_validation_summary(fmt_reports, expected_files), "files": fmt_reports,
                }

            old_bom, new_bom = live_bom(live_info), live_bom(final_info)
            savings = estimate_smt_fee_savings(
                [dict(old_part_class=a.old_part_class, new_part_class=a.new_part_class,
                      old_supplier_part=a.old_supplier_part) for a in verified],
                before_bom=old_bom.values(), after_bom=new_bom.values(),
            )
            if dry_run and planned:
                changes = [dict(schematic_name=a.schematic_name, page_name=a.page_name, designator=a.designator,
                                old_supplier_part=a.old_supplier_part, old_part_class=a.old_part_class,
                                target_lcsc_id=a.new_supplier_part, target_part_class=a.new_part_class) for a in planned]
                savings = estimated_diff(old_bom, changes)
            coverage = {k: [] for k in ("已写入", "已保护", "资料不足 / 条件缺失", "类型未覆盖")}
            planned_refs = {action.designator for action in planned}
            unapproved_refs = {action["designator"] for group in frozen_selection.plan["approval_groups"]
                               for action in group["actions"]} - planned_refs if frozen_selection else set()
            for c in model.components:
                if freeze_approval and c.designator in planned_refs:
                    continue
                reasons = [r for r in risks if r.designator == c.designator]
                if any(a.designator == c.designator for a in verified):
                    category, reason = "已写入", "保存后回读通过"
                elif reasons:
                    missing = any("MISSING" in r.code or "UNVERIFIED" in r.code for r in reasons)
                    category = "资料不足 / 条件缺失" if missing else "已保护"
                    reason = "；".join(r.message for r in reasons)
                elif c.designator in unapproved_refs:
                    category, reason = "已保护", "审批组未获批准，保留"
                elif c.part_class == "Basic Part":
                    category, reason = "已保护", "已是基础库，保留"
                elif not passive_kind(c.designator):
                    category, reason = "类型未覆盖", "未参与本次自动替换"
                else:
                    category, reason = "资料不足 / 条件缺失", "预演、作用域限制或缺少合规候选"
                coverage[category].append(f"{c.page_name} / {c.designator} · {reason}")

            approval_plan = None
            if freeze_approval:
                self.progress('approval')
                self.plan_summary = dict(explanation_zh=explanation_zh, total_tokens=llm_audit.get('total_tokens'),
                                         estimated_cost_cny=llm_audit.get('estimated_cost_cny'))
                if locked_targets is not None:
                    # Freeze precisely the records that passed the solver. Apply refreshes them again.
                    devices = locked_devices
                else:
                    devices = self.bridge.refresh_planned_library_devices(
                        session_id, sorted({action.new_supplier_part for action in planned})
                    ) if planned else {}
                for action in planned:
                    device = devices[action.new_supplier_part]
                    props = device["otherProperty"]
                    if (device["name"] != action.new_device_name or device["libraryUuid"] != action.new_library_uuid
                        or props.get("JLCPCB Part Class") != action.new_part_class
                        or (action.role not in ("regulator_chip_swap", ptp.ROLE) and props.get("Value") != action.new_value)):
                        raise ValueError(f"TARGET_LIBRARY_DRIFT：{action.designator} 官方库参数已变化")
                entries = [_frozen_action(action, devices[action.new_supplier_part]) for action in planned]
                groups = group_actions(entries, divider_logs, old_bom)
                power = power_checks(devices)
                for group in groups:
                    if group["divider"]:
                        group["power_compatibility"] = power[group["divider"]["regulator"]]
                approval_plan = {
                    **({'ic_proposals': proposals} if proposals else {}),
                    "scope_question": question, "explicit_output_targets": user_targets,
                    "declared_limits": declared_rail_limits(question, model.nets, rail_limits),
                    "schema_version": "1.0", "project_name": model.project_name,
                    "project_manifest": model.manifest_path.name, "project_sha256": draft_sha,
                    "preserve_pours": preserve_pours, "resistor_stress_revision": 1,
                    "sensitive_capacitor_revision": 1, "approval_groups": groups,
                    "board_bom": [[list(key), list(value)] for key, value in old_bom.items()],
                    "sku_bundles": sku_bundles(groups, old_bom, risks, sensitive),
                    "protected_and_skipped": coverage, "estimated_bom_diff": estimated_diff(old_bom, entries),
                    "intercepted_risks": [asdict(risk) for risk in risks],
                    "rail_voltages": decision.get("rail_voltages") or {},
                    "rail_evidence": decision.get("rail_evidence") or {},
                    "sensitive_capacitors": sensitive, "resistor_stress": resistor_stress,
                    "net_boundaries": boundaries,
                }
                # Presentation evidence is separate from the exact acknowledgement and action records.
                parts = {c.designator: c for c in model.components}
                specs = {}
                for action in planned:
                    if not action.review_required or action.role == ptp.ROLE:
                        continue
                    part = parts[action.designator]
                    props = devices[action.new_supplier_part]['otherProperty']
                    size = _extract_smd_size(part.footprint)
                    target = _extract_smd_size(props.get('Supplier Footprint') or '')
                    specs[action.designator] = dict(
                        package=size if size == target else '',
                        old=next(filter(None, _capacitor_dielectric(part.raw_properties)), None),
                        new=next(filter(None, _capacitor_dielectric(props)), None))
                if specs:
                    approval_plan['review_specs'] = specs
                if locked_targets is not None:
                    approval_plan["locked_targets"] = locks
                if llm_audit.get("subgraph_pruning"):
                    approval_plan["subgraph_pruning"] = llm_audit["subgraph_pruning"]
                approval_plan["plan_sha256"] = plan_seal(approval_plan)
                select_groups(approval_plan)

            return RefactorReport(
                project_name=model.project_name,
                project_dir=model.project_dir.as_posix(),
                dry_run=dry_run,
                rolled_back=rolled_back,
                llm_audit=llm_audit,
                rail_voltages=decision.get("rail_voltages") or {},
                planned_actions=planned, verified_actions=verified, coverage=coverage,
                intercepted_risks=risks,
                divider_recalculations=divider_logs, power_compatibility=power,
                smt_savings=savings,
                before_drc=before_drc,
                after_drc=after_drc,
                format_validation=fmt_reports,
                pcb_placement_checks=pcb_placement_checks if not rolled_back else [],
                pcb_rebuilt_pour_count=pcb_rebuilt_pour_count if not rolled_back else 0,
                datasheet_checks=datasheet_checks,
                explanation_zh=explanation_zh, approval_plan=approval_plan,
                rail_evidence=decision.get("rail_evidence") or {},
                gate_checkpoints=checkpoints, failure_diagnostic=failure_diagnostic,
                teardrop_changes=teardrop_changes, net_boundaries=boundaries,
                resistor_stress=resistor_stress, sensitive_capacitors=sensitive, pcb_map=pcb_map,
            )
        finally:
            if created_by_cli and self.bridge.close_session(session_id, destroy=True) is not True and not dry_run:
                raise RuntimeError(f"会话未确认释放，保留快照 {snapshot.snapshot_dir}")
            if legacy_manifest is not None and not verified and not rolled_back and not keep_snapshot:
                if (snapshot.compute_tree_digest(legacy_manifest=legacy_manifest) == snapshot.before_digest
                    and native_manifest_migration(legacy_manifest, model.manifest_path.read_bytes())):
                    model.manifest_path.write_bytes(legacy_manifest)
            if not dry_run and not keep_snapshot and snapshot.snapshot_dir is not None:
                snapshot.cleanup()

    def _host_decision(
        self, raw: dict[str, Any], digest: dict[str, Any], *, ask: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        decision = normalize_topology_decision(raw, digest)
        audit = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "agent_host_ask" if ask else "agent_host_direct",
            "host": str(raw.get("host") or "AgentHost"),
            "vendor": str(raw.get("vendor") or self.router.config.vendor_label),
            "model_requested": str(raw.get("model") or self.router.config.model),
            "model_returned": str(raw.get("model") or self.router.config.model),
            "latency_ms": float(raw.get("latency_ms") or 0.0),
            **summarize_api_usage({}, ""),
            "project": digest.get("project"),
            "decision_summary": {
                "rail_voltages": decision["rail_voltages"],
                "feedback_dividers": decision["feedback_dividers"],
                "component_count": len(decision["component_roles"]),
                **{key: decision[key] for key in ("run_basic_costdown", "chip_swaps") if key in decision},
            },
        }
        self.router._save_audit_log(audit)
        return decision, audit

    def _plan_ask(
        self, session_id: str, digest: dict[str, Any], question: str, plan_file: str | Path | None,
        datasheet: str | Path | None, fetch_datasheet: bool, *, request_digest=None, proposal_refs=None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]], dict[str, DatasheetFacts]]:
        references, targets = _ask_mentions(question, digest)
        designators = {str(c["designator"]).upper() for c in digest["components"]}
        installed = {str(c["lcsc"]).upper() for c in digest["components"]
                     if str(c["designator"]).upper() in references and c.get("lcsc")}
        part_ids = sorted(targets | installed)
        devices = self.bridge.get_devices_by_lcsc_ids(session_id, part_ids) if part_ids else []
        library = {str((part.get("otherProperty") or {}).get("Supplier Part") or "").upper(): part for part in devices}
        facts = {}
        for lcsc, part in library.items():
            manual = datasheet if targets == {lcsc} else None
            facts[lcsc] = extract_datasheet(manual, part.get("otherProperty"), fetch_pdf=fetch_datasheet)
        def validator(plan: dict[str, Any]) -> dict[str, Any]:
            if proposal_refs:
                validate_ask_plan(plan)
                if plan['run_basic_costdown'] or any(
                        s['designator'].upper() not in proposal_refs or s['target_lcsc_id'].upper() in designators
                        or s.get('new_vref_v') is not None or s.get('target_vout_v') is not None
                        for s in plan['chip_swaps']):
                    raise ValueError('IC_PROPOSAL_SCOPE')
                return plan
            return _validate_ask_scope(plan, designators, references, targets)

        if plan_file is not None:
            plan = validator(json.loads(Path(plan_file).read_text(encoding="utf-8")))
            decision, audit = self._host_decision(plan, digest, ask=True)
        else:
            context = {
                "mentioned_designators": sorted(references),
                "mentioned_lcsc_ids": sorted(targets),
                "parts": {lcsc: {"name": library[lcsc]["name"], **asdict(info)} for lcsc, info in facts.items()},
            }
            if proposal_refs:
                context['ic_proposals'] = sorted(proposal_refs)
                context['instruction'] = '仅为列出的位号提议国产直替料号。不要调整电压或执行阻容降本。每项须核验并人工批准。'
            if datasheet is not None and not targets:
                context["local_datasheet"] = asdict(extract_datasheet(datasheet))
            decision, audit = self.router.plan_ask(
                digest, question, context, validator=validator, request_digest=request_digest,
            )
            if proposal_refs:
                validator(decision)
        # A local manual is bound to the chosen chip only after plan validation.
        if datasheet is not None:
            for item in decision["chip_swaps"]:
                lcsc = item["target_lcsc_id"].upper()
                if targets != {lcsc}:
                    facts.pop(lcsc, None)
        return decision, audit, library, facts

    def _plan_chip_swap(
        self,
        *,
        session_id: str,
        components: list[ComponentNode],
        decision: dict[str, Any],
        req: ChipSwapRequest,
        planned: list[PlannedAction],
        risks: list[InterceptedRisk],
        divider_logs: list[dict[str, Any]],
        handled_designators: set[str],
        datasheet: str | Path | None = None,
        fetch_datasheet: bool = False,
        datasheet_checks: dict[str, DatasheetFacts] | None = None,
        library_device: dict[str, Any] | None = None,
        prefetched_facts: DatasheetFacts | None = None,
        pcb_files=None,
    ) -> None:
        comp_map = {c.designator.upper(): c for c in components}
        ic = comp_map.get(req.designator.upper())
        if ic is None:
            risks.append(
                InterceptedRisk(
                    designator=req.designator,
                    code="COMPONENT_NOT_FOUND",
                    severity="HIGH",
                    message=f"工程中未找到位号为 {req.designator} 的目标芯片",
                    recommendation="请核对原理图中的准确芯片位号。",
                )
            )
            return

        unsuitable_topologies = {"C58756": "恒流 LED 驱动", "C404027": "固定输出 LDO"}
        unsuitable = unsuitable_topologies.get(ic.supplier_part) or unsuitable_topologies.get(req.target_lcsc_id)
        kind = ptp.source_kind(ic)
        fixed_pair = (kind == ptp.LDO and req.target_lcsc_id not in CHIP_KNOWLEDGE and
                      'C58756' not in (ic.supplier_part, req.target_lcsc_id))
        if unsuitable and not fixed_pair:
            risks.append(InterceptedRisk(ic.designator, "CHIP_TOPOLOGY_UNSUPPORTED", "HIGH",
                                         f"{unsuitable}缺少适用的电压反馈分压拓扑，保留原件。",
                                         "按实际电源拓扑和负载需求人工审核替换。"))
            return

        if kind and ic.supplier_part not in CHIP_KNOWLEDGE:
            handled_designators.add(ic.designator.upper())
            try:
                if kind == ptp.MCU:
                    raise ptp.Rejected('MCU_FIRMWARE_COUPLED', '主控涉及固件、时钟和启动配置迁移，禁止自动替换。')
                if req.new_vref_v is not None or req.target_vout_v is not None:
                    raise ptp.Rejected('CHIP_TOPOLOGY_UNSUPPORTED', '直替不允许调整输出或反馈基准。')
                device, proof = ptp.verify(self.bridge, session_id, ic, req.target_lcsc_id,
                                           decision.get('rail_evidence', {}))
            except ptp.Rejected as exc:
                risks.append(InterceptedRisk(ic.designator, exc.code, 'HIGH', exc.message, '保留原件并核对官方资料。'))
                return
            props = device['otherProperty']
            action = PlannedAction(
                designator=ic.designator, schematic_name=ic.schematic_name, page_name=ic.page_name,
                primitive_id=ic.primitive_id, old_supplier_part=ic.supplier_part, old_part_class=ic.part_class,
                old_value=ic.manufacturer_part or ic.device_name, old_voltage=ic.voltage_rating,
                new_supplier_part=req.target_lcsc_id, new_part_class=props['JLCPCB Part Class'],
                new_value=props['Manufacturer Part'], new_voltage=props.get('Output Voltage', ''),
                new_library_uuid=device['libraryUuid'], new_device_name=device['name'], rail_voltage_v=0,
                role=ptp.ROLE, reason='官方库封装、逐脚定义及已确认的供电上界相符。',
                pin_nets=dict(ic.pin_nets), align_pcb_pads=True, review_required=True,
                sensitive_role=kind, review_evidence=proof)
            if pcb_files is not None:
                try:
                    board = Board.capture(pcb_files, [action])
                    proof['pad_preview'] = ptp.preflight(board, action, self.bridge.footprint_pads(session_id, device))
                except (ValueError, KeyError, TypeError) as exc:
                    risks.append(InterceptedRisk(ic.designator, 'PAD_CONTACT_UNVERIFIED', 'HIGH',
                                                 f'同号焊盘、网络或线端余量未通过预检。{exc}', '保留原件并检查布局。'))
                    return
            planned.append(action)
            return

        fetched = [library_device] if library_device else self.bridge.get_devices_by_lcsc_ids(
            session_id, [req.target_lcsc_id],
        )
        if not fetched:
            risks.append(
                InterceptedRisk(
                    designator=ic.designator,
                    code="TARGET_NOT_FOUND",
                    severity="HIGH",
                    message=f"立创系统库中未检索到目标平替料号 {req.target_lcsc_id}",
                    recommendation="请确认目标立创商城 C 编号是否准确且在系统库可用。",
                )
            )
            return

        target_dev = fetched[0]
        t_props = target_dev.get("otherProperty") or {}
        target_chip = CHIP_KNOWLEDGE.get(req.target_lcsc_id.upper())
        source_chip = CHIP_KNOWLEDGE.get(ic.supplier_part.upper())
        facts = None
        if target_chip is None:
            facts = prefetched_facts or extract_datasheet(datasheet, t_props, fetch_pdf=fetch_datasheet)
            if datasheet_checks is not None:
                datasheet_checks[ic.designator] = facts
        old_pkg = _normalize_ic_package(ic.footprint or ic.raw_properties.get("FootprintName", ""))
        new_pkg = _normalize_ic_package(
            str(t_props.get("Supplier Footprint") or (facts.package if facts else "") or t_props.get("3D Model Title") or "")
        )
        manual_pkg = _normalize_ic_package(facts.package) if facts else ""

        # 异封装安全拦截门禁：绝不强行写入破坏现有 PCB 走线
        if (not old_pkg or not new_pkg or old_pkg != new_pkg) or (manual_pkg and new_pkg and manual_pkg != new_pkg):
            handled_designators.add(ic.designator.upper())
            risks.append(
                InterceptedRisk(
                    designator=ic.designator,
                    code="PACKAGE_INCOMPATIBLE",
                    severity="HIGH",
                    message=(
                        f"检测到异封装芯片替换请求: 原芯片 {ic.designator} ({ic.supplier_part}) 封装为 {old_pkg}，"
                        f"目标芯片 ({req.target_lcsc_id}) 库封装为 {new_pkg or '未知'}，手册封装为 {manual_pkg or '未提供'}。"
                    ),
                    recommendation=(
                        f"安全护栏已拦截自动覆盖以保护现有 PCB 走线。建议人工确认 {old_pkg} -> {new_pkg} 引脚重映射并预留局部扇出空间。"
                    ),
                )
            )
            return

        handled_designators.add(ic.designator.upper())
        source_pins = ic.pin_names or {
            str(n): name for n, name in enumerate(source_chip.pin_functions if source_chip else (), 1)
        }
        source_pins = {n: normalize_pin(name) for n, name in source_pins.items()}
        pin_nets = {normalize_pin(name): net for name, net in ic.pin_nets.items()}
        for number, name in source_pins.items():
            if number in pin_nets:
                pin_nets.setdefault(name, pin_nets[number])

        target_pins: dict[str, str] = {}
        if facts is not None:
            if target_dev.get("symbol"):
                target_pins = {
                    n: normalize_pin(name)
                    for n, name in self.bridge.get_device_pin_names(session_id, target_dev).items()
                }
            if any(target_pins.get(n, name) != name for n, name in facts.pin_names.items()):
                risks.append(InterceptedRisk(
                    ic.designator, "DATASHEET_PINOUT_CONFLICT", "HIGH",
                    "手册脚号定义与立创系统库符号不一致。", "核实目标芯片型号及修订版的引脚表。",
                ))
                return
            target_pins = target_pins or facts.pin_names
            target_chip = _dynamic_chip_knowledge(target_dev["name"], facts, target_pins, source_pins)
            decision.setdefault("_verified_dynamic", {})[ic.designator] = target_chip

        if target_chip is not None:
            rail_voltages = {n:r["confirmed_upper_v"] for n,r in decision.get("rail_evidence", {}).items()
                             if r.get("confirmed_upper_v") is not None}
            violations = find_chip_pin_overvoltages(target_chip, pin_nets, rail_voltages)
            for violation in violations:
                limit_label = "绝对最大额定值" if violation.absolute_limit else "推荐工作上限"
                risks.append(
                    InterceptedRisk(
                        designator=ic.designator,
                        code="PIN_ABS_MAX_EXCEEDED" if violation.absolute_limit else "PIN_OPERATING_MAX_EXCEEDED",
                        severity="HIGH",
                        message=(
                            f"{target_chip.model} {violation.pin.name}"
                            + (f"（{violation.pin.number} 脚）" if violation.pin.number else "")
                            + f"接 "
                            f"{violation.net}（{violation.voltage_v:g} V），超过"
                            f"{limit_label} {violation.maximum_v:g} V。"
                        ),
                        recommendation="请按数据手册降低该引脚所接网络的电压，或选用符合额定值的器件。",
                    )
                )
            if violations:
                return
            for number, pin in target_pins.items() if facts is not None else enumerate(target_chip.pin_functions, 1):
                if pin == "FB" and not any(limit.name == "FB" and limit.absolute_max_v is not None
                                           for limit in target_chip.pin_limits):
                    risks.append(InterceptedRisk(ic.designator, "PIN_LIMIT_MISSING", "HIGH",
                                                 "缺少反馈脚的绝对额定值。", "请补充目标器件手册。"))
                    return
                if pin not in ("VIN", "EN"):
                    continue
                net = pin_nets.get(str(number)) or pin_nets.get(pin)
                rated = any(limit.name == pin and
                            (limit.absolute_max_v is not None or limit.operating_max_v is not None)
                            for limit in target_chip.pin_limits)
                if (not rated or net not in rail_voltages or rail_voltages[net] < 0 or
                        decision.get("rail_evidence", {}).get(net, {}).get("confirmed_upper_v") is None):
                    risks.append(InterceptedRisk(ic.designator, "PIN_LIMIT_MISSING", "HIGH",
                                                 f"{pin} 缺少可信额定值或网络供电上界。", "补充手册及供电规格。"))
                    return
            if facts is not None:
                vin_number = next((n for n, name in target_pins.items() if name == "VIN"), "")
                vin_net = pin_nets.get(vin_number) or pin_nets.get("VIN")
                vin = rail_voltages.get(vin_net)
                if facts.vin_min_v is not None and vin is not None and vin < facts.vin_min_v:
                    risks.append(InterceptedRisk(
                        ic.designator, "PIN_OPERATING_MIN_UNDERRUN", "HIGH",
                        f"{target_chip.model} VIN {vin:g} V 低于推荐输入下限 {facts.vin_min_v:g} V。",
                        "确认供电范围或选择适用芯片。",
                    ))
                    return
                if not source_pins or not target_pins:
                    risks.append(InterceptedRisk(
                        ic.designator, "CHIP_PINOUT_UNVERIFIED", "HIGH",
                        "缺少原芯片或替代料的完整物理脚号定义。", "提供包含引脚表的本地 --datasheet。",
                    ))
                    return
            else:
                target_pins = {str(n): name for n, name in enumerate(target_chip.pin_functions, 1)}
            if not source_pins or source_pins != target_pins:
                risks.append(
                    InterceptedRisk(
                        designator=ic.designator,
                        code="PINOUT_INCOMPATIBLE",
                        severity="HIGH",
                        message=f"{ic.manufacturer_part or ic.supplier_part} 与 {target_chip.model} 的物理脚号功能不同。",
                        recommendation="请按两份数据手册重接原理图引脚与 PCB 焊盘，再重新核验。",
                    )
                )
                return

        chip_action = PlannedAction(
            designator=ic.designator,
            schematic_name=ic.schematic_name,
            page_name=ic.page_name,
            primitive_id=ic.primitive_id,
            old_supplier_part=ic.supplier_part,
            old_part_class=ic.part_class or "Extended Part",
            old_value=ic.value or ic.device_name,
            old_voltage=ic.voltage_rating,
            new_supplier_part=str(t_props.get("Supplier Part") or req.target_lcsc_id),
            new_part_class=str(t_props.get("JLCPCB Part Class") or "Extended Part"),
            new_value=str(t_props.get("Manufacturer Part") or target_dev["name"]),
            new_voltage=str(t_props.get("Voltage Rating") or ""),
            new_library_uuid=str(target_dev["libraryUuid"]),
            new_device_name=str(target_dev["name"]),
            rail_voltage_v=0.0,
            role="regulator_chip_swap",
            reason=f"同封装 ({old_pkg or '兼容封装'}) 芯片国产平替"
                   + (f"，资料来源 {facts.source}" if facts and facts.source else ""),
            pin_nets=dict(ic.pin_nets),
            align_pcb_pads=True,
        )

        vref_v = target_chip.vref_v if target_chip else None
        if vref_v is None:
            risks.append(InterceptedRisk(ic.designator, "VREF_MISSING", "HIGH",
                                         "缺少可信反馈基准或固定输出规格。", "请补充可核验的芯片资料。"))
            return
        has_proposal = any(d.get("regulator_designator", "").upper() == ic.designator.upper()
                           and (d.get("target_vout_v") is not None or "model_target" in d)
                           for d in decision.get("feedback_dividers", []))
        if (
            not has_proposal and source_chip and source_chip.vref_v == vref_v
            and req.new_vref_v is None and req.target_vout_v is None
        ):
            planned.append(chip_action)
            return

        divided = self._plan_feedback_swap(
            session_id, ic, req, comp_map, decision, vref_v, risks, handled_designators,
            target_pins=target_pins,
        )
        if divided is not None:
            divider_actions, divider_log = divided
            planned.extend((chip_action, *divider_actions))
            divider_logs.append(divider_log)

    def _plan_feedback_swap(
        self,
        session_id: str,
        ic: ComponentNode,
        req: ChipSwapRequest,
        components: dict[str, ComponentNode],
        decision: dict[str, Any],
        vref_v: float | None,
        risks: list[InterceptedRisk],
        handled_designators: set[str],
        *,
        target_pins: dict[str, str],
    ) -> tuple[list[PlannedAction], dict[str, Any]] | None:
        """核对反馈脚、输出轨与两颗可用分压电阻，再生成联动方案。"""
        divider = next(
            (d for d in decision.get("feedback_dividers") or []
             if str(d.get("regulator_designator", "")).upper() == ic.designator.upper()),
            {},
        )
        top = components.get(str(divider.get("r_top_designator", "")).upper())
        bottom = components.get(str(divider.get("r_bot_designator", "")).upper())
        fb_net = divider.get("fb_net")
        output_net = divider.get("vout_net")
        fb_pin = next((n for n, name in target_pins.items() if name == "FB"), "")
        actual_fb = ic.pin_nets.get(fb_pin) or ic.pin_nets.get("FB")

        if (
            vref_v is None or not top or not bottom or top is bottom
            or not fb_net or not output_net or fb_net == output_net
            or fb_net not in ic.pin_nets.values()
            or (target_pins and actual_fb != fb_net)
            or set(top.pin_nets.values()) != {fb_net, output_net}
            or fb_net not in bottom.pin_nets.values()
            or len(set(bottom.pin_nets.values())) != 2
            or not any(infer_net_voltage_from_name(net) == 0.0 for net in bottom.pin_nets.values())
        ):
            risks.append(
                InterceptedRisk(
                    designator=ic.designator,
                    code="DIVIDER_TOPOLOGY_UNVERIFIED",
                    severity="HIGH",
                    message="无法从实际网表核实反馈基准和上下分压电阻，已拦截联动平替。",
                    recommendation="请确认目标芯片 Vref、反馈脚、输出轨和完整分压网络。",
                )
            )
            return None

        handled_designators.update((top.designator.upper(), bottom.designator.upper()))
        try:
            evidence = decision.get("rail_evidence", {})
            output_v = divider_target(ic, top, bottom, decision.get("_physical_parts", components.values()), fb_net, output_net,
                                      req.target_vout_v, divider.get("target_vout_v"), evidence)
            if "model_target" in divider:
                divider_target(ic, top, bottom, decision.get("_physical_parts", components.values()), fb_net, output_net,
                               req.target_vout_v, divider["model_target"], evidence)
        except ValueError as exc:
            risks.append(InterceptedRisk(ic.designator, str(exc), "HIGH", "反馈回路或输出目标无法确认。", "核对原理图及输出规格。"))
            return None

        sol = solve_feedback_divider(v_target=float(output_v), v_ref_new=vref_v)
        bound = evidence.get(output_net, {}).get("confirmed_upper_v")
        if bound is not None and sol.v_actual > bound:
            risks.append(InterceptedRisk(ic.designator, "OUTPUT_RAIL_LIMIT_EXCEEDED", "HIGH", "实际输出超过上界。", "核对分压。"))
            return None
        actions: list[PlannedAction] = []
        for resistor, new_label, delta_v in (
            (top, sol.r_top_label, abs(sol.v_actual - vref_v)), (bottom, sol.r_bot_label, vref_v),
        ):
            pkg = _extract_smd_size(resistor.footprint)
            candidate, blocked = self._find_verified_basic_resistor(
                session_id=session_id,
                target_value_label=new_label,
                footprint=pkg,
                role="feedback_divider",
                original_props=resistor.raw_properties,
                delta_v=delta_v,
            )
            if candidate is None:
                if blocked and blocked.stress_status:
                    decision.get("resistor_stress", {})[resistor.designator] = {
                        "status": blocked.stress_status, "delta_v": delta_v, "passed": blocked.passed,
                        "reason": blocked.reason,
                    }
                risks.append(
                    InterceptedRisk(
                        designator=resistor.designator,
                        code=blocked.code if blocked else "DIVIDER_PART_UNAVAILABLE",
                        severity="HIGH",
                        message=blocked.reason if blocked else f"未找到 {new_label} ±1% ({pkg}) 基础库电阻，已拦截联动平替。",
                        recommendation=f"请人工核对 {new_label} ±1% ({pkg}) 电阻和输出电压。",
                    )
                )
                return None
            properties = candidate["otherProperty"]
            stress = verify_resistor_stress(parse_resistance_ohms(new_label), delta_v, properties)
            decision.get("resistor_stress", {})[resistor.designator] = {
                "status": stress.stress_status, "delta_v": delta_v, "passed": stress.passed, "reason": stress.reason,
            }
            actions.append(
                PlannedAction(
                    designator=resistor.designator,
                    schematic_name=resistor.schematic_name,
                    page_name=resistor.page_name,
                    primitive_id=resistor.primitive_id,
                    old_supplier_part=resistor.supplier_part,
                    old_part_class=resistor.part_class or "Extended Part",
                    old_value=resistor.value,
                    old_voltage=resistor.voltage_rating,
                    new_supplier_part=str(properties.get("Supplier Part") or ""),
                    new_part_class=str(properties.get("JLCPCB Part Class") or "Basic Part"),
                    new_value=str(properties.get("Value") or ""),
                    new_voltage=str(properties.get("Voltage Rating") or ""),
                    new_library_uuid=str(candidate["libraryUuid"]),
                    new_device_name=str(candidate["name"]),
                    rail_voltage_v=float(output_v),
                    role="feedback_divider",
                    reason=(
                        f"随 {ic.designator} 平替 (Vref={vref_v}V) 联动重算分压："
                        f"{resistor.value} → {new_label} (±1%)，Vout={sol.v_actual}V (误差 {sol.error_pct}%)。{stress.reason}"
                    ),
                    pin_nets=dict(resistor.pin_nets),
                )
            )
        top_r, bottom_r = (parse_resistance_ohms(a.new_value) for a in actions)
        if not top_r or not bottom_r:
            actual = None
        else:
            actual = vref_v * (1 + top_r / bottom_r)
        if actual is None or abs(actual / float(output_v) - 1) >= 0.01:
            risks.append(InterceptedRisk(ic.designator, "DIVIDER_OUTPUT_UNVERIFIED", "HIGH",
                                         "实际选中阻值无法证明输出误差小于 1%。", "核对上下臂真实阻值。"))
            return None
        return actions, {
            "regulator": ic.designator,
            "new_chip_lcsc": req.target_lcsc_id,
            "new_vref_v": vref_v,
            "target_vout_v": sol.v_target,
            "actual_vout_v": actual,
            "error_pct": abs(actual / float(output_v) - 1) * 100,
            "r_top_designator": top.designator,
            "r_top_new": actions[0].new_value,
            "r_bot_designator": bottom.designator,
            "r_bot_new": actions[1].new_value,
        }

    def _plan_passive_basic_replacements(
        self,
        *,
        session_id: str,
        components: list[ComponentNode],
        decision: dict[str, Any],
        planned: list[PlannedAction],
        risks: list[InterceptedRisk],
        handled_designators: set[str],
        sensitive=None,
        resistor_stress=None,
        exact_device=None,
    ) -> None:
        sensitive = sensitive or {}
        if resistor_stress is None:
            resistor_stress = {}
        rail_voltages: dict[str, float] = decision.get("rail_voltages") or {}
        roles_map: dict[str, dict[str, Any]] = decision.get("component_roles") or {}

        for comp in components:
            des_up = comp.designator.upper()
            if des_up in handled_designators:
                continue
            kind = passive_kind(des_up)
            is_cap = kind == "capacitor"
            is_res = kind == "resistor"
            if not (is_cap or is_res):
                continue

            role_info = roles_map.get(comp.designator) or {}
            role = str(role_info.get("role") or ("decoupling" if is_cap else "general_passive"))
            pin_v = [rail_voltages[n] for n in comp.pin_nets.values() if n in rail_voltages]
            span = voltage_span(list(comp.pin_nets.values()), decision.get("rail_evidence", {}))
            rail_v = max([span or 0.0, *(abs(v) for v in pin_v)])
            review = sensitive.get(comp.designator, {})
            if review:
                role = review["sensitive_role"]
            if is_cap and polarized_capacitor(comp.raw_properties, comp.footprint):
                risks.append(InterceptedRisk(
                    designator=comp.designator, code="POLARIZED_CAP_PROTECTED", severity="HIGH",
                    message="保留有极性电容，自动更换介质可能改变 ESR 与环路稳定性。",
                    recommendation="人工核对极性、焊盘、纹波电流及稳压器 ESR 要求。",
                ))
                continue
            nets = set(comp.pin_nets.values())
            missing = nets & set(decision.get("unverified_external_nets", ()))
            pkg = _extract_smd_size(comp.footprint)
            if not pkg:
                continue

            # 若已经是 Basic Part，仍需审计其现有额定耐压是否低于所在高压轨安全降额下限！
            if exact_device is None and comp.part_class == "Basic Part":
                if is_cap:
                    req_v = compute_required_capacitor_voltage(rail_v)
                    cur_v = parse_voltage_volts(comp.voltage_rating)
                    if cur_v is not None and cur_v + 1e-6 >= req_v:
                        continue
                else:
                    continue

            if is_cap:
                cap_f = parse_capacitance_farads(comp.value)
                if cap_f is None:
                    continue
                val_label = format_capacitance_label(cap_f)
                req_v = compute_required_capacitor_voltage(rail_v)
                cand, blocked = self._find_verified_basic_capacitor(
                    session_id=session_id, exact_device=exact_device,
                    target_value_label=val_label,
                    footprint=pkg,
                    rail_voltage_v=rail_v,
                    role=role,
                    original_props=comp.raw_properties,
                )
                if cand is None and blocked is not None:
                    risks.append(
                        InterceptedRisk(
                            designator=comp.designator,
                            code=blocked.code or "DERATING_UNAVAILABLE",
                            severity="HIGH",
                            message=blocked.reason,
                            recommendation="保留原料，或人工核对同封装、同介质及相同精度等级的替代料。",
                        )
                    )
                    continue
                if "max_voltage_v" in role_info and role_info["max_voltage_v"] is None:
                    missing.update(nets - rail_voltages.keys())
                if missing or span is None:
                    risks.append(InterceptedRisk(comp.designator, "SUPPLY_BOUND_MISSING", "HIGH",
                                                 f"缺少供电上界或连接证据：{', '.join(sorted(missing))}。",
                                                 "用 --rail-max NET=V 提供工作电压上界。"))
                    continue
                if cand is None:
                    risks.append(
                        InterceptedRisk(
                            designator=comp.designator,
                            code="DERATING_UNAVAILABLE",
                            severity="HIGH",
                            message=(
                                f"{comp.designator} ({val_label}, {pkg}) 位于 {rail_v:g}V 供电轨，"
                                f"安全降额要求额定耐压 >= {req_v:g}V，但立创 SMT 基础库无同封装合规物料。"
                            ),
                            recommendation=(
                                f"已拦截盲目降级替换，保留高耐压配置或建议将封装升级至 0805/1206 后选用 >= {req_v:g}V 电容。"
                            ),
                        )
                    )
                    continue

                c_props = cand["otherProperty"]
                planned.append(
                    PlannedAction(
                        designator=comp.designator,
                        schematic_name=comp.schematic_name,
                        page_name=comp.page_name,
                        primitive_id=comp.primitive_id,
                        old_supplier_part=comp.supplier_part,
                        old_part_class=comp.part_class or "Extended Part",
                        old_value=comp.value,
                        old_voltage=comp.voltage_rating or "未标注",
                        new_supplier_part=str(c_props.get("Supplier Part") or ""),
                        new_part_class="Basic Part",
                        new_value=str(c_props.get("Value") or val_label),
                        new_voltage=str(c_props.get("Voltage Rating") or ""),
                        new_library_uuid=str(cand["libraryUuid"]),
                        new_device_name=str(cand["name"]),
                        rail_voltage_v=rail_v,
                        role=role,
                        reason=f"识别所在电源轨 {rail_v:g}V (要求耐压 >= {req_v:g}V)，匹配同封装 {c_props.get('Voltage Rating') or c_props.get('Voltage Rated')} 嘉立创基础库",
                        pin_nets=dict(comp.pin_nets),
                        review_required=bool(review),
                        sensitive_role=review.get("sensitive_role", ""),
                        review_evidence=review,
                    )
                )

            elif is_res:
                res_ohm = parse_resistance_ohms(comp.value)
                if role == "current_sense":
                    risks.append(InterceptedRisk(comp.designator, "CURRENT_EVIDENCE_MISSING", "HIGH", "采样电阻保留。", "核对电流、TCR、脉冲。"))
                    continue
                if res_ohm is None:
                    continue
                val_label = format_resistance_label(res_ohm)
                delta_v = (decision.get("feedback_delta_v") or {}).get(comp.designator)
                if delta_v is None and not (role == "current_sense" and res_ohm <= 1.0):
                    delta_v = dc_resistor_delta(comp.pin_nets, decision.get("rail_evidence", {}))
                cand, blocked = self._find_verified_basic_resistor(
                    session_id=session_id, exact_device=exact_device,
                    target_value_label=val_label,
                    footprint=pkg,
                    role=role,
                    original_props=comp.raw_properties,
                    delta_v=delta_v,
                )
                if cand is None and blocked:
                    if blocked.stress_status:
                        resistor_stress[comp.designator] = {"status": blocked.stress_status, "delta_v": delta_v,
                                                            "passed": blocked.passed, "reason": blocked.reason}
                    risks.append(InterceptedRisk(
                        designator=comp.designator, code=blocked.code, severity="HIGH",
                        message=blocked.reason, recommendation="保留原料或选用相同或更高精度的电阻。",
                    ))
                    continue
                if missing:
                    risks.append(InterceptedRisk(comp.designator, "SUPPLY_BOUND_MISSING", "HIGH",
                                                 f"缺少供电上界：{', '.join(sorted(missing))}。",
                                                 "用 --rail-max NET=V 提供工作电压上界。"))
                    continue
                if cand is None:
                    continue
                c_props = cand["otherProperty"]
                stress = verify_resistor_stress(res_ohm, delta_v, c_props)
                resistor_stress[comp.designator] = {"status": stress.stress_status, "delta_v": delta_v,
                                                    "passed": stress.passed, "reason": stress.reason}
                planned.append(
                    PlannedAction(
                        designator=comp.designator,
                        schematic_name=comp.schematic_name,
                        page_name=comp.page_name,
                        primitive_id=comp.primitive_id,
                        old_supplier_part=comp.supplier_part,
                        old_part_class=comp.part_class or "Extended Part",
                        old_value=comp.value,
                        old_voltage=comp.voltage_rating,
                        new_supplier_part=str(c_props.get("Supplier Part") or ""),
                        new_part_class="Basic Part",
                        new_value=str(c_props.get("Value") or val_label),
                        new_voltage=str(c_props.get("Voltage Rating") or ""),
                        new_library_uuid=str(cand["libraryUuid"]),
                        new_device_name=str(cand["name"]),
                        rail_voltage_v=rail_v,
                        role=role,
                        reason=f"角色 {role}，匹配同封装 ({pkg}) {c_props.get('Tolerance', '±1%')} 嘉立创基础库。{stress.reason}",
                        pin_nets=dict(comp.pin_nets),
                    )
                )

    def _find_verified_basic_capacitor(
        self,
        *,
        session_id: str,
        target_value_label: str,
        footprint: str,
        rail_voltage_v: float,
        role: str,
        original_props: dict[str, Any],
        exact_device=None,
    ) -> tuple[dict[str, Any] | None, SafetyCheckResult | None]:
        queries = [
            f"{target_value_label} {footprint} 50V",
            f"{target_value_label} {footprint}",
        ]
        seen: set[str] = set()
        valid: list[tuple[float, dict[str, Any]]] = []
        blocked: SafetyCheckResult | None = None
        for q in queries if exact_device is None else [None]:
            candidates = [exact_device] if exact_device is not None else self.bridge.search_basic_library_candidates(
                session_id, q, footprint_filter=footprint, component_kind="capacitor", normalized_value=target_value_label)
            for item in candidates:
                uid = str(item.get("uuid") or "")
                if uid in seen:
                    continue
                seen.add(uid)
                props = item.get("otherProperty") or {}
                chk = verify_candidate_safety(
                    component_kind="capacitor",
                    role=role,
                    rail_voltage_v=rail_voltage_v,
                    expected_footprint=footprint,
                    expected_value_str=target_value_label,
                    candidate_props=props,
                    original_props=original_props,
                )
                if chk.passed:
                    valid.append((chk.candidate_voltage, item))
                elif exact_device is not None or (chk.code and (blocked is None or chk.code == "DIELECTRIC_DOWNGRADE_BLOCKED")):
                    blocked = chk
            if valid:
                break
        if not valid:
            return None, blocked
        # 同为基础库时，优先选取耐压裕量更高的器件（如 50V 优于 16V）
        return max(valid, key=lambda item: item[0])[1], None

    def _find_verified_basic_resistor(
        self,
        *,
        session_id: str,
        target_value_label: str,
        footprint: str,
        role: str,
        original_props: dict[str, Any],
        delta_v: float | None = None,
        exact_device=None,
    ) -> tuple[dict[str, Any] | None, SafetyCheckResult | None]:
        blocked = None
        queries = [
            f"{target_value_label} {footprint} 1%",
            f"{target_value_label}Ω {footprint}",
        ]
        for q in queries if exact_device is None else [None]:
            candidates = [exact_device] if exact_device is not None else self.bridge.search_basic_library_candidates(
                session_id, q, footprint_filter=footprint, component_kind="resistor", normalized_value=target_value_label)
            for item in candidates:
                props = item.get("otherProperty") or {}
                chk = verify_candidate_safety(
                    component_kind="resistor",
                    role=role,
                    rail_voltage_v=5.0,
                    expected_footprint=footprint,
                    expected_value_str=target_value_label,
                    candidate_props=props,
                    original_props=original_props,
                )
                if chk.passed:
                    resistance = parse_resistance_ohms(str(props.get("Value") or ""))
                    stress = verify_resistor_stress(resistance, delta_v, props)
                    if stress.passed:
                        return item, None
                    blocked = stress
                if chk.code and blocked is None:
                    blocked = chk
        return None, blocked


def _dynamic_chip_knowledge(
    model: str,
    facts: DatasheetFacts,
    target_pins: dict[str, str],
    source_pins: dict[str, str],
) -> ChipKnowledge:
    # Source names can locate an overstressed net even before target pinout is verified.
    names = target_pins or source_pins
    ratings: dict[tuple[str, str], float] = {}
    for name, value in facts.pin_abs_max.items():
        pin = names.get(name, name)
        number = name if name.isdigit() else next((n for n, label in names.items() if label == pin), "")
        ratings[number, pin] = min(value, ratings.get((number, pin), value))
    vin = next((n for n, name in names.items() if name == "VIN"), ""), "VIN"
    keys = ratings.keys() | ({vin} if facts.vin_max_v is not None else set())
    limits = tuple(
        ChipPinLimit(number, name, ratings.get((number, name)), facts.vin_max_v if name == "VIN" else None)
        for number, name in sorted(keys)
    )
    return ChipKnowledge(model, tuple(names.get(str(i + 1), "") for i in range(len(names))), limits, facts.vref_v)


GATE_FIELDS = (("ERC", "sch_error_count"), ("PCB DRC", "pcb_violation_count"), ("飞线", "pcb_ratline_count"))
RESULT_LABELS = {
    "baseline_only": "仅基线",
    "committed": "已提交并核验通过",
    "rolled_back": "已回滚恢复",
    "committed_export_failed": "工程已提交，报告导出失败",
}
BOM_DIFF_PURPOSE = "采购复核用 ECO 差异表。贴装平台整板 BOM 请单独导出。"


def result_summary(report: RefactorReport) -> dict[str, Any]:
    written = 0 if report.dry_run or report.rolled_back else len(report.verified_actions)
    status = ("rolled_back" if report.rolled_back else
              "committed_export_failed" if written and report.export_failed else
              "committed" if written else "baseline_only")
    return {
        "status": status,
        "written": written,
        "format_errors": sum(row["errors"] for row in report.format_validation) if report.format_validation else None,
        "format_ok": next((snapshot["format"]["ok"] for key in ("after_save", "baseline")
                           if (snapshot := report.gate_checkpoints.get(key, {})).get("format") is not None),
                          all(row.get("ok", True) and not row["errors"] for row in report.format_validation)
                          if report.format_validation else None),
        "gates": {key: [getattr(report.before_drc, key, None),
                        getattr(report.after_drc, key, None) if written or report.rolled_back else None]
                  for _, key in GATE_FIELDS},
    }


def diagnostic_sections(report: RefactorReport):
    stages = {stage: {
        **{key: snapshot[key] for key in ("observed", "evidence", "project_sha256", "format", "page_order_anchors") if key in snapshot},
        **{label: snapshot["drc"].get(key) for label, key in GATE_FIELDS if "drc" in snapshot},
    } for stage, snapshot in report.gate_checkpoints.items()}
    return [
        ("电源兼容性 · 一阶计算与实测边界", report.power_compatibility),
        ("分阶段门禁", stages),
        ("结构化失败明细", report.failure_diagnostic),
        ("原生泪滴变更（独立于核心铜区、走线及过孔）", report.teardrop_changes),
        ("独立原理图同名网络", report.net_boundaries),
        ("电阻压差与额定值核验", report.resistor_stress),
        ("位置级敏感电容复核", report.sensitive_capacitors),
        ("审批复核确认", report.llm_audit.get("acknowledged_reviews", {})),
    ]


def render_markdown_report(report: RefactorReport) -> str:
    """生成人类可读的中文《工程降本与平替安全核验报告》."""
    summary = result_summary(report)
    mode = "Dry-Run 仅预演" if report.dry_run else RESULT_LABELS[summary["status"]]
    elapsed = report.llm_audit.get("latency_ms")
    host = str(report.llm_audit.get("mode") or "").startswith("agent_host")
    channel = "宿主直驱" if host else "模型推理"
    duration = f"（耗时 `{elapsed} ms`）" if elapsed is not None and (elapsed or not host) else ""
    lines: list[str] = [
        f"# 工程重构与安全降额核验报告：`{report.project_name}`",
        "",
        f"- **工程路径**：`{report.project_dir}`",
        f"- **执行模式**：`{mode}`（`{summary['status']}`）",
        f"- **{channel}**：`{report.llm_audit.get('vendor') or '—'} / "
        f"{report.llm_audit.get('model_returned') or '—'}`{duration}",
        f"- **预计单次 SMT 净省扩展库换料费**：**¥{report.smt_savings.get('estimated_saved_feeder_fee_cny', 0.0):.2f}** "
        f"（{feeder_sku_summary(report.smt_savings)}，实际写入 `{summary['written']}` 个位号）",
        f"- **CSV** {BOM_DIFF_PURPOSE}",
        "",
        "## 1. 拓扑供电轨电压推理结果",
        "",
        "| 网络名称 | 推理工作电压 (V) | 安全电容额定耐压下限 (V) |",
        "| :--- | :---: | :---: |",
    ]
    audit = report.llm_audit
    if audit.get("selection_mode"):
        lines[2:2] = [
            f"- 审批单 SHA-256 `{audit['plan_sha256']}`，工程 SHA-256 `{audit['project_sha256']}`",
            f"- 选择单 SHA-256 `{audit.get('selection_sha256') or '—'}`",
            f"- 选组模式 `{audit['selection_mode']}`，批准来源 `{audit['approval_sources']}`",
            f"- 忽略的旧文件批准组 `{', '.join(audit['ignored_file_approved_groups']) or '—'}`", "",
        ]
    if report.explanation_zh:
        lines[2:2] = ["## 工程答复", "", report.explanation_zh.strip(), ""]
    for net, v in sorted(report.rail_voltages.items()):
        min_c_v = compute_required_capacitor_voltage(v) if v > 0 else 0.0
        lines.append(f"| `{net}` | `{v:g}V` | `{min_c_v:g}V` |")

    if report.rail_evidence:
        lines.extend(["", "### 供电依据", "",
                      "| 网络 | 网名标称 (V) | 已确认工作上界 (V) | 依据 |",
                      "| --- | ---: | ---: | --- |"])
        for net, entry in sorted(report.rail_evidence.items()):
            nominal, upper = entry["nominal_hint_v"], entry["confirmed_upper_v"]
            source = entry["source"]
            if entry["regulator"]:
                source += " · " + entry["regulator"]
            lines.append(f"| `{net}` | {nominal if nominal is not None else '—'} | "
                         f"{upper if upper is not None else '—'} | {source} |")

    if report.datasheet_checks:
        lines.extend(["", "### 芯片手册参数", ""])
        for designator, facts in report.datasheet_checks.items():
            limits = "、".join(f"{pin} {value:g} V" for pin, value in sorted(facts.pin_abs_max.items())) or "未提取"
            lines.append(
                f"- C 编号平替位号 `{designator}` · 来源 {facts.source or '未取得'} · "
                f"Vref {facts.vref_v if facts.vref_v is not None else '未提取'} · 绝对最大额定值 {limits}"
            )
            lines.extend(f"  - {warning}" for warning in facts.warnings)

    if report.divider_recalculations:
        lines.extend(
            [
                "",
                "## 2. 芯片国产平替与外围分压网络联动重算",
                "",
                "| 稳压芯片 | 目标平替 C 编号 | 新基准 $V_{\\text{ref}}$ | 目标 $V_{\\text{out}}$ | 重算后上/下分压电阻 | 实际 $V_{\\text{out}}$ (理论误差) |",
                "| :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for d in report.divider_recalculations:
            lines.append(
                f"| `{d['regulator']}` | `{d['new_chip_lcsc']}` | `{d['new_vref_v']}V` | `{d['target_vout_v']}V` | "
                f"`{d['r_top_designator']}={d['r_top_new']}` / `{d['r_bot_designator']}={d['r_bot_new']}` | "
                f"`{d['actual_vout_v']}V` (`{d['error_pct']}%`) |"
            )

    lines.extend(
        [
            "",
            "## 3. 嘉立创 SMT 基础库与平替写入清单",
            "",
            "| 位号 | 角色 | 原物料 (库类别 / 耐压) | 新物料 (库类别 / 耐压) | 工程核验依据 |",
            "| :---: | :--- | :--- | :--- | :--- |",
        ]
    )
    if (report.planned_actions if report.dry_run else report.verified_actions):
        for a in (report.planned_actions if report.dry_run else report.verified_actions):
            lines.append(
                f"| `{a.designator}` | `{a.role}` | `{a.old_supplier_part}` `{a.old_value}` ({a.old_part_class}, {a.old_voltage or '-'}) | "
                f"**`{a.new_supplier_part}`** `{a.new_value}` ({a.new_part_class}, {a.new_voltage or '-'}) | {a.reason} |"
            )
    else:
        lines.append("| - | - | 无需替换项 | - | 本轮没有可写入的动作 |")

    if report.intercepted_risks:
        lines.extend(
            [
                "",
                "## 4. 安全护栏风险拦截与人工复核建议",
                "",
                "| 位号 | 风险码 | 拦截原因 | 工程建议 |",
                "| :---: | :--- | :--- | :--- |",
            ]
        )
        for r in report.intercepted_risks:
            lines.append(f"| `{r.designator}` | `{r.code}` | {r.message} | {r.recommendation} |")

    errors = summary["format_errors"]
    fmt = "未核验" if errors is None else f"`{errors}`" + ("（校验失败）" if not summary["format_ok"] else "")
    lines.extend([
        "", "## 5. 格式与 EDA 门禁核验", "",
        *(["下列写后数据来自触发回滚的尝试。", ""] if report.rolled_back else []),
        f"- **格式 Error 数** {fmt}",
        f"- **PCB 覆铜重建区域数** {report.pcb_rebuilt_pour_count}",
    ])
    for label, key in GATE_FIELDS:
        before, after = summary["gates"][key]
        value = f"{before} → {after}" if after is not None else f"{before} 基线" if before is not None else "未核验"
        lines.append(f"- **{label}** {value}")

    if report.pcb_placement_checks:
        lines.extend(
            [
                "",
                "## 6. PCB 器件原位核验",
                "",
                "| PCB | 位号 | 保存后 X / Y (mil) | 旋转 (°) | 层 ID | 原位检查 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for check in report.pcb_placement_checks:
            placement = check["after"]
            action = "恢复后回读一致" if check["restored"] else "原位回读一致"
            if check.get("padRotationCompensated"):
                action += "（已补偿库封装零度方向差）"
            lines.append(
                f"| `{check['board']}` | `{check['designator']}` | "
                f"`{placement['x']}` / `{placement['y']}` | `{placement['rotation']}` | "
                f"`{placement['layer']}` | {action} |"
            )

    for title, rows in report.coverage.items():
        lines.extend(["", "### " + title, "", *("- " + row for row in rows)])
    for label, details in diagnostic_sections(report):
        if details:
            lines.extend(["", f"## {label}", "", "```json", json.dumps(details, ensure_ascii=False, indent=2), "```"])
    return "\n".join(lines) + "\n"


def _extract_smd_size(footprint_str: str) -> str:
    for code in ("0201", "0402", "0603", "0805", "1206", "1210", "2512"):
        if code in footprint_str:
            return code
    return ""


def _normalize_ic_package(raw_pkg: str) -> str:
    u = raw_pkg.strip().upper().replace("_", "-")
    if re.search(r"SOT-?23-?(?:THIN-?)?6|TSOT-?23-?6|SOT-?26\b", u):
        return "SOT-23-6"
    if re.search(r"SOT-?23-?(?:THIN-?)?5|TSOT-?23-?5|SOT-?25\b|SC-?74A", u):
        return "SOT-23-5"
    for std in (
        "SOT-23-6",
        "SOT-23-5",
        "SOT-23-3",
        "SOT-223",
        "SOIC-8",
        "SOP-8",
        "ESOP-8",
        "TSSOP-20",
        "QFN-16",
        "QFN-20",
        "QFN-32",
        "LQFP-48",
        "LQFP-64",
    ):
        compact = std.replace("-", "")
        if re.search(r"(?<![A-Z0-9])" + compact + r"(?![0-9])", u.replace("-", "")):
            return std
    return u
