import contextlib
import io
import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from jlc_eco_refactor import cli
from jlc_eco_refactor.cli_bridge import DrcSnapshot, _merge_page_netlists
from jlc_eco_refactor.electrical_solver import verify_candidate_safety, verify_resistor_stress
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.refactor_agent import GateRegression, check_drc_regression, identify_sensitive_capacitors


class DiagnosticsTests(unittest.TestCase):
    def test_same_count_erc_changes_after_reopen(self):
        row = {"type": "error", "rule": "CHECKFLOATPIN", "pageName": "Power", "schematicName": "S",
               "net": "VIN", "primitives": [{"designator": "C1", "pin": "2"}]}
        added = {**row, "primitives": [{"designator": "C5", "pin": "1"}]}
        before = DrcSnapshot(1, 0, [row], 0, [])
        with self.assertRaises(GateRegression) as captured:
            check_drc_regression(before, replace(before, sch_errors=[added]), stage="after_reopen")
        diagnosis = captured.exception.diagnostic
        self.assertEqual(diagnosis["failure_stage"], "after_reopen")
        self.assertEqual(diagnosis["differences"]["sch_errors"], {"added": [added], "removed": [row]})

    def test_validate_reports_errors_missing_files_and_empty_list(self):
        row = {"file": "a.esch2", "ok": True, "errors": 1}
        for reports, expected in (([row], ["a.esch2"]), ([dict(row, errors=0)], ["a.esch2", "b.epcb2"]), ([], [])):
            with self.subTest(reports=reports, expected=expected), \
                 patch.object(cli, "LcedaCliBridge") as bridge, \
                 patch.object(cli, "resolve_eprj3_dir", return_value=(Path("p"), None)), \
                 patch.object(cli, "expected_validation_files", return_value=expected), \
                 patch.object(cli, "load_dotenv_file"), contextlib.redirect_stdout(io.StringIO()) as output:
                bridge.return_value.validate_eprj3_sources.return_value = reports
                self.assertEqual(cli.main(["validate", "p"]), 1)
                result = json.loads(output.getvalue())
                self.assertFalse(result["ok"])
                self.assertEqual(result["expected_files"], expected)
                self.assertEqual(result["validated_files"], [row["file"] for row in reports])

    def test_homonymous_nets_in_independent_schematics_are_not_merged(self):
        refs = [{"schematicName": "S1", "designator": "C1"}, {"schematicName": "S2", "designator": "C2"}]
        pages = [{"schematicName": row["schematicName"], "protel": f"(\nVCC\n{row['designator']}-1\n)", "jlc": ""}
                 for row in refs]
        boundaries = {}
        self.assertEqual(_merge_page_netlists(pages, components=refs, boundaries=boundaries),
                         {"S1::VCC": ["C1.1"], "S2::VCC": ["C2.1"]})
        self.assertEqual(boundaries["VCC"], {"S1": ["C1.1"], "S2": ["C2.1"]})


class ElectricalEvidenceTests(unittest.TestCase):
    def test_pix_roles_and_crystal_load_follow_physical_pins(self):
        def part(ref, nets, names=None, value=""):
            return ComponentNode(ref, ref, "USB Display", "Power", value=value,
                                 pin_nets=dict(zip(("1", "2"), nets)), pin_names=names or {})
        components = [
            part("U3", ("FB_DCDC", "CORE_SW"), {"1": "FB", "2": "SW"}),
            part("L1", ("CORE_SW", "VDD_HP")),
            part("R1", ("FB_DCDC", "VDD_HP")),
            part("C3", ("VDD_HP", "FB_DCDC"), value="22pF"),
            part("C2", ("VDD_HP", "GND"), value="22uF"),
            part("U106", ("BUCK_SW", "BUCK_FB"), {"1": "SW", "2": "FB"}),
            part("L101", ("BUCK_SW", "+3V3")),
            part("C111", ("+3V3", "GND"), value="22uF"),
            part("U1", ("CHIP_PU", "GND"), {"1": "CHIP_PU", "2": "GND"}),
            part("C6", ("CHIP_PU", "GND"), value="1uF"),
            part("X1", ("XTAL_P", "XTAL_N"), value="40MHz"),
            part("C43", ("XTAL_P", "GND"), value="12pF"),
            part("C50", ("RESET", "GND"), value="1uF"),
            part("U150", ("SYS_5V", "SYS_5V"), {"1": "EN", "2": "VIN"}),
            part("C107", ("SYS_5V", "GND"), value="22uF"),
            part("U104", ("EXT_5V", "SYS_5V"), {"1": "VIN", "2": "VOUT"}),
            replace(part("U4", ("+3V3", "LDO_OUT"), {"1":"VIN","2":"VOUT"}),
                    raw_properties={"LCSC Part Name": "低压差线性稳压器"}),
            part("C120", ("LDO_OUT", "GND"), value="22uF"),
        ]
        roles = identify_sensitive_capacitors(components)
        self.assertEqual({ref: row["sensitive_role"] for ref, row in roles.items()},
                         {"C3": "feedback_feedforward", "C2": "regulator_output_bulk",
                          "C111": "regulator_output_bulk", "C6": "startup_reset_rc", "C43": "crystal_load",
                          "C120": "regulator_output_bulk"})
        self.assertEqual(roles["C3"]["pin_nets"], {"1": "VDD_HP", "2": "FB_DCDC"})

    def test_temperature_range_downgrade_is_blocked(self):
        result = verify_candidate_safety(
            component_kind="capacitor", role="regulator_output_bulk", rail_voltage_v=3.3,
            expected_footprint="1206", expected_value_str="22uF",
            candidate_props={"JLCPCB Part Class":"Basic Part", "Value":"22uF", "Voltage Rating":"25V",
                             "Supplier Footprint":"1206", "Temperature Coefficient":"X5R"},
            original_props={"Manufacturer Part": "CL31B226KPHNNNE", "Description":"22uF 10V X7R"},
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.code, "DIELECTRIC_DOWNGRADE_BLOCKED")

    def test_resistor_stress_has_three_evidence_states(self):
        self.assertEqual(verify_resistor_stress(1000, None, {}).stress_status, "skipped_no_delta_v")
        self.assertEqual(verify_resistor_stress(1000, 1, {}).stress_status, "insufficient_rating")
        self.assertEqual(verify_resistor_stress(1000, 1, {"Power Rating": "0.1W", "Voltage Rating": "50V"})
                         .stress_status, "verified")


class SkuApprovalTests(unittest.TestCase):
    def fixture(self, *, count=3, blocked=(), review=(), extra_bom=None):
        from jlc_eco_refactor.approval import group_actions, plan_seal, sku_bundles

        refs = [f"C{i+1}" for i in range(count)]
        review_rows = {ref: {"sensitive_role": "regulator_output_bulk", "review_conditions": "核对偏压"}
                       for ref in review}
        bom = {("S", "P", ref): ("C700", "Extended Part") for ref in refs}
        bom["S", "P", "R8"] = ("C875", "Extended Part")
        bom.update(extra_bom or {})
        actions = [
            {"schematic_name": "S", "page_name": "P", "designator": ref, "role": "decoupling",
             "old_supplier_part": "C700", "old_part_class": "Extended Part",
             "target_lcsc_id": "C701", "target_part_class": "Basic Part",
             "review_required": ref in review, "sensitive_role": "regulator_output_bulk",
             "review_evidence": review_rows.get(ref, {})}
            for ref in refs if ref not in blocked
        ]
        actions.append({"schematic_name": "S", "page_name": "P", "designator": "R8", "role": "general_passive",
                        "old_supplier_part": "C875", "old_part_class": "Extended Part",
                        "target_lcsc_id": "C810", "target_part_class": "Basic Part"})
        groups = group_actions(actions, [], bom)
        groups[-1]["approved"] = True
        plan = {"schema_version": "1.0", "project_manifest": "x.eprj3", "project_sha256": "a"*64,
                "preserve_pours": True, "approval_groups": groups,
                "sku_bundles": sku_bundles(groups, bom, [], review_rows)}
        plan["plan_sha256"] = plan_seal(plan)
        return plan

    def test_partial_and_complete_sku_savings(self):
        from jlc_eco_refactor.approval import select_groups

        plan = self.fixture()
        self.assertEqual(plan["approval_groups"][0]["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 0)
        bundle = plan["sku_bundles"]["C700"]
        self.assertTrue(bundle["bundle_ready"])
        self.assertEqual(bundle["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 20)
        selection = select_groups(plan, only_skus=["c700"])
        self.assertEqual(selection.audit()["ignored_file_approved_groups"], ["basic-R8"])
        self.assertEqual(selection.audit()["approval_sources"],
                         {f"basic-C{i}": ["cli_only_sku:C700"] for i in range(1, 4)})

    def test_multi_unit_extended_ic_does_not_break_passive_approval(self):
        from jlc_eco_refactor.approval import select_groups
        from jlc_eco_refactor.refactor_agent import live_bom

        info = {"components": [
            {"schematicName": "S", "pageName": "P", "designator": "U2", "primitiveId": primitive,
             "properties": {"Supplier Part": "C900", "JLCPCB Part Class": "Extended Part"}}
            for primitive in ("amp-a", "amp-b")
        ]}
        bom = live_bom(info)
        self.assertIn(("S", "P", "U2", "amp-b"), bom)
        plan = self.fixture(extra_bom=bom)
        self.assertNotIn("C900", plan["sku_bundles"])
        self.assertTrue(plan["sku_bundles"]["C700"]["bundle_ready"])
        selection = select_groups(plan, only_skus=["C700"])
        self.assertEqual([group["group_id"] for group in selection.groups], ["basic-C1", "basic-C2", "basic-C3"])

    def test_ambiguous_passive_reference_counts_once_and_stays_protected(self):
        from jlc_eco_refactor.approval import select_groups

        plan = self.fixture(extra_bom={("S", "P", "C2", "cmp-extra"): ("C700", "Extended Part")})
        bundle = plan["sku_bundles"]["C700"]
        self.assertEqual(bundle["total_instances"], 3)
        self.assertEqual(bundle["group_ids"], ["basic-C1", "basic-C3"])
        self.assertEqual([item["designator"] for item in bundle["protected"]], ["C2"])
        self.assertFalse(bundle["bundle_ready"])
        self.assertEqual(bundle["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 0)
        with self.assertRaisesRegex(ValueError, "SKU_BUNDLE_INCOMPLETE.*2/3.*C2"):
            select_groups(plan, only_skus=["C700"])

    def test_incomplete_and_sensitive_bundles_have_distinct_gates(self):
        from jlc_eco_refactor.approval import select_groups

        plan = self.fixture(blocked=["C2"])
        with self.assertRaisesRegex(ValueError, "SKU_BUNDLE_INCOMPLETE.*2/3"):
            select_groups(plan, only_skus=["C700"], ack_reviews=["C2"])
        self.assertEqual(plan["sku_bundles"]["C700"]["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 0)
        plan = self.fixture(review=["C3"])
        self.assertFalse(plan["sku_bundles"]["C700"]["bundle_ready"])
        self.assertEqual(plan["sku_bundles"]["C700"]["safe_count"], 2)
        with self.assertRaisesRegex(ValueError, "SKU_BUNDLE_REVIEW_REQUIRED.*C3"):
            select_groups(plan, only_skus=["C700"])
        with self.assertRaisesRegex(ValueError, "CAPACITOR_REVIEW_REQUIRED.*C3"):
            select_groups(plan, only_ids=["basic-C3"])
        result = select_groups(plan, only_skus=["C700"], ack_reviews=["c3"])
        self.assertEqual(result.audit()["acknowledged_reviews"]["C3"]["source"], "cli_ack_review")

    def test_sku_selection_cannot_approve_chip_bundle(self):
        from jlc_eco_refactor.approval import plan_seal, select_groups

        plan = self.fixture()
        group = plan["approval_groups"][0]
        group["kind"] = "chip_swap_bundle"
        group["actions"][0]["role"] = "regulator_chip_swap"
        plan["plan_sha256"] = plan_seal(plan)
        with self.assertRaisesRegex(ValueError, "INVALID_APPROVAL_PLAN"):
            select_groups(plan, only_skus=["C700"])

    def test_exact_sku_scope_conflicts_with_other_cli_modes(self):
        for flags in (["--only-group", "basic-C3"], ["--approve-all"], ["--approve-group", "basic-C3"]):
            with patch.object(cli, "LcedaCliBridge") as bridge, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(["apply", "p", "--approval-file", "plan", "--only-sku", "C700", *flags])
                self.assertEqual(caught.exception.code, 2)
                bridge.assert_not_called()
