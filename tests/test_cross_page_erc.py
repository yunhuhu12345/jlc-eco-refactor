import json
import unittest
from pathlib import Path

from jlc_eco_refactor.cli_bridge import _summarize_drc


class CrossPageErc(unittest.TestCase):
    def test_real_three_page_results(self):
        root = Path(__file__).resolve().parents[1] / 'benchmarks/case9_revb'
        for case, count in [('rev_a', 132), ('grid_30', 0)]:
            rows = json.loads((root / f'{case}_erc.json').read_text(encoding='utf8'))
            self.assertEqual([len(row['errors']) for row in rows], [count] * 3)
            items = [dict(error, schematicName='S', pageName=row['page']['name'])
                     for row in rows for error in row['errors']]
            self.assertEqual(_summarize_drc(items, []).sch_warn_count, count)

    def test_identity_and_multiplicity(self):
        a = dict(type='warn', rule='grid', schematicName='S', pageName='A',
                 primitives=[dict(sheet='1', primitiveId='p')])
        b = dict(a, pageName='B')
        other = dict(b, primitives=[dict(sheet='2', primitiveId='p')])
        items = [a, b, b, other, dict(b, rule='other'), dict(b, type='error'),
                 dict(a, primitives=[]), dict(b, primitives=[])]
        drc = _summarize_drc(items, [])
        self.assertEqual((drc.sch_warn_count, drc.sch_error_count), (6, 1))
