"""Freeze explicit purchase choices on a fresh copy. Applying is a separate operation."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import shutil
from subprocess import TimeoutExpired

from ..cli_bridge import LcedaCliError, LCSC_SYS_LIB_UUID
from ..electrical_guard import verify_write, voltage_span
from ..eprj3_parser import resolve_eprj3_dir, ProjectSnapshot
from ..power_compatibility import passive_power_issue
from ..refactor_agent import EcoRefactorAgent, InterceptedRisk, passive_kind
from ..report_export import save_receipt, write_artifact
from ..review import make_selection, load_selection
from .procurement import BASIC, SKU, protection, envelope_issue


def resolve_locks(components, targets, by):
    refs, skus = defaultdict(list), defaultdict(list)
    for c in components:
        refs[c.designator].append(c)
        skus[c.supplier_part].append(c)
    resolved, errors = {}, {}
    for key, target in sorted(targets.items()):
        # C123 can be both a capacitor reference and a supplier number.
        if by == 'auto' and key in refs and key in skus:
            errors[key] = 'AMBIGUOUS_SOURCE'
            continue
        items = refs[key] if by == 'ref' or (by == 'auto' and key in refs) else skus[key]
        if not items:
            errors[key] = 'SOURCE_NOT_FOUND'
        for c in items:
            ref = c.designator
            if len(refs[ref]) != 1 or resolved.setdefault(ref, target) != target:
                errors[ref] = 'AMBIGUOUS_SOURCE'
            elif not SKU.fullmatch(c.supplier_part or '') or c.supplier_part == target:
                errors[ref] = 'INVALID_SOURCE_OR_NO_CHANGE'
    return resolved, errors


def _lookup(bridge, session, sku):
    if not isinstance(sku, str) or not SKU.fullmatch(sku):
        return None
    try:
        device = bridge.refresh_planned_library_devices(session, [sku])[sku]
        a = device['otherProperty']
        if (device.get('libraryUuid') == LCSC_SYS_LIB_UUID and device.get('uuid') and device.get('name')
                and a.get('Supplier') == 'LCSC' and a.get('Supplier Part') == sku and a.get('Manufacturer Part')):
            return device
    except (LcedaCliError, KeyError, AttributeError, ValueError, TypeError, TimeoutError, TimeoutExpired):
        return None


def check_lock(c, device, role, exclusions, components, evidence):
    ref = c.designator
    if not passive_kind(ref) or ref[0] not in ('R', 'C'):
        return 'UNSUPPORTED_DEVICE'
    if ref in exclusions.get('钽电容', ()):
        return 'POLARIZED_CAP_PROTECTED'
    if ref in exclusions.get('精密电阻', ()):
        return 'PRECISION_RESISTOR_PROTECTED'
    if ref in exclusions.get('反馈分压电阻', ()) or ref in exclusions.get('晶振偏置电阻', ()):
        return 'SENSITIVE_RESISTOR_PROTECTED'
    if ref in exclusions.get('有待人工复核的敏感件', ()):
        return 'SENSITIVE_CAP_PROTECTED'
    if issue := protection(ref[0], c.raw_properties, role):
        return issue
    a = device['otherProperty']
    if a.get('Designator') != ref[0]+'?':
        return 'TARGET_TYPE_MISMATCH'
    if a.get('JLCPCB Part Class') != BASIC:
        return 'TARGET_NOT_BASIC'
    if voltage_span(list(c.pin_nets.values()), evidence) is None:
        return 'SUPPLY_BOUND_MISSING'
    return (passive_power_issue(c, components) or
            envelope_issue(ref[0], [c.raw_properties], a))


def plan_locks(agent, session, components, eligible, decision, exclusions, sensitive, request, risks):
    """Evaluate only requested identities. Never use the generic candidate search."""
    locks, errors = request
    devices, actions = {}, []
    available = {c.designator: c for c in eligible}
    for ref, target in locks.items():
        if ref in errors:
            continue
        c = available.get(ref)
        if c is None:
            errors[ref] = 'SOURCE_UNVERIFIED'
            continue
        if target not in devices:
            devices[target] = _lookup(agent.bridge, session, target)
        device = devices[target]
        if not device:
            errors[ref] = 'TARGET_IDENTITY_UNVERIFIED'
            continue
        role = (decision.get('component_roles', {}).get(ref) or {}).get('role', '')
        evidence = decision['rail_evidence']
        if issue := check_lock(c, device, role, exclusions, components, evidence):
            errors[ref] = issue
            continue
        draft = []
        agent._plan_passive_basic_replacements(
            session_id=session, components=[c], decision=decision, planned=draft, risks=risks,
            handled_designators=set(), sensitive=sensitive, resistor_stress=decision['resistor_stress'],
            exact_device=device)
        if not draft:
            if not any(r.designator == ref for r in risks):
                errors[ref] = 'PASSIVE_UNVERIFIED'
            continue
        action, = draft
        if action.new_supplier_part != target:
            errors[ref] = 'TARGET_IDENTITY_MISMATCH'
            continue
        try:
            verify_write(components, draft, devices, evidence, [], {})
        except ValueError as exc:
            risks.append(InterceptedRisk(ref, 'ELECTRICAL_GUARD_BLOCK', 'HIGH', str(exc), '保留原料。'))
        else:
            actions.append(action)
    for ref, code in errors.items():
        risks.append(InterceptedRisk(ref, code, 'HIGH', f'{ref} → {locks.get(ref, "?")} · {code}', '保留原料并复核采购建议。'))
    return actions, devices, locks


def plan_targets(project, targets, *, rail_limits, by='auto', decision_file=None, agent=None):
    """Plan against a caller-owned isolated copy, without generating a selection."""
    if by not in ('auto', 'ref', 'sku') or not targets or not all(isinstance(k, str) and k for k in targets):
        raise ValueError('INVALID_TARGET_MAP')
    if any(not isinstance(v, str) for v in targets.values()):
        raise ValueError('INVALID_TARGET_ID')
    if any(type(v) not in (int, float) or not 0 < abs(v) < 1000 for v in (rail_limits or {}).values()):
        raise ValueError('INVALID_RAIL_LIMIT')
    return (agent or EcoRefactorAgent()).plan(
        project, locked_targets=(dict(targets), by), rail_limits=rail_limits, decision_file=decision_file,
        use_offline_heuristic=True, preserve_pours=True)


def freeze(project, folder, targets, *, rail_limits, by='auto', decision_file=None, agent=None):
    """Create a new job folder containing the isolated project and sealed proposal.

    targets maps SKU or designator to an exact C number. Use by='sku' or 'ref'
    to resolve ambiguous names. No selection file is emitted for an empty plan.
    """
    source, manifest = resolve_eprj3_dir(project)
    folder = Path(folder).resolve()
    if (folder.is_relative_to(source) or len(list(source.glob('*.eprj3'))) != 1
            or not any((source/'sch').rglob('*.esch2')) or not any((source/'pcb').rglob('*.epcb2'))):
        raise ValueError('INCOMPLETE_OR_UNSAFE_PROJECT')
    folder.mkdir(parents=True, exist_ok=False)
    copy = Path(shutil.copytree(source, folder/'project'/source.name))
    plan = plan_targets(copy, targets, rail_limits=rail_limits, by=by, decision_file=decision_file, agent=agent)
    if (plan['project_manifest'] != manifest.name or
            ProjectSnapshot(source).compute_tree_digest() != plan['project_sha256']):
        raise ValueError('STALE_PROJECT_PLAN')
    def save(name, obj):
        write_artifact(folder/name, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False))
    save('approval.json', plan)
    if plan['approval_groups']:
        selection, _ = make_selection(plan, groups=[g['group_id'] for g in plan['approval_groups']])
        save('selection.json', selection)
    return plan


def apply(folder, *, agent=None):
    """Apply the sealed selection only to this job's copy, exporting a standard receipt."""
    folder = Path(folder).resolve()
    approval, selection = folder/'approval.json', folder/'selection.json'
    selected = load_selection(approval, selection)
    if not selected.plan.get('locked_targets') or (folder/'receipt.json').exists():
        raise ValueError('INVALID_OR_COMPLETED_JOB')
    project, = (folder/'project').iterdir()
    if not project.resolve().is_relative_to(folder) or not project.is_dir():
        raise ValueError('UNSAFE_PROJECT_COPY')
    report = (agent or EcoRefactorAgent()).apply(project, approval, selection_file=selection)
    save_receipt(folder/'receipt.json', report, '按采购选择锁定具体立创编号')
    return report
