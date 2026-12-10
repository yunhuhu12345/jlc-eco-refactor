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


def _safe_path(value: str, suffix: str) -> PurePosixPath | None:
    """Only archived relative file paths can be rendered as links."""
    try:
        raw = unquote(value)
        url = urlsplit(raw)
        path = PurePosixPath(url.path)
    except ValueError:
        return None
    if (not raw or "\\" in raw or any(ord(c) < 32 for c in raw) or ":" in raw or "%" in raw
            or url.netloc or url.query or url.fragment or path.is_absolute()
            or ".." in path.parts or path.suffix.lower() != suffix):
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


def render_matrix_html(matrix_path: Path, logs_dir: Path, output_dir: Path | None = None) -> str:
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
        local_report = _archive_file(matrix_path.parent, _safe_path(row.report_path, ".md"))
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
    demo = _archive_file(output_dir, PurePosixPath("demo_report_case5.html"))
    links = _link(matrix_path, output_dir, "归档矩阵") + (" · " + _link(demo, output_dir, "Case 5 审计示例") if demo else "")
    stats = (
        ("已通过厂商", f"{passed} / {total}",
         f'<progress class="progress" max="{text(total)}" value="{text(passed)}" aria-label="厂商验收进度"></progress>'),
        ("归档审计日志", f"{with_log} / {len(archive)}", ""),
        ("待续测厂商", str(total - passed), ""),
        ("PCB DRC 统一基线", pcb, '<p class="caption">基线允许原有未连接项</p>' if pcb_baseline else ""),
    )
    cards = "".join(f'<article class="kpi"><h2>{text(label)}</h2><div class="number">{text(value)}</div>{extra}</article>'
                    for label, value, extra in stats)
    waiting = "".join(f'<li class="label">{text(_plain(name))}</li>' for name in pending)
    content = (
        '<header class="hero"><div class="wrap">'
        '<span class="eyebrow">v1.0.0-beta · 归档实测</span><h1>多模型兼容矩阵</h1>'
        f'<p class="sub">归档基线 {text(baseline[1] if baseline else None)} · {text(fixture[1] if fixture else None)}</p>'
        f'<p class="sub">{links}</p></div></header>'
        f'<main class="wrap"><section class="grid" aria-label="验证摘要">{cards}</section>'
        '<section class="panel"><h2>各厂商闭环结果</h2>'
        + table(("厂商", "模型版本", "接入与时间", "电压轨", "写入 / 节省", "格式与 DRC", "证据"),
                rows, classes="matrix")
        + notes + "</section>"
        + (f'<section class="panel"><h2>待续测厂商</h2><ul class="pending">{waiting}</ul></section>' if pending else "")
        + "</main>"
    )
    return html_page("多模型兼容矩阵 · jlc-eco", content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    benchmarks = REPO_ROOT / "benchmarks"
    parser.add_argument("--matrix", type=Path, default=benchmarks / "COMPATIBILITY_MATRIX.md")
    parser.add_argument("--logs-dir", type=Path, default=benchmarks / "logs")
    parser.add_argument("--output", type=Path, default=benchmarks / "dashboard.html")
    args = parser.parse_args(argv)
    page = render_matrix_html(args.matrix, args.logs_dir, args.output.parent)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page, encoding="utf-8", newline="\n")
    print(args.output.resolve().as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
