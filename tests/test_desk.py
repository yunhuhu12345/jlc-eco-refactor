"""Studio purchase presets, packaged view and static evidence."""
import base64
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'src')]
from revb_protocol import PROJECT, ARCHIVE
from jlc_eco_refactor.studio import session
from jlc_eco_refactor.report_export import read_receipt, render_html_report


class DeskTests(unittest.TestCase):
    def test_shared_snapshot_and_chip_bundle(self):
        subprocess.run(['node', str(ROOT/'tests/desk.cjs')], check=True, timeout=15)

    def test_rescue_only_moves_shortages(self):
        file = session.FileInventory(ROOT/'examples'/PROJECT/'pcb/PCB1.epcb2')
        quotes = {c:dict(count=100, moq=1, step=10, tiers=[dict(low=1,price=.02)]) for c in ('C466768','C14663')}
        req = dict(quotes=quotes, boards=5, shortages_only=True)
        self.assertFalse(session.trial(file, req)['targets'])
        quotes['C466768']['count'] = 27  # 25 required, minimum purchase 30
        for mode, fee in [('hand_solder',0),('jlc_smt',-20)]:
            result = session.trial(file, dict(req, mode=mode))
            self.assertEqual(result['targets'], dict.fromkeys(('C1','C20','C21','C22','C29'),'C14663'))
            self.assertEqual(result['feeder_delta_cny'], fee)
        quotes['C14663']['count'] = 59
        self.assertFalse(session.trial(file, req)['targets'])
        quotes['C14663']['count'] = 100
        quotes['C466768']['count'] = None
        self.assertFalse(session.trial(file, req)['targets'])

    def test_zero_stock_without_count_is_a_shortage(self):
        file = session.FileInventory(ROOT/'examples'/PROJECT/'pcb/PCB1.epcb2')
        q = dict(stock='无货', moq=1, step=1, tiers=[dict(low=1, price=.02)])
        result = session.trial(file, dict(quotes={'C466768':q}, shortages_only=True))
        row = next(r for r in result['before'] if r['code']=='C466768')
        self.assertEqual(row['count'], 0)
        self.assertFalse(row['ready'])

    def test_packaged_desk_and_script_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'scan.eext'
            subprocess.run([sys.executable, '-B','-X','utf8',str(ROOT/'scripts/build_studio_extension.py'),
                            '--scan','--out',str(out)], cwd=ROOT, check=True, capture_output=True)
            with ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                page = z.read('boards/scan.html').decode()
                code = page.split('<script>')[1].split('</script>')[0]
                digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
                self.assertIn(f"script-src 'sha256-{digest}'",page)
                self.assertNotIn('unsafe-eval', page)
                self.assertNotIn('<script src=', page)
                self.assertIn('id="boardSvg"',page)
                self.assertIn('data-preset="chip"',page)

    def test_desk_controls_start_safe_and_use_separate_permissions(self):
        markup = (ROOT/'scripts/budget.html').read_text(encoding='utf8')
        desk = (ROOT/'scripts/studio_desk.js').read_text(encoding='utf8')
        self.assertRegex(markup, r'<button [^>]*id="freeze"[^>]* disabled')
        self.assertIn("$('safety').classList.toggle('gold',bound)", desk)
        self.assertIn("$('freeze').disabled=!state.canFreeze", desk)
        self.assertIn("$('csvOut').disabled=!state.canExport", desk)
        self.assertIn("$('freeze').title=state.title", desk)

    def test_static_report_has_no_scripts(self):
        report, query = read_receipt(ARCHIVE/'receipt.json')
        # Older receipts predate the persisted map. Supply saved board positions in memory.
        file = session.FileInventory(ROOT/'examples'/PROJECT/'pcb/PCB1.epcb2')
        points = [[r[k] for k in ('ref','x','y','layer')] for r in file.all_rows]
        report.pcb_map = dict(boards=[dict(positions=points, chips=[])], protected=[])
        html = render_html_report(report, user_query=query)
        self.assertNotIn('<script',html.lower())
        self.assertIn('<svg',html.lower())
