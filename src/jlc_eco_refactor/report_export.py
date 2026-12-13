"""Serialize ECO receipts and export the verified procurement difference."""
from __future__ import annotations

import csv
from dataclasses import asdict
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.datasheet_extractor import DatasheetFacts
from jlc_eco_refactor.electrical_solver import JLC_EXTENDED_FEEDER_FEE_CNY
from jlc_eco_refactor.html_report import render_html_report
from jlc_eco_refactor.refactor_agent import (
    InterceptedRisk, PlannedAction, RefactorReport, render_markdown_report, result_summary,
)


OUTPUT_FIELDS = ("report_out", "html_out", "json_out", "bom_diff_out", "receipt_out")
CSV_FIELDS = (
    "schematic_name", "page_name", "designator", "group_id", "approval_source", "selection_mode", "selection_sha256",
    "old_lcsc_id", "old_part_class", "old_value", "old_voltage", "new_lcsc_id",
    "new_part_class", "new_value", "new_voltage", "qty", "sku_fee_impact", "readback_status", "reason",
    "run_status", "eliminated_extended_sku_types", "introduced_extended_sku_types",
    "net_eliminated_extended_sku_types", "estimated_saved_feeder_fee_cny",
)


def validate_output_paths(directory, outputs, *, inputs=()):
    paths = [path.resolve() for path in outputs if path is not None]
    if any(path.is_relative_to(Path(directory).resolve()) for path in paths):
        raise ValueError("审批单、回执和报告请保存到工程目录之外")
    if len(set(paths)) != len(paths) or set(paths).intersection(path.resolve() for path in inputs if path):
        raise ValueError("输入与各项输出需要使用不同路径")
    if any(a != b and a.is_relative_to(b) for a in paths for b in paths):
        raise ValueError("输出文件不能同时作为另一输出的目录")


def _spreadsheet_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def render_bom_diff(report):
    summary = result_summary(report)
    actions = (report.planned_actions if report.dry_run and not report.rolled_back
               else report.verified_actions if summary["written"] else [])
    audit = report.llm_audit
    group_map = audit.get("approval_action_groups", {})
    sources = audit.get("approval_sources", {})
    savings = report.smt_savings
    eliminated = set(savings.get("eliminated_skus", ()))
    introduced = set(savings.get("introduced_skus", ()))
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_FIELDS)
    # Board totals are non-additive. Emit once, separately from each SKU contribution.
    for index, action in enumerate(actions):
        group = group_map.get(action.designator, "")
        net = int(action.old_supplier_part in eliminated) - int(action.new_supplier_part in introduced)
        eliminated.discard(action.old_supplier_part)
        introduced.discard(action.new_supplier_part)
        writer.writerow(_spreadsheet_cell(value) for value in (
            action.schematic_name, action.page_name, action.designator, group,
            "+".join(sources.get(group, ())), audit.get("selection_mode", ""), audit.get("selection_sha256"),
            action.old_supplier_part, action.old_part_class, action.old_value, action.old_voltage,
            action.new_supplier_part, action.new_part_class, action.new_value, action.new_voltage,
            1, round(net * JLC_EXTENDED_FEEDER_FEE_CNY, 2),
            "preview" if report.dry_run else "verified", action.reason, summary["status"],
            *(savings.get(key, 0) if index == 0 else "" for key in CSV_FIELDS[-4:]),
        ))
    return output.getvalue()


def _json(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _report_data(report):
    return {**asdict(report), "result_summary": result_summary(report)}


def write_artifact(path, content, *, encoding="utf-8"):
    """Replace one output atomically, leaving an existing file intact on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding=encoding, newline="",
                                dir=path.parent, prefix=".jlc-eco-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _receipt(report, user_query):
    return _json({"schema_version": "1.0", "user_query": user_query, "report": _report_data(report)})


def read_receipt(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != "1.0":
        raise ValueError("不支持的执行回执版本")
    try:
        report = data["report"]
        stored_summary = report.pop("result_summary")
        for key, cls in (("planned_actions", PlannedAction), ("verified_actions", PlannedAction),
                         ("intercepted_risks", InterceptedRisk)):
            report[key] = [cls(**item) for item in report[key]]
        for key in ("before_drc", "after_drc"):
            if report[key] is not None:
                report[key] = DrcSnapshot(**report[key])
        report["datasheet_checks"] = {ref: DatasheetFacts(**item) for ref, item in report["datasheet_checks"].items()}
        result = RefactorReport(**report)
        if stored_summary != result_summary(result) or not isinstance(data["user_query"], str):
            raise ValueError("回执结果摘要与数据不符")
        return result, data["user_query"]
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("执行回执结构无效") from exc


def export_reports(report, args, *, user_query="", completed=None):
    renderers = {
        "report_out": (lambda: render_markdown_report(report), "utf-8"),
        "html_out": (lambda: render_html_report(report, user_query=user_query), "utf-8"),
        "json_out": (lambda: _json(_report_data(report)), "utf-8"),
        "bom_diff_out": (lambda: render_bom_diff(report), "utf-8-sig"),
    }
    for field, (render, encoding) in renderers.items():
        path = getattr(args, field, None)
        if path is not None:
            write_artifact(path, render(), encoding=encoding)
            if completed is not None:
                completed.append(field)


def save_receipt(path, report, user_query):
    write_artifact(path, _receipt(report, user_query))


def recovery_receipt(report, args, user_query):
    requested = getattr(args, "receipt_out", None)
    filename = f"eco-receipt-{uuid4().hex}.json"
    project = Path(report.project_dir).resolve()
    destinations = [requested, project.parent / ".jlc_backups" / "receipts" / filename]
    destinations.extend(getattr(args, field).resolve().parent / filename
                        for field in OUTPUT_FIELDS if getattr(args, field, None))
    destinations.append(Path.cwd() / ".jlc_backups" / "receipts" / filename)
    for path in destinations:
        if path is None or path.resolve().is_relative_to(project):
            continue
        try:
            save_receipt(path, report, user_query)
        except OSError:
            continue
        return path
    return None
