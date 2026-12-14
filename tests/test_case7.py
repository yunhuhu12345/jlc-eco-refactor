"""Case 7 saved topology, cross-Vref planning and Gerber geometry."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jlc_eco_refactor.eprj3_parser import load_eprj3_project, saved_pad_nets
from jlc_eco_refactor.refactor_agent import (
    ChipSwapRequest, EcoRefactorAgent, GateRegression, execution_scope, qualify_rail_limits, reconcile,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_case7_gerber import Shape, audit_layout, shape_gap  # noqa: E402


class Case7Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_eprj3_project(ROOT / "examples" / "case7_routed_dcdc_chip_swap")
        cls.refs = {c.designator: c for c in cls.model.components}
        for (_, _, ref, pin), nets in saved_pad_nets(cls.model.pcb_files, cls.refs).items():
            net, = nets
            cls.refs[ref].pin_nets[pin] = net
            cls.model.nets.setdefault(net, []).append(f"{ref}.{pin}")
        for ref, sku in {"U1": "C49375221", "R1": "C25967", "R2": "C25804"}.items():
            cls.refs[ref].supplier_part = sku
        cls.refs["R1"].value, cls.refs["R2"].value = "31.6k", "10k"
        cls.refs["U1"].footprint = "SOT-23-6"
        for ref in ("R1", "R2"):
            cls.refs[ref].footprint = "0603"

    def test_persisted_pad_connectivity_includes_entire_power_path(self):
        refs = self.refs
        self.assertEqual(len(refs), 17)
        self.assertEqual(sum(len(ref.pin_nets) for ref in refs.values()), 40)
        self.assertEqual(refs["U1"].pin_nets, {
            "1": "SW_BST", "2": "GND", "3": "DCDC_FB", "4": "EN_3V3", "5": "VIN_12V", "6": "DCDC_SW",
        })
        self.assertEqual(refs["L1"].pin_nets, {"1": "DCDC_SW", "2": "VOUT_3V3"})
        self.assertEqual(refs["C4"].pin_nets, {"1": "SW_BST", "2": "DCDC_SW"})
        self.assertEqual(refs["J2"].pin_nets, {"1": "VOUT_3V3", "2": "GND", "3": "DCDC_FB", "4": "EN_3V3"})
        for ref, first, second in (
            ("R1", "VOUT_3V3", "DCDC_FB"), ("R2", "DCDC_FB", "GND"),
            ("R3", "VIN_12V", "EN_3V3"), ("R4", "EN_3V3", "GND"),
        ):
            self.assertEqual(refs[ref].pin_nets, {"1": first, "2": second})

    def test_boardwide_eco_with_high_impedance_measurement_constraint(self):
        digest = {"components": [{"designator": ref} for ref in self.refs]}
        self.assertEqual(
            execution_scope("把 U1 平替为 C89358，同时全板基础库降本。J2 的 EN 仅接高阻测量。", digest),
            ("full_board", set()),
        )
        self.assertEqual(
            execution_scope("全板降本，只替换 C1。J2 仅接高阻测量。", digest),
            ("target_designators", {"C1"}),
        )

    def test_wrong_reopened_sku_is_reported_with_physical_designator(self):
        sheet = dict(schematicName="Schematic1", pageName="P1", designator="U1")
        action = SimpleNamespace(schematic_name="Schematic1", page_name="P1", designator="U1",
                                 new_supplier_part="C89358")

        def board(sku):
            return {"components": [{**sheet, "properties": {
                "Supplier Part": sku, "JLCPCB Part Class": "Extended Part",
            }}]}

        with self.assertRaises(GateRegression) as failure:
            reconcile([action], [{**sheet, "supplierPart": "C89358"}], board("C49375221"), board("C88474"))
        self.assertEqual(failure.exception.diagnostic["failure_stage"], "after_reopen")
        self.assertEqual(failure.exception.diagnostic["differences"]["bom"], [{
            "schematic_name": "Schematic1", "page_name": "P1", "designator": "U1",
            "expected_lcsc": "C89358", "readback_lcsc": "C88474",
        }])

    def test_real_divider_and_supply_gate_for_mapped_chip(self):
        bridge = Mock()
        bridge.get_devices_by_lcsc_ids.return_value = [{
            "name": "MT2492", "libraryUuid": "system",
            "otherProperty": {"Supplier Part": "C89358", "Supplier Footprint": "SOT-23-6"},
        }]
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        agent._find_verified_basic_resistor = Mock(side_effect=lambda **kw: ({
            "name": "resistor", "libraryUuid": "system", "otherProperty": {
                "Value": kw["target_value_label"], "JLCPCB Part Class": "Basic Part",
                "Power(Watts)": "100mW", "Voltage-Supply(Max)": "75V",
                "Supplier Part": {"68k": "C23231", "15k": "C22809"}[kw["target_value_label"]],
            },
        }, None))
        for declared in ({}, {"VIN_12V": 12.6, "EN_3V3": 3.5}):
            with self.subTest(declared=declared):
                decision = {"rail_voltages": {"VIN_12V": 12},
                            "feedback_dividers": [{
                                "regulator_designator": "U1", "fb_net": "DCDC_FB",
                                "vout_net": "VOUT_3V3", "r_top_designator": "R1", "r_bot_designator": "R2",
                            }]}
                qualify_rail_limits(self.model, decision, "", declared)
                actions, risks, logs = [], [], []
                agent._plan_chip_swap(
                    session_id="case7", components=list(self.refs.values()), decision=decision,
                    req=ChipSwapRequest("U1", "C89358", new_vref_v=0.8, target_vout_v=3.3),
                    planned=actions, risks=risks, divider_logs=logs, handled_designators=set(),
                )
                if not declared:
                    self.assertEqual(actions, [])
                    self.assertEqual([risk.code for risk in risks], ["PIN_LIMIT_MISSING"])
                else:
                    self.assertEqual(risks, [])
                    self.assertEqual([a.new_supplier_part for a in actions], ["C89358", "C23231", "C22809"])
                    self.assertEqual([a.align_pcb_pads for a in actions], [True, False, False])
                    self.assertEqual(logs[0]["new_vref_v"], 0.6)
                    self.assertAlmostEqual(logs[0]["actual_vout_v"], 3.32)


class GerberGeometryTests(unittest.TestCase):
    def test_stroke_to_opening_distance_includes_both_radii(self):
        stroke = Shape(((0, 0), (1, 0)), 0.075)
        opening = Shape(((0.5, 0.5),), 0.25)
        self.assertAlmostEqual(shape_gap(stroke, opening), 0.175)
        overlap = Shape(((0.5, 0.25),), 0.25)
        self.assertAlmostEqual(shape_gap(stroke, overlap), -0.075)

    def test_route_geometry_checks_junctions_and_native_pour_islands(self):
        geometry = {
            "tracks": [["VIN_12V", 1, 24, 0, 0, 4, 0], ["VIN_12V", 1, 24, 4, 0, 5, 1]],
            "vias": [], "parts": {},
            "pours": [{"layer": layer, "positiveRegions": 1, "islands": False} for layer in (1, 2)],
        }
        self.assertEqual(audit_layout(geometry)["bends_45"], 1)
        geometry["tracks"][1][-2] = 4
        with self.assertRaisesRegex(ValueError, "unchamfered"):
            audit_layout(geometry)
        geometry["tracks"][1][-2] = 5
        geometry["pours"][0]["positiveRegions"] = 2
        with self.assertRaisesRegex(ValueError, "one connected GND"):
            audit_layout(geometry)


if __name__ == "__main__":
    unittest.main()
