"""Render the archived compatibility matrix as a single offline HTML page."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from urllib.parse import quote, unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
from jlc_eco_refactor.html_report import html_page, table, text  # noqa: E402


@dataclass(frozen=True)
class ArchiveRow:
    vendor: str
    model: str
    access: str
    rails: str
    written: str
    gates: str
    report_path: str
    log_path: str


def _plain(markdown: str) -> str:
    return markdown.strip().replace("**", "").replace(chr(96), "").replace(r"\|", "|")


def _section(markdown: str, heading: str) -> str:
    match = re.search(rf"^##\s+{re.escape(heading)}[^\n]*\n(.*?)(?=^##\s|\Z)", markdown, re.M | re.S)
    return match[1] if match else ""


def _link_source(field: str, label: str) -> str:
    match = re.search(rf"\[{re.escape(label)}\]\(([^)\n]+)\)", field)
    return match[1].strip() if match else ""


def _rows(summary: str) -> list[ArchiveRow]:
    rows = []
    for line in summary.splitlines():
        if not re.match(r"^\s*\|\s*\d+\s*\|", line):
            continue
        cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
        if len(cells) != 8:
            raise ValueError("兼容矩阵数据行应包含 8 列")
        vendor, model, access, rails, written, gates = map(_plain, cells[1:7])
        rows.append(ArchiveRow(vendor, model, access, rails, written, gates,
                               _link_source(cells[7], "报告"), _link_source(cells[7], "日志")))
    if not rows:
        raise ValueError("兼容矩阵缺少已通过实测的归档行")
    return rows


def _safe_path(value: str, suffix: str | tuple[str, ...]) -> PurePosixPath | None:
    """Only archived relative file paths can be rendered as links."""
    try:
        raw = unquote(value)
        url = urlsplit(raw)
        path = PurePosixPath(url.path)
    except ValueError:
        return None
    allowed = (suffix,) if isinstance(suffix, str) else suffix
    if (not raw or "\\" in raw or any(ord(c) < 32 for c in raw) or ":" in raw or "%" in raw
            or url.netloc or url.query or url.fragment or path.is_absolute()
            or ".." in path.parts or path.suffix.lower() not in allowed):
        return None
    return path


def _archive_file(root: Path, path: PurePosixPath | None) -> Path | None:
    if path is None:
        return None
    candidate = root.joinpath(*path.parts).resolve()
    return candidate if candidate.is_relative_to(root) and candidate.is_file() else None


def _link(target: Path | None, parent: Path, label: str) -> str:
    if target is None:
        return ""
    try:
        relative = os.path.relpath(target, parent)
    except ValueError:  # For explicitly configured input on another Windows volume.
        url = target.as_uri()
    else:
        url = quote(Path(relative).as_posix(), safe="/")
    return f'<a href="{text(url)}">{text(label)}</a>'


def _logs(directory: Path) -> dict[str, dict]:
    result = {}
    for file in directory.glob("*.json"):
        try:
            resolved = file.resolve()
            if not resolved.is_relative_to(directory):
                continue
            audit = json.loads(resolved.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(audit, dict):
            result[file.name] = audit
    return result


def _audit_time(audit: dict) -> str:
    stamp = audit.get("timestamp")
    if not isinstance(stamp, str) or not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp
    if moment.tzinfo is None:
        return stamp
    return moment.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M UTC+8")


def _cloud_results(directory: Path, output_dir: Path) -> str:
    panels = []
    for path in sorted(directory.glob("*/run.json"), reverse=True):
        parent = path.parent.resolve()
        if not parent.is_relative_to(directory.resolve()) or not path.resolve().is_relative_to(parent):
            continue
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(batch, dict) or not isinstance(batch.get("results"), list):
            continue
        rows = []
        for row in batch["results"]:
            if not isinstance(row, dict):
                continue
            audit = row.get("audit") if isinstance(row.get("audit"), dict) else {}
            gates = row.get("gates") if isinstance(row.get("gates"), dict) else {}
            errors = row.get("format_errors")
            checks = [f"格式 Error={errors}"] if type(errors) is int else []
            for key, label in (("sch_error_count", "ERC"), ("pcb_violation_count", "DRC"),
                               ("pcb_ratline_count", "飞线")):
                values = gates.get(key)
                if isinstance(values, list) and len(values) == 2:
                    checks.append(f"{label} {values[0]}→{values[1]}")
            if "model_reasoning" in row:
                checks.extend([str(row.get("task")), f"模型推理 {'通过' if row['model_reasoning'] else '未通过'}",
                               f"规则兜底 {'有补全' if any(row.get('rule_adjustments', {}).values()) else '无补全'}",
                               f"EDA 闭环 {'通过' if row['eda_closure'] else '未通过'}"])
            status = {"PASS": "通过", "FAIL": "未通过", "ERROR": "调用失败",
                      "PREVIEW": "预演", "NO_CHANGES": "无变更"}.get(str(row.get("status")), "—")
            evidence = "".join(
                _link(_archive_file(parent, _safe_path(str(row.get(key) or ""), suffix)), output_dir, label)
                for key, suffix, label in (("report", ".html", "HTML 报告"), ("log", ".json", "审计 JSON"))
            )
            duration, tokens, cost = (audit.get(key) for key in ("latency_ms", "total_tokens", "estimated_cost_cny"))
            readings = [f"{duration} ms" if type(duration) in (int, float) else "—",
                        f"{tokens} Token" if type(tokens) is int else "—",
                        f"¥{cost:.6f}" if type(cost) in (int, float) else "—"]
            rows.append((text(row.get("vendor")), text(audit.get("model_returned") or row.get("model_requested")),
                         text(" / ".join(readings)), text(row.get("written")),
                         text((" / ".join(checks)) or row.get("error")), text(status),
                         f'<div class="evidence">{evidence or "—"}</div>'))
        when = _audit_time(batch)
        label = f"{text(batch.get('project'))} · {text(when)}"
        panels.append(f'<section class="panel"><h2>云端批次 · {label}</h2>'
                      + table(("厂商", "模型", "耗时 / 用量 / 估算", "写入", "门禁", "结果", "证据"),
                              rows, classes="matrix") + "</section>")
    return "".join(panels)


def render_matrix_html(
    matrix_path: Path,
    logs_dir: Path,
    output_dir: Path | None = None,
    cloud_dir: Path | None = None,
    include_cloud_runs: bool = True,
) -> str:
    """Render the Markdown archive and enrich its rows using their exact linked log."""
    matrix_path = matrix_path.resolve()
    logs_dir = logs_dir.resolve()
    output_dir = (output_dir or matrix_path.parent).resolve()
    markdown = matrix_path.read_text(encoding="utf-8-sig")
    summary = _section(markdown, "已通过实测厂商")
    archive = _rows(summary)
    logs = _logs(logs_dir)
    progress = re.search(r"进度\s*[：:]\s*\d+\s*/\s*(\d+)", markdown)
    pending = re.findall(r"^\s*-\s*\[\s\]\s*(.+)$", _section(markdown, "待续测厂商"), re.M)
    passed = len({row.vendor.casefold() for row in archive})
    total = max(int(progress[1]), passed) if progress else passed + len(pending)
    baseline = re.search(r"统一代码基线.*?" + chr(96) + r"([^" + chr(96) + r"]+)" + chr(96), markdown)
    fixture = re.search(r"\]\(\.\./examples/([^)]+)\)", markdown)
    pcb_baseline = re.search(r"PCB DRC[^\n]*?(\d+)\s*→\s*(\d+)", _section(markdown, "统一测试基准"))
    pcb = f"{pcb_baseline[1]} → {pcb_baseline[2]}" if pcb_baseline else "—"

    rows: list[tuple[str, ...]] = []
    with_log = 0
    for row in archive:
        local_report = _archive_file(matrix_path.parent, _safe_path(row.report_path, (".md", ".html")))
        log_reference = _safe_path(row.log_path, ".json")
        log_file = _archive_file(logs_dir, PurePosixPath(log_reference.name)) if log_reference else None
        audit = logs.get(log_reference.name, {}) if log_file else {}
        with_log += bool(audit)
        when = _audit_time(audit)
        model = audit.get("model_returned")
        model_detail = f'<span class="secondary">日志版本 {text(model)}</span>' if model and model != row.model else ""
        evidence = _link(local_report, output_dir, "实测报告") + _link(log_file, output_dir, "审计 JSON")
        if not audit:
            evidence += '<span class="secondary">未读到日志</span>'
        rows.append((
            text(row.vendor), f'<span class="mono">{text(row.model)}</span>{model_detail}',
            text(row.access) + (f'<span class="secondary">{text(when)}</span>' if when else ""),
            text(row.rails), text(row.written), text(row.gates),
            f'<div class="evidence">{evidence or "—"}</div>',
        ))

    notes = "".join(
        f'<p class="note">{text(_plain(line.lstrip("> ")))}</p>'
        for line in summary.splitlines() if line.startswith(">") and "差异" in line
    )
    links = " · ".join(filter(None, (
        _link(matrix_path, output_dir, "当前矩阵"),
        _link(_archive_file(matrix_path.parent, PurePosixPath("COMPATIBILITY_MATRIX.md")), output_dir, "v0.1.0 归档")
        if matrix_path.name != "COMPATIBILITY_MATRIX.md" else "",
        _link(_archive_file(matrix_path.parent, PurePosixPath("demo_report_case5.html")), output_dir, "Case 5 审计"),
        _link(_archive_file(matrix_path.parent, PurePosixPath("demo_report_case6_4layer.html")), output_dir, "Case 6 审计"),
    )))
    pcb_caption = (
        '<p class="caption">零 DRC 零飞线全闭环</p>' if pcb == "0 → 0"
        else ('<p class="caption">基线允许原有未连接项</p>' if pcb_baseline else "")
    )
    stats = (
        ("已通过厂商", f"{passed} / {total}",
         f'<progress class="progress" max="{text(total)}" value="{text(passed)}" aria-label="厂商验收进度"></progress>'),
        ("归档审计日志", f"{with_log} / {len(archive)}", ""),
        ("待续测厂商", str(total - passed), ""),
        ("PCB DRC 统一基线", pcb, pcb_caption),
    )
    cards = "".join(f'<article class="kpi"><h2>{text(label)}</h2><div class="number">{text(value)}</div>{extra}</article>'
                    for label, value, extra in stats)
    waiting = "".join(f'<li class="label">{text(_plain(name))}</li>' for name in pending)
    content = (
        '<header class="hero"><div class="wrap">'
        '<span class="eyebrow">v0.4 · 实测归档</span><h1>多模型兼容矩阵</h1>'
        f'<p class="sub">归档基线 {text(baseline[1] if baseline else None)} · {text(fixture[1] if fixture else None)}</p>'
        f'<p class="sub">{links}</p></div></header>'
        f'<main class="wrap"><section class="grid" aria-label="验证摘要">{cards}</section>'
        '<section class="panel"><h2>各厂商闭环结果</h2>'
        + table(("厂商", "模型版本", "接入与时间", "电压轨", "写入 / 节省", "格式与 DRC", "证据"),
                rows, classes="matrix")
        + notes + "</section>"
        + (f'<section class="panel"><h2>待续测厂商</h2><ul class="pending">{waiting}</ul></section>' if pending else "")
        + (_cloud_results(cloud_dir or matrix_path.parent / "cloud_runs", output_dir) if include_cloud_runs else "")
        + "</main>"
    )
    return html_page("多模型兼容矩阵 · jlc-eco", content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    benchmarks = REPO_ROOT / "benchmarks"
    parser.add_argument("--matrix", type=Path, default=benchmarks / "COMPATIBILITY_MATRIX_v0.4.md")
    parser.add_argument("--logs-dir", type=Path, default=benchmarks / "v0.4_cloud_10of10" / "logs")
    parser.add_argument("--cloud-dir", type=Path, help="云端批次目录，默认读取归档矩阵旁的 cloud_runs")
    parser.add_argument("--no-cloud-runs", action="store_true", help="忽略本地未跟踪的 cloud_runs 临时批次")
    parser.add_argument("--output", type=Path, default=benchmarks / "dashboard.html")
    args = parser.parse_args(argv)
    page = render_matrix_html(
        args.matrix, args.logs_dir, args.output.parent, args.cloud_dir,
        include_cloud_runs=not args.no_cloud_runs,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page, encoding="utf-8", newline="\n")
    print(args.output.resolve().as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
