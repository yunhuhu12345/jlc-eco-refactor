import csv
from dataclasses import replace
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_approval
import test_v06
from jlc_eco_refactor import cli
from jlc_eco_refactor.approval import plan_seal
from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.eco_equivalence import Board, Land, contact
from jlc_eco_refactor.eprj3_parser import ProjectSnapshot, parse_v3_log_stream
from jlc_eco_refactor.refactor_agent import GateRegression, check_drc_regression


class TransactionTests(unittest.TestCase):
    def setUp(self):
        f = self.fixture = test_approval.ApprovalTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.plan = f.freeze()
        self.after = f.info(('C5','C105'))
        f.bridge.inspect_full_project.side_effect = [f.before, self.after]
        self.digest = ProjectSnapshot(f.board).compute_tree_digest()

        def save(**kwargs):
            (f.board / 'x.esch2').write_text('ECO')
            return {'drc':f.before['drc'], 'applied':[dict(schematicName='S',pageName='P',
                                                        designator='C5',supplierPart='C105')]}
        f.bridge.execute_replacements_and_sync.side_effect = save

    def apply(self):
        f = self.fixture
        return f.agent.apply(f.board, f.file, only_groups=['basic-C5'])

    def assert_rollback(self, reason):
        report = self.apply()
        self.assertTrue(report.rolled_back)
        self.assertIn(reason, report.failure_diagnostic['message'])
        self.assertEqual(ProjectSnapshot(self.fixture.board).compute_tree_digest(), self.digest)

    def test_correct_lcsc_wrong_value(self):
        self.after['components'][1]['properties']['Value'] = '10uF'
        self.assert_rollback('READBACK_PROPERTY_DRIFT')

    def test_unapproved_property(self):
        self.after['components'][0]['properties']['Tolerance'] = '20%'
        self.assert_rollback('UNAPPROVED_PROPERTY_DRIFT')

    def test_unapproved_pin(self):
        self.after['nets']['PWR'].remove('C1.1')
        self.assert_rollback('SCHEMATIC_NET_DRIFT')

    def test_unapproved_pad(self):
        with patch.object(Board, 'capture', side_effect=[Board(pads={'C1':'PWR'}), Board(pads={'C1':'GND'})]):
            self.assert_rollback('PCB_PAD_NET_DRIFT')

    def test_unapproved_placement(self):
        key = ('PCB1','pcb','C1')
        with patch.object(Board, 'capture', side_effect=[Board(placement={key:(0,0,1,90)}),
                                                          Board(placement={key:(0,1,1,90)})]):
            self.assert_rollback('PCB_PLACEMENT_DRIFT')

    def test_snapshot_retained_when_release_fails(self):
        f = self.fixture
        f.bridge.close_session.return_value = False
        with self.assertRaisesRegex(RuntimeError, '恢复风险') as exc:
            self.apply()
        backup = Path(str(exc.exception).split('保留快照 ')[1])
        self.assertTrue(backup.is_dir())
        self.assertEqual((backup/'x.esch2').read_bytes(), b'')
        self.assertEqual((f.board/'x.esch2').read_bytes(), b'ECO')

    def test_resealed_unsafe_plan(self):
        self.plan['declared_limits']['PWR'] = 45
        self.plan['plan_sha256'] = plan_seal(self.plan)
        self.fixture.file.write_text(json.dumps(self.plan), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '耐压'):
            self.apply()
        self.fixture.bridge.execute_replacements_and_sync.assert_not_called()

    def test_inspect_cannot_write_into_project(self):
        f = self.fixture
        out = f.board/'inspect.json'
        with patch.object(cli,'LcedaCliBridge'), self.assertRaisesRegex(ValueError, '工程目录之外'):
            cli.main(['inspect', str(f.board), '--out', str(out)])
        self.assertFalse(out.exists())


class EquivalenceTests(unittest.TestCase):
    def test_same_count_different_violation(self):
        for kind in ('Clearance','Netlist Error'):
            old = dict(errorType=kind, ruleName='R', netName='SYS', obj1='a',message='wrong pin')
            for diff in (dict(obj1='b'), dict(message='wrong net')):
                with self.assertRaises(GateRegression):
                    check_drc_regression(DrcSnapshot(0,0,[],1,[old]),DrcSnapshot(0,0,[],1,[{**old, **diff}]))

    def test_tombstone_high_water_mark(self):
        text = '{"type":"DOCHEAD"}||{"docType":"PCB"}|\n'
        for ticket, payload in [(1,'{}'),(3,''),(2,'{}'),(3,'{}')]:
            text += json.dumps({'ticket':ticket,'type':'VIA','id':'a'})+'||'+payload+'|\n'
        self.assertFalse(parse_v3_log_stream(text)[0].records)

    def test_copper_whitelist_for_both_kinds(self):
        for n, ref, role in [(6,'C5','decoupling'),(7,'U1','regulator_chip_swap')]:
            files = list(Path('examples').glob(f'case{n}_*/pcb/*.epcb2'))
            action = SimpleNamespace(designator=ref,role=role)
            board = Board.capture(files,[action])
            self.assertTrue(board.verify(board)['verified'])
            changed = Board.capture(files,[action])
            changed.copper.clear()
            with self.assertRaisesRegex(ValueError, 'COPPER'):
                board.verify(changed)

    def test_shift_overlap_and_endpoint(self):
        for land in [Land(11,0,40,40), Land(0,0,10,10), Land(4,0,40,40)]:
            with self.assertRaisesRegex(ValueError,'PAD_CONTACT'):
                contact(Land(0,0,40,40),land,[(-18,0)])

    def test_duplicate_units_keep_their_own_pin_names(self):
        from test_v09 import fixture
        from jlc_eco_refactor.eprj3_parser import (
            build_llm_topology_digest, prune_llm_topology_digest,
        )
        model = fixture()
        second = replace(model.components[0], page_name='Other', primitive_id='instance-b',
                                 pin_nets={'1':'OTHER_SUPPLY'}, pin_names={'1':'VIN'})
        model.components.append(second)
        digest = prune_llm_topology_digest(model, build_llm_topology_digest(model), target_designators=['U1'])
        units = [row for row in digest['components'] if row['designator']=='U1']
        self.assertEqual([(row['pins']['1'],row['pin_names']['1']) for row in units],
                         [('VDD_3V3','VDD'),('OTHER_SUPPLY','VIN')])

    def test_board_totals_are_not_repeated(self):
        f = test_v06.ReceiptExports()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.report.verified_actions.append(replace(f.report.verified_actions[0],designator='R2'))
        with patch('sys.stdout',io.StringIO()):
            self.assertEqual(cli._finish_run(f.report,f.args, test_v06.Mock(),user_query=''),0)
        rows = list(csv.DictReader(f.args.bom_diff_out.read_text(encoding='utf-8-sig').splitlines()))
        field = 'estimated_saved_feeder_fee_cny'
        self.assertEqual(len(rows),2)
        self.assertEqual(sum(float(row[field] or 0) for row in rows),20)
        self.assertEqual(sum(float(row['sku_fee_impact']) for row in rows),20)
        self.assertEqual(json.loads(f.args.receipt_out.read_text(encoding='utf-8'))['report']['smt_savings'][field],20)
        for path in [f.args.report_out,f.args.html_out]:
            self.assertIn('20.00',path.read_text(encoding='utf-8'))
