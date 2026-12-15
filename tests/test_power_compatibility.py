import unittest
from types import SimpleNamespace

from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.power_compatibility import BLOCK, PASS, REVIEW, evaluate


class PowerTests(unittest.TestCase):
    def setUp(self):
        def part(ref, value, *nets):
            return ComponentNode(ref, ref, "S", "P", value=value, tolerance="±1%",
                                 pin_nets={str(i): n for i, n in enumerate(nets, 1)})
        self.chip = part("U1", "", "BST", "GND", "FB", "EN", "VIN", "SW")
        self.chip.supplier_part = "C49375221"
        self.chip.footprint = "SOT23-6"
        self.parts = [self.chip, part("R1", "31.6kΩ", "FB", "OUT"), part("R2", "10kΩ", "FB", "GND"),
                      part("L1", "4.7µH", "OUT", "SW"), part("C13", "22pF", "OUT", "FB")]
        self.actions = [SimpleNamespace(designator=ref, new_supplier_part=sku)
                        for ref, sku in [("U1", "C89358"), ("R1", "C23231"), ("R2", "C22809")]]
        self.devices = {"C89358": {"otherProperty": {"Supplier Footprint": "SOT-23-6"}},
                        "C23231": {"otherProperty": {"Value": "68kΩ", "Tolerance": "±1%"}},
                        "C22809": {"otherProperty": {"Value": "15kΩ", "Tolerance": "±1%"}}}
        self.evidence = {n: {"confirmed_upper_v": v, "source": "declared_rail_limit"}
                         for n, v in [("OUT", 3.5), ("VIN", 12.6), ("EN", 3.5), ("FB", .83)]}
        self.evidence["VIN"]["nominal_hint_v"] = 12

    def report(self):
        return evaluate(self.parts, self.actions, self.devices, self.evidence,
                        dict(regulator="U1", target_vout_v=3.3, r_top_designator="R1", r_bot_designator="R2"))

    def test_windows_and_nominal(self):
        checks = self.report()["checks"]
        self.assertEqual(len(checks), 8)
        window = checks["worst_case_vout_window"]
        self.assertEqual(window["status"], PASS)
        self.assertAlmostEqual(window["new_window_v"][0], .588*(1+67.32/15.15))
        self.assertAlmostEqual(window["new_window_v"][1], .612*(1+68.68/14.85))
        self.assertAlmostEqual(window["old_window_v"][1], .823*(1+31.916/9.9))
        self.assertAlmostEqual(checks["nominal_vout_error"]["error_pct"], .606061, places=5)
        self.assertEqual(checks["loop_dynamic_stability"]["status"], REVIEW)

    def test_window_limit_text(self):
        def window():
            return self.report()["checks"]["worst_case_vout_window"]
        self.assertIn("OUT 上界 3.5 V", window()["conclusion"])
        del self.evidence["OUT"]
        for label, nets in [("OUT", {"1": "FB", "2": "OUT"}), ("输出轨", {"1": "FB"})]:
            with self.subTest(label=label):
                self.parts[1].pin_nets = nets
                row = window()
                self.assertEqual(row["status"], REVIEW)
                self.assertIsNone(row["upper_v"])
                self.assertIn(f"{label} 未声明上界", row["conclusion"])
                self.assertNotIn("None", row["conclusion"])

    def test_ripple(self):
        row = self.report()["checks"]["switching_freq_and_inductor_ripple"]
        self.assertEqual(row["status"], REVIEW)
        self.assertAlmostEqual(row["ratio"], 7/3)
        self.assertAlmostEqual(row["ripple_pp_a"][0], .364, places=3)
        self.assertAlmostEqual(row["ripple_pp_a"][1], .848, places=3)
        self.assertGreater(row["ripple_at_upper_a"][1], row["ripple_pp_a"][1])

    def test_library_name_fallback_and_conflict(self):
        coil = self.parts[3]
        coil.value = ""
        coil.raw_properties["LCSC Part Name"] = "4.7uH ±20%"
        key = "switching_freq_and_inductor_ripple"
        self.assertAlmostEqual(self.report()["checks"][key]["ratio"], 7/3)
        coil.value = "47uH"
        self.assertIsNone(self.report()["checks"][key]["ratio"])

    def test_retained_feedforward(self):
        row = self.report()["checks"]["feedforward_compensation_shift"]
        self.assertEqual(row["capacitors"], ["C13"])
        self.assertEqual([round(z/1000) for z in row["zero_hz"]], [229, 106])
        self.assertEqual(row["status"], REVIEW)

    def test_absent_or_wrong_nets(self):
        self.parts[3].pin_nets["1"] = "OTHER"
        self.parts.pop()
        checks = self.report()["checks"]
        self.assertIsNone(checks["switching_freq_and_inductor_ripple"]["ratio"])
        self.assertIsNone(checks["feedforward_compensation_shift"]["zero_hz"])

    def test_no_unknown_chip_defaults(self):
        self.chip.supplier_part = "C999"
        checks = self.report()["checks"]
        self.assertIsNone(checks["worst_case_vout_window"]["old_window_v"])
        self.assertEqual(checks["worst_case_vout_window"]["status"], REVIEW)
        self.assertIsNone(checks["switching_freq_and_inductor_ripple"]["ratio"])

    def test_missing_real_tolerance(self):
        del self.devices["C23231"]["otherProperty"]["Tolerance"]
        self.assertEqual(self.report()["checks"]["worst_case_vout_window"]["status"], REVIEW)

    def test_block_window_even_if_nominal_passes(self):
        self.evidence["OUT"]["confirmed_upper_v"] = 3.4
        report = self.report()
        self.assertEqual(report["checks"]["nominal_vout_error"]["status"], PASS)
        self.assertEqual(report["checks"]["worst_case_vout_window"]["status"], BLOCK)
        self.assertEqual(report["status"], BLOCK)

    def test_voltage_erratum_and_operating_limit(self):
        self.evidence["EN"]["confirmed_upper_v"] = 12
        key = "pin_voltage_limits"
        self.assertEqual(self.report()["checks"][key]["status"], PASS)
        for name, value in [("VIN", 16.1), ("EN", 18), ("FB", 6.1)]:
            with self.subTest(pin=name):
                rail = self.evidence[name]
                saved = rail["confirmed_upper_v"]
                rail["confirmed_upper_v"] = value
                self.assertEqual(self.report()["checks"][key]["status"], BLOCK)
                rail["confirmed_upper_v"] = saved
