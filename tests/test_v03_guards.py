import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.electrical_solver import verify_candidate_safety


class V03Guards(unittest.TestCase):
    def test_windows_path_sources(self):
        reg = MagicMock()
        reg.QueryValueEx.side_effect = [("%LOCALAPPDATA%/tools;user", 2), ("machine", 1)]
        with patch.dict("sys.modules", winreg=reg), patch("os.name", "nt"), patch.dict(
            os.environ, {"LOCALAPPDATA": "D:/Apps"}
        ), patch("os.path.expandvars", side_effect=lambda v: v.replace("%LOCALAPPDATA%", "D:/Apps")):
            paths = list(LcedaCliBridge._windows_install_dirs())
        self.assertEqual(paths[:3], ["D:/Apps/tools", "user", "machine"])
        self.assertIn(r"D:\lceda-pro", paths)
        self.assertIn("Programs", paths[-1])

    def test_fallback_without_registry_access(self):
        reg = MagicMock()
        reg.OpenKey.side_effect = PermissionError()
        with patch.dict("sys.modules", winreg=reg), patch("os.name", "nt"), patch.dict(
            os.environ, {}, clear=True
        ):
            self.assertIn(r"C:\Program Files\lceda-pro", list(LcedaCliBridge._windows_install_dirs()))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / ("lceda-pro.exe" if os.name == "nt" else "lceda-pro")
            exe.touch()
            exe.chmod(0o755)
            (root / "docs").mkdir()
            (root / "docs" / "easyeda-cli.md").touch()
            with patch.dict(os.environ, {"PATH": "", "LCEDA_PRO_BIN": ""}), patch.object(
                LcedaCliBridge, "_windows_install_dirs", return_value=[tmp]
            ):
                self.assertEqual(Path(LcedaCliBridge._resolve_executable(None)), exe)

    def check_part(self, kind, original, candidate):
        return verify_candidate_safety(
            component_kind=kind, role="general_passive", rail_voltage_v=3.3,
            expected_footprint="0603", expected_value_str="10k" if kind == "resistor" else "1uF",
            original_props=original,
            candidate_props={"JLCPCB Part Class": "Basic Part", "Supplier Footprint": "0603",
                             "Value": "10k" if kind == "resistor" else "1uF",
                             "Voltage Rating": "16V", **candidate},
        )

    def test_polarized_capacitor(self):
        for key, value in [("Description", "Tantalum"), ("LCSC Part Name", "铝电解电容"),
                           ("Supplier Footprint", "CAP-SMD_CASE-B"), ("Description", "Electrolytic")]:
            with self.subTest(value=value):
                self.assertEqual(self.check_part("capacitor", {key: value}, {}).code,
                                 "POLARIZED_CAP_PROTECTED")
        self.assertTrue(self.check_part("capacitor", {"Description": "MLCC X7R"}, {"Temperature Coefficient":"X7R"}).passed)

    def test_resistor_tolerance(self):
        for old, new in [("0.1%", "0.5%"), ("0.5%", "1%"), ("1%", "5%"), ("1%", "")]:
            with self.subTest(old=old, new=new):
                self.assertEqual(self.check_part("resistor", {"Description": "10k ±" + old},
                                                 {"Tolerance": new}).code, "TOLERANCE_DOWNGRADE_BLOCKED")
        for new in ("±0.1%", "±1%"):
            self.assertTrue(self.check_part("resistor", {"Tolerance": "±1%"},
                                            {"Tolerance": new}).passed)

    def test_case6_original_r1_precision(self):
        # Official system library: C2073738 -> C25804 would loosen 0.05% to 1%.
        result = self.check_part("resistor", {"Tolerance": "±0.05%"}, {"Tolerance": "±1%"})
        self.assertEqual(result.code, "TOLERANCE_DOWNGRADE_BLOCKED")
        self.assertTrue(self.check_part("resistor", {"Tolerance": "±0.05%"},
                                        {"Tolerance": "±0.01%"}).passed)
