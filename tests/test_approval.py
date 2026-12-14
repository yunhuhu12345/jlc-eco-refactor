from copy import deepcopy
from html import escape
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jlc_eco_refactor.approval import group_actions, load_approval, plan_seal, select_groups
from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.eprj3_parser import ComponentNode, ProjectSnapshot
from jlc_eco_refactor.html_report import render_approval_preview
from jlc_eco_refactor.llm_router import normalize_topology_decision, validate_topology_decision
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, PlannedAction, check_drc_regression


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        base = Path(".jlc_backups/unit_test_tmp").resolve()
        base.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.board = self.root / "board"
        self.board.mkdir()
        (self.board / "test.eprj3").write_text("{}", encoding="utf-8")
        (self.board / "x.esch2").touch()
        self.file = self.root / "approval.json"
        self.bridge, self.router = Mock(), Mock()
        self.bridge.open_project_session.return_value = ("session", True)
        self.bridge.close_session.return_value = True
        self.bridge.validate_eprj3_sources.return_value = [{"file":"x.esch2","ok":True,"errors":0,"warnings":0}]
        self.agent = EcoRefactorAgent(self.bridge, self.router)
        self.before = self.info()
        self.bridge.inspect_full_project.return_value = self.before
        devices = {}
        for ref, part in (("C1", "C101"), ("C5", "C105")):
            devices[part] = {"name": ref+"-new", "uuid":ref+"-id", "libraryUuid":"library",
                             "otherProperty":{"Supplier Part":part, "Supplier Footprint":"0603", "Temperature Coefficient":"X7R","Value":"1uF",
                                              "JLCPCB Part Class":"Basic Part","Voltage Rating":"50V"}}
        self.bridge.refresh_planned_library_devices.side_effect = lambda _, ids: {part: devices[part] for part in ids}
        self.router.analyze_topology.return_value = ({"rail_voltages":{"PWR":5.0}}, {})
        self.actions = [PlannedAction(ref, "S", "P", ref, old, "Extended Part", "1uF", "16V",
                                      new, "Basic Part", "1uF", "50V", "library", ref+"-new", 5.0,
                                      "decoupling", "test", {"1":"PWR","2":"GND"})
                        for ref, old, new in (("C1","C201","C101"),("C5","C205","C105"))]
        self.agent._plan_passive_basic_replacements = Mock(
            side_effect=lambda **kwargs: kwargs["planned"].extend(self.actions))
        self.devices = devices

    def info(self, change=None):
        parts = []
        for ref, old in (("C1","C201"),("C5","C205")):
            part = change[1] if change and change[0] == ref else old
            parts.append({"schematicName":"S","pageName":"P","designator":ref,"primitiveId":ref,
                          "properties":{"Supplier Part":part, "Supplier Footprint":"0603", "Temperature Coefficient":"X7R", "Value":"1uF", "Voltage Rating":"50V" if part != old else "16V",
                                        "JLCPCB Part Class":"Extended Part" if part == old else "Basic Part"}})
        return {"projectId":"fixture","components":parts,"nets":{"PWR":["C1.1","C5.1"],"GND":["C1.2","C5.2"]},
                "drc":DrcSnapshot(0,0,[],0,[])}

    def freeze(self):
        plan = self.agent.plan(self.board, use_offline_heuristic=True, rail_limits={"PWR":5})
        self.file.write_text(json.dumps(plan), encoding="utf-8")
        return plan

    def test_fingerprint_and_stale_reject_before_eda(self):
        plan = self.freeze()
        self.assertEqual(plan["project_sha256"], ProjectSnapshot(self.board).compute_tree_digest())
        self.assertEqual(plan["project_manifest"], "test.eprj3")
        self.assertEqual(plan["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 40)
        self.assertFalse(any(group["approved"] for group in plan["approval_groups"]))
        self.bridge.open_project_session.reset_mock()
        (self.board/"new.txt").write_text("changed", encoding="utf-8")
        changed = ProjectSnapshot(self.board).compute_tree_digest()
        with self.assertRaisesRegex(ValueError, "STALE_PROJECT_PLAN"):
            self.agent.apply(self.board, self.file, approve_all=True)
        self.assertEqual(ProjectSnapshot(self.board).compute_tree_digest(), changed)
        self.bridge.open_project_session.assert_not_called()

    def test_partial_apply_executes_exact_frozen_actions(self):
        self.freeze()
        after = self.info(("C5","C105"))
        self.bridge.inspect_full_project.side_effect = [self.before, after]
        self.bridge.execute_replacements_and_sync.return_value = {
            "drc":self.before["drc"], "applied":[{"schematicName":"S","pageName":"P","designator":"C5","supplierPart":"C105"}]}
        self.router.analyze_topology.reset_mock()
        self.agent._plan_passive_basic_replacements.reset_mock()
        report = self.agent.apply(self.board, self.file, approve_groups=["basic-C5"])
        self.router.analyze_topology.assert_not_called()
        self.agent._plan_passive_basic_replacements.assert_not_called()
        self.assertEqual([a.designator for a in report.verified_actions], ["C5"])
        self.assertEqual(self.bridge.open_project_session.call_count, 3)  # plan, apply, saved-board reopen
        self.assertEqual(report.smt_savings["estimated_saved_feeder_fee_cny"], 20)
        args = self.bridge.execute_replacements_and_sync.call_args.kwargs
        self.assertEqual([(a["designator"],a["name"]) for a in args["replacements"]], [("C5","C5-new")])
        self.assertEqual(self.bridge.refresh_planned_library_devices.call_args.args[1], ["C105"])

    def test_only_group_ignores_old_approval_during_actual_write(self):
        plan = self.freeze()
        next(g for g in plan["approval_groups"] if g["group_id"] == "basic-C1")["approved"] = True
        self.file.write_text(json.dumps(plan), encoding="utf-8")
        after = self.info(("C5", "C105"))
        self.bridge.inspect_full_project.side_effect = [self.before, after]
        self.bridge.execute_replacements_and_sync.return_value = {
            "drc": self.before["drc"],
            "applied": [{"schematicName": "S", "pageName": "P", "designator": "C5", "supplierPart": "C105"}],
        }
        report = self.agent.apply(self.board, self.file, only_groups=["basic-C5"])
        self.assertEqual([a.designator for a in report.verified_actions], ["C5"])
        self.assertEqual(report.llm_audit["ignored_file_approved_groups"], ["basic-C1"])
        self.assertEqual([a["designator"] for a in self.bridge.execute_replacements_and_sync.call_args.kwargs["replacements"]], ["C5"])

    def test_reopen_only_erc_swap_is_reported_and_rolled_back(self):
        from jlc_eco_refactor.report_export import read_receipt, render_bom_diff, save_receipt

        old = {"schematicName":"S", "pageName":"P", "rule":"IN-IN", "type":"error",
               "net":"PWR", "primitives":[{"designator":"C1","pin":"1"}]}
        new = {**old, "primitives":[{"designator":"C5","pin":"1"}]}
        self.before["drc"] = DrcSnapshot(1, 0, [old], 0, [])
        self.freeze()
        before = ProjectSnapshot(self.board).compute_tree_digest()
        reopened = self.info(("C5", "C105"))
        reopened["drc"] = DrcSnapshot(1, 0, [new], 0, [])
        self.bridge.inspect_full_project.side_effect = [self.before, reopened]
        def save(**kwargs):
            (self.board / "x.esch2").write_text("edited", encoding="utf-8")
            return {"drc": self.before["drc"], "applied": [
                {"schematicName":"S","pageName":"P","designator":"C5","supplierPart":"C105"}]}
        self.bridge.execute_replacements_and_sync.side_effect = save
        report = self.agent.apply(self.board, self.file, only_groups=["basic-C5"])
        self.assertTrue(report.rolled_back)
        self.assertEqual(ProjectSnapshot(self.board).compute_tree_digest(), before)
        self.assertEqual(report.smt_savings["estimated_saved_feeder_fee_cny"], 0)
        self.assertEqual(len(render_bom_diff(report).splitlines()), 1)
        self.assertEqual(report.failure_diagnostic["failure_stage"], "after_reopen")
        self.assertEqual(report.failure_diagnostic["differences"]["sch_errors"], {"added": [new], "removed": [old]})
        self.assertTrue(all(snapshot["observed"] for snapshot in report.gate_checkpoints.values()))
        output = self.root / "receipt.json"
        save_receipt(output, report, "")
        recovered, _ = read_receipt(output)
        self.assertEqual(recovered.failure_diagnostic, report.failure_diagnostic)

    def test_reopen_native_netlist_error_still_rolls_back(self):
        fault = {"board": "pcb-id", "boardName": "PCB1", "ruleName": "Import Changes",
                 "errorType": "Netlist Error", "obj1Type": "Schematic Netlist",
                 "obj2Type": "PCB Netlist", "position": {"x": 0, "y": 0}}
        self.freeze()
        before = ProjectSnapshot(self.board).compute_tree_digest()
        reopened = self.info(("C5", "C105"))
        reopened["drc"] = DrcSnapshot(0, 0, [], 1, [fault])
        self.bridge.inspect_full_project.side_effect = [self.before, reopened]

        def save(**kwargs):
            (self.board / "x.esch2").write_text("changed", encoding="utf-8")
            return {"drc": self.before["drc"], "applied": [
                {"schematicName":"S","pageName":"P","designator":"C5","supplierPart":"C105"}]}

        self.bridge.execute_replacements_and_sync.side_effect = save
        result = self.agent.apply(self.board, self.file, only_groups=["basic-C5"])
        self.assertTrue(result.rolled_back)
        self.assertEqual(result.verified_actions, [])
        self.assertEqual(result.failure_diagnostic["failure_stage"], "after_reopen")
        self.assertEqual(result.failure_diagnostic["differences"]["pcb_violations"]["added"], [fault])
        self.assertEqual(ProjectSnapshot(self.board).compute_tree_digest(), before)

    def test_legacy_approval_requires_current_rail_evidence(self):
        plan = self.freeze()
        del plan["rail_evidence"]
        plan["plan_sha256"] = plan_seal(plan)
        self.file.write_text(json.dumps(plan), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "APPROVAL_REPLAN_REQUIRED"):
            self.agent.apply(self.board, self.file, only_groups=["basic-C5"])
        self.bridge.execute_replacements_and_sync.assert_not_called()

    def test_zero_approval_and_manual_group_approval(self):
        plan = self.freeze()
        self.bridge.open_project_session.reset_mock()
        report = self.agent.apply(self.board, self.file)
        self.assertFalse(report.verified_actions)
        self.bridge.open_project_session.assert_not_called()
        plan["approval_groups"][0]["approved"] = True
        self.file.write_text(json.dumps(plan), encoding="utf-8")
        self.assertEqual(len(load_approval(self.file).groups), 1)
        with self.assertRaisesRegex(ValueError, "UNKNOWN_APPROVAL_GROUP"):
            load_approval(self.file, ["C99"])

    def test_candidate_metadata_drift_rejects_before_write(self):
        self.freeze()
        self.devices["C105"]["otherProperty"]["Voltage Rating"] = "10V"
        with self.assertRaisesRegex(ValueError, "TARGET_LIBRARY_DRIFT"):
            self.agent.apply(self.board, self.file, approve_groups=["basic-C5"])
        self.bridge.execute_replacements_and_sync.assert_not_called()

    def test_tampered_target_and_atomic_bundle_rejected(self):
        plan = self.freeze()
        tampered = deepcopy(plan)
        tampered["approval_groups"][0]["actions"][0]["target_lcsc_id"] = "C99"
        with self.assertRaisesRegex(ValueError, "INVALID_APPROVAL_PLAN"):
            select_groups(tampered, approve_all=True)
        seed = plan["approval_groups"][0]["actions"][0]
        independent = deepcopy(plan)
        independent["approval_groups"][0]["actions"][0]["role"] = "feedback_divider"
        independent["plan_sha256"] = plan_seal(independent)
        self.assertEqual(len(select_groups(independent, approve_all=True).groups), 2)

        divider = {"regulator":"U1","r_top_designator":"R1","r_bot_designator":"R2",
                   "new_chip_lcsc":"C777","r_top_new":"68k","r_bot_new":"15k"}
        actions = [dict(seed, designator=ref, role=role, target_lcsc_id=part, target_value=value)
                   for ref, role, part, value in (("U1","regulator_chip_swap","C777","MT"),
                                                ("R1","feedback_divider","C67","68k"),
                                                ("R2","feedback_divider","C15","15k"))]
        plan["approval_groups"] = group_actions(actions, [divider], {})
        plan["plan_sha256"] = plan_seal(plan)
        group, = select_groups(plan, ["chip-U1"]).groups
        self.assertEqual([a["designator"] for a in group["actions"]], ["U1", "R1", "R2"])
        group["actions"].pop()
        plan["plan_sha256"] = plan_seal(plan)
        with self.assertRaisesRegex(ValueError, "INVALID_APPROVAL_PLAN"):
            select_groups(plan, ["chip-U1"])

    def test_preview_is_offline_and_escaped(self):
        plan = self.freeze()
        hostile = '<script src="https://example.com/a.js">&</script>'
        plan["project_name"] = hostile
        plan["approval_groups"][0]["actions"][0]["reason"] = hostile
        page = render_approval_preview(plan, project=hostile, approval_file="approval.json")
        self.assertIn(escape(hostile), page)
        self.assertIn("--only-group", page)
        self.assertNotIn("<script", page)
        self.assertNotIn("<link", page)
        self.assertIn("¥40.00", page)

    def test_unknown_voltage_keeps_role_and_blocks_selection(self):
        decision = {"unknown_supply_nets":["VIN_BUS"], "rail_voltages":{"GND":0,"VIN_BUS":12},
                    "component_roles":{"C1":{"role":"hv_input_filter","max_voltage_v":None}}}
        digest = {"nets":{"VIN_BUS":["C1.1"],"GND":["C1.2"]},
                  "components":[{"designator":"C1","pins":{"1":"VIN_BUS","2":"GND"}}]}
        normalized = normalize_topology_decision(validate_topology_decision(decision), digest)
        self.assertIsNone(normalized["component_roles"]["C1"]["max_voltage_v"])
        self.assertEqual(normalized["component_roles"]["C1"]["role"], "hv_input_filter")
        self.assertNotIn("VIN_BUS", normalized["rail_voltages"])
        del decision["component_roles"]["C1"]["max_voltage_v"]
        self.assertEqual(normalize_topology_decision(decision, digest), normalized)
        normalized["unverified_external_nets"] = {"VIN_BUS"}
        agent = EcoRefactorAgent(bridge=Mock(), router=Mock())
        agent._find_verified_basic_capacitor = Mock(return_value=(None, None))
        actions, risks = [], []
        agent._plan_passive_basic_replacements(
            session_id="s", components=[ComponentNode("p","C1","S","P",value="1uF",footprint="0603",
                                                      pin_nets={"1":"VIN_BUS","2":"GND"})],
            decision=normalized, planned=actions, risks=risks, handled_designators=set(),
        )
        self.assertEqual([risk.code for risk in risks], ["SUPPLY_BOUND_MISSING"])
        self.assertFalse(actions)
        agent._find_verified_basic_capacitor.assert_called_once()

    def test_unrouted_pad_drc_uses_pin_and_net_after_footprint_move(self):
        old = {"board": "pcb", "ruleName": "Common", "errorType": "No Connection",
               "obj1Type": "SMD Pad", "layerIds": [1], "obj1": "old", "position": {"x": 100, "y": 200}}
        new = dict(old, obj1="new", position={"x": 110, "y": 200})
        before = DrcSnapshot(0, 0, [], 1, [old])
        after = DrcSnapshot(0, 0, [], 1, [new])
        old_pads = {("pcb", "old"): ("U1", "2", "GND")}
        new_pads = {("pcb", "new"): ("U1", "2", "GND")}
        check_drc_regression(before, after, before_pads=old_pads, after_pads=new_pads)
        with self.assertRaisesRegex(ValueError, "新的 ERC"):
            check_drc_regression(before, after, before_pads=old_pads,
                                 after_pads={("pcb", "new"): ("U1", "3", "GND")})
        old["errorType"] = new["errorType"] = "Safe Spacing"
        with self.assertRaisesRegex(ValueError, "新的 ERC"):
            check_drc_regression(before, after, before_pads=old_pads, after_pads=new_pads)
