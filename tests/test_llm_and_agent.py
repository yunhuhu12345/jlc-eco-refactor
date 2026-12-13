"""单元测试：验证多模型 JSON 提取容错（含 <think> 块剥离）、电压锚点交叉护栏与芯片平替参数解析."""

from __future__ import annotations

from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from jlc_eco_refactor.cli_bridge import DrcSnapshot

from jlc_eco_refactor.llm_router import (
    extract_json_object,
    infer_vendor_from_model_name,
    normalize_topology_decision,
)
from jlc_eco_refactor.eprj3_parser import ComponentNode, Eprj3ProjectModel
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, parse_chip_swap_arg


class TestLlmAndAgent(unittest.TestCase):
    def test_extract_json_with_reasoning_think_tags(self) -> None:
        raw = """<think>
让我先分析一下 VIN_24V 和 FB 分压网络...
</think>
```json
{
  "rail_voltages": {"VIN_24V": 24.0, "GND": 0.0},
  "component_roles": {"C1": {"role": "hv_input_filter", "max_voltage_v": 24.0, "reason": "input cap"}},
  "feedback_dividers": []
}
```"""
        parsed = extract_json_object(raw)
        self.assertEqual(parsed["rail_voltages"]["VIN_24V"], 24.0)

    def test_conservative_voltage_safety_guardrail(self) -> None:
        # 即使某个轻量模型误把 VIN_24V 低估成 5.0V，交叉护栏也会依据确定性网络锚点拉回 24.0V！
        digest = {
            "project": "guardrail_test",
            "nets": {"VIN_24V": ["C1.1"], "GND": ["C1.2"]},
            "components": [
                {"designator": "C1", "value": "100nF", "pins": {"1": "VIN_24V", "2": "GND"}}
            ],
        }
        weak_llm_out = {
            "rail_voltages": {"VIN_24V": 5.0, "GND": 0.0},
            "component_roles": {"C1": {"role": "decoupling", "max_voltage_v": 5.0, "reason": "guess"}},
            "feedback_dividers": [],
        }
        merged = normalize_topology_decision(weak_llm_out, digest)
        self.assertEqual(merged["rail_voltages"]["VIN_24V"], 24.0)
        self.assertEqual(merged["component_roles"]["C1"]["max_voltage_v"], 24.0)

    def test_mt2492_enable_voltage_blocks_chip_before_divider_planning(self) -> None:
        bridge = Mock()
        bridge.get_devices_by_lcsc_ids.return_value = [
            {
                "libraryUuid": "system",
                "name": "MT2492",
                "otherProperty": {"Supplier Part": "C89358", "Supplier Footprint": "SOT-23-6"},
            }
        ]
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        regulator = ComponentNode(
            "u1", "U1", "Schematic1", "P1",
            supplier_part="C49375221",
            footprint="SOT-23-6",
            pin_nets={"4": "ENABLE", "5": "VIN_12V"},
        )
        for enable_v, expected_code in ((18.0, "PIN_ABS_MAX_EXCEEDED"), (12.0, None), (3.3, None)):
            with self.subTest(enable_v=enable_v):
                planned, risks, dividers, handled = [], [], [], set()
                agent._plan_chip_swap(
                    session_id="test",
                    components=[regulator],
                    decision={"rail_evidence": {"ENABLE":{"confirmed_upper_v":enable_v}, "VIN_12V":{"confirmed_upper_v":12}}, "rail_voltages": {"ENABLE": enable_v, "VIN_12V": 12.0}},
                    req=parse_chip_swap_arg("U1:C89358:vref=0.6,vout=3.3"),
                    planned=planned, risks=risks, divider_logs=dividers, handled_designators=handled,
                )
                self.assertEqual(handled, {"U1"})
                if expected_code:
                    self.assertEqual(planned, [])
                    self.assertEqual(dividers, [])
                    risk, = risks
                    self.assertEqual((risk.designator, risk.code, risk.severity), ("U1", expected_code, "HIGH"))
                    for detail in ("EN", "4", "ENABLE", "18 V", "17 V"):
                        self.assertIn(detail, risk.message)
                else:
                    self.assertEqual([risk.code for risk in risks], ["DIVIDER_TOPOLOGY_UNVERIFIED"])
                    self.assertEqual(planned, [])
                    self.assertEqual(dividers, [])

    def test_known_reference_requires_both_replacement_resistors(self) -> None:
        bridge = Mock()
        bridge.get_devices_by_lcsc_ids.return_value = [{
            "libraryUuid": "system", "name": "MT2492",
            "otherProperty": {"Supplier Part": "C89358", "Supplier Footprint": "SOT-23-6"},
        }]
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        resistor_candidate = {
            "libraryUuid": "system", "name": "basic resistor",
            "otherProperty": {"Supplier Part": "C123", "JLCPCB Part Class": "Basic Part"},
        }
        parts = [
            ComponentNode("u1", "U1", "Sch", "P1", supplier_part="C49375221",
                          footprint="SOT-23-6", pin_nets={"3": "FB", "4": "ENABLE", "5": "VIN", "6":"SW"}),
            ComponentNode("l1", "L1", "Sch", "P1", pin_nets={"1":"SW","2":"OUT"}),
            ComponentNode("r1", "R1", "Sch", "P1", value="31.6k", footprint="0603", pin_nets={"1": "OUT", "2": "FB"}),
            ComponentNode("r2", "R2", "Sch", "P1", value="10k", footprint="0603", pin_nets={"1": "FB", "2": "GND"}),
        ]
        decision = {
            "rail_evidence": {"ENABLE":{"confirmed_upper_v":3.3}, "VIN":{"confirmed_upper_v":12}},
            "rail_voltages": {"ENABLE": 3.3, "VIN": 12.0, "GND": 0.0},
            "feedback_dividers": [{
                "regulator_designator": "U1", "fb_net": "FB", "vout_net": "OUT", "target_vout_v": 3.3,
                "r_top_designator": "R1", "r_bot_designator": "R2",
            }],
        }
        agent._find_verified_basic_resistor = Mock()
        for lower_candidate in (resistor_candidate, None):
            with self.subTest(both_available=lower_candidate is not None):
                agent._find_verified_basic_resistor.side_effect = [({**resistor_candidate, "otherProperty": {**resistor_candidate["otherProperty"], "Value": "45k"}}, None),
                    (None if lower_candidate is None else {**lower_candidate, "otherProperty": {**lower_candidate["otherProperty"], "Value": "10k"}}, None)]
                planned, risks, dividers = [], [], []
                agent._plan_chip_swap(
                    session_id="test", components=parts, decision=decision, req=parse_chip_swap_arg("U1:C89358:vref=0.8"),
                    planned=planned, risks=risks, divider_logs=dividers, handled_designators=set(),
                )
                if lower_candidate is None:
                    self.assertEqual([risk.code for risk in risks], ["DIVIDER_PART_UNAVAILABLE"])
                    self.assertEqual(planned, [])
                    self.assertEqual(dividers, [])
                else:
                    self.assertEqual(risks, [])
                    self.assertEqual([action.designator for action in planned], ["U1", "R1", "R2"])
                    self.assertAlmostEqual(dividers[0]["new_vref_v"], 0.6)

        bad = {**resistor_candidate, "otherProperty": {**resistor_candidate["otherProperty"], "Value":"10k"}}
        agent._find_verified_basic_resistor.side_effect = [(bad, None), (bad, None)]
        planned, risks, dividers = [], [], []
        agent._plan_chip_swap(session_id="test", components=parts, decision=decision,
                              req=parse_chip_swap_arg("U1:C89358:vref=0.8"), planned=planned, risks=risks,
                              divider_logs=dividers, handled_designators=set())
        self.assertFalse(planned)
        self.assertEqual(risks[0].code, "DIVIDER_OUTPUT_UNVERIFIED")

    def test_new_ratline_rolls_back_with_no_drc_violations(self) -> None:
        project_path = Path("routed_fixture")
        model = Eprj3ProjectModel(
            project_dir=project_path,
            manifest_path=project_path / "fixture.eprj3",
            project_name="fixture", manifest={},
            pcb_files=[project_path / "pcb/PCB1.epcb2"],
            components=[
                ComponentNode("r1", "R1", "Sch", "P1", supplier_part="C2073738",
                              part_class="Extended Part", footprint="0603", value="10kΩ", pin_nets={"1":"VIN", "2":"GND"}),
            ],
        )
        bridge = Mock()
        bridge.close_session.return_value = True
        bridge.open_project_session.return_value = ("headless", True)
        bridge.inspect_full_project.return_value = {
            "projectId": "fixture", "components": [], "nets": {"VIN":["R1.1"], "GND":["R1.2"]}, "drc": DrcSnapshot(0, 0, [], 0, []),
        }
        bridge.search_basic_library_candidates.return_value = [{
            "libraryUuid": "system", "name": "basic 10k",
            "otherProperty": {"Supplier Part": "C25804", "Value": "10kΩ", "Power":"0.1W", "Voltage Rating":"50V",
                              "Supplier Footprint": "0603", "JLCPCB Part Class": "Basic Part"},
        }]
        bridge.refresh_planned_library_devices.return_value = {"C25804":bridge.search_basic_library_candidates.return_value[0]}
        bridge.execute_replacements_and_sync.return_value = {"drc": DrcSnapshot(0, 0, [], 0, [], pcb_ratline_count=1)}
        bridge.validate_eprj3_sources.return_value = []
        router = Mock()
        router.analyze_topology.return_value = ({}, {})

        with (
            patch("jlc_eco_refactor.refactor_agent.load_eprj3_project", return_value=model),
            patch("jlc_eco_refactor.refactor_agent.ProjectSnapshot") as snapshot,
        ):
            report = EcoRefactorAgent(bridge=bridge, router=router).run(project_path,rail_limits={"VIN":3.3})

        bridge.execute_replacements_and_sync.assert_called_once()
        snapshot.return_value.rollback.assert_called_once()
        self.assertTrue(report.rolled_back)
        self.assertEqual(report.after_drc.pcb_violation_count, 0)
        self.assertEqual(report.after_drc.pcb_ratline_count, 1)
        risk, = report.intercepted_risks
        self.assertEqual(risk.code, "TRANSACTION_ROLLED_BACK")
        self.assertIn("飞线: 0->1", risk.message)

    def test_vendor_inference_and_swap_arg_parser(self) -> None:
        self.assertEqual(infer_vendor_from_model_name("grok-3-mini"), "xAI")
        self.assertEqual(infer_vendor_from_model_name("MiniMax-Text-01"), "MiniMax")
        self.assertEqual(infer_vendor_from_model_name("glm-4-flash"), "GLM")

        req = parse_chip_swap_arg("u1:c2837493:vref=0.6,vout=3.3")
        self.assertEqual(req.designator, "U1")
        self.assertEqual(req.target_lcsc_id, "C2837493")
        self.assertAlmostEqual(req.new_vref_v or 0.0, 0.6)
        self.assertAlmostEqual(req.target_vout_v or 0.0, 3.3)


if __name__ == "__main__":
    unittest.main()
