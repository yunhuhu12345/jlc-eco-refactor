"""Regression checks for preflight, relay diagnostics, and independent benchmark evidence."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
import urllib.request
import unittest
from unittest.mock import Mock, patch

from jlc_eco_refactor import cli
from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.eprj3_parser import ProjectSnapshot
from jlc_eco_refactor.llm_router import (
    LlmConfig, LlmRouter, ModelRequestError, extract_json_object, model_endpoint,
)

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import run_benchmark
finally:
    sys.path.remove(str(SCRIPTS))


from jlc_eco_refactor.refactor_agent import PlannedAction


class PreflightTest(unittest.TestCase):
    def setUp(self):
        root = SCRIPTS.parent / ".jlc_backups"
        root.mkdir(exist_ok=True)
        directory = TemporaryDirectory(dir=root, prefix="test_preflight_")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.secret = "test-only-gateway-private-credential"

    def test_endpoint_preserves_versioned_paths_and_explicit_route(self):
        for base, expected in (
            ("https://relay.test", "https://relay.test/v1/chat/completions"),
            ("https://relay.test/v1/", "https://relay.test/v1/chat/completions"),
            ("https://relay.test/proxy", "https://relay.test/proxy/v1/chat/completions"),
            ("https://relay.test/compatible-mode/v1", "https://relay.test/compatible-mode/v1/chat/completions"),
            ("https://relay.test/api/paas/v4", "https://relay.test/api/paas/v4/chat/completions"),
            ("https://relay.test/v1beta/openai", "https://relay.test/v1beta/openai/chat/completions"),
            ("https://relay.test/chat/completions", "https://relay.test/chat/completions"),
        ):
            self.assertEqual(model_endpoint(base), (expected, False))
        self.assertEqual(model_endpoint("https://api.anthropic.com"), ("https://api.anthropic.com/v1/messages", True))
        self.assertEqual(model_endpoint("https://relay.test/native/messages"), ("https://relay.test/native/messages", True))
        with self.assertRaisesRegex(ValueError, "不能包含凭证"):
            model_endpoint(f"https://relay.test/v1?key={self.secret}")

    def test_reasoning_and_multiple_json_blocks(self):
        payload = {"rail_voltages": {}, "component_roles": {}}
        text = '<THINK> {"rail_voltages": {"wrong": 100}, "component_roles": {}} </THINK> '
        text += '```json\n{"example":true}\n```\n```JSON\n' + json.dumps(payload) + '\n```'
        self.assertEqual(extract_json_object(text), payload)
        self.assertEqual(extract_json_object("reasoning </think> " + json.dumps(payload) + " end"), payload)

    def test_host_plan_does_not_inherit_cloud_model_label(self):
        args = cli.build_parser().parse_args(["ask", "board.eprj3", "核对", "--plan-file", "plan.json"])
        with patch.object(cli, "LlmRouter") as router:
            router.return_value.config = LlmConfig("https://relay.test", self.secret, "remote-model", "Remote")
            cli._build_router_from_args(args)
        chosen = router.call_args.kwargs["config"]
        self.assertEqual((chosen.vendor_label, chosen.model), ("AgentHost", "未指定模型"))

    def test_http_error_with_echoed_key_is_not_in_trace_or_audit(self):
        router = LlmRouter(LlmConfig("https://relay.test", self.secret, "gpt-5.4-mini"), log_dir=self.root)
        body = io.BytesIO(json.dumps({"error": {"key": self.secret}}).encode())
        error = HTTPError(f"https://relay.test/{self.secret}", 401, self.secret, {}, body)
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaisesRegex(ModelRequestError, "HTTP 401") as caught:
                router.analyze_topology({"project": "test", "nets": {}, "components": []})
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://relay.test/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {self.secret}")
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertNotIn(self.secret, str(caught.exception))
        audit = next(self.root.glob("*.json")).read_text(encoding="utf-8")
        self.assertNotIn(self.secret, audit)
        self.assertIn("HTTP 401", audit)

    def test_doctor_structured_check_is_optional_and_never_prints_credentials(self):
        config = self.root / "模型 配置.json"
        config.write_text(json.dumps({"models": [{"vendor": "A", "model": "B", "base_url": "https://a.test",
                                                  "api_key": self.secret}]}), encoding="utf-8")
        output = io.StringIO()
        with patch.object(cli, "LcedaCliBridge") as bridge, patch.object(cli.shutil, "which", return_value="C:/bin/eda"), redirect_stdout(output):
            bridge.return_value.doctor.return_value = {"connected": True, "api_key": self.secret}
            bridge.return_value.ensure_half_offline_mode.return_value = "HALF_OFFLINE"
            self.assertEqual(cli.run_doctor(config), 0)
        summary = json.loads(output.getvalue())
        self.assertEqual(summary["models"]["credentials_configured"], 1)
        self.assertNotIn(self.secret, output.getvalue())
        config.write_text(f'{{ "api_key": "{self.secret}",', encoding="utf-8")
        output = io.StringIO()
        with patch.object(cli.shutil, "which", return_value=None), redirect_stdout(output):
            self.assertEqual(cli.run_doctor(config), 1)
        self.assertEqual(json.loads(output.getvalue())["models"]["status"], "invalid")
        self.assertNotIn(self.secret, output.getvalue())

    def test_corrupt_snapshot_does_not_remove_current_project(self):
        project = self.root / "中文 项目"
        project.mkdir()
        manifest = project / "project.eprj3"
        manifest.write_text("{}", encoding="utf-8")
        snapshot = ProjectSnapshot(project)
        saved = snapshot.create()
        manifest.write_text("edited", encoding="utf-8")
        (saved / manifest.name).write_text("corrupt", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "快照校验失败"):
            snapshot.rollback()
        self.assertEqual(manifest.read_text(encoding="utf-8"), "edited")
        self.assertTrue(saved.is_dir())

    def test_unchanged_snapshot_does_not_rename_open_directory(self):
        project = self.root / "board"
        project.mkdir()
        (project / "board.eprj3").write_text("{}", encoding="utf-8")
        snapshot = ProjectSnapshot(project)
        snapshot.create()
        with patch.object(Path, "rename", side_effect=PermissionError) as rename:
            self.assertTrue(snapshot.rollback())
        rename.assert_not_called()

    def test_windows_directory_lock_uses_verified_file_restore(self):
        project = self.root / "board"
        project.mkdir()
        manifest = project / "board.eprj3"
        manifest.write_text("{}", encoding="utf-8")
        snapshot = ProjectSnapshot(project)
        snapshot.create()
        manifest.write_text('{"changed":true}', encoding="utf-8")
        (project / "extra.txt").write_text("extra", encoding="utf-8")
        failure = PermissionError("Directory handle still held")
        failure.winerror = 5
        with patch.object(Path, "rename", side_effect=failure):
            self.assertTrue(snapshot.rollback())
        self.assertEqual(snapshot.compute_tree_digest(), snapshot.before_digest)
        self.assertEqual(manifest.read_text(encoding="utf-8"), "{}")
        self.assertFalse((project / "extra.txt").exists())

    def test_failed_rename_preserves_project_and_snapshot(self):
        project = self.root / "恢复 测试"
        project.mkdir()
        manifest = project / "project.eprj3"
        manifest.write_text("{}", encoding="utf-8")
        snapshot = ProjectSnapshot(project)
        saved = snapshot.create()
        manifest.write_text("edited", encoding="utf-8")
        old_rename = Path.rename

        def fail_restore(source, target):
            if source.name == "restored":
                raise PermissionError("fixture restore failed")
            return old_rename(source, target)

        with patch.object(Path, "rename", new=fail_restore), self.assertRaises(PermissionError):
            snapshot.rollback()
        self.assertEqual(manifest.read_text(encoding="utf-8"), "edited")
        self.assertEqual((saved / manifest.name).read_text(encoding="utf-8"), "{}")
        self.assertFalse(list(self.root.glob(".jlc_restore_*")))

    def test_empty_model_cannot_pass_on_rules_and_perfect_eda(self):
        action = PlannedAction("C5", "S", "P", "p", "C1", "Extended Part", "1uF", "", "C15849",
                               "Basic Part", "1uF", "", "lib", "C", 3.3, "decoupling", "ok")
        drc = DrcSnapshot(0, 0, [], 0, [])
        report = Mock(before_drc=drc, after_drc=drc, verified_actions=[action], rolled_back=False,
                      dry_run=False, format_validation=[{"errors":0}], smt_savings={}, intercepted_risks=[],
                      llm_audit={"model_fields":{"rail_voltages":{}, "component_roles":{}}})
        self.assertEqual(run_benchmark.result_row(report)["status"], "FAIL")
        report.llm_audit["model_fields"] = {"rail_voltages":{"VIN_BUS":12.6,"SYS_3V3":3.3},
                                            "component_roles":{k:{"role":"test"} for k in ("C1","C5","R1")}}
        self.assertEqual(run_benchmark.result_row(report, "specified")["status"], "FAIL")

    def test_benchmark_vendor_filter_uses_directory_copy_and_leaves_archive(self):
        benchmarks = self.root / "benchmarks"
        benchmarks.mkdir()
        archive = benchmarks / "COMPATIBILITY_MATRIX.md"
        archive.write_bytes(b"archive")
        project = self.root / "测试 PCB"
        project.mkdir()
        manifest = project / "c6.eprj3"
        manifest.write_text("{}", encoding="utf-8")
        config = self.root / "models.json"
        config.write_text(json.dumps({"models": [
            {"vendor": vendor, "model": "m", "base_url": "https://relay.test", "api_key": self.secret}
            for vendor in ("A", "B")
        ]}), encoding="utf-8")
        drc = DrcSnapshot(0, 0, [], 0, [])
        report = Mock(before_drc=drc, after_drc=drc, verified_actions=[PlannedAction("R1","S","P","p","C1","Extended Part","1k","","C2","Basic Part","1k","","lib","R",0,"pull_up_down","ok")], planned_actions=[1], rolled_back=False, dry_run=False,
                      format_validation=[{"errors": 0}], smt_savings={}, llm_audit={"model_fields":{"rail_voltages":{"GND":0},"component_roles":{"R1":{"role":"pull_up_down"}}}})
        with patch.object(run_benchmark.subprocess, "check_output", return_value="a" * 40), \
                patch.object(run_benchmark, "REPO_ROOT", self.root), patch.object(run_benchmark, "LcedaCliBridge"), \
                patch.object(run_benchmark, "EcoRefactorAgent") as agent, \
                patch.object(run_benchmark, "render_html_report", return_value="<html></html>"), \
                patch.object(run_benchmark, "refresh_dashboard") as refresh, redirect_stdout(io.StringIO()):
            agent.return_value.run.return_value = report
            self.assertEqual(run_benchmark.main([
                "--project", str(manifest), "--models-config", str(config), "--vendor", "a", "--refresh-dashboard",
            ]), 0)
        agent.return_value.run.assert_called_once()
        self.assertEqual(agent.return_value.run.call_args.args[0].name, manifest.name)
        self.assertFalse(agent.return_value.run.call_args.args[0].parent.exists())
        refresh.assert_called_once_with([])
        self.assertEqual(archive.read_bytes(), b"archive")
        run, = benchmarks.glob("cloud_runs/*/run.json")
        result = json.loads(run.read_text(encoding="utf-8"))["results"]
        self.assertEqual([(entry["vendor"], entry["status"]) for entry in result], [("A", "PASS")])
        self.assertTrue((run.parent / result[0]["report"]).is_file())
        self.assertNotIn(self.secret, run.read_text(encoding="utf-8"))

    def test_sse_stream_aggregates_content_usage_and_ignores_reasoning_content(self) -> None:
        sse_lines = [
            b'data: {"model":"kimi-k3.1-pro","choices":[{"delta":{"reasoning_content":"hidden thought"}}]}\n',
            b'data: {"model":"kimi-k3.1-pro","choices":[{"delta":{"content":"{\\"ok\\":"}}]}\n',
            b'data: {"model":"kimi-k3.1-pro","choices":[{"delta":{"content":"true}"}}]}\n',
            b'data: {"model":"kimi-k3.1-pro","choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}\n',
            b"data: [DONE]\n",
        ]
        parsed = LlmRouter._parse_openai_sse_lines(sse_lines)
        self.assertEqual(parsed["model"], "kimi-k3.1-pro")
        self.assertEqual(parsed["choices"][0]["message"]["content"], '{"ok":true}')
        self.assertEqual(parsed["usage"]["total_tokens"], 15)

    def test_http_400_temperature_rejection_retries_without_temperature(self) -> None:
        seen_payloads: list[dict] = []

        class _FakeResp:
            headers = {"Content-Type": "text/event-stream"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                return iter([
                    b'data: {"model":"kimi-k3.1-pro","choices":[{"delta":{"content":"{\\"rail_voltages\\":{\\"GND\\":0},\\"component_roles\\":{}}"}}]}\n',
                    b'data: {"model":"kimi-k3.1-pro","choices":[],"usage":{"prompt_tokens":12,"completion_tokens":8,"total_tokens":20}}\n',
                    b"data: [DONE]\n",
                ])

        def _fake_open(self_opener, req, timeout=None):
            body = json.loads(req.data.decode("utf-8"))
            seen_payloads.append(body)
            if "temperature" in body:
                err_body = io.BytesIO(b'{"error":{"message":"invalid temperature: only 1 is allowed for this model"}}')
                raise HTTPError(req.full_url, 400, "Bad Request", {}, err_body)
            return _FakeResp()

        router = LlmRouter(
            config=LlmConfig(base_url="https://relay.test/v1", api_key=self.secret, model="kimi-k3.1-pro", vendor_label="Kimi"),
            log_dir=self.root / "logs",
        )
        with patch.object(urllib.request.OpenerDirector, "open", _fake_open):
            content, model, usage = router._call_remote_api(
                system_prompt="sys", messages=[{"role": "user", "content": "hi"}],
            )
        self.assertEqual(len(seen_payloads), 2)
        self.assertIn("temperature", seen_payloads[0])
        self.assertNotIn("temperature", seen_payloads[1])
        self.assertEqual(model, "kimi-k3.1-pro")
        self.assertEqual(usage["total_tokens"], 20)
        self.assertIn("rail_voltages", content)
