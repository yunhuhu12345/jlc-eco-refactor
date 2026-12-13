from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr

from jlc_eco_refactor.approval import fingerprint, group_actions, plan_seal, sku_bundles
from jlc_eco_refactor.cli import main
from jlc_eco_refactor.review import interactive, load_selection, make_selection


def fixture():
    bom, actions, sensitive = {}, [], {}
    def add(ref, sku, role="decoupling", review=False):
        key = ("S", "P" + ref[-1], ref)
        bom[key] = (sku, "Extended Part")
        if review:
            sensitive[ref] = {"review_conditions": "确认介质和有效容量"}
        actions.append(dict(designator=ref, schematic_name="S", page_name=key[1], role=role,
                            target_lcsc_id="C89358" if ref == "U1" else "C123", target_value="1",
                            target_part_class="Extended Part" if ref == "U1" else "Basic Part",
                            old_part_class="Extended Part", old_supplier_part=sku, review_required=review,
                            sensitive_role="滤波", review_evidence=sensitive.get(ref, {})))
    add("U1", "C49375221", "regulator_chip_swap")
    add("R1", "C31", "feedback_divider")
    add("R2", "C31", "feedback_divider")
    for i in range(1, 6):
        add(f"C{i}", "C466768")
    for ref in ("C16", "C23", "C30"):
        add(ref, "C3015156", review=True)
    add("C13", "C91701", review=True)
    divider = dict(regulator="U1", r_top_designator="R1", r_bot_designator="R2", r_top_new="1",
                   r_bot_new="1", new_chip_lcsc="C89358")
    groups = group_actions(actions, [divider], bom)
    groups[-1]["approved"] = True
    plan = dict(schema_version="1.0", project_manifest="x.eprj3", project_sha256="a"*64, preserve_pours=False,
                approval_groups=groups, board_bom=list(bom.items()), sku_bundles=sku_bundles(groups, bom, [], sensitive))
    plan["plan_sha256"] = plan_seal(plan)
    return plan


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.plan = fixture()
        temp = tempfile.TemporaryDirectory(dir=".jlc_backups")
        self.addCleanup(temp.cleanup)
        self.approval = Path(temp.name)/"approval.json"
        self.output = self.approval.with_name("selection.json")
        self.approval.write_text(json.dumps(self.plan), encoding="utf-8")
        self.args = ["review", "--approval-file", str(self.approval), "--out", str(self.output)]

    def test_stream_and_totals(self):
        stream = StringIO("group chip-U1\nsku C466768\nsku C3015156\nack C16\nack C23\nack C30\nsave\n")
        out = StringIO()
        data, selected = interactive(self.plan, stream, out)
        self.assertIn("已选 8 件", out.getvalue())
        self.assertIn("确认介质", out.getvalue())
        self.assertEqual(data["estimated_bom_diff"]["selected_components"], 11)
        self.assertEqual(data["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 60)
        self.assertEqual(selected.ignored_file_approved_groups, ["basic-C13"])
        self.assertNotIn("basic-C13", selected.approval_sources)

    def test_board_diff_with_partial_and_overlapping_choices(self):
        ids = [f"basic-C{i}" for i in range(1, 6)]
        for count in range(1, 6):
            data, _ = make_selection(self.plan, ids[:count])
            self.assertEqual(data["estimated_bom_diff"]["estimated_saved_feeder_fee_cny"], 20 if count == 5 else 0)
        data, _ = make_selection(self.plan, ids, ["C466768"])
        self.assertEqual(data["estimated_bom_diff"]["selected_components"], 5)

    def test_deselection_drops_ack(self):
        with self.assertRaisesRegex(ValueError, "REVIEW_REQUIRED"):
            interactive(self.plan, StringIO("sku C91701\nack C13\nsku C91701\nsku C91701\nsave\n"), StringIO())

    def test_missing_one_ack(self):
        with self.assertRaisesRegex(ValueError, "C30"):
            make_selection(self.plan, [], ["C3015156"], ["C16", "C23"])

    def test_cli_no_eda_and_immutable(self):
        before = self.approval.read_bytes()
        with patch("jlc_eco_refactor.cli.LcedaCliBridge") as bridge, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            args = self.args + ["--select-group", "chip-U1", "--select-sku", "C466768"]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 1)
            bridge.assert_not_called()
        self.assertEqual(before, self.approval.read_bytes())
        result = load_selection(self.approval, self.output)
        self.assertEqual(result.selection_mode, "selection_file")
        self.assertEqual(len(result.groups), 6)

    def test_hash_and_cross_binding(self):
        for field in ("selection_sha256", "plan_sha256", "project_sha256"):
            data, _ = make_selection(self.plan, ["chip-U1"])
            data[field] = "b" * 64
            if field != "selection_sha256":
                del data["selection_sha256"]
                data["selection_sha256"] = fingerprint(data)
            self.output.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SELECTION"):
                load_selection(self.approval, self.output)

    def test_resealed_forged_ack_or_total(self):
        for field in ("estimated_bom_diff", "acknowledged_reviews"):
            data, _ = make_selection(self.plan, [], ["C91701"], ["C13"])
            del data["selection_sha256"]
            data[field] = {}
            data["selection_sha256"] = fingerprint(data)
            self.output.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_selection(self.approval, self.output)

    def test_mutually_exclusive(self):
        for flag in ("--only-group", "--only-sku", "--approve-group", "--approve-all", "--ack-review"):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main(["apply", "x", "--approval-file", "a", "--selection-file", "s", flag]
                     + ([] if flag == "--approve-all" else ["x"]))
