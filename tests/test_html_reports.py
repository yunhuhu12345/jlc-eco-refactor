"""Offline HTML audit rendering, escaping, and archive provenance."""

from dataclasses import replace
from html import escape
from html.parser import HTMLParser
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from jlc_eco_refactor import cli
from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.html_report import render_html_report
from jlc_eco_refactor.refactor_agent import InterceptedRisk, PlannedAction, RefactorReport
from scripts.render_matrix_html import main as render_matrix_main


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == "a":
            self.links.append(dict(attrs).get("href"))


PAYLOAD = """</title><script>alert(1)</script><img src=x onerror="alert(2)"> & '引号'"""
RISK_CODES = (
    "DIELECTRIC_DOWNGRADE_BLOCKED", "PIN_ABS_MAX_EXCEEDED",
    "PACKAGE_INCOMPATIBLE", "DERATING_UNAVAILABLE",
)


def make_report() -> RefactorReport:
    report = RefactorReport(
        project_name=PAYLOAD, project_dir="D:/test", dry_run=False, rolled_back=False,
        llm_audit={"vendor": PAYLOAD, "model_returned": "gpt-test", "latency_ms": 14.23,
                   "prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160,
                   "estimated_cost_cny": 0.012345},
        rail_voltages={"VIN_5V": 5, "GND": 0},
        planned_actions=[PlannedAction(
            designator="R1", schematic_name="Schematic1", page_name="P1", primitive_id="p1",
            old_supplier_part="C206", old_part_class="Extended Part", old_value="10kΩ ±1%",
            old_voltage="25V", new_supplier_part="C25804", new_part_class="Basic Part",
            new_value="10kΩ", new_voltage="50V", new_library_uuid="system", new_device_name="R",
            rail_voltage_v=5, role="general_passive", reason=PAYLOAD,
        )],
        intercepted_risks=[InterceptedRisk("C3", code, "HIGH", PAYLOAD, "保留原器件 ±5%") for code in RISK_CODES],
        divider_recalculations=[{"regulator": "U1", "new_chip_lcsc": "C88474", "new_vref_v": 0.6,
                                "target_vout_v": 3.3, "r_top_designator": "R1", "r_top_new": "68k",
                                "r_bot_designator": "R2", "r_bot_new": "15k", "actual_vout_v": 3.32,
                                "error_pct": 0.6061}],
        smt_savings={"estimated_saved_feeder_fee_cny": 80},
        before_drc=DrcSnapshot(0, 0, [], 0, []),
        after_drc=DrcSnapshot(0, 0, [], 0, []),
        format_validation=[{"file": "PCB1.epcb2", "errors": 0, "ok": True}],
        pcb_placement_checks=[{"board": "PCB1", "designator": "R1", "restored": False,
                               "before": {"x": 10, "y": 20, "rotation": 0, "layer": 1},
                               "after": {"x": 10, "y": 20, "rotation": 0, "layer": 1}}],
    )

    report.verified_actions = list(report.planned_actions)
    return report


class TestHtmlReports(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[1] / ".jlc_backups" / "unit_test_tmp"
        parent.mkdir(parents=True, exist_ok=True)
        directory = TemporaryDirectory(dir=parent)
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name)

    def assert_offline_document(self, page: str) -> PageParser:
        self.assertTrue(page.lower().startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', page)
        self.assertIn("@media print", page)
        parser = PageParser()
        parser.feed(page)
        self.assertFalse({"script", "link", "img", "iframe"} & {tag for tag, _ in parser.tags})
        self.assertFalse(any(k.startswith("on") or k == "src" for _, attrs in parser.tags for k in attrs))
        return parser

    def test_audit_escapes_all_dynamic_sections_and_shows_kpis(self):
        page = render_html_report(make_report(), user_query=PAYLOAD, explanation_zh=PAYLOAD)
        self.assert_offline_document(page)
        self.assertGreaterEqual(page.count(escape(PAYLOAD, quote=True)), 8)
        self.assertNotIn(PAYLOAD, page)
        for phrase in ("¥80.00", "¥0.012345", "0 → 0", "±1%", "基础库 / 平替实际写入", "format validate",
                       "自然语言意图与 AI 工程答复", "PCB 原位坐标核验", "3.32 V", "Basic Part",
                       "Extended Part", "0.6061%", *RISK_CODES):
            self.assertIn(phrase, page)

    def test_host_audit_has_explicit_channel_without_fake_zero_cost(self):
        report = replace(make_report(), llm_audit={
            "mode": "agent_host_ask", "host": "Codex", "latency_ms": 0, "estimated_cost_cny": 0,
        })
        page = render_html_report(report)
        self.assertIn("宿主直驱 · Codex", page)
        self.assertNotIn("¥0.000000", page)
        self.assertNotIn(">0 ms<", page)

    def test_dry_run_and_rollback_are_distinct_from_actual_success(self):
        report = make_report()
        preview = render_html_report(replace(report, dry_run=True))
        self.assertIn("计划写入", preview)
        self.assertIn("0 基线", preview)
        self.assertNotIn("0 → 0", preview)
        rollback = render_html_report(replace(
            report, rolled_back=True, format_validation=[{"errors": 2}],
            after_drc=DrcSnapshot(0, 0, [], 2, [], pcb_ratline_count=1),
        ))
        self.assertIn("已回滚", rollback)
        self.assertIn('<span class="label bad"><span>PCB DRC</span><strong>0 → 2</strong>', rollback)
        self.assertIn('<span class="label bad"><span>飞线</span><strong>0 → 1</strong>', rollback)
        self.assertIn('<span class="label bad"><span>format validate</span><strong>2 错误（校验失败）</strong>', rollback)
        self.assertIn('<div class="number">0<span', rollback)

    def test_cli_writes_html_for_both_commands(self):
        agent = Mock()
        agent.ask.return_value = replace(make_report(), explanation_zh="按 5 V 轨核验。")
        agent.run.return_value = make_report()
        for command, wording in (("refactor", []), ("ask", ["保护 C0G & NP0"])):
            with self.subTest(command=command):
                output = self.temp / command / "report.html"
                board = self.temp / "board"
                board.mkdir(exist_ok=True)
                (board / "board.eprj3").touch()
                with (
                    patch.object(cli, "LcedaCliBridge"),
                    patch.object(cli, "EcoRefactorAgent", return_value=agent),
                    patch.object(cli, "_build_router_from_args"),
                    patch("sys.stdout", new=io.StringIO()),
                    patch("sys.stderr", new=io.StringIO()),
                ):
                    self.assertEqual(cli.main([command, str(board / "board.eprj3"), *wording, "--html-out", str(output)]), 0)
                page = output.read_text(encoding="utf-8")
                self.assert_offline_document(page)
                if command == "ask":
                    self.assertIn("保护 C0G &amp; NP0", page)
                    self.assertIn("按 5 V 轨核验。", page)

    def test_matrix_script_uses_exact_archive_evidence_and_safe_links(self):
        archive = self.temp / "benchmarks"
        logs = archive / "logs"
        logs.mkdir(parents=True)
        matrix = archive / "COMPATIBILITY_MATRIX.md"
        matrix.write_text(
            "## 统一测试基准\n- **统一代码基线**：`v0.1.0`\n"
            "- PCB DRC `57 → 57`\n"
            "## 已通过实测厂商汇总（当前进度：2 / 3）\n"
            "| # | 厂商 | 模型 | 接入 | 电压 | 写入 | 格式 | 证据 |\n"
            "| 1 | **OpenAI** | `gpt-archived` | Codex | 24V / 5V / 3.3V | 3 件 / ¥60 | Error=0、新增 DRC=0 "
            "| [报告](./report_case4.md) · [日志](./logs/archive.json) |\n"
            f"| 2 | **{PAYLOAD}** | `unsafe` | Host | 5V | 4 件 / ¥80 | 20/20 原位 "
            "| [报告](javascript%3Aalert%281%29.md) · [日志](../escape.json) |\n"
            "> **注（实测差异）**：C0G ±5%。\n"
            "## 待续测厂商（剩余 1 家）\n- [ ] `待续测模型`\n",
            encoding="utf-8",
        )
        (archive / "report_case4.md").write_text("# Archived report\n", encoding="utf-8")
        (logs / "archive.json").write_text(json.dumps({
            "vendor": "OpenAI", "model_returned": "gpt-archived", "timestamp": "2026-12-09T11:14:28+00:00",
        }), encoding="utf-8")
        (logs / "later.json").write_text(json.dumps({"vendor": "OpenAI", "model_returned": "do-not-relabel"}), encoding="utf-8")
        output = self.temp / "view" / "dashboard.html"
        with patch("sys.stdout", new=io.StringIO()):
            self.assertEqual(render_matrix_main(["--matrix", str(matrix), "--logs-dir", str(logs), "--output", str(output)]), 0)
        page = output.read_text(encoding="utf-8")
        parsed = self.assert_offline_document(page)
        self.assertEqual(parsed.links,
                         ["../benchmarks/COMPATIBILITY_MATRIX.md", "../benchmarks/report_case4.md", "../benchmarks/logs/archive.json"])
        self.assertIn("2 / 3", page)
        self.assertIn("1 / 2", page)
        self.assertIn("57 → 57", page)
        self.assertIn("2026-12-09 19:14 UTC+8", page)
        self.assertIn("未读到日志", page)
        self.assertIn("C0G ±5%", page)
        self.assertIn(escape(PAYLOAD), page)
        self.assertNotIn("do-not-relabel", page)
