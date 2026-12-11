from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from jlc_eco_refactor.cli_bridge import DrcSnapshot, _summarize_drc
from jlc_eco_refactor.eprj3_parser import ComponentNode, Eprj3ProjectModel
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, check_drc_regression, passive_kind


class SixLayerRegressionTests(unittest.TestCase):
    def test_special_reference_is_not_a_passive(self):
        self.assertIsNone(passive_kind("CARD1"))
        self.assertIsNone(passive_kind("RF1"))
        self.assertEqual(passive_kind("R12"), "resistor")
        self.assertEqual(passive_kind("C20"), "capacitor")

    def test_existing_pcb_violation_cannot_change_position_at_equal_count(self):
        error = {"board": "main", "ruleName": "otherClearance", "position": {"x": 1, "y": 2}}
        before = _summarize_drc([], [error], 0, {"main": 0, "auxiliary": 0})
        after = _summarize_drc([], [dict(error, position={"x": 2, "y": 1})], 0,
                               {"main": 0, "auxiliary": 0})
        with self.assertRaisesRegex(ValueError, "新的"):
            check_drc_regression(before, after)
        check_drc_regression(before, before)

    def test_per_board_ratlines_cannot_move_between_boards(self):
        before = DrcSnapshot(0, 0, [], 0, [], 1, {"main": 1, "aux": 0})
        after = DrcSnapshot(0, 0, [], 0, [], 1, {"main": 0, "aux": 1})
        with self.assertRaisesRegex(ValueError, "飞线增加"):
            check_drc_regression(before, after)

    def test_existing_erc_warning_cannot_move_to_another_page(self):
        warning = {"type": "warn", "rule": "GLOBALNETSHORTED", "pageName": "Power", "net": "VCC,VDD"}
        before = _summarize_drc([warning], [])
        after = _summarize_drc([dict(warning, pageName="LCD")], [])
        with self.assertRaisesRegex(ValueError, "新的"):
            check_drc_regression(before, after)

    def test_missing_live_symbol_geometry_is_not_a_write_candidate(self):
        project = Path("fixture")
        component = ComponentNode("p", "R1", "Sch", "Power", supplier_part="C1", value="10k")
        model = Eprj3ProjectModel(project, project/"x.eprj3", "fixture", {}, components=[component])
        bridge = Mock()
        bridge.open_project_session.return_value = ("session", True)
        bridge.validate_eprj3_sources.return_value = []
        bridge.inspect_full_project.return_value = {
            "projectId": "p", "nets": {"GND": ["R1.1"]}, "drc": DrcSnapshot(0, 0, [], 0, []),
            "components": [{"designator":"R1", "schematicName":"Sch", "pageName":"Power",
                            "primitiveId":"p", "properties":{}, "pinCoords":[]}],
        }
        router = Mock()
        router.analyze_topology.return_value = ({}, {})
        agent = EcoRefactorAgent(bridge, router)
        with patch("jlc_eco_refactor.refactor_agent.load_eprj3_project", return_value=model), \
             patch("jlc_eco_refactor.refactor_agent.ProjectSnapshot"):
            report = agent.run(project, dry_run=True)
        self.assertEqual([r.code for r in report.intercepted_risks], ["SOURCE_SYMBOL_UNVERIFIED"])
        self.assertFalse(report.planned_actions)
        bridge.search_basic_library_candidates.assert_not_called()
