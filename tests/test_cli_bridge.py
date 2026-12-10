"""单元测试：验证 JLCEDA JSON 网表解析与 DRC 错误分级统计."""

from __future__ import annotations

import json
import unittest

from jlc_eco_refactor.cli_bridge import (
    LcedaCliError,
    _merge_page_netlists,
    _summarize_drc,
    _verify_pcb_copper_layers,
    parse_jlceda_json_netlist,
)


class TestCliBridgeHelpers(unittest.TestCase):
    def test_parse_jlceda_netlist_dict_and_list_shapes(self) -> None:
        sample = {
            "components": [
                {
                    "designator": "U1",
                    "pins": {
                        "1": {"net": "GND"},
                        "2": {"net": "VOUT_3V3"},
                        "3": {"net": "VIN_24V"},
                    },
                },
                {
                    "props": {"Designator": "C1"},
                    "pins": [
                        {"number": "1", "net": "VIN_24V"},
                        {"number": "2", "net": "GND"},
                    ],
                },
            ]
        }
        nets = parse_jlceda_json_netlist(json.dumps(sample))
        self.assertEqual(nets["VIN_24V"], ["C1.1", "U1.3"])
        self.assertEqual(nets["GND"], ["C1.2", "U1.1"])
        self.assertEqual(nets["VOUT_3V3"], ["U1.2"])

    def test_merge_named_nets_from_all_sheets(self) -> None:
        power = "(\nSYS_3V3\nU2-2 AMS1117-3.3.VOUT Passive\n)\n(\nGND\nU2-1 AMS1117-3.3.GND Passive\n)\n"
        control = json.dumps({"components": [
            {"designator": "C5", "pins": {"1": "SYS_3V3", "2": "GND"}},
        ]})
        self.assertEqual(
            _merge_page_netlists([{"protel": power, "jlc": ""}, {"protel": "", "jlc": control},
                                  {"protel": power, "jlc": ""}]),
            {"SYS_3V3": ["C5.1", "U2.2"], "GND": ["C5.2", "U2.1"]},
        )

    def test_four_layer_copper_uses_native_ids_and_rejects_missing_inner_copper(self) -> None:
        layers = [{"id": i, "type": t} for i, t in
                  [(1, "SIGNAL"), (15, "PLANE"), (16, "PLANE"), (2, "SIGNAL")]]
        order = [1, 15, 16, 2]
        before = {"layers": layers, "pouredLayers": [15, 16], "stackOrder": order}
        _verify_pcb_copper_layers({
            "board": "PCB1", "before": before,
            "after": {**before, "layers": layers[::-1], "pouredLayers": [16, 15]},
        })
        for after in (
            {**before, "pouredLayers": [15]},
            {**before, "pouredLayers": [15, 16, 3]},
            {**before, "layers": layers[:2] + layers[3:]},
            {**before, "stackOrder": [1, 16, 15, 2]},
        ):
            with self.assertRaises(LcedaCliError):
                _verify_pcb_copper_layers({"board": "PCB1", "before": before, "after": after})

    def test_drc_error_vs_warning_filtering(self) -> None:
        snap = _summarize_drc(
            sch_items=[
                {"type": "warn", "code": "CHECKFLOATPIN"},
                {"type": "error", "code": "SHORT_CIRCUIT"},
            ],
            pcb_items=[{"rule": "Clearance"}],
            pcb_ratline_count=2,
        )
        self.assertEqual(snap.sch_error_count, 1)
        self.assertEqual(snap.sch_warn_count, 1)
        self.assertEqual(snap.pcb_violation_count, 1)
        self.assertEqual(snap.pcb_ratline_count, 2)


if __name__ == "__main__":
    unittest.main()
