"""Self-contained HTML export for an ECO transaction and its evidence."""

from __future__ import annotations

import json

from html import escape
from typing import Iterable, Sequence

from jlc_eco_refactor import __version__
from jlc_eco_refactor.pcb_map import render_map
from jlc_eco_refactor.electrical_solver import compute_required_capacitor_voltage, feeder_sku_summary

from jlc_eco_refactor.refactor_agent import BOM_DIFF_PURPOSE, GATE_FIELDS, RESULT_LABELS, RefactorReport, diagnostic_sections, result_summary


_CSS = """
:root {
  color-scheme: light;
  --paper: #f3f6fa; --surface: #fff; --ink: #17293b; --muted: #4e6174;
  --line: #dce5ee; --accent: #005e61; --navy: #102841;
  --good: #116047; --good-bg: #e5f5ee;
  --warn: #785025; --warn-bg: #fff2df;
  --bad: #9a312b; --bad-bg: #fcebe7;
  font: 15px/1.65 "Segoe UI", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
}
* { box-sizing: border-box; }
body { margin: 0; color: var(--ink); background: var(--paper); }
a { color: var(--accent); text-underline-offset: .22em; }
a:focus-visible { outline: 2px solid currentColor; outline-offset: 3px; }
.wrap { width: min(100% - 72px, 1320px); margin-inline: auto; }
.hero { background: var(--navy); color: #fff; border-bottom: 4px solid #289697; }
.hero .wrap { padding: 38px 0 34px; }
.hero a { color: #c9ece8; }
.hero p { margin: 0; }
.hero .sub { color: #c5d5e3; margin-top: 5px; overflow-wrap: anywhere; }
.eyebrow { display: block; color: #b0dada; font-weight: 650; font-size: .85rem; letter-spacing: .13em; }
.hero .label:not(.good):not(.warn):not(.bad) { border: 1px solid #778b9c; background: transparent; color: #e7f6f6; }
.hero-title { display: flex; align-items: baseline; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
h1 { font-size: clamp(1.85rem, 4vw, 3.1rem); line-height: 1.18; margin: .17em 0; overflow-wrap: anywhere; min-width: 0; }
h2 { font-size: 1.38rem; line-height: 1.35; margin: 0 0 15px; }
h3 { font-size: 1.02rem; margin: 0 0 6px; }
main.wrap { margin-block: 28px 60px; }
.grid { display: grid; gap: 16px; grid-template-columns: repeat(4, minmax(0, 1fr)); }
.kpi, .panel { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; }
.kpi { padding: 17px 19px; }
.kpi h2 { font-size: .93rem; margin: 0 0 7px; color: var(--muted); }
.number { font-size: clamp(1.7rem, 3vw, 2.65rem); font-weight: 720; line-height: 1.2; font-variant-numeric: tabular-nums; }
.currency { color: var(--accent); }
.caption { color: var(--muted); margin: 8px 0 0; font-size: .86rem; }
.panel { margin-top: 18px; padding: 20px 23px; scroll-margin-top: 16px; }
.intent { border-left: 4px solid #168687; }
.pcb-layout { display:grid; grid-template-columns: 1.8fr 1fr; gap:22px; }
.split { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.preserve { white-space: pre-wrap; overflow-wrap: anywhere; }
.text { margin: 0; }
.gates { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; padding: 0; margin: 0; list-style: none; }
.gates .label { font-size: .75rem; width: 100%; justify-content: space-between; }
.label { display: inline-flex; align-items: center; gap: .45em; padding: 2px 8px; border-radius: 6px;
  color: #344c65; background: #eaf0f7; font-size: .82rem; font-weight: 650; }
.good { color: var(--good); background: var(--good-bg); }
.warn { color: var(--warn); background: var(--warn-bg); }
.bad { color: var(--bad); background: var(--bad-bg); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; text-align: left; font-variant-numeric: tabular-nums; }
th, td { padding: 10px 13px; border-bottom: 1px solid var(--line); vertical-align: top; overflow-wrap: anywhere; }
th { background: #edf3f8; color: #364e68; font-size: .83rem; font-weight: 700; }
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: #f7fafd; }
td:first-child { font-weight: 630; }
.mono { font-family: "Cascadia Code", "Consolas", monospace; overflow-wrap: anywhere; }
.material { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 142px; }
.secondary { display: block; color: var(--muted); font-size: .85rem; }
.risks { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.risks li { border-left: 3px solid #b65a35; background: #fff9f3; border-radius: 4px; padding: 10px 12px; }
.risks p { margin: 4px 0; }
.risk-code { font-family: "Cascadia Code", "Consolas", monospace; overflow-wrap: anywhere; }
.meta { margin: 0; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px 20px; }
.meta div { min-width: 0; }
.meta dt { color: var(--muted); font-size: .84rem; font-weight: 640; }
.meta dd { margin: 0; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.progress { width: 100%; height: 9px; margin-top: 10px; accent-color: #147f7f; }
.matrix { min-width: 880px; }
.matrix td:first-child { min-width: 98px; white-space: nowrap; }
.evidence { min-width: 105px; display: flex; flex-wrap: wrap; gap: .25em .8em; }
.note { padding: 11px 13px; margin-top: 15px; border-left: 3px solid #b47131; background: #fff8ed; }
.pending { display: flex; flex-wrap: wrap; gap: 6px 10px; margin: 0; padding: 0; list-style: none; }
@media (max-width: 1000px) {
  .grid, .meta { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .wrap { width: calc(100% - 32px); }
  .hero .wrap { padding: 24px 0; }
  .grid, .split, .pcb-layout { grid-template-columns: 1fr; gap: 10px; }
  .panel { padding: 14px; }
  .report-table { min-width: 620px; }
}
@media print {
  @page { size: A4; margin: 13mm; }
  :root { font-size: 9.5pt; }
  body, .hero { background: #fff; color: #111; }
  .hero .sub, .eyebrow, .hero .label, .hero a { color: #263c4a; }
  .hero { border-bottom: 1px solid #999; }
  .hero .wrap { padding: 0 0 12pt; }
  .wrap { width: 100%; }
  main.wrap { margin: 12pt 0 0; }
  .grid, .meta { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .table-wrap { overflow: visible; }
  table, .matrix, .report-table, .matrix td:first-child { min-width: 0; }
  .matrix td:first-child { white-space: normal; }
  .kpi, .intent, tr, .risks li, .meta div, .note { break-inside: avoid; }
  h2, h3 { break-after: avoid; }
  thead { display: table-header-group; }
  th, td { padding: 5px 6px; }
}
"""


def text(value: object) -> str:
    """Escape a text node or quoted HTML attribute."""
    return "—" if value in (None, "") else escape(str(value), quote=True)


def html_page(title: str, body: str) -> str:
    """Wrap trusted, already-escaped fragments in the shared offline stylesheet."""
    return (
        '<!doctype html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{text(title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )


def table(headers: Sequence[str], rows: Iterable[Sequence[str]], *, classes: str = "") -> str:
    """Render trusted row fragments and escaped plain-text headers."""
    heading = "".join(f'<th scope="col">{text(h)}</th>' for h in headers)
    content = "\n".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table-wrap"><table class="{escape(classes)}"><thead><tr>{heading}</tr></thead><tbody>\n{content}\n</tbody></table></div>'


def _section(title: str, body: str) -> str:
    return f'<section class="panel"><h2>{text(title)}</h2>\n{body}\n</section>'


def _label(value: object, tone: str = "") -> str:
    class_name = f"label {tone}" if tone else "label"
    return f'<span class="{escape(class_name)}">{text(value)}</span>'


def _kpi(title: str, content: str) -> str:
    return f'<article class="kpi"><h2>{text(title)}</h2>{content}</article>'


def _metric(value: object, suffix: str = "") -> str:
    number = f"{value:g}" if isinstance(value, (int, float)) else value
    return text(f"{number}{suffix}" if value not in (None, "") else None)


def _gate(label: str, value: str, tone: str = "") -> str:
    return f'<li><span class="label {escape(tone)}"><span>{text(label)}</span><strong>{text(value)}</strong></span></li>'


def _gates(summary: dict) -> str:
    errors = summary["format_errors"]
    if errors is None:
        gates = [_gate("format validate", "未核验")]
    else:
        label = f"{errors} 错误" + ("（校验失败）" if not summary["format_ok"] else "")
        gates = [_gate("format validate", label, "good" if summary["format_ok"] else "bad")]
    for label, key in GATE_FIELDS:
        before, after = summary["gates"][key]
        if after is not None:
            gates.append(_gate(label, f"{before} → {after}", "bad" if after > before else "good"))
        elif before is not None:
            gates.append(_gate(label, f"{before} 基线"))
        else:
            gates.append(_gate(label, "未核验"))
    return '<ul class="gates">' + "".join(gates) + "</ul>"


def _material(part: str, value: str, part_class: str, voltage: str, *, target: bool = False) -> str:
    arrow = '<span aria-hidden="true">→</span>' if target else ""
    tone = {"Basic Part": "good", "Extended Part": "warn"}.get(part_class, "")
    return (
        f'<span class="material">{arrow}<strong class="mono">{text(part)}</strong>{_label(part_class, tone)}</span>'
        f'<span class="secondary">{text(value)} · {text(voltage)}</span>'
    )


def _placement(values: dict) -> str:
    return (
        f'{_metric(values.get("x"))} / {_metric(values.get("y"))} mil'
        f'<span class="secondary">{_metric(values.get("rotation"), "°")} · 层 {_metric(values.get("layer"))}</span>'
    )


def render_html_report(report: RefactorReport, *, user_query: str = "", explanation_zh: str = "") -> str:
    """Render an offline UTF-8 audit page for a completed, previewed or rolled-back run."""
    summary = result_summary(report)
    status = summary["status"]
    actions = report.planned_actions if report.dry_run else report.verified_actions if summary["written"] else []
    fee = report.smt_savings.get("estimated_saved_feeder_fee_cny", 0)
    mode = "仅预演" if report.dry_run else RESULT_LABELS[status]
    tone = {"committed": "good", "rolled_back": "bad", "committed_export_failed": "warn"}.get(status, "")
    written, write_label = (len(actions), "计划写入") if report.dry_run else (summary["written"], "实际写入")

    audit = report.llm_audit
    model = audit.get("model_returned") or audit.get("model_requested")
    parts = [
        f'<header class="hero"><div class="wrap"><span class="eyebrow">嘉立创 EDA · v{text(__version__)} 工程重构审计</span>',
        f'<div class="hero-title"><h1>{text(report.project_name)}</h1>{_label(mode, tone)} <code>{text(status)}</code></div>',
        f'<p class="sub">{text(audit.get("vendor"))} · {text(model)}</p></div></header>',
        '<main class="wrap"><section class="grid" aria-label="审计摘要">',
        _kpi("预计单次 SMT 净省换料费", f'<div class="number currency">¥{text(f"{fee:.2f}")}</div><p>{text(feeder_sku_summary(report.smt_savings))}</p>'),
        _kpi(f"基础库 / 平替{write_label}", f'<div class="number">{text(written)}<span class="caption"> 个位号</span></div>'),
        _kpi("安全护栏拦截", f'<div class="number">{text(len(report.intercepted_risks))}<span class="caption"> 项</span></div>'),
        _kpi("闭环门禁", _gates(summary)),
        "</section>",
        f"<p>{text(BOM_DIFF_PURPOSE)}</p>",
        "<p>门禁写后数据来自触发回滚的尝试。</p>" if report.rolled_back else "",
    ]
    drawing = render_map(report)
    if drawing:
        parts.append(_section("PCB 改版分布与焊盘接触", drawing))
    answer = explanation_zh or report.explanation_zh
    if user_query or answer:
        columns = []
        if user_query:
            columns.append(f'<div><h3>自然语言意图</h3><p class="text preserve">{text(user_query)}</p></div>')
        if answer:
            columns.append(f'<div><h3>AI 工程答复</h3><p class="text preserve">{text(answer)}</p></div>')
        parts.append('<section class="panel intent"><h2>自然语言意图与 AI 工程答复</h2>'
                     f'<div class="split">{"".join(columns)}</div></section>')

    rails = ((text(net), _metric(v, " V"), _metric(compute_required_capacitor_voltage(v), " V") if v else "—")
             for net, v in sorted(report.rail_voltages.items()))
    parts.append(_section("供电轨与 MLCC 耐压降额", table(
        ("网络", "推理工作电压", "额定耐压下限"), rails,
    ) if report.rail_voltages else '<p class="text">未取得供电轨。</p>'))

    if report.rail_evidence:
        parts.append(_section("供电依据", table(("网络", "网名标称", "确认上界", "依据"), (
            (text(net), _metric(entry["nominal_hint_v"], " V"), _metric(entry["confirmed_upper_v"], " V"),
             text(entry["source"] + (" · " + entry["regulator"] if entry["regulator"] else "")))
            for net, entry in sorted(report.rail_evidence.items())
        ))))

    if report.divider_recalculations:
        rows = (
            (text(d.get("regulator")), text(d.get("new_chip_lcsc")), _metric(d.get("new_vref_v"), " V"),
             _metric(d.get("target_vout_v"), " V"),
             f'{text(d.get("r_top_designator"))} {text(d.get("r_top_new"))}Ω / '
             f'{text(d.get("r_bot_designator"))} {text(d.get("r_bot_new"))}Ω',
             _metric(d.get("actual_vout_v"), " V"), _metric(d.get("error_pct"), "%"))
            for d in report.divider_recalculations
        )
        parts.append(_section("芯片平替与反馈分压重算", table(
            ("稳压芯片", "目标 C 编号", "反馈基准", "目标输出", "上臂 / 下臂", "理论输出", "相对误差"),
            rows, classes="report-table",
        )))

    if actions:
        rows = ((text(a.designator), _material(a.old_supplier_part, a.old_value, a.old_part_class, a.old_voltage),
                 _material(a.new_supplier_part, a.new_value, a.new_part_class, a.new_voltage, target=True), text(a.reason))
                for a in actions)
        suffix = "（已回滚）" if report.rolled_back else "（预演）" if report.dry_run else ""
        parts.append(_section("嘉立创基础库与平替清单" + suffix, table(
            ("位号", "原物料", "目标物料", "工程依据"), rows, classes="report-table",
        )))
    else:
        parts.append(_section("嘉立创基础库与平替清单", '<p class="text">本次无写入项。</p>'))

    if report.intercepted_risks:
        risks = (
            f'<li><strong>{text(r.designator)}</strong> {_label(r.severity, "warn")} '
            f'<code class="label bad risk-code">{text(r.code)}</code>'
            f'<p class="preserve">{text(r.message)}</p><p class="preserve"><strong>工程建议</strong> {text(r.recommendation)}</p></li>'
            for r in report.intercepted_risks
        )
        parts.append(_section("安全护栏拦截", '<ul class="risks">' + "".join(risks) + "</ul>"))

    if report.pcb_placement_checks:
        rows = (
            (text(c.get("board")), text(c.get("designator")), _placement(c.get("before") or {}),
             _placement(c.get("after") or {}),
             _label("封装方向补偿" if c.get("padRotationCompensated") else
                    "恢复后回读" if c.get("restored") else "原位一致", "good"))
            for c in report.pcb_placement_checks
        )
        parts.append(_section("PCB 原位坐标核验", table(
            ("PCB", "位号", "写入前 X / Y", "保存后 X / Y", "位置核验"), rows, classes="report-table",
        )))

    cost = audit.get("estimated_cost_cny")
    elapsed = audit.get("latency_ms")
    host_run = str(audit.get("mode") or "").startswith("agent_host")
    if host_run and elapsed == 0:
        elapsed = None
    channel = ("宿主直驱" + (f" · {audit['host']}" if audit.get("host") else "")) if host_run else {
        "llm_api": "云端 API", "llm_api_ask": "云端 API", "offline_heuristic": "离线规则",
        "approval_apply": "冻结审批执行",
    }.get(audit.get("mode"), audit.get("mode"))
    metadata = (
        ("厂商", text(audit.get("vendor"))), ("返回模型版本", text(model)),
        ("模型耗时", _metric(elapsed, " ms")), ("执行通道", text(channel)),
        ("输入 Token", _metric(audit.get("prompt_tokens"))), ("输出 Token", _metric(audit.get("completion_tokens"))),
        ("总 Token", _metric(audit.get("total_tokens"))),
        ("估算费用", f"¥{text(f'{cost:.6f}')}" if not host_run and isinstance(cost, (int, float)) else "—"),
        ("审计时间", text(audit.get("timestamp"))), ("重建覆铜区域", _metric(report.pcb_rebuilt_pour_count)),
    )
    if audit.get("mode") == "approval_apply":
        metadata += (("获批组", text("、".join(audit.get("approved_group_ids", ())))),
                     ("冻结单 SHA-256", text(audit.get("plan_sha256"))),
                     ("工程 SHA-256", text(audit.get("project_sha256"))),
                     ("选择单 SHA-256", text(audit.get("selection_sha256"))),
                     ("选组模式", text(audit.get("selection_mode"))),
                     ("批准来源", text(audit.get("approval_sources"))),
                     ("忽略的旧文件批准组", text("、".join(audit.get("ignored_file_approved_groups", ())))))
    parts.append(_section("模型与审计元数据", '<dl class="meta">' + "".join(
        f"<div><dt>{text(label)}</dt><dd>{value}</dd></div>" for label, value in metadata
    ) + "</dl>"))
    for title, rows in report.coverage.items():
        parts.append(_section(title, "<ul>" + "".join(f"<li>{text(row)}</li>" for row in rows) + "</ul>"))
    for label, details in diagnostic_sections(report):
        if details:
            parts.append(_section(label, f'<pre>{text(json.dumps(details, ensure_ascii=False, indent=2))}</pre>'))
    parts.append("</main>")
    return html_page(f"{report.project_name} · ECO 审计报告", "\n".join(parts))


def render_approval_preview(plan: dict, *, project: str, approval_file: str) -> str:
    """Render the exact frozen groups as a static, offline review page."""
    title = f"{plan['project_name']} · 工程审批预览"
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"

    command = f"jlc-eco apply {quote(project)} --approval-file {quote(approval_file)}"
    total = plan["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"]
    parts = [
        f'<header class="hero"><div class="wrap"><h1>{text(title)}</h1></div></header>',
        '<main class="wrap">',
        f"<p>离线混合勾选并逐项确认敏感件</p><pre>jlc-eco review --approval-file {text(quote(approval_file))} --out selection.json\n{text(command)} --selection-file selection.json</pre>",
        f"<p>整单预计净省 <strong>¥{text(f'{total:.2f}')}</strong>。{text(feeder_sku_summary(plan['estimated_bom_diff']))}。整单金额包含待复核候选。批准多组可重复传 --only-group，批准多包可重复传 --only-sku。</p>",
        f"<p>工程 SHA-256 <code>{text(plan['project_sha256'])}</code></p>",
    ]
    if pruning := plan.get("subgraph_pruning"):
        rows = [(text(label), text(pruning.get(f"full_{key}")), text(pruning.get(f"pruned_{key}")))
                for label, key in (("器件", "component_count"), ("网络", "net_count"), ("摘要字节", "digest_bytes"))]
        parts.append(_section("云端模型输入裁剪",
                              table(("指标", "全板", "送审子图"), rows)
                              + "<p>审批、算费和写入核验使用完整工程。</p>"))
    if plan.get("sku_bundles"):
        rows = []
        for sku, bundle in plan["sku_bundles"].items():
            amount = bundle["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"]
            reviews = bundle["reviews"]
            blocked = bundle["protected"]
            status = (f"待复核 {len(reviews)}/{bundle['total_instances']}，确认后预计净省 ¥{amount:.2f}"
                      if reviews and not blocked else f"本包预计净省 ¥{amount:.2f}")
            locations = [f"{row['designator']}（{row['reason']}）" for row in reviews]
            locations += [f"{row['designator']}（{'、'.join(row['reasons'])}）" for row in blocked]
            select = (f"<code>{text(command + ' --only-sku ' + quote(sku))}</code>" if bundle["bundle_ready"]
                      else text("整包被保护项阻止" if blocked else "待逐项核验后使用 --ack-review"))
            rows.append((text(sku), text(f"{bundle['safe_count']}/{bundle['total_instances']}"),
                         text(status), text("；".join(locations) or "—"), select))
        parts.append(_section("原扩展库 SKU 省费包",
                              table(("原料号", "已核验 / 总实例", "整包估算", "保护与复核", "审批"), rows)))
    for group in plan["approval_groups"]:
        if power := group.get("power_compatibility"):
            parts.append(_section("电源兼容性 · " + text(group["group_id"]),
                                  "<ul>" + "".join(f"<li>{text(line)}</li>" for line in power["summary"])
                                  + "</ul><pre>" + text(json.dumps(power["checks"], ensure_ascii=False, indent=2))
                                  + "</pre><p>" + text(power["sources"]) + "</p>"))
    for group in plan["approval_groups"]:
        group_id = group["group_id"]
        chip = group["kind"] == "chip_swap_bundle"
        label = "芯片平替原子组" if chip else "独立阻容换料"
        binding = "组内器件一起审批、一起写入。" if chip else "可单独审批。"
        amount = group["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"]
        rows = [
            (text(a["page_name"]), text(a["designator"]), text(a["old_supplier_part"]),
             text(a["target_lcsc_id"]), text(a["target_part_class"]), text(a["target_value"]),
             text(a["target_voltage"]), text(a["reason"]))
            for a in group["actions"]
        ]
        divider = group.get("divider")
        if divider:
            binding += f" 名义输出 {divider['actual_vout_v']:.4g} V，误差 {divider['error_pct']:.4f}%。"
        review_refs = [a["designator"] for a in group["actions"] if a.get("review_required")]
        group_command = command + " --only-group " + quote(group_id)
        if review_refs:
            binding += " 执行前须逐颗确认人工复核。"
            group_command += "".join(" --ack-review " + quote(ref) for ref in review_refs)
        parts.append(_section(
            group_id,
            f"<p>{text(label)}。{text(binding)} 单独应用预计净省 ¥{text(f'{amount:.2f}')}。{text(feeder_sku_summary(group['estimated_bom_diff']))}。</p>"
            + table(("图页", "位号", "原料号", "目标料号", "类别", "值", "耐压", "依据"), rows)
            + f"<p>选择此组</p><pre><code>{text(group_command)}</code></pre>",
        ))
    if plan.get("sensitive_capacitors"):
        parts.append(_section("位置级敏感电容复核",
                              f'<pre>{text(json.dumps(plan["sensitive_capacitors"], ensure_ascii=False, indent=2))}</pre>'))
    if plan.get("resistor_stress"):
        parts.append(_section("电阻压差与额定值核验",
                              f'<pre>{text(json.dumps(plan["resistor_stress"], ensure_ascii=False, indent=2))}</pre>'))
    for label, items in plan["protected_and_skipped"].items():
        parts.append(_section(label, "<ul>" + "".join(f"<li>{text(item)}</li>" for item in items) + "</ul>"))
    parts.append("</main>")
    return html_page(title, "\n".join(parts))
