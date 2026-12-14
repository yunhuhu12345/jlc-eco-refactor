"""Case 8 native source, routing and manufacturing-audit regressions."""

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jlc_eco_refactor.eprj3_parser import load_eprj3_project
from jlc_eco_refactor.refactor_agent import _validate_ask_scope

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_case6 import read_case6_copper  # noqa: E402
from build_case8_rs485 import NAME  # noqa: E402
from check_case7_gerber import aperture_shape  # noqa: E402
from check_case8_rs485 import (  # noqa: E402
    audit_reference_corridor, count_short_reversals, differential_audit, routing_audit,
)


class Case8SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = ROOT / "examples" / NAME
        cls.model = load_eprj3_project(directory)
        cls.pcb = read_case6_copper(directory)

    def test_cross_sheet_power_domains_and_real_pinout(self):
        refs = {c.designator: c for c in self.model.components}
        self.assertEqual(len(refs), 30)
        self.assertEqual({c.page_name for c in refs.values()}, {"Power", "Interface_ADC"})
        self.assertEqual((refs["U1"].page_name, refs["U3"].page_name), ("Power", "Interface_ADC"))
        pads = self.pcb["pad_nets"]
        self.assertEqual(pads["U1.5"], "VIN_12V")
        self.assertEqual(pads["U1.4"], pads["R3.2"])
        self.assertEqual(pads["R3.1"], "VIN_12V")
        self.assertEqual(pads["R4.2"], "GND")
        self.assertEqual({pads[p] for p in ("L1.2", "U2.1", "U3.8", "C5.1", "J3.5")}, {"SYS_3V3"})
        self.assertEqual({pads[p] for p in ("U2.5", "C12.1", "J3.6")}, {"AUX_1V8"})
        self.assertEqual({pads[p] for p in ("U3.6", "J2.1", "R5.1")}, {"RS485_A"})
        self.assertEqual({pads[p] for p in ("U3.7", "J2.2", "R5.2")}, {"RS485_B"})
        self.assertEqual({pads[p] for p in ("U3.2", "U3.3", "R10.1", "J3.2")}, {"DE_RE"})
        self.assertEqual({pads[p] for p in ("C3.1", "C14.1", "R8.2", "R9.1", "J3.7")}, {"ADC_OUT"})

    def test_saved_trace_and_plane_rules(self):
        report = routing_audit(self.pcb)
        for key in ("right_angles", "acute_angles", "other_angles", "short_reversals"):
            self.assertEqual(report[key], 0, key)
        self.assertGreater(report["standard_45"], 0)
        self.assertEqual({r[1] for r in self.pcb["traces"]}, {1, 2, 16})
        self.assertEqual(
            {(p["layerId"], p["netName"], p["keepIsland"]) for p in self.pcb["planes"]},
            {(15, "GND", False), (16, "SYS_3V3", False)},
        )

    def test_interface_chip_drop_in_requires_explicit_designator_authorization(self):
        plan = {
            "rail_voltages": {"SYS_3V3": 3.5}, "component_roles": {}, "feedback_dividers": [],
            "run_basic_costdown": True, "explanation_zh": "测试未获授权的接口芯片平替",
            "chip_swaps": [{"designator": "U3", "target_lcsc_id": "C89358", "target_vout_v": 3.3}],
        }
        with self.assertRaisesRegex(ValueError, "超出用户明确提及的位号"):
            _validate_ask_scope(plan, {"U1", "U2", "U3"}, {"U1"}, {"C89358"})


class Case8GeometryTests(unittest.TestCase):
    def test_turn_metrics_and_short_offset_reversal(self):
        source = {"vias": [], "traces": [
            ("A", 1, 10, (0, 0), (30, 0)),
            ("A", 1, 10, (30, 0), (30, 30)),
            ("A", 1, 10, (30, 30), (15, 15)),
        ]}
        result = routing_audit(source)
        self.assertEqual(result["right_angles"], 1)
        self.assertEqual(result["acute_angles"], 1)
        self.assertEqual(count_short_reversals([(0, 0), (35, 0), (52, 17), (75, 17), (92, 0)]), 1)
        self.assertEqual(count_short_reversals([(0, 0), (35, 0), (52, 17), (75, 17)]), 0)

    def test_mirrored_pair_requires_symmetric_pad_fanout(self):
        a = [(0, 25), (50, 25), (75, 0), (120, 0)]
        b = [(0, 75), (50, 75), (75, 100), (120, 100)]
        board = {"traces": [(net, 1, 8, p, q) for net, path in (("RS485_A", a), ("RS485_B", b))
                            for p, q in zip(path, path[1:])]}
        geometry = {"parts": {
            "U3": {"pads": {"6": {"at": a[0]}, "7": {"at": b[0]}}},
            "J2": {"pads": {"1": {"at": a[-1]}, "2": {"at": b[-1]}}},
        }}
        report = differential_audit(board, geometry)
        self.assertAlmostEqual(report["lengths_mil"][0], 95 + 25 * math.sqrt(2))
        self.assertEqual(report["mismatch_mil"], 0.0)
        def region(left):
            return "\n".join(("%FSLAX45Y45*%", "%MOMM*%", "G36*", f"X{left}Y-50000D02*", "G01X400000Y-50000D01*",
                              "X400000Y300000D01*", f"X{left}Y300000D01*",
                              f"X{left}Y-50000D01*", "G37*"))

        self.assertGreater(audit_reference_corridor(region(-50000), report)["samples_in_ground"], 0)
        with self.assertRaisesRegex(ValueError, "Missing Inner1 GND"):
            audit_reference_corridor(region(40000), report)
        board["traces"][-1] = ("RS485_B", 2, 8, b[-2], b[-1])
        with self.assertRaisesRegex(ValueError, "direct routed backbone"):
            differential_audit(board, geometry)

    def test_gerber_obround_dimensions_preserve_rounded_ends(self):
        shape = aperture_shape((2, 4), "O", [1.95, 0.56])
        self.assertAlmostEqual(shape.radius, 0.28)
        x0, y0, x1, y1 = shape.bounds()
        self.assertAlmostEqual(x1 - x0, 1.95)
        self.assertAlmostEqual(y1 - y0, 0.56)


if __name__ == "__main__":
    unittest.main()
