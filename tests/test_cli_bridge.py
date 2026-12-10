"""单元测试：验证 JLCEDA JSON 网表解析与 DRC 错误分级统计."""

from __future__ import annotations

import json
import unittest

from jlc_eco_refactor.cli_bridge import _summarize_drc, parse_jlceda_json_netlist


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
