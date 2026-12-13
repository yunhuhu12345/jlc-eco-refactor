import csv
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_case9_revb import NAME, PARTS_B
from check_case9_revb import measure, VIN
from route_case9_revb import plan

BOARD = ROOT / 'examples' / NAME
ARCHIVE = ROOT / 'benchmarks/case9_revb'


def read(name):
    return json.loads((ARCHIVE / name).read_text(encoding='utf8'))


class Case9RevB(unittest.TestCase):
    def test_local_wire_paths_and_title(self):
        pages = sorted(BOARD.rglob('*.esch2'))
        self.assertEqual(len(pages), 3)
        for page, count in zip(pages, (3, 4, 3)):
            text = page.read_text(encoding='utf8')
            self.assertIn('ECO-009B', text)
            self.assertIn('Drawing-Symbol_A3', text)
            self.assertEqual(text.count('"strokeColor":"#415669","strokeStyle":"SHORT_DASH"'), count)
            self.assertGreater(text.count('"type":"LINE"'), text.count('"type":"WIRE"'))

    def test_physical_copper(self):
        report = measure(BOARD, read('pads.json'))
        self.assertEqual(report['off_grid'], 0)
        self.assertLess(report['adc_mm'], 3)
        self.assertEqual([report['minimum_mil'][n] for n in VIN], [18]*3)
        self.assertLess(report['usb']['B']['skew_mil'], 1)
        self.assertAlmostEqual(report['usb']['A']['skew_mil'], 0)
        self.assertLess(report['d2_ground_via_mm'], 0.7)
        self.assertEqual(report['osc'], read('rev_b.json')['osc'])

    def test_recipe(self):
        parts = {r: code for _, r, code, *_ in PARTS_B}
        self.assertEqual(len(parts), 72)
        self.assertEqual(parts['R16'], parts['R15'])
        self.assertEqual((parts['C33'], parts['C34']), ('C15195','C52923'))
        route = plan()
        self.assertFalse(any(v['net'].startswith('OSC_') for v in route['vias']))
        for line in route['routes']:
            if line['net'] in VIN:
                self.assertTrue(18 <= line['width'] <= 24)

    def test_host_receipts(self):
        success = read('eco3_checkpoints.json')
        self.assertEqual(success['verified_actions'], 11)
        eq = success['after_reopen']['equivalence']
        self.assertTrue(eq['verified'])
        self.assertEqual(len(eq['chip_contacts']), 6)
        for contact in eq['chip_contacts']:
            self.assertGreaterEqual(contact['overlap'], .5)
            self.assertGreaterEqual(min(contact['endpoint_margins_mil']), 1)
        failure = read('failure_checkpoints.json')
        self.assertEqual(failure['failure']['failure_stage'], 'after_reopen')
        self.assertTrue(failure['after_rollback']['observed'])
        for name, digest in failure['restored_sha256'].items():
            path = BOARD / name.replace('\\', '/')
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_csv_single_summary(self):
        with (ARCHIVE/'bom_diff.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 11)
        self.assertEqual({r['readback_status'] for r in rows}, {'verified'})
        self.assertEqual([r['estimated_saved_feeder_fee_cny'] for r in rows], ['60.0']+['']*10)
