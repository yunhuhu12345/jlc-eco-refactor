"""Offline ECO Studio rendering, plan integrity and JS/Python selection parity."""
import base64
import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from jlc_eco_refactor import cli, workbench
from jlc_eco_refactor.approval import plan_seal
from jlc_eco_refactor.review import load_selection
from jlc_eco_refactor.report_export import read_receipt
from jlc_eco_refactor.workbench_history import _verified_history

sys.path.insert(0, str(ROOT / 'scripts'))
import build_studio_extension

APPROVAL = ROOT / 'benchmarks/v0.13_release/approval.json'
RECEIPT = APPROVAL.with_name('receipt.json')
PROJECT = ROOT / 'examples/case9_revb_4layer_stm32_dual_bus_node'


def payload(html):
    return json.loads(html.split('id="payload" type="application/json">', 1)[1].split('</script>', 1)[0])


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / 'studio.html'
        self.plan = json.loads(APPROVAL.read_text(encoding='utf-8'))

    def test_saved_layout(self):
        data = workbench.workbench_data(self.plan, PROJECT)
        board = data['layout']
        self.assertEqual(board['layers'], 4)
        self.assertEqual([len(board[key]) for key in ('parts', 'traces', 'vias')], [72, 386, 121])
        self.assertEqual(set(data['acks']), {'C16', 'C23', 'C30'})
        self.assertEqual({p[0] for p in board['parts']}, {key[2] for key, _ in data['bom']})
        self.assertEqual(len(next(p[-1] for p in board['parts'] if p[0] == 'U1')), 6)

    def test_reject_other_board(self):
        other = ROOT / 'examples/case7_routed_dcdc_chip_swap'
        with self.assertRaisesRegex(ValueError, 'STALE_PROJECT_PLAN'):
            workbench.generate(APPROVAL, other, self.out)
        self.assertFalse(self.out.exists())

    def test_tampered_plan(self):
        self.plan['scope_question'] += ' edited'
        with self.assertRaisesRegex(ValueError, 'INVALID_APPROVAL_PLAN'):
            workbench.workbench_data(self.plan)

    def test_no_overwrite(self):
        self.out.write_bytes(b'original')
        with self.assertRaises(FileExistsError):
            workbench.generate(APPROVAL, None, self.out)
        self.assertEqual(self.out.read_bytes(), b'original')
        with self.assertRaisesRegex(ValueError, '工程目录之外'):
            workbench.generate(APPROVAL, PROJECT, PROJECT / 'studio.html')
        with self.assertRaises(ValueError):
            workbench.generate(APPROVAL, None, self.out.with_suffix('.json'))

    def test_embedded_text_and_script_hash(self):
        question = 'C1 </script><em> & 反馈电阻'
        self.plan['scope_question'] = question
        self.plan['plan_sha256'] = plan_seal(self.plan)
        src = self.out.with_suffix('.json')
        src.write_text(json.dumps(self.plan), encoding='utf-8')
        workbench.generate(src, None, self.out)
        text = self.out.read_text(encoding='utf-8')
        self.assertNotIn(question, text)
        self.assertEqual(payload(text)['query'], question)
        self.assertIsNone(payload(text)['layout'])
        self.assertEqual(text.count('</script>'), 2)
        script = text.split('<script>')[1].split('</script>')[0]
        digest = base64.b64encode(sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", text)
        self.assertIn("default-src 'none'", text)

    def test_cli_offline(self):
        with (patch.object(cli, 'LcedaCliBridge') as bridge, patch.object(cli, 'LlmRouter') as router,
              patch.object(cli, 'load_model_configs') as configs, contextlib.redirect_stdout(io.StringIO())):
            code = cli.main(['workbench', '--approval-file', str(APPROVAL), '--out', str(self.out)])
        self.assertEqual(code, 0)
        for dependency in (bridge, router, configs):
            dependency.assert_not_called()
        self.assertEqual(payload(self.out.read_text(encoding='utf-8'))['plan'], self.plan['plan_sha256'])

    def test_archived_receipt_without_after_project(self):
        workbench.generate(APPROVAL, None, self.out, RECEIPT)
        data = payload(self.out.read_text(encoding='utf-8'))
        self.assertIsNone(data['layout'])
        diff = data['diff']
        self.assertNotIn('afterLayout', diff)
        self.assertEqual((diff['count'], diff['nets'], len(diff['refs'])), (72, 261, 11))
        self.assertEqual(len(diff['contacts']), 6)
        self.assertEqual(diff['rotations'], [dict(ref='U1', before=0, after=90)])

    def test_receipt_must_match_plan_and_selection(self):
        for field in ('project_sha256', 'plan_sha256', 'selection_sha256'):
            with self.subTest(field=field):
                report, _ = read_receipt(RECEIPT)
                report.llm_audit[field] = '0' * 64
                with self.assertRaisesRegex(ValueError, 'STALE_RECEIPT'):
                    _verified_history(self.plan, report)

    def test_uncommitted_or_unverified_receipt(self):
        for field in ('dry_run', 'rolled_back', 'export_failed', 'missing_checkpoint'):
            with self.subTest(field=field):
                report, _ = read_receipt(RECEIPT)
                if field == 'missing_checkpoint':
                    del report.gate_checkpoints['after_reopen']
                else:
                    setattr(report, field, True)
                with self.assertRaisesRegex(ValueError, 'UNVERIFIED_RECEIPT'):
                    _verified_history(self.plan, report)

    def test_receipt_cannot_change_material_or_scope(self):
        content = json.loads(RECEIPT.read_text(encoding='utf-8'))
        path = self.out.with_suffix('.json')
        for field in ('new_supplier_part', 'designator'):
            action = content['report']['verified_actions'][0]
            old, action[field] = action[field], 'ZZ999'
            path.write_text(json.dumps(content), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'STALE_RECEIPT'):
                workbench.generate(APPROVAL, None, self.out, path)
            self.assertFalse(self.out.exists())
            action[field] = old

    def test_incomplete_reopen_evidence(self):
        for case in ('missing_pin', 'bad_overlap', 'empty_ends', 'drc'):
            report, _ = read_receipt(RECEIPT)
            checkpoint = report.gate_checkpoints['after_reopen']
            rows = checkpoint['equivalence']['chip_contacts']
            if case == 'missing_pin':
                rows.pop()
            elif case == 'bad_overlap':
                rows[0]['overlap'] = 0
            elif case == 'empty_ends':
                rows[0]['endpoint_margins_mil'] = []
            else:
                checkpoint.pop('drc')
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'INVALID_RECEIPT'):
                _verified_history(self.plan, report)

    def test_compare_requires_both_inputs_and_safe_output(self):
        with self.assertRaisesRegex(ValueError, '--receipt'):
            workbench.generate(APPROVAL, PROJECT, self.out, after_project=PROJECT)
        with self.assertRaisesRegex(ValueError, '--project'):
            workbench.generate(APPROVAL, None, self.out, RECEIPT, PROJECT)
        with self.assertRaisesRegex(ValueError, '实改工程目录之外'):
            workbench.generate(APPROVAL, None, PROJECT / 'studio.html', RECEIPT, PROJECT)
        with self.assertRaisesRegex(ValueError, 'STALE_RECEIPT'):
            workbench.generate(APPROVAL, PROJECT, self.out, RECEIPT, PROJECT)
        self.assertFalse(self.out.exists())

    def test_snapshot_extension(self):
        out = self.out.with_suffix('.eext')
        boards = [('Rev.B', APPROVAL, PROJECT, RECEIPT, '-')]
        build_studio_extension.build(boards, out)
        with ZipFile(out) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), {'extension.json', 'boards/1.html', 'dist/index.js', 'LICENSE'})
            menu = json.loads(z.read('extension.json'))['headerMenus']['pcb'][0]['menuItems'][0]
            self.assertEqual(menu['registerFn'], 'openBoard1')
            self.assertEqual(payload(z.read('boards/1.html').decode())['plan'], self.plan['plan_sha256'])
        with self.assertRaises(FileExistsError):
            build_studio_extension.build(boards, out)
        with self.assertRaisesRegex(ValueError, '工程目录之外'):
            build_studio_extension.build(boards, PROJECT / 'studio.eext')

    @unittest.skipUnless(shutil.which('node'), 'Optional JS tests need Node with Web Crypto')
    def test_web_selection_roundtrip(self):
        self._check_js(None, None)

    @unittest.skipUnless(shutil.which('node'), 'Optional JS tests need Node with Web Crypto')
    def test_web_selection_with_history(self):
        self._check_js(PROJECT, RECEIPT)

    @unittest.skipUnless(shutil.which('node'), 'Node required for paired review pricing')
    def test_paired_review_pricing(self):
        import cunjin
        workbench.generate(APPROVAL, PROJECT, self.out)
        script = ''.join((ROOT / 'scripts' / name).read_text(encoding='utf-8')
                         for name in ('cunjin_common.js', 'cunjin_review.js'))
        html = cunjin.paired_page(self.out.read_text(encoding='utf-8'), script)
        subprocess.run(['node', str(ROOT / 'tests/review_pricing.cjs')],
                       input=html.encode(), check=True, timeout=15)

    def _check_js(self, project, receipt):
        workbench.generate(APPROVAL, project, self.out, receipt)
        result = subprocess.run(['node', str(ROOT / 'tests/workbench_selection.cjs'), str(self.out)],
                                capture_output=True, encoding='utf-8', timeout=20)
        if result.returncode == 77:
            self.skipTest('Node lacks Web Crypto')
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = result.stdout.splitlines()
        self.assertEqual(len(rows), 3)
        path = self.out.with_suffix('.json')
        for row, count, fee in zip(rows, (8, 9, 11), (40, 40, 60)):
            path.write_text(row, encoding='utf-8')
            selected = load_selection(APPROVAL, path)
            self.assertEqual(sum(len(g['actions']) for g in selected.groups), count)
            self.assertEqual(len(selected.acknowledged_reviews), count - 8)
            self.assertEqual(json.loads(row)['estimated_bom_diff']['estimated_saved_feeder_fee_cny'], fee)
