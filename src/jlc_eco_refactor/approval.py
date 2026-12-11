"""Frozen ECO approval documents and approval-group integrity checks."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from jlc_eco_refactor.electrical_solver import estimate_smt_fee_savings


def fingerprint(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def plan_seal(plan: dict[str, Any]) -> str:
    payload = {key: value for key, value in plan.items() if key != "plan_sha256"}
    payload["approval_groups"] = [
        {key: value for key, value in group.items() if key != "approved"}
        for group in plan["approval_groups"]
    ]
    return fingerprint(payload)


def action_key(action):
    return action["schematic_name"], action["page_name"], action["designator"]


def estimated_diff(bom, actions):
    projected = dict(bom)
    for action in actions:
        projected[action_key(action)] = (action["target_lcsc_id"], action["target_part_class"])
    return estimate_smt_fee_savings(
        [{"old_part_class": action["old_part_class"], "new_part_class": action["target_part_class"],
          "old_supplier_part": action["old_supplier_part"], "new_supplier_part": action["target_lcsc_id"]} for action in actions],
        before_bom=bom.values(), after_bom=projected.values(),
    )


def group_actions(actions, dividers, bom):
    """Each divider log reserves its regulator and both resistors as a unit."""
    by_ref = {action["designator"]: action for action in actions}
    if len(by_ref) != len(actions):
        raise ValueError("INVALID_APPROVAL_PLAN：计划含重复位号")
    groups = []
    assigned = set()
    by_regulator = {item["regulator"]: item for item in dividers}
    for action in actions:
        ref = action["designator"]
        if action["role"] != "regulator_chip_swap":
            continue
        divider = by_regulator.get(ref)
        refs = [ref] if divider is None else [ref, divider["r_top_designator"], divider["r_bot_designator"]]
        if len(set(refs)) != len(refs) or any(name not in by_ref or name in assigned for name in refs):
            raise ValueError("INVALID_APPROVAL_PLAN：芯片联动组缺少动作或存在重复占用")
        bundle = [by_ref[name] for name in refs]
        assigned.update(refs)
        groups.append({"group_id": f"chip-{ref}", "kind": "chip_swap_bundle", "approved": False,
                       "actions": bundle, "divider": divider, "estimated_bom_diff": estimated_diff(bom, bundle)})
    for action in actions:
        ref = action["designator"]
        if ref not in assigned:
            groups.append({"group_id": f"basic-{ref}", "kind": "basic_costdown", "approved": False,
                           "actions": [action], "divider": None, "estimated_bom_diff": estimated_diff(bom, [action])})
    return groups


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"INVALID_APPROVAL_PLAN：JSON 字段重复 {key}")
        result[key] = value
    return result


@dataclass
class ApprovalSelection:
    plan: dict[str, Any]
    groups: list[dict[str, Any]]
    selection_mode: str
    approval_sources: dict[str, list[str]]
    ignored_file_approved_groups: list[str]

    def audit(self) -> dict[str, Any]:
        return {
            "mode": "approval_apply",
            "plan_sha256": self.plan["plan_sha256"],
            "project_sha256": self.plan["project_sha256"],
            "selection_mode": self.selection_mode,
            "approved_group_ids": list(self.approval_sources),
            "approval_sources": self.approval_sources,
            "ignored_file_approved_groups": self.ignored_file_approved_groups,
            "approval_action_groups": {action["designator"]: group["group_id"]
                                       for group in self.groups for action in group["actions"]},
        }


def select_groups(plan: dict[str, Any], ids=(), approve_all=False, *, only_ids=()) -> ApprovalSelection:
    groups = plan.get("approval_groups") if isinstance(plan, dict) else None
    if not isinstance(groups, list) or plan.get("schema_version") != "1.0":
        raise ValueError("INVALID_APPROVAL_PLAN：审批单格式或版本无效")
    seen_ids = set()
    seen_actions = set()
    try:
        for group in groups:
            identifier = group["group_id"]
            if not isinstance(identifier, str) or not identifier or identifier in seen_ids:
                raise ValueError
            if type(group["approved"]) is not bool:
                raise ValueError
            seen_ids.add(identifier)
            actions = group["actions"]
            if not isinstance(actions, list) or not actions:
                raise ValueError
            refs = [a["designator"] for a in actions]
            keys = [action_key(a) for a in actions]
            if len(set(keys)) != len(keys) or seen_actions.intersection(keys):
                raise ValueError
            seen_actions.update(keys)
            if any(not a["target_lcsc_id"] or "approved" in a for a in actions):
                raise ValueError
            divider = group["divider"]
            roles = [a["role"] for a in actions]
            if group["kind"] == "chip_swap_bundle":
                if roles[0] != "regulator_chip_swap":
                    raise ValueError
                if divider is None:
                    if len(refs) != 1:
                        raise ValueError
                elif (refs != [divider["regulator"], divider["r_top_designator"], divider["r_bot_designator"]]
                      or roles[1:] != ["feedback_divider", "feedback_divider"]
                      or actions[0]["target_lcsc_id"] != divider["new_chip_lcsc"]
                      or actions[1]["target_value"] != divider["r_top_new"]
                      or actions[2]["target_value"] != divider["r_bot_new"]):
                    raise ValueError
            elif (group["kind"] != "basic_costdown" or len(refs) != 1
                  or roles[0] == "regulator_chip_swap" or divider is not None
                  or actions[0]["target_part_class"] != "Basic Part"):
                raise ValueError
        if plan["plan_sha256"] != plan_seal(plan):
            raise ValueError
        if (not isinstance(plan["project_manifest"], str) or not isinstance(plan["project_sha256"], str)
            or len(plan["project_sha256"]) != 64 or type(plan["preserve_pours"]) is not bool):
            raise ValueError
    except (KeyError, TypeError, IndexError, AttributeError, ValueError):
        raise ValueError("INVALID_APPROVAL_PLAN：完整性校验失败或原子审批组结构不完整") from None
    selected, only = set(ids), set(only_ids)
    if only and (selected or approve_all):
        raise ValueError("--only-group 与 --approve-group / --approve-all 互斥")
    if unknown := (selected | only) - seen_ids:
        raise ValueError("UNKNOWN_APPROVAL_GROUP：" + "、".join(sorted(unknown)))
    mode = "only_groups" if only else "approve_all" if approve_all else "merge_groups" if selected else "plan_file_only"
    sources = {}
    approved = []
    ignored = []
    for group in groups:
        key = group["group_id"]
        if only:
            reasons = ["cli_only_group"] if key in only else []
            if not reasons and group["approved"]:
                ignored.append(key)
        else:
            reasons = [source for source, active in (
                ("cli_approve_all", approve_all), ("cli_approve_group", key in selected),
                ("plan_file", group["approved"]),
            ) if active]
        if reasons:
            sources[key] = reasons
            approved.append(group)
    return ApprovalSelection(plan, approved, mode, sources, ignored)


def load_approval(path: str | Path, ids=(), approve_all=False, *, only_ids=()) -> ApprovalSelection:
    with Path(path).open(encoding="utf-8-sig") as stream:
        return select_groups(json.load(stream, object_pairs_hook=_unique_fields), ids, approve_all, only_ids=only_ids)
