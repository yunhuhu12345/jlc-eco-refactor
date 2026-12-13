import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.electrical_solver import parse_resistor_power_w, verify_resistor_stress
from jlc_eco_refactor.eprj3_parser import ComponentNode, ProjectSnapshot, native_manifest_migration
from jlc_eco_refactor.refactor_agent import (
    ChipSwapRequest, EcoRefactorAgent, dc_resistor_delta, feedback_resistor_deltas,
)


class ResistorStress(unittest.TestCase):
    def test_power_formats_and_invalid_inputs(self):
        for raw, power in (("1/16W", .0625), ("1/10W", .1), ("1/8W", .125), ("1/4W", .25),
                           ("62.5mW", .0625), ("100mW", .1), ("0.1W", .1), ("0.125W", .125), ("0.25W", .25)):
            with self.subTest(raw=raw):
                self.assertAlmostEqual(parse_resistor_power_w(raw), power)
        for raw in ("1/0W", "75V", "0W", "-"):
            self.assertIsNone(parse_resistor_power_w(raw))

    def test_overstress_and_missing_ratings(self):
        props = {"Power(Watts)": "100mW", "Voltage-Supply(Max)": "75V"}
        self.assertEqual(verify_resistor_stress(100, 24, props).code, "RESISTOR_POWER_EXCEEDED")
        self.assertEqual(verify_resistor_stress(1e6, 80, props).code, "RESISTOR_VOLTAGE_EXCEEDED")
        self.assertEqual(verify_resistor_stress(1000, 5, {"Power": "100mW", "Overload Voltage": "200V"}).code,
                         "RESISTOR_RATING_UNVERIFIED")
        self.assertTrue(verify_resistor_stress(1000, 5, props).passed)

    def test_jumpers_and_unknown_signals(self):
        self.assertIn("跳线", verify_resistor_stress(0, 100, {}).reason)
        self.assertFalse(verify_resistor_stress(0.005, None, {}).passed)
        self.assertIn("未证实", verify_resistor_stress(47, None, {}).reason)
        self.assertIsNone(dc_resistor_delta({"1": "VIN", "2": "GPIO"},
                                           {"VIN": {"confirmed_upper_v": 100}}))

    def test_proven_intervals_never_subtract_two_upper_limits(self):
        evidence = {"A": {"confirmed_upper_v": 12.6}, "B": {"confirmed_upper_v": 5.25},
                    "GND": {"confirmed_upper_v": 0.0}}
        self.assertIsNone(dc_resistor_delta({"1":"A", "2":"B"}, evidence))
        self.assertEqual(dc_resistor_delta({"1":"A", "2":"GND"}, evidence), 12.6)
        evidence["A"]["confirmed_lower_v"] = 11.4
        evidence["B"]["confirmed_lower_v"] = 4.75
        self.assertAlmostEqual(dc_resistor_delta({"1":"A", "2":"B"}, evidence), 7.85)

    def test_existing_feedback_arms_use_physical_fb(self):
        chip = ComponentNode("u", "U3", "S", "P", supplier_part="C141836", pin_nets={"4":"VIN", "5":"FB"})
        top = ComponentNode("a", "R1", "S", "P", footprint="0603", value="499kΩ", pin_nets={"1":"VOUT", "2":"FB"})
        bottom = ComponentNode("b", "R2", "S", "P", footprint="0603", value="499kΩ", pin_nets={"1":"FB", "2":"GND"})
        plan = {"feedback_dividers":[{"regulator_designator":"U3", "r_top_designator":"R1",
                                      "r_bot_designator":"R2", "fb_net":"FB", "vout_net":"VOUT"}]}
        self.assertEqual(feedback_resistor_deltas([chip, top, bottom], plan), {"R1": .6, "R2": .6})
        chip.pin_nets["5"] = "VIN"
        self.assertEqual(feedback_resistor_deltas([chip, top, bottom], plan), {})

    def test_cross_vref_uses_real_per_arm_difference(self):
        bridge = Mock()
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        source = ComponentNode("u", "U1", "S", "P", pin_nets={"5":"VIN", "3":"FB", "6":"OUT"}, pin_names={"3":"FB","6":"OUT"})
        top = ComponentNode("a", "R1", "S", "P", footprint="0603", value="31.6kΩ", pin_nets={"1":"OUT", "2":"FB"})
        bottom = ComponentNode("b", "R2", "S", "P", footprint="0603", value="10kΩ", pin_nets={"1":"FB","2":"GND"})
        def choose(**kwargs):
            return {"name":"r","libraryUuid":"sys", "otherProperty":{
                "Value": kwargs["target_value_label"], "Power(Watts)":"100mW", "Voltage-Supply(Max)":"75V",
                "Supplier Part":"C1"}}, None
        agent._find_verified_basic_resistor = Mock(side_effect=choose)
        decision = {"rail_voltages":{"VIN":24}, "feedback_dividers":[{
            "regulator_designator":"U1","r_top_designator":"R1","r_bot_designator":"R2","fb_net":"FB","vout_net":"OUT"}]}
        planned, _ = agent._plan_feedback_swap("s", source, ChipSwapRequest("U1","C89358",target_vout_v=3.3),
                                               {"R1":top,"R2":bottom}, decision, .6, [], set(),
                                               target_pins={"3":"FB"})
        self.assertIn("ΔV=2.72 V", planned[0].reason)
        self.assertIn("ΔV=0.6 V", planned[1].reason)
        self.assertEqual(agent._find_verified_basic_resistor.call_args.kwargs["delta_v"], .6)

    def test_fixed_and_led_topologies_never_enter_feedback_swap(self):
        for part in ("C58756", "C404027"):
            bridge = Mock()
            agent = EcoRefactorAgent(bridge=bridge, router=Mock())
            risks=[]
            agent._plan_chip_swap(session_id="s", components=[ComponentNode("p","U1","S","P",supplier_part=part)],
                                  decision={}, req=ChipSwapRequest("U1","C89358"), planned=[], risks=risks,
                                  divider_logs=[], handled_designators=set())
            self.assertEqual(risks[0].code,"CHIP_TOPOLOGY_UNSUPPORTED")
            bridge.get_devices_by_lcsc_ids.assert_not_called()


class FormatCoverage(unittest.TestCase):
    def test_spaces_panel_and_ecfg_get_native_format_checks(self):
        root = Path(".jlc_backups/unit_test_tmp").resolve()
        root.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=root) as d:
            directory = Path(d)
            for name in ("board.eprj3", "a panel.epan2", "USB Display.epcb2", "USB Display.ecfg", "a page.esch2"):
                (directory/name).write_text("{}", encoding="utf8")
            bridge = LcedaCliBridge.__new__(LcedaCliBridge)
            bridge.run_cli_json = Mock(return_value={"value":{"ok":True}})
            files = {r["file"] for r in bridge.validate_eprj3_sources(directory)}
            self.assertEqual(files, {"a panel.epan2","USB Display.epcb2","USB Display.ecfg","a page.esch2"})

    def test_only_the_equivalent_native_manifest_conversion_preserves_approval_digest(self):
        root = Path(".jlc_backups/unit_test_tmp").resolve()
        root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root) as d:
            manifest = Path(d) / "board.eprj3"
            dochead = '{"type":"DOCHEAD"}||{"docType":"CONFIG","uuid":"CONFIG"}|'
            setting = '{"type":"UNIVERSAL","id":"UNIVERSAL"}||{"allowLibRename":true}|'
            meta = '{"type":"META","id":"META"}||{"defaultSheet":"board-page"}|'
            before = {"default_sheet": "", "config": "\n".join([dochead, setting, meta]), "name":"board"}
            original = json.dumps(before).encode()
            manifest.write_bytes(original)
            snapshot = ProjectSnapshot(d)
            expected = snapshot.compute_tree_digest()
            after = {"default_sheet": "board-page", "name":"board", "config": {
                "defaultSheet": "board-page", "settings": {
                    "UNIVERSAL": {"dataType":"UNIVERSAL", "data": {"allowLibRename": True}},
                },
            }}
            migrated = json.dumps(after).encode()
            self.assertTrue(native_manifest_migration(original, migrated))
            manifest.write_bytes(migrated)
            self.assertEqual(snapshot.compute_tree_digest(legacy_manifest=original), expected)
            self.assertNotEqual(snapshot.compute_tree_digest(), expected)
            (Path(d)/"unrelated").touch()
            self.assertNotEqual(snapshot.compute_tree_digest(legacy_manifest=original), expected)
            after["config"]["settings"]["UNIVERSAL"]["data"]["allowLibRename"] = False
            self.assertFalse(native_manifest_migration(original, json.dumps(after).encode()))
