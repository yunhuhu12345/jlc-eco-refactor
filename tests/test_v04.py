from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.eprj3_parser import ComponentNode, Eprj3ProjectModel
from jlc_eco_refactor.electrical_solver import estimate_smt_fee_savings, parse_resistance_ohms, verify_candidate_safety
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, declared_rail_limits, execution_scope, reconcile, _normalize_ic_package


class ReleaseGuards(unittest.TestCase):
    def test_package_and_milliohms(self):
        self.assertNotEqual(_normalize_ic_package("ESOP-8"), _normalize_ic_package("SOP-8"))
        for value in ("5m0", "5mΩ", "R005"):
            self.assertEqual(parse_resistance_ohms(value), .005)

    def test_nominal_resistance_must_match(self):
        check = verify_candidate_safety(component_kind="resistor", role="feedback_divider", rail_voltage_v=5,
            expected_footprint="0603", expected_value_str="10.1k", original_props={"Tolerance": "0.1%"},
            candidate_props={"JLCPCB Part Class": "Basic Part", "Value": "10k", "Tolerance": "0.1%"})
        self.assertFalse(check.passed)

    def test_partial_sku_elimination(self):
        basic, extended = ("C2", "Basic Part"), ("C1", "Extended Part")
        report = estimate_smt_fee_savings([], before_bom=[extended, extended], after_bom=[extended, basic])
        self.assertEqual(report["estimated_saved_feeder_fee_cny"], 0)

    def test_scope(self):
        digest = {"components": [{"designator": name} for name in ("R12", "C3")]}
        self.assertEqual(execution_scope("只检查 R12", digest), ("inspect_only", {"R12"}))
        self.assertEqual(execution_scope("只替换 R12，保护 C3", digest), ("target_designators", {"R12"}))

    def test_wrong_readback_rolls_back_even_at_zero_drc(self):
        board = Path("fixture")
        model = Eprj3ProjectModel(project_dir=board, manifest_path=board/"f.eprj3", project_name="f",
                                  manifest={}, pcb_files=[], components=[])
        row = {"pageName":"P1", "schematicName":"S", "designator":"R1", "primitiveId":"1",
               "properties":{"Supplier Part":"C1", "Supplier Footprint":"0603", "Value":"10k", "JLCPCB Part Class":"Extended Part"}}
        drc = DrcSnapshot(0, 0, [], 0, [])
        info = {"projectId":"p", "nets":{"GND":["R1.1"],"VIN":["R1.2"]}, "components":[row], "drc":drc}
        bridge, router = Mock(), Mock()
        bridge.close_session.return_value = True
        bridge.open_project_session.return_value = ("s", True)
        bridge.inspect_full_project.return_value = info
        bridge.validate_eprj3_sources.return_value = [{"file":"x.esch2","ok":True,"errors":0}]
        bridge.execute_replacements_and_sync.return_value = {"applied":[dict(row, supplierPart="C3")], "drc":drc}
        bridge.refresh_planned_library_devices.return_value = {"C2":{"name":"res","libraryUuid":"lib","otherProperty":{"Value":"10k","Power":"0.1W","Voltage Rating":"50V","Supplier Footprint":"0603","JLCPCB Part Class":"Basic Part"}}}
        router.analyze_topology.return_value = ({}, {})
        agent = EcoRefactorAgent(bridge=bridge, router=router)
        action = SimpleNamespace(designator="R1", schematic_name="S", page_name="P1", primitive_id="1",
                      new_library_uuid="lib", new_device_name="res", new_supplier_part="C2", role="general_passive", new_value="10k", new_part_class="Basic Part",
                      pin_nets={"1":"GND"}, align_pcb_pads=False, review_required=False)
        with patch.object(agent, "_plan_passive_basic_replacements", side_effect=lambda **kw: kw["planned"].append(action)), \
             patch("jlc_eco_refactor.refactor_agent.load_eprj3_project", return_value=model), \
             patch("jlc_eco_refactor.refactor_agent.expected_validation_files", return_value=["x.esch2"]), \
             patch("jlc_eco_refactor.refactor_agent.ProjectSnapshot") as snapshot:
            report = agent.run(board,rail_limits={"VIN":3.3})
        self.assertTrue(report.rolled_back)
        self.assertFalse(report.verified_actions)
        self.assertIn("目标料号不符", report.failure_diagnostic["message"])
        snapshot.return_value.rollback.assert_called_once()

    def test_changed_pin_nets_fail_with_matching_bom(self):
        a = SimpleNamespace(schematic_name="S", page_name="P", designator="R1", new_supplier_part="C2",
                            new_part_class="Basic Part", pin_nets={"1":"GND"})
        row = {"schematicName":"S","pageName":"P","designator":"R1"}
        def info(part, net):
            return {"components":[dict(row, properties={"Supplier Part":part,"JLCPCB Part Class":"Basic Part"})],
                    "nets":{net:["R1.1"]}}
        with self.assertRaisesRegex(ValueError, "网络"):
            reconcile([a], [dict(row, supplierPart="C2")], info("C1","GND"), info("C2","VCC"))

    def test_scope_is_enforced_before_write(self):
        model = Eprj3ProjectModel(project_dir=Path("scope"), manifest_path=Path("scope/f.eprj3"),
                                  project_name="scope", manifest={}, components=[
                                      ComponentNode("p", "R12", "S", "P")])
        bridge = Mock()
        bridge.validate_eprj3_sources.return_value = []
        bridge.close_session.return_value = True
        bridge.open_project_session.return_value = ("s", True)
        bridge.inspect_full_project.return_value = {"projectId":"p","components":[],"nets":{},
                                                   "drc":DrcSnapshot(0,0,[],0,[])}
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        plan = {"chip_swaps":[], "explanation_zh":"测试", "run_basic_costdown":True}
        def propose(**kw):
            kw["planned"].append(SimpleNamespace(designator="R2", schematic_name="S", page_name="P",
                                                 old_supplier_part="C1", old_part_class="Extended Part",
                                                 new_supplier_part="C2", new_part_class="Basic Part"))
        with patch("jlc_eco_refactor.refactor_agent.load_eprj3_project", return_value=model), \
             patch("jlc_eco_refactor.refactor_agent.ProjectSnapshot"), patch.object(agent, "_plan_ask", return_value=(plan, {}, {}, {})), \
             patch.object(agent, "_plan_passive_basic_replacements", side_effect=propose):
            report = agent.ask(model.project_dir, "只检查 R12")
            self.assertFalse(report.verified_actions)
            with self.assertRaisesRegex(ValueError, "范围"):
                agent.ask(model.project_dir, "只替换 R12")
        bridge.execute_replacements_and_sync.assert_not_called()

    def test_missing_external_limit_defers_cap(self):
        agent = EcoRefactorAgent(bridge=Mock(), router=Mock())
        agent._find_verified_basic_capacitor = Mock(return_value=({"otherProperty":{}}, None))
        risks, actions = [], []
        agent._plan_passive_basic_replacements(session_id="s", components=[
            ComponentNode("p","C1","S","P",value="100nF",footprint="0603",pin_nets={"1":"VIN_BUS","2":"GND"})],
            decision={"unverified_external_nets":{"VIN_BUS"}}, planned=actions, risks=risks,
            handled_designators=set())
        self.assertFalse(actions)
        self.assertEqual(risks[0].code, "SUPPLY_BOUND_MISSING")

    def test_explicit_condition_and_conflict(self):
        self.assertEqual(declared_rail_limits("VIN_BUS 输入 12 V ±5%", ["VIN_BUS"], {}), {"VIN_BUS":12.6})
        self.assertEqual(declared_rail_limits("VIN_BUS 上界未知", ["VIN_BUS"], {}), {})
        with self.assertRaises(ValueError):
            declared_rail_limits("VIN_BUS 输入 12 V ±5%", ["VIN_BUS"], {"VIN_BUS":5.0})

    def test_duplicate_or_extra_readback_cannot_commit(self):
        a = SimpleNamespace(schematic_name="S", page_name="P", designator="R1", new_supplier_part="C2")
        item = {"schematicName":"S","pageName":"P","designator":"R1","supplierPart":"C2"}
        for rows in ([], [item, item], [item, dict(item, designator="R2")]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "回读"):
                reconcile([a], rows, {}, {})
