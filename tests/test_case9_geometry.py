"""Offline Case 9 PCB geometry and reference-plane regressions."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_case7_gerber import read_layer, read_mask_openings  # noqa: E402
from check_case9_stm32_node import audit_reference_corridor, differential_audit, routing_audit  # noqa: E402


def trace(a, b, *, net="GND", width=8, layer=1):
    return (net, layer, width, a, b)


def board(*traces, vias=()):
    return {"traces": traces, "vias": vias}


def part(net, point):
    return {"at": (*point, 0, 1), "pads": {"1": {"at": point, "net": net}}}


class RouteTests(unittest.TestCase):
    def test_unsegmented_t_junction_and_pad_escape_are_not_ordinary_bends(self):
        source = board(trace((0, 0), (100, 0)), trace((40, 0), (40, 60)), trace((40, 60), (60, 60)))
        geometry = {"parts": {"C1": part("GND", (40, 60))}}
        result = routing_audit(source, geometry)
        self.assertEqual(result["branch_junctions"], 1)
        self.assertEqual(result["pad_or_via_junctions"], 1)
        self.assertEqual(result["right_angles"], 0)
        self.assertEqual(result["acute_junction_pairs"], 0)
        result = routing_audit(source, {"parts": {}})
        self.assertEqual(result["right_angles"], 1)

    def test_acute_junctions_are_detected_separately_from_ordinary_bends(self):
        source = board(trace((0, 0), (100, 0)), trace((40, 0), (90, 50)))
        result = routing_audit(source, {"parts": {}})
        self.assertEqual(result["branch_junctions"], 1)
        self.assertEqual(result["acute_junction_pairs"], 1)
        self.assertEqual(result["acute_angles"], 0)

    def test_short_jitter_and_45_degree_bends(self):
        a = ((0, 0), (30, 0), (40, 10), (60, 10), (75, -5), (90, -5))
        source = board(*(trace(p, q) for p, q in zip(a, a[1:])))
        result = routing_audit(source, {"parts": {}})
        self.assertEqual(result["short_reversals"], 1)
        self.assertEqual(result["standard_45"], 4)

    def test_track_neckdown_and_cross_net_copper_gap(self):
        source = board(trace((0, 0), (100, 0)), trace((0, 12), (100, 12), net="POWER"))
        with self.assertRaisesRegex(ValueError, "neck-down"):
            routing_audit(source, {"parts": {}}, power_widths_mil={"POWER": 20})
        with self.assertRaisesRegex(ValueError, "copper gap 4 mil"):
            routing_audit(source, {"parts": {}})
        self.assertEqual(routing_audit(source, {"parts": {}}, min_track_clearance_mil=4)["trace_count"], 2)


class PairTests(unittest.TestCase):
    def setUp(self):
        a, b = ((20, 10), (20, 110)), ((34, 10), (34, 112))
        self.board = board(trace(*a, net="D+"), trace(*b, net="D-"))
        self.geometry = {"parts": {
            "U4": part("D+", a[0]), "J2": part("D+", a[1]),
            "X4": part("D-", b[0]), "Y2": part("D-", b[1]),
        }}
        self.settings = {"nets": ["D+", "D-"], "source_pads": [["U4", 1], ["X4", 1]],
                         "target_pads": [["J2", 1], ["Y2", 1]], "max_skew_mil": 4, "min_gap_mil": 6}

    def test_rotated_backbones_measure_skew_and_clearance(self):
        pair = differential_audit(self.board, self.geometry, "USB", self.settings)
        self.assertEqual(pair["lengths_mil"], [100, 102])
        self.assertEqual(pair["mismatch_mil"], 2)
        self.assertEqual(pair["min_edge_gap_mil"], 6)
        self.assertEqual(pair["parallel_center_spacing_mil"], [14, 14])
        with self.assertRaisesRegex(ValueError, "skew"):
            differential_audit(self.board, self.geometry, "USB", {**self.settings, "max_skew_mil": 1})

    def test_reference_is_checked_along_all_legs_without_x_axis_assumptions(self):
        def gerber(right):
            return "\n".join(("%FSLAX45Y45*%", "%MOMM*%", "G36*", "X0Y0D02*", f"G01X{right}Y0D01*",
                              f"X{right}Y400000D01*", "X0Y400000D01*", "X0Y0D01*", "G37*"))

        pair = differential_audit(self.board, self.geometry, "USB", self.settings)
        result = audit_reference_corridor(gerber(130000), "USB", pair)
        self.assertEqual(result["samples_per_leg"], [150, 153])
        with self.assertRaisesRegex(ValueError, "missing G1 reference"):
            audit_reference_corridor(gerber(90000), "USB", pair)

    def test_pcb_pad_identification_and_layer_are_required(self):
        with self.assertRaisesRegex(ValueError, "physical pin net"):
            mismatch = {**self.settings, "target_pads": list(reversed(self.settings["target_pads"]))}
            differential_audit(self.board, self.geometry, "USB", mismatch)
        with self.assertRaisesRegex(ValueError, "No Top routing"):
            top, bottom = self.board["traces"]
            differential_audit(board(top, (bottom[0], 2, *bottom[2:])), self.geometry, "USB", self.settings)


class GerberGeometryTests(unittest.TestCase):
    def test_mask_regions_are_audited_individually_alongside_flashes(self):
        source = "\n".join(("%FSLAX45Y45*%", "%MOMM*%", "%ADD10C,0.4*%",
                            "G54D10*", "X100000Y100000D03*", "G36*", "G01X0Y0D02*",
                            "X40000Y0D01*", "X40000Y20000D01*", "X0Y0D01*", "G37*"))
        marks = read_mask_openings(source)
        self.assertEqual(len(marks), 2)
        self.assertEqual(marks[1].bounds(), (0, 0, 0.4, 0.2))
        with self.assertRaisesRegex(ValueError, "polarity"):
            read_mask_openings(source + "\n%LPC*%")
        with self.assertRaisesRegex(ValueError, "Unbalanced"):
            read_mask_openings(source.replace("G37*", ""))

    def test_native_fixed_polygon_aperture_is_measured(self):
        source = "\n".join(("%FSLAX45Y45*%", "%MOMM*%",
                            "%AMPolygonMacro1*4,1,4,-0.3,-0.65,0.3,-0.65,0.3,0.65,-0.3,0.65,-0.3,-0.65,0*%",
                            "%ADD21PolygonMacro1*%", "G54D21*", "X100000Y200000D03*"))
        pads, _, _ = read_layer(source)
        self.assertEqual(pads[0].bounds(), (0.7, 1.35, 1.3, 2.65))
        with self.assertRaisesRegex(ValueError, "Unsupported fixed Gerber polygon"):
            read_layer(source.replace("-0.3,-0.65,0*%", "-0.3,-0.65,90*%"))


if __name__ == "__main__":
    unittest.main()
