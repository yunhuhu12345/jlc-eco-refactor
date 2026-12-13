"""Offline replay of the measured Rev.B release artifacts. No EDA or network."""
from io import StringIO
import json
from pathlib import Path
import unittest

from jlc_eco_refactor.report_export import read_receipt, render_bom_diff
from jlc_eco_refactor.review import interactive, load_selection


class ReleaseReplayTests(unittest.TestCase):
    folder = Path(__file__).resolve().parents[1] / "benchmarks" / "v0.13_release"

    def test_stdin_reproduces_real_selection(self):
        selection = load_selection(self.folder / "approval.json", self.folder / "selection.json")
        output = StringIO()
        commands = "group chip-U1\nsku C466768\nsku C3015156\nack C16\nack C23\nack C30\nsave\n"
        data, _ = interactive(selection.plan, StringIO(commands), output)
        self.assertEqual(data["selection_sha256"], selection.selection_sha256)
        self.assertEqual(data["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 60)
        self.assertIn("229 → 106 kHz", output.getvalue())
        self.assertIn("2.33×", output.getvalue())

    def test_receipt_recreates_procurement_bytes(self):
        report, _ = read_receipt(self.folder / "receipt.json")
        self.assertEqual(render_bom_diff(report).encode("utf-8-sig"), (self.folder / "bom_diff.csv").read_bytes())
        self.assertEqual(report.llm_audit["selection_mode"], "selection_file")
        self.assertEqual(len(report.verified_actions), 11)
        self.assertNotIn("C13", report.llm_audit["approval_action_groups"])
        for name in ("preview.html", "report.html"):
            self.assertNotIn("<script", (self.folder / name).read_text(encoding="utf-8").lower())

    def test_reopened_contacts_and_fault_evidence(self):
        report, _ = read_receipt(self.folder / "receipt.json")
        check = report.power_compatibility["U1"]["checks"]["footprint_and_pad_contact"]
        self.assertEqual(check["status"], "PASS")
        self.assertEqual(len(check["contacts"]), 6)
        self.assertEqual(check["contacts"], report.gate_checkpoints["after_reopen"]["equivalence"]["chip_contacts"])
        audit = json.loads((self.folder / "audit.json").read_text(encoding="utf-8"))
        rollback = audit["rollback"]
        self.assertEqual(rollback["failure_diagnostic"]["failure_stage"], "after_reopen")
        self.assertEqual(rollback["before"], rollback["after"])
        self.assertEqual(len(rollback["after"]), 6)
