"""Portable datasheet extraction and dynamic regulator guardrails."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import zlib

from jlc_eco_refactor.datasheet_extractor import extract_datasheet, extract_flate_pdf_text
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.refactor_agent import ChipSwapRequest, EcoRefactorAgent


PIN_ROWS = ["1 BS", "2 GND", "3 FB", "4 EN", "5 IN", "6 LX"]
MANUAL = [
    "Package: SOT-23-6",
    "Pin Configuration",
    *PIN_ROWS,
    "Recommended Operating Conditions",
    "VIN: 4.5 V to 16 V",
    "Absolute Maximum Ratings",
    "VIN: -0.3 to 18 V",
    "EN: -0.3 to 5.5 V",
    "Pin 3: 4 V",
    "Electrical Characteristics",
    "Feedback Reference Voltage 0.588 0.600 0.612 V",
]


def make_flate_pdf(lines: list[str]) -> bytes:
    # Single-page PDF with standard font, length, xref and compressed page content.
    content = b"BT /F1 10 Tf 55 770 Td 15 TL\n"
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content += f"({escaped}) Tj T*\n".encode("ascii")
    content += b"ET"
    stream = zlib.compress(content)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n".encode() + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets:
        pdf += f"{offset:010d} 00000 n \n".encode()
    pdf += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(pdf)


class TestDatasheetExtractor(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / ".jlc_backups" / "unit_test_tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        directory = self._temp_dir(scratch)
        self.path = Path(directory) / "test-manual.pdf"
        self.path.write_bytes(make_flate_pdf(MANUAL))

    def _temp_dir(self, scratch):
        directory = TemporaryDirectory(dir=scratch)
        self.addCleanup(directory.cleanup)
        return directory.name

    def test_minimal_flate_pdf_extracts_typical_and_separate_ratings(self):
        self.assertEqual(extract_flate_pdf_text(self.path.read_bytes()).splitlines(), MANUAL)
        with patch.dict("sys.modules", {"pypdf": None}):
            facts = extract_datasheet(self.path)
        self.assertEqual((facts.vref_v, facts.vin_min_v, facts.vin_max_v), (0.6, 4.5, 16))
        self.assertEqual(facts.pin_abs_max, {"VIN": 18, "EN": 5.5, "3": 4})
        self.assertEqual(facts.pin_names["5"], "VIN")
        self.assertEqual(facts.package, "SOT-23-6")

    def test_markdown_and_library_attributes_keep_supply_and_vref_distinct(self):
        path = self.path.with_suffix(".md")
        path.write_text("# Ratings\nVIN abs max = 18 V\nEN abs max = 5.5 V\nVref = 0.6 V\n", encoding="utf-8")
        props = {"Voltage - Supply": "4.5V~16V", "Output Voltage": "3.3V"}
        self.assertIsNone(extract_datasheet(properties=props).vref_v)
        facts = extract_datasheet(path, props)
        self.assertEqual((facts.vref_v, facts.vin_min_v, facts.vin_max_v), (0.6, 4.5, 16))
        self.assertEqual(facts.pin_abs_max["EN"], 5.5)

    def test_http_unavailable_keeps_structured_facts(self):
        props = {"Voltage - Supply": "4.5V~16V", "Datasheet": "https://example.com/sheet.pdf"}
        for failure in (HTTPError(props["Datasheet"], 403, "", None, None),
                        HTTPError(props["Datasheet"], 429, "", None, None), TimeoutError(), ValueError("HTML")):
            with self.subTest(failure=type(failure).__name__):
                with patch("jlc_eco_refactor.datasheet_extractor._fetch_pdf", side_effect=failure) as fetch:
                    facts = extract_datasheet(properties=props, fetch_pdf=True)
                fetch.assert_called_once()
                self.assertEqual(facts.vin_max_v, 16)
                self.assertIn("--datasheet", facts.warnings[0])

    def test_opt_in_http_200_pdf(self):
        from jlc_eco_refactor.datasheet_extractor import _fetch_pdf
        data = self.path.read_bytes()
        with patch("jlc_eco_refactor.datasheet_extractor.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = data
            self.assertEqual(_fetch_pdf("https://example.com/test.pdf"), data)
            response.read.return_value = b"<html>Blocked</html>"
            with self.assertRaisesRegex(ValueError, "PDF"):
                _fetch_pdf("https://example.com/test.pdf")

    def test_unknown_regulator_gates_en_by_name_and_recalculates_safe_divider(self):
        bridge = Mock()
        bridge.get_devices_by_lcsc_ids.return_value = [{
            "name": "unknown-buck", "libraryUuid": "system",
            "otherProperty": {"Supplier Part": "C88474", "Supplier Footprint": "SOT-23-6"},
        }]
        agent = EcoRefactorAgent(bridge=bridge, router=Mock())
        source = ComponentNode("u1", "U1", "Sch", "P1", supplier_part="C49375221",
                               footprint="SOT-23-6", pin_nets={"EN": "ENABLE", "5": "VIN_12V", "3": "FB", "6":"SW"})
        resistors = [
            ComponentNode("l1", "L1", "Sch", "P1", pin_nets={"1":"SW","2":"VOUT_3V3"}),
            ComponentNode("r1", "R1", "Sch", "P1", value="31.6k", footprint="0603", pin_nets={"1": "VOUT_3V3", "2": "FB"}),
            ComponentNode("r2", "R2", "Sch", "P1", value="10k", footprint="0603", pin_nets={"1": "FB", "2": "GND"}),
        ]
        agent._find_verified_basic_resistor = Mock(side_effect=lambda **kw: ({
            "libraryUuid": "system", "name": "basic resistor",
            "otherProperty": {"Value": kw["target_value_label"], "Supplier Part": "C123", "JLCPCB Part Class": "Basic Part"},
        }, None))
        for en_voltage in (12.0, 3.3):
            with self.subTest(en_voltage=en_voltage):
                actions, risks, dividers = [], [], []
                agent._plan_chip_swap(
                    session_id="test", components=[source, *resistors],
                    decision={"rail_evidence": {"ENABLE":{"confirmed_upper_v":en_voltage}, "VIN_12V":{"confirmed_upper_v":12}}, "rail_voltages": {"ENABLE": en_voltage, "VIN_12V": 12.0},
                              "feedback_dividers": [{"regulator_designator": "U1", "fb_net": "FB",
                                                     "vout_net": "VOUT_3V3", "r_top_designator": "R1",
                                                     "r_bot_designator": "R2", "target_vout_v": 3.3}]},
                    req=ChipSwapRequest("U1", "C88474"), planned=actions, risks=risks, divider_logs=dividers,
                    handled_designators=set(), datasheet=self.path,
                )
                if en_voltage > 5.5:
                    risk, = risks
                    self.assertEqual(risk.code, "PIN_ABS_MAX_EXCEEDED")
                    self.assertIn("EN（4 脚）", risk.message)
                    self.assertIn("5.5 V", risk.message)
                    self.assertEqual(actions, [])
                else:
                    self.assertEqual(risks, [])
                    self.assertEqual([a.designator for a in actions], ["U1", "R1", "R2"])
                    self.assertEqual([a.align_pcb_pads for a in actions], [True, False, False])
                    self.assertEqual(dividers[0]["new_vref_v"], 0.6)
