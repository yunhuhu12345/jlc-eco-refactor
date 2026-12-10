from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.eprj3_parser import ComponentNode, Eprj3ProjectModel
from jlc_eco_refactor.electrical_solver import estimate_smt_fee_savings, parse_resistance_ohms, verify_candidate_safety
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, execution_scope, reconcile, _normalize_ic_package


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
               "properties":{"Supplier Part":"C1", "JLCPCB Part Class":"Extended Part"}}
        drc = DrcSnapshot(0, 0, [], 0, [])
        info = {"projectId":"p", "nets":{"GND":["R1.1"]}, "components":[row], "drc":drc}
        bridge, router = Mock(), Mock()
        bridge.open_project_session.return_value = ("s", True)
        bridge.inspect_full_project.return_value = info
        bridge.execute_replacements_and_sync.return_value = {"applied":[dict(row, supplierPart="C3")], "drc":drc}
        router.analyze_topology.return_value = ({}, {})
        agent = EcoRefactorAgent(bridge=bridge, router=router)
        action = SimpleNamespace(designator="R1", schematic_name="S", page_name="P1", primitive_id="1",
                      new_library_uuid="lib", new_device_name="res", new_supplier_part="C2",
                      pin_nets={"1":"GND"}, align_pcb_pads=False)
        with patch.object(agent, "_plan_passive_basic_replacements", side_effect=lambda **kw: kw["planned"].append(action)), \
             patch("jlc_eco_refactor.refactor_agent.load_eprj3_project", return_value=model), \
             patch("jlc_eco_refactor.refactor_agent.ProjectSnapshot") as snapshot:
            report = agent.run(board)
        self.assertTrue(report.rolled_back)
        self.assertFalse(report.verified_actions)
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
