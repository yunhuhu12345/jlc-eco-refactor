"""Offline approval selection. A digest detects editing, it does not authenticate a signer."""
from __future__ import annotations

import json
from pathlib import Path

from .approval import _unique_fields, action_key, estimated_diff, fingerprint, select_groups


def _read(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream, object_pairs_hook=_unique_fields)


def _diff(selection):
    rows = selection.plan.get("board_bom")
    if not isinstance(rows, list):
        raise ValueError("APPROVAL_REPLAN_REQUIRED：请重新冻结整板 BOM")
    bom = {tuple(key): tuple(value) for key, value in rows}
    actions = [a for group in selection.groups for a in group["actions"]]
    if len(rows) != len(bom) or any(bom.get(action_key(a)) != (a["old_supplier_part"], a["old_part_class"])
                                     for a in actions):
        raise ValueError("INVALID_APPROVAL_PLAN：整板 BOM 与动作不一致")
    return {"selected_components": len(actions), **estimated_diff(bom, actions)}


def make_selection(plan, groups=(), skus=(), reviews=()):
    selected = select_groups(plan, only_ids=groups, only_skus=skus, ack_reviews=reviews, mixed=True)
    if not selected.groups:
        raise ValueError("EMPTY_SELECTION：未勾选审批项")
    data = {"schema_version": "1.0", "plan_sha256": plan["plan_sha256"],
            "project_sha256": plan["project_sha256"], "selected_group_ids": sorted(set(groups)),
            "selected_skus": list(selected.selected_skus), "acknowledged_reviews": selected.acknowledged_reviews,
            "estimated_bom_diff": _diff(selected)}
    if "locked_targets" in plan:
        data["locked_targets"] = {a["designator"]: a["target_lcsc_id"]
                                  for g in selected.groups for a in g["actions"]}
    data["selection_sha256"] = selected.selection_sha256 = fingerprint(data)
    return data, selected


def load_selection(approval_file, selection_file):
    plan, data = _read(approval_file), _read(selection_file)
    try:
        seal = data.pop("selection_sha256")
        if seal != fingerprint(data):
            raise ValueError("INVALID_SELECTION_HASH")
        if data["plan_sha256"] != plan["plan_sha256"] or data["project_sha256"] != plan["project_sha256"]:
            raise ValueError("STALE_SELECTION：审批单或工程指纹不匹配")
        # Re-derive all evidence, totals and sources. Never trust the supplied review values.
        _, selected = make_selection(plan, data["selected_group_ids"], data["selected_skus"],
                                     data["acknowledged_reviews"])
        if seal != selected.selection_sha256:
            raise ValueError("INVALID_SELECTION：选择单与冻结证据不一致")
        return selected
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("INVALID_SELECTION：选择单结构无效") from exc


def _show(selected, out):
    diff = _diff(selected)
    print("已选 {selected_components} 件 | 扩展 SKU 消除 {eliminated_extended_sku_types} / "
          "新增 {introduced_extended_sku_types} / 净减 {net_eliminated_extended_sku_types} | "
          "预计净省 ¥{estimated_saved_feeder_fee_cny:.2f}".format(**diff), file=out)
    for group in selected.groups:
        for action in group["actions"]:
            if action.get("review_required"):
                ref = action["designator"]
                status = "已确认" if ref in selected.acknowledged_reviews else "待复核"
                print(status, ref, action["sensitive_role"], action["review_evidence"]["review_conditions"], file=out)
        for line in group.get("power_compatibility", {}).get("summary", []):
            print(line, file=out)


def interactive(plan, stream, out):
    groups, skus, reviews = set(), set(), set()
    while True:
        selected = select_groups(plan, only_ids=groups, only_skus=skus, ack_reviews=reviews, mixed=True, preview=True)
        for group in plan["approval_groups"]:
            gid = group["group_id"]
            refs = ", ".join(a["designator"] + "→" + a["target_lcsc_id"] for a in group["actions"])
            mark = "x" if gid in groups else "+" if gid in selected.approval_sources else " "
            print(f"[{mark}] group {gid}  {refs}", file=out)
        for sku, bundle in plan["sku_bundles"].items():
            pending = ",".join(r["designator"] for r in bundle["reviews"])
            label = "不可整包" if bundle["protected"] else "待复核 " + pending if pending else ""
            print(f"[{'x' if sku in skus else ' '}] sku {sku}  {bundle['total_instances']} 颗 {label}", file=out)
        _show(selected, out)
        print("切换 group ID / sku C编号 / ack 位号（+ 为整包包含）| save 保存 | quit 放弃 > ",
              file=out, flush=True, end="")
        command = stream.readline().strip().split()
        if not command or command == ["quit"]:
            raise ValueError("已取消，未生成选择单")
        if command == ["save"]:
            return make_selection(plan, groups, skus, reviews)
        if len(command) != 2 or command[0] not in ("group", "sku", "ack"):
            print("未知操作", file=out)
            continue
        kind, value = command
        target = {"group": groups, "sku": skus, "ack": reviews}[kind]
        toggle = {value if kind == "group" else value.upper()}
        target ^= toggle
        try:
            draft = select_groups(plan, only_ids=groups, only_skus=skus, mixed=True, preview=True)
            required = {a["designator"].upper() for g in draft.groups for a in g["actions"] if a.get("review_required")}
            if kind == "ack" and not toggle <= required:
                raise ValueError("只能逐项确认已选的待复核位号")
            reviews.intersection_update(required)
        except ValueError as exc:
            target ^= toggle
            print(exc, file=out)


def run_review(args, stream, out):
    plan = _read(args.approval_file)
    if args.select_group or args.select_sku or args.ack_review:
        data, selected = make_selection(plan, args.select_group, args.select_sku, args.ack_review)
    else:
        data, selected = interactive(plan, stream, out)
    _show(selected, out)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print("选择单 SHA-256", selected.selection_sha256, file=out)
