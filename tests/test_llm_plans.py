"""Schema, retry billing, and natural-language transaction regression tests."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from jlc_eco_refactor.cli import build_parser
from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.eprj3_parser import ComponentNode, Eprj3ProjectModel
from jlc_eco_refactor.llm_router import LlmConfig, LlmRouter, summarize_api_usage, validate_ask_plan
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, _ask_mentions, render_markdown_report


class TestLlmPlans(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".jlc_backups" / "unit_test_tmp"
        base.mkdir(parents=True, exist_ok=True)
        directory = TemporaryDirectory(dir=base)
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name)

    def test_retries_invalid_json_and_missing_schema_and_bills_all_requests(self):
        router = LlmRouter(LlmConfig("https://example.com/v1", "test", "gpt-5.4-mini"), log_dir=self.temp)
        calls = []
        outputs = iter(["not json", '{"rail_voltages": {}}', '{"rail_voltages": {}, "component_roles": {}}'])

        def remote(**kwargs):
            calls.append(deepcopy(kwargs["messages"]))
            return next(outputs), "gpt-5.4-mini-2026-03-17", {"prompt_tokens": 1250, "completion_tokens": 15}

        with patch.object(router, "_call_remote_api", side_effect=remote):
            decision, audit = router.analyze_topology({"project": "empty", "nets": {}, "components": []})
        self.assertEqual(decision["rail_voltages"], {})
        self.assertEqual(len(calls), 3)
        self.assertIn("校验错误", calls[1][-1]["content"])
        self.assertIn("component_roles", calls[2][-1]["content"])
        self.assertEqual((audit["prompt_tokens"], audit["completion_tokens"], audit["total_tokens"]), (3750, 45, 3795))
        self.assertEqual(audit["estimated_cost_cny"], 0.021708)
        archive, = self.temp.glob("*.json")
        self.assertEqual(json.loads(archive.read_text(encoding="utf-8"))["attempts"], audit["attempts"])

    def test_retry_exhaustion_is_audited_without_unvalidated_decision(self):
        router = LlmRouter(LlmConfig("https://example.com/v1", "test", "unknown"), log_dir=self.temp)
        with patch.object(router, "_call_remote_api", return_value=("{}", "unknown", {})) as remote:
            with self.assertRaisesRegex(ValueError, "请求 3 次"):
                router.analyze_topology({"project": "empty", "nets": {}, "components": []})
        self.assertEqual(remote.call_count, 3)
        archive, = self.temp.glob("*.json")
        record = json.loads(archive.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "error")
        self.assertIsNone(record["estimated_cost_cny"])

    def test_anthropic_token_normalization_and_unknown_reference_rate(self):
        usage = {"input_tokens": 100, "output_tokens": 30, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 80}
        record = summarize_api_usage(usage, "claude-sonnet-4-6")
        self.assertEqual((record["prompt_tokens"], record["completion_tokens"], record["total_tokens"]), (200, 30, 230))
        self.assertEqual(record["estimated_cost_cny"], 0.00756)
        self.assertIsNone(summarize_api_usage(usage, "example-relay-model")["estimated_cost_cny"])

    def test_cli_and_plan_validate_cjk_mentions_and_options(self):
        args = build_parser().parse_args(["ask", "board.eprj3", "把U1换成C88474，保护C3", "--plan-file", "p.json",
                                          "--datasheet", "chip.pdf", "--dry-run", "--report-out", "report.md"])
        self.assertEqual((args.plan_file, args.datasheet, args.report_out), (Path("p.json"), Path("chip.pdf"), Path("report.md")))
        self.assertTrue(args.dry_run)
        self.assertEqual(_ask_mentions(args.question, {"components": [{"designator": "U1"}, {"designator": "C3"}]}),
                         ({"U1", "C3"}, {"C88474"}))
        plan = {"run_basic_costdown": False, "chip_swaps": [{"designator": "U1", "target_lcsc_id": "C88474"}],
                "rail_voltages": {}, "component_roles": {}, "feedback_dividers": [], "explanation_zh": "保留 3.3 V。"}
        self.assertEqual(validate_ask_plan(plan), plan)
        with self.assertRaisesRegex(ValueError, "同一位号"):
            validate_ask_plan({**plan, "chip_swaps": plan["chip_swaps"] * 2})

    def test_host_ask_uses_normal_transaction_and_can_disable_costdown(self):
        plan_path = self.temp / "plan.json"
        plan_path.write_text(json.dumps({
            "host": "Codex", "vendor": "OpenAI", "model": "test",
            "run_basic_costdown": False, "chip_swaps": [], "rail_voltages": {}, "component_roles": {},
            "feedback_dividers": [], "explanation_zh": "现有物料符合要求，保留。",
        }, ensure_ascii=False), encoding="utf-8")
        project = Eprj3ProjectModel(
            project_dir=self.temp, manifest_path=self.temp / "board.eprj3", project_name="board", manifest={},
            components=[ComponentNode("u1", "U1", "Sch", "P1", supplier_part="C49375221")],
        )
        project.manifest_path.write_text("{}", encoding="utf-8")
        bridge = Mock(open_project_session=Mock(return_value=("headless", True)))
        bridge.inspect_full_project.return_value = {
            "projectId": "live", "components": [], "nets": {}, "drc": DrcSnapshot(0, 0, [], 0, []),
        }
        bridge.get_devices_by_lcsc_ids.return_value = [{
            "name": "source regulator", "otherProperty": {"Supplier Part": "C49375221", "Voltage - Supply": "5V~30V"},
        }]
        bridge.validate_eprj3_sources.return_value = []
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        with patch("jlc_eco_refactor.refactor_agent.load_eprj3_project", return_value=project):
            report = agent.ask(self.temp, "检查U1", plan_file=plan_path, dry_run=True)
        bridge.get_devices_by_lcsc_ids.assert_called_once_with("headless", ["C49375221"])
        bridge.search_basic_library_candidates.assert_not_called()
        bridge.execute_replacements_and_sync.assert_not_called()
        self.assertEqual(report.llm_audit["mode"], "agent_host_ask")
        self.assertIn("## 工程答复\n\n现有物料符合要求", render_markdown_report(report))
