"""Frozen ECO approval documents and approval-group integrity checks."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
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
        if action["role"] not in ("regulator_chip_swap", "pin_to_pin_swap"):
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


def sku_bundles(groups, bom, risks, sensitive):
    """Count physical BOM positions, including unplanned and protected references."""
    # live_bom preserves extra symbol records with a primitive ID suffix.
    # A shared reference counts once per SKU but cannot be approved atomically.
    ambiguous = {key[:3] for key in bom if len(key) == 4}
    by_part = {}
    for key, (part, part_class) in bom.items():
        if part_class == "Extended Part" and re.fullmatch(r"C\d+", part or ""):
            by_part.setdefault(part, set()).add(key[:3])
    by_action = {action_key(group["actions"][0]): group for group in groups
                 if group["kind"] == "basic_costdown"}
    risk_reasons = {}
    for risk in risks:
        risk_reasons.setdefault(risk.designator, []).append(f"{risk.code}: {risk.message}")
    bundles = {}
    for part, instances in sorted(by_part.items()):
        if not any(re.fullmatch(r"[CR]\d+", ref, re.I) for _, _, ref in instances):
            continue
        eligible, protected, reviews = [], [], []
        for key in sorted(instances):
            schematic, page, ref = key
            location = {"schematic_name": schematic, "page_name": page, "designator": ref}
            group = by_action.get(key) if key not in ambiguous else None
            if group is None:
                reason = "同位号含多条符号记录，无法独立替换" if key in ambiguous else "无独立、合规的基础库替换动作"
                protected.append({**location, "reasons": risk_reasons.get(ref, [reason])})
                continue
            action = group["actions"][0]
            eligible.append(group)
            if action.get("review_required"):
                reviews.append({**location, "reason": sensitive[ref]["review_conditions"]})
        diff = estimated_diff(bom, [group["actions"][0] for group in eligible])
        bundles[part] = {
            "old_lcsc_id": part, "total_instances": len(instances),
            "eligible_count": len(eligible), "safe_count": len(eligible) - len(reviews),
            "protected": protected, "reviews": reviews,
            "group_ids": [group["group_id"] for group in eligible],
            "bundle_ready": not protected and not reviews,
            "estimated_bom_diff": diff,
        }
    return bundles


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
    acknowledged_reviews: dict[str, dict[str, Any]] = field(default_factory=dict)
    selected_skus: tuple[str, ...] = ()
    selection_sha256: str | None = None

    def audit(self) -> dict[str, Any]:
        return {
            "mode": "approval_apply",
            "plan_sha256": self.plan["plan_sha256"],
            "project_sha256": self.plan["project_sha256"],
            "selection_sha256": self.selection_sha256,
            "selection_mode": self.selection_mode,
            "approved_group_ids": list(self.approval_sources),
            "approval_sources": self.approval_sources,
            "ignored_file_approved_groups": self.ignored_file_approved_groups,
            "acknowledged_reviews": self.acknowledged_reviews,
            "selected_skus": list(self.selected_skus),
            "approval_action_groups": {action["designator"]: group["group_id"]
                                       for group in self.groups for action in group["actions"]},
        }


def select_groups(plan: dict[str, Any], ids=(), approve_all=False, *,
                  only_ids=(), only_skus=(), ack_reviews=(), mixed=False, preview=False) -> ApprovalSelection:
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
                if roles[0] == 'pin_to_pin_swap':
                    a = actions[0]
                    if (len(actions) != 1 or divider is not None or identifier != 'chip-' + refs[0]
                            or a['align_pcb_pads'] is not True or a['review_required'] is not True
                            or not a['review_evidence']['pins'] or a['sensitive_role'] != a['review_evidence']['category']):
                        raise ValueError
                elif roles[0] != "regulator_chip_swap":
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
                  or roles[0] in ("regulator_chip_swap", "pin_to_pin_swap") or divider is not None
                  or actions[0]["target_part_class"] != "Basic Part"):
                raise ValueError
        if "locked_targets" in plan:
            locks = plan["locked_targets"]
            if any(g["kind"] != "basic_costdown" or any(
                    locks.get(a["designator"]) != a["target_lcsc_id"] for a in g["actions"]) for g in groups):
                raise ValueError
        if plan["plan_sha256"] != plan_seal(plan):
            raise ValueError
        if (not isinstance(plan["project_manifest"], str) or not isinstance(plan["project_sha256"], str)
            or len(plan["project_sha256"]) != 64 or type(plan["preserve_pours"]) is not bool):
            raise ValueError
    except (KeyError, TypeError, IndexError, AttributeError, ValueError):
        raise ValueError("INVALID_APPROVAL_PLAN：完整性校验失败或原子审批组结构不完整") from None
    selected, only = set(ids), set(only_ids)
    skus = {sku.upper() for sku in only_skus}
    acknowledgements = {ref.upper() for ref in ack_reviews}
    if (only and (selected or approve_all or (skus and not mixed))) or (skus and (selected or approve_all)):
        raise ValueError("--only-group / --only-sku 与其他选组方式互斥")
    by_id = {group["group_id"]: group for group in groups}
    sku_for_group = {}
    for sku in sorted(skus):
        bundle = plan.get("sku_bundles", {}).get(sku)
        if bundle is None:
            raise ValueError(f"UNKNOWN_SKU_BUNDLE：{sku}")
        group_ids = bundle["group_ids"]
        if (bundle["protected"] or len(group_ids) != bundle["total_instances"] or not group_ids):
            protected = "、".join(item["designator"] for item in bundle["protected"])
            raise ValueError(f"SKU_BUNDLE_INCOMPLETE：{sku} 仅 {len(group_ids)}/{bundle['total_instances']} 可替换，保留 {protected}")
        for group_id in group_ids:
            group = by_id.get(group_id)
            if (group is None or group["kind"] != "basic_costdown" or group_id in sku_for_group
                or group["actions"][0]["old_supplier_part"] != sku
                or group["actions"][0]["old_part_class"] != "Extended Part"):
                raise ValueError(f"INVALID_APPROVAL_PLAN：{sku} 包含重复或非独立阻容组")
            sku_for_group[group_id] = sku
    if unknown := (selected | only) - seen_ids:
        raise ValueError("UNKNOWN_APPROVAL_GROUP：" + "、".join(sorted(unknown)))
    mode = ("selection_file" if mixed else "only_skus" if skus else "only_groups" if only else "approve_all" if approve_all
            else "merge_groups" if selected else "plan_file_only")
    sources = {}
    approved = []
    ignored = []
    for group in groups:
        key = group["group_id"]
        if mixed:
            reasons = [f"selection_group:{key}"] if key in only else []
            if key in sku_for_group:
                reasons.append(f"selection_sku:{sku_for_group[key]}")
            if group["approved"]:
                ignored.append(key)
        elif only or skus:
            reasons = (["cli_only_group"] if key in only else
                       [f"cli_only_sku:{sku_for_group[key]}"] if key in sku_for_group else [])
            if group["approved"] and (skus or not reasons):
                ignored.append(key)
        else:
            reasons = [source for source, active in (
                ("cli_approve_all", approve_all), ("cli_approve_group", key in selected),
                ("plan_file", group["approved"]),
            ) if active]
        if reasons:
            sources[key] = reasons
            approved.append(group)
    required = {action["designator"].upper(): (group["group_id"], action)
                for group in approved for action in group["actions"] if action.get("review_required")}
    if not preview and (missing := required.keys() - acknowledgements):
        code = "SKU_BUNDLE_REVIEW_REQUIRED" if skus else "CAPACITOR_REVIEW_REQUIRED"
        if any(required[r][1]['role'] == 'pin_to_pin_swap' for r in missing):
            code = 'IC_REVIEW_REQUIRED'
        details = "；".join(f"{ref}（{required[ref][1]['sensitive_role']}）" for ref in sorted(missing))
        raise ValueError(f"{code}：请人工核对 {details} 后逐项使用 --ack-review")
    if extra := acknowledgements - required.keys():
        raise ValueError("UNKNOWN_REVIEW_ACK：本次选择没有这些待复核项 " + "、".join(sorted(extra)))
    recorded = {ref: {"group_id": group_id, "sensitive_role": action["sensitive_role"],
                      "source": "selection_ack_review" if mixed else "cli_ack_review", "evidence": action["review_evidence"]}
                for ref, (group_id, action) in required.items() if ref in acknowledgements}
    return ApprovalSelection(plan, approved, mode, sources, ignored, recorded, tuple(sorted(skus)))


def load_approval(path: str | Path, ids=(), approve_all=False, *, only_ids=(),
                  only_skus=(), ack_reviews=()) -> ApprovalSelection:
    with Path(path).open(encoding="utf-8-sig") as stream:
        return select_groups(json.load(stream, object_pairs_hook=_unique_fields), ids, approve_all,
                             only_ids=only_ids, only_skus=only_skus, ack_reviews=ack_reviews)
