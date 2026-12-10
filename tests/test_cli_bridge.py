"""单元测试：验证 JLCEDA JSON 网表解析与 DRC 错误分级统计."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jlc_eco_refactor.cli_bridge import (
    LcedaCliBridge,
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

    def test_build_subprocess_env_strips_electron_run_as_node(self) -> None:
        cleaned = LcedaCliBridge._build_subprocess_env({
            "ELECTRON_RUN_AS_NODE": "1",
            "electron_run_as_node": "true",
            "PATH": "C:\\Tools",
            "LCEDA_KEEP": "yes",
        })
        self.assertNotIn("ELECTRON_RUN_AS_NODE", cleaned)
        self.assertNotIn("electron_run_as_node", cleaned)
        self.assertEqual(cleaned["PATH"], "C:\\Tools")
        self.assertEqual(cleaned["LCEDA_KEEP"], "yes")

    def test_resolve_executable_prefers_cli_capable_install_over_legacy_path_entry(self) -> None:
        exe_name = "lceda-pro.exe" if os.name == "nt" else "lceda-pro"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_dir = root / "legacy"
            modern_dir = root / "modern"
            legacy_dir.mkdir()
            (modern_dir / "docs").mkdir(parents=True)
            legacy_exe = legacy_dir / exe_name
            modern_exe = modern_dir / exe_name
            legacy_exe.write_text("legacy", encoding="utf-8")
            modern_exe.write_text("modern", encoding="utf-8")
            if os.name != "nt":
                legacy_exe.chmod(0o755)
                modern_exe.chmod(0o755)
            (modern_dir / "docs" / "cli-for-ai.md").write_text("# CLI", encoding="utf-8")

            fake_env = {"PATH": os.pathsep.join([str(legacy_dir), str(modern_dir)])}
            if os.name == "nt":
                fake_env["PATHEXT"] = ".EXE;.CMD;.BAT"
            with patch.dict(os.environ, fake_env, clear=True):
                resolved = LcedaCliBridge._resolve_executable(None)
                self.assertEqual(Path(resolved).resolve(), modern_exe.resolve())

            with patch.dict(os.environ, {**fake_env, "LCEDA_PRO_BIN": str(legacy_exe)}, clear=True):
                explicit_env = LcedaCliBridge._resolve_executable(None)
                self.assertEqual(Path(explicit_env).resolve(), legacy_exe.resolve())


if __name__ == "__main__":
    unittest.main()
