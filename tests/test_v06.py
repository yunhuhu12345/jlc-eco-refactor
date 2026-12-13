import csv
import io
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jlc_eco_refactor import cli
from jlc_eco_refactor.approval import group_actions, plan_seal, select_groups
from jlc_eco_refactor.electrical_solver import estimate_smt_fee_savings
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, qualify_rail_limits, render_markdown_report, result_summary
from jlc_eco_refactor.report_export import CSV_FIELDS, read_receipt, render_bom_diff, validate_output_paths, write_artifact
from test_html_reports import make_report


class NetFeederFees(unittest.TestCase):
    def test_case2_and_an_extra_extended_sku(self):
        before = [("old_chip", "Extended Part"), ("old_R", "Extended Part")]
        after = [("C89358", "Extended Part"), ("new_R", "Basic Part")]
        savings = estimate_smt_fee_savings([], before_bom=before, after_bom=after)
        self.assertEqual(savings["eliminated_skus"], ["old_R", "old_chip"])
        self.assertEqual(savings["introduced_skus"], ["C89358"])
        self.assertEqual((savings["net_eliminated_extended_sku_types"],
                          savings["estimated_saved_feeder_fee_cny"]), (1, 20))
        after.extend([("X", "Extended Part"), ("Y", "Extended Part")])
        savings = estimate_smt_fee_savings([], before_bom=before, after_bom=after)
        self.assertEqual(savings["estimated_saved_feeder_fee_cny"], -20)

    def test_fallback_extended_and_partial_whole_board(self):
        item = dict(old_supplier_part="C1", old_part_class="Extended Part",
                    new_supplier_part="C2", new_part_class="Extended Part")
        savings = estimate_smt_fee_savings([item])
        self.assertEqual(savings["introduced_skus"], ["C2"])
        self.assertEqual(savings["estimated_saved_feeder_fee_cny"], 0)
        b = [("C1", "Extended Part")] * 2
        a = [("C1", "Extended Part"), ("C2", "Basic Part")]
        self.assertEqual(estimate_smt_fee_savings([item], before_bom=b, after_bom=a)["eliminated_skus"], [])
        self.assertEqual(estimate_smt_fee_savings([])["net_eliminated_extended_sku_types"], 0)


class PreciseApproval(unittest.TestCase):
    def test_only_ignores_file_and_legacy_still_merges(self):
        actions = [dict(designator=ref, schematic_name="S", page_name="P", role="general_passive",
                        old_supplier_part="C999", old_part_class="Extended Part",
                        target_lcsc_id="C100", target_part_class="Basic Part") for ref in ("C1", "C5")]
        plan = dict(schema_version="1.0", project_manifest="board.eprj3",
                    project_sha256="f"*64, preserve_pours=False,
                    approval_groups=group_actions(actions, [], {}))
        plan["plan_sha256"] = plan_seal(plan)
        plan["approval_groups"][0]["approved"] = True
        exact = select_groups(plan, only_ids=("basic-C5",)).audit()
        self.assertEqual(exact["selection_mode"], "only_groups")
        self.assertEqual(exact["approved_group_ids"], ["basic-C5"])
        self.assertEqual(exact["approval_sources"], {"basic-C5": ["cli_only_group"]})
        self.assertEqual(exact["ignored_file_approved_groups"], ["basic-C1"])
        self.assertEqual(exact["project_sha256"], plan["project_sha256"])
        self.assertEqual(exact["plan_sha256"], plan["plan_sha256"])
        self.assertEqual(select_groups(plan, ("basic-C5",)).audit()["approved_group_ids"], ["basic-C1", "basic-C5"])
        self.assertEqual(select_groups(plan, approve_all=True).audit()["selection_mode"], "approve_all")
        self.assertEqual(select_groups(plan).audit()["selection_mode"], "plan_file_only")

    def test_incompatible_flags_error_before_bridge(self):
        for flags in (["--approve-group", "other"], ["--approve-all"]):
            with patch.object(cli, "LcedaCliBridge") as bridge, patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    cli.main(["apply", "board", "--approval-file", "plan", "--only-group", "C5", *flags])
                self.assertEqual(exc.exception.code, 2)
                bridge.assert_not_called()


def passive(ref, net, *, value, props=None):
    return ComponentNode(ref, ref, "S", "P", footprint="0603", value=value,
                         pin_nets={"1": net, "2": "GND"}, raw_properties=props or {})


def candidate(value, **props):
    return {"uuid": value, "name": value, "libraryUuid": "lib",
            "otherProperty": {"Value": value, "Supplier Part": "C100", "Supplier Footprint": "0603",
                              "Voltage Rating": "50V", "JLCPCB Part Class": "Basic Part", **props}}


class RailProof(unittest.TestCase):
    def plan(self, components, decision, lookup):
        bridge = Mock()
        bridge.search_basic_library_candidates.side_effect = lookup
        actions, risks = [], []
        EcoRefactorAgent(bridge=bridge, router=Mock())._plan_passive_basic_replacements(
            session_id="fake", components=components, decision=decision, planned=actions, risks=risks,
            handled_designators=set())
        return [a.designator for a in actions], {r.designator: r.code for r in risks}

    def test_nominal_names_cannot_authorize_external_inputs(self):
        for vin in ("VIN_BUS", "VIN_12V"):
            with self.subTest(vin=vin):
                cap, downstream = passive("C1", vin, value="100nF"), passive("C5", "SYS_3V3", value="100nF")
                cap.raw_properties["Description"] = downstream.raw_properties["Description"] = "X7R"
                regulator = ComponentNode("U2", "U2", "S", "P", supplier_part="C6186",
                                          manufacturer_part="AMS1117-3.3", pin_nets={"2": "SYS_3V3"})
                model = SimpleNamespace(components=[cap, downstream, regulator],
                                        nets={vin: ["J1.1", "C1.1"], "GND": ["C1.2", "C5.2"],
                                              "SYS_3V3": ["U2.2", "C5.1", "J2.1"]})
                for limits in ({}, {vin: 12.6}):
                    decision = {"rail_voltages": {vin: 12}, "unknown_supply_nets": ["SYS_3V3"]}
                    qualify_rail_limits(model, decision, None, limits)
                    evidence = decision["rail_evidence"]
                    actions, risks = self.plan([cap, downstream], decision, lambda *a, **k: [candidate("100nF", Description="X7R")])
                    self.assertEqual(evidence["SYS_3V3"]["source"], "regulator_output_verified")
                    self.assertEqual(evidence["GND"]["source"], "ground_reference")
                    self.assertEqual(evidence[vin]["nominal_hint_v"], 12.0 if vin.endswith("12V") else None)
                    self.assertEqual(evidence[vin]["confirmed_upper_v"], limits.get(vin))
                    if limits:
                        self.assertEqual(set(actions), {"C1", "C5"})
                        self.assertFalse(risks)
                    else:
                        self.assertEqual(actions, ["C5"])
                        self.assertEqual(risks, {"C1": "SUPPLY_BOUND_MISSING"})

    def test_intrinsic_checks_precede_missing_rail(self):
        c3 = passive("C3", "CTRL", value="150pF", props={"Temperature Coefficient": "C0G"})
        r1 = passive("R1", "CTRL", value="10kΩ", props={"Tolerance": "±0.05%"})
        decision = {"component_roles": {ref: {"max_voltage_v": None} for ref in ("C3", "R1")},
                    "unverified_external_nets": {"CTRL"}}
        actions, risks = self.plan([c3, r1], decision, lambda s, q, **kwargs:
                                   [candidate("150pF", **{"Temperature Coefficient": "X7R"})]
                                   if "150pF" in q else [candidate("10kΩ", Tolerance="±1%")])
        self.assertFalse(actions)
        self.assertEqual(risks, {"C3": "DIELECTRIC_DOWNGRADE_BLOCKED", "R1": "TOLERANCE_DOWNGRADE_BLOCKED"})


class ReceiptExports(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[1] / ".jlc_backups" / "unit_test_tmp"
        parent.mkdir(parents=True, exist_ok=True)
        d = TemporaryDirectory(dir=parent)
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.board = self.root / "project"
        self.board.mkdir()
        (self.board / "board.eprj3").touch()
        report = make_report()
        verified = report.verified_actions[0]
        report.smt_savings = estimate_smt_fee_savings([vars(verified)])
        report.project_dir = str(self.board)
        report.llm_audit.update(approval_sources={"basic-R1": ["cli_only_group"]},
                                approval_action_groups={"R1": "basic-R1"})
        self.report = report
        self.args = SimpleNamespace(
            receipt_out=self.root / "receipt.json", report_out=self.root / "report.md",
            html_out=self.root / "report.html", bom_diff_out=self.root / "bom.csv", json_out=self.root / "result.json")

    def test_four_channels_and_reexport_are_identical(self):
        with patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli._finish_run(self.report, self.args, Mock(), user_query="检验"), 0)
        self.assertTrue(self.args.bom_diff_out.read_bytes().startswith(bytes.fromhex("efbbbf")))
        rows = list(csv.DictReader(io.StringIO(self.args.bom_diff_out.read_text(encoding="utf-8-sig"))))
        self.assertEqual(tuple(rows[0]), CSV_FIELDS)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["designator"], rows[0]["new_lcsc_id"], rows[0]["group_id"],
                          rows[0]["approval_source"], rows[0]["readback_status"], rows[0]["sku_fee_impact"]),
                         ("R1", "C25804", "basic-R1", "cli_only_group", "verified", "20.0"))
        result = json.loads(self.args.json_out.read_text(encoding="utf8"))
        self.assertEqual(result["result_summary"]["status"], "committed")
        outputs = [("--report-out", self.args.report_out), ("--html-out", self.args.html_out),
                   ("--bom-diff-out", self.args.bom_diff_out)]
        args = ["export", "--receipt", str(self.args.receipt_out)]
        for flag, file in outputs:
            args.extend([flag, str(file.with_name("copy-" + file.name))])
        with patch.object(cli, "LcedaCliBridge") as bridge, patch.object(cli, "load_dotenv_file") as env:
            self.assertEqual(cli.main(args), 0)
            bridge.assert_not_called()
            env.assert_not_called()
        for _, file in outputs:
            self.assertEqual(file.read_bytes(), file.with_name("copy-" + file.name).read_bytes())

    def test_export_error_after_commit_keeps_a_recovery_receipt(self):
        self.args.receipt_out = None
        self.args.html_out.mkdir()
        stderr = io.StringIO()
        with patch("sys.stderr", stderr):
            self.assertEqual(cli._finish_run(self.report, self.args, Mock()), 2)
        self.assertIn("COMMITTED_REPORT_EXPORT_FAILED", stderr.getvalue())
        receipt, = (self.root / ".jlc_backups" / "receipts").glob("*.json")
        self.assertIn(str(receipt), stderr.getvalue())
        recovered, _ = read_receipt(receipt)
        self.assertEqual(result_summary(recovered)["status"], "committed_export_failed")
        self.assertEqual(len(recovered.verified_actions), 1)
        self.assertIn("committed_export_failed", self.args.report_out.read_text(encoding="utf8"))

    def test_no_write_csv_is_header_only_and_preview_is_marked(self):
        for report in (replace(self.report, rolled_back=True), replace(self.report, verified_actions=[])):
            self.assertEqual(list(csv.reader(io.StringIO(render_bom_diff(report)))), [list(CSV_FIELDS)])
        dry = replace(self.report, dry_run=True, verified_actions=[])
        self.assertEqual(list(csv.DictReader(io.StringIO(render_bom_diff(dry))))[0]["readback_status"], "preview")

    def test_format_errors_and_output_destination_checks(self):
        error = replace(self.report, format_validation=[{"ok": False, "errors": 2}])
        self.assertIn("格式 Error 数** `2`", render_markdown_report(error))
        self.assertEqual(result_summary(error)["format_errors"], 2)
        path = self.root / "report.md"
        for outputs, inputs in (([self.board / "report.csv"], []), ([path, path], []), ([path], [path])):
            with self.assertRaises(ValueError):
                validate_output_paths(self.board, outputs, inputs=inputs)
