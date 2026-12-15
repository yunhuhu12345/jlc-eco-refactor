"""WP1-a: local prices and live-agent contracts without a network or native editor."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'src')]
import cunjin_market
import cunjin_parts
from jlc_eco_refactor.cli_bridge import DrcSnapshot, LCSC_SYS_LIB_UUID, LcedaCliError
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent
from jlc_eco_refactor.studio import catalog, parts, planning
from jlc_eco_refactor.studio.procurement import BASIC, EXTENDED, SENSITIVE, envelope_issue, trial


def attrs(sku, cls=EXTENDED, kind='C', **extra):
    return {'Supplier Part': sku, 'Manufacturer Part': 'M'+sku, 'Supplier': 'LCSC',
            'Manufacturer': 'Test', 'JLCPCB Part Class': cls, 'Designator': kind+'?',
            'Supplier Footprint': '0603', 'Value': '100nF' if kind == 'C' else '10kΩ',
            'Voltage Rating': '25V', 'Tolerance': '±1%', 'Temperature Coefficient': 'X7R', **extra}


def device(sku, **kwargs):
    return dict(libraryUuid=LCSC_SYS_LIB_UUID, uuid=sku+'-id', name='M'+sku,
                otherProperty=attrs(sku, BASIC, **kwargs))


def quote(price, count=100):
    return dict(moq=6, step=5, count=count, tiers=[dict(low=1, high=19, price=1),
                                                   dict(low=20, high=None, price=price)])


class ProcurementTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(ref='C1', sku='C101', attrs=attrs('C101')),
                     dict(ref='C2', sku='C102', attrs=attrs('C102', Value='0.1uF'))]
        self.quotes = {'C101': quote('.02'), 'C102': quote('.03'), 'C103': quote('.05')}

    def test_aliases_include_private_helpers_and_patch_targets(self):
        self.assertIs(cunjin_market, catalog)
        self.assertIs(cunjin_parts, parts)
        with patch.object(cunjin_parts, '_library_items') as f:
            self.assertIs(f, parts._library_items)

    def test_hand_merges_existing_reprices_after_rounding(self):
        result = trial(self.rows, self.quotes, boards=9, feeder_fee=999, candidates=[device('C103')])
        self.assertEqual(result['targets'], {'C2': 'C101'})
        line, = result['after']
        self.assertEqual((line['demand'], line['buy'], line['price']), (18, 20, Decimal('.02')))
        self.assertEqual(result['material_after_cny'], Decimal('.40'))
        self.assertEqual(result['feeder_delta_cny'], 0)
        self.assertEqual(trial(self.rows, self.quotes)['after'][0]['buy'], 10)

    def test_smt_prefers_basic_and_counts_net_types(self):
        for rate in (20, 7):
            result = trial(self.rows, self.quotes, boards=10, mode='jlc_smt', feeder_fee=rate,
                           candidates=[device('C103')])
            self.assertEqual(set(result['targets'].values()), {'C103'})
            self.assertEqual(result['extended_delta'], -2)
            self.assertEqual(result['feeder_delta_cny'], -2*rate)
            self.assertFalse(result['smt_stock_verified'])
            self.assertIn('商城库存快照', result['stock_note'])
        self.assertEqual(trial(self.rows, self.quotes, mode='jlc_smt')['feeder_delta_cny'], -20)

    def test_joint_stock_includes_protected_instances_and_multiples(self):
        self.rows.append(dict(self.rows[0], ref='C3', role='crystal_load'))
        for value in (None, 29, 0):
            self.quotes['C101']['count'] = value
            self.quotes['C102']['count'] = 19
            self.assertFalse(trial(self.rows, self.quotes, boards=9)['targets'])
        self.quotes['C101']['count'] = 30
        result = trial(self.rows, self.quotes, boards=9)
        self.assertEqual(result['after'][0]['buy'], 30)
        self.assertEqual(result['targets'], {'C2': 'C101'})

    def test_strictest_is_intersection_not_first_or_last(self):
        self.rows[0]['attrs']['Temperature Coefficient'] = 'C0G'
        self.rows[1]['attrs']['Voltage Rating'] = '50V'
        for rows in (self.rows, self.rows[::-1]):
            self.assertFalse(trial(rows, self.quotes)['targets'])
            good = device('C103', **{'Temperature Coefficient': 'NP0', 'Voltage Rating': '50V'})
            self.assertEqual(len(trial(rows, self.quotes, candidates=[good])['targets']), 2)

    def test_dielectric_tolerance_voltage_and_package(self):
        for k, old, new in [('Temperature Coefficient', 'C0G', 'X7R'), ('Temperature Coefficient', 'X7R', 'X5R'),
                            ('Temperature Coefficient', 'X6S', 'X5R'), ('Tolerance', '±0.05%', '±5%'),
                            ('Tolerance', '±1%', '±5%'), ('Voltage Rating', '50V', '25V'),
                            ('Supplier Footprint', '0603', '0402'), ('Voltage Rating', '25V', '')]:
            with self.subTest(k=k, old=old, new=new):
                self.assertTrue(envelope_issue('C', [attrs('C101', **{k: old})], attrs('C102', **{k: new})))

    def test_protected_capacitors_preserved(self):
        for role in SENSITIVE:
            result = trial([dict(self.rows[0], role=role), self.rows[1]], self.quotes)
            self.assertEqual(result['blocked']['C1'], 'SENSITIVE_CAP_PROTECTED')
            self.assertNotIn('C1', result['targets'])
        self.rows[0]['attrs']['Description'] = 'Tantalum capacitor'
        self.assertEqual(trial(self.rows, self.quotes)['blocked']['C1'], 'POLARIZED_CAP_PROTECTED')

    def test_resistor_precision_and_tolerance(self):
        rows = [dict(ref='R1', sku='C101', attrs=attrs('C101', kind='R')),
                dict(ref='R2', sku='C102', attrs=attrs('C102', kind='R', Tolerance='±5%'))]
        self.quotes['C101']['count'] = 0
        self.assertFalse(trial(rows, self.quotes)['targets'])
        rows[0]['attrs']['Tolerance'] = '±0.05%'
        self.assertEqual(trial(rows, self.quotes)['blocked']['R1'], 'PRECISION_RESISTOR_PROTECTED')

    def test_resistor_voltage_required_and_retained_sku_still_billed(self):
        first = attrs('C101', kind='R')
        second = attrs('C102', BASIC, kind='R')
        rows = [dict(ref='R1', sku='C101', attrs=first), dict(ref='R2', sku='C102', attrs=second),
                dict(ref='R3', sku='C101', attrs=first, role='current_sense')]
        result = trial(rows, self.quotes, mode='jlc_smt')
        self.assertEqual(result['targets'], {'R1': 'C102'})
        self.assertEqual(result['feeder_delta_cny'], 0)
        del first['Voltage Rating']
        self.assertFalse(trial(rows, self.quotes, mode='jlc_smt')['targets'])

    def test_external_identity_and_ambiguous_tier_fail_closed(self):
        self.quotes['C101']['count'] = self.quotes['C102']['count'] = 0
        bad = dict(device('C103'), libraryUuid='community')
        self.assertFalse(trial(self.rows, self.quotes, candidates=[bad])['targets'])
        self.quotes['C103']['tiers'].append(dict(low=1, high=None, price=1))
        result = trial(self.rows, self.quotes, candidates=[device('C103')])
        self.assertFalse(result['targets'])
        self.assertIsNone(result['total_delta_cny'])

    def test_real_revb_fragment_inventory_synthetic_prices(self):
        board = ROOT/'examples/case9_revb_4layer_stm32_dual_bus_node/pcb/PCB1.epcb2'
        scan = json.loads(subprocess.check_output(['node', str(ROOT/'tests/passive.cjs'), str(board)]))
        prices = {code: dict(moq=1, step=10, count=100, tiers=[dict(low=1, high=49, price='.03'),
                                                              dict(low=50, price='.01')])
                  for code in ('C466768', 'C14663')}
        rows = [p for p in scan['passives'] if p['sku'] in prices]
        result = trial(rows, prices, boards=5, mode='jlc_smt')
        self.assertEqual(result['targets'], dict.fromkeys(('C1', 'C20', 'C21', 'C22', 'C29'), 'C14663'))
        line, = result['after']
        self.assertEqual((line['demand'], line['buy'], line['amount']), (55, 60, Decimal('.60')))
        self.assertEqual(result['total_delta_cny'], Decimal('-21.20'))
        self.assertEqual(set(result['blocked']), {'C4', 'C19'})

    def test_single_sku_shortage_and_conflicting_identity(self):
        self.quotes['C101']['count'] = 0
        result = trial(self.rows[:1], self.quotes, candidates=[device('C103')])
        self.assertEqual(result['targets'], {'C1': 'C103'})
        with self.assertRaisesRegex(ValueError, 'CONFLICTING'):
            trial(self.rows + [dict(self.rows[0], ref='C4', attrs=attrs('C101', Value='1uF'))], self.quotes)


class LockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = self.root/'job'
        self.project = self.root/'original'
        (self.project/'sch').mkdir(parents=True)
        (self.project/'pcb').mkdir()
        (self.project/'board.eprj3').write_text('{}')
        (self.project/'sch/x.esch2').touch()
        (self.project/'pcb/x.epcb2').write_text(
            '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"p"}|\n'
            '{"type":"COMPONENT","id":"c"}||{"x":1,"y":1,"layerId":1,"angle":0}|\n'
            '{"type":"ATTR","id":"a"}||{"parentId":"c","key":"Designator","value":"C1"}|\n')
        b = self.bridge = Mock()
        self.agent = EcoRefactorAgent(b)
        b.open_project_session.return_value = ('test', True)
        b.close_session.return_value = True
        b.validate_eprj3_sources.return_value = [dict(file=f, ok=True, errors=0, warnings=0)
                                                 for f in ('sch/x.esch2', 'pcb/x.epcb2')]
        self.device = device('C14663', **{'Voltage Rating': '50V'})
        b.refresh_planned_library_devices.return_value = {'C14663': self.device}
        self.source = attrs('C466768', Designator='C1')
        self.info = dict(projectId='test', drc=DrcSnapshot(0, 0, [], 0, []),
                         components=[dict(designator='C1', primitiveId='p1', schematicName='S',
                                          pageName='P', properties=self.source)],
                         nets={'VIN': ['C1.1'], 'GND': ['C1.2']})
        b.inspect_full_project.return_value = self.info

    def freeze(self, mapping=None, **opts):
        return planning.freeze(self.project, self.job, mapping or {'C466768': 'C14663'},
                               rail_limits=opts.pop('rail_limits', {'VIN': 12}), agent=self.agent, **opts)

    def check_block(self, code, **opts):
        plan = self.freeze(**opts)
        self.assertIn(code, {r['code'] for r in plan['intercepted_risks']})
        self.assertFalse(plan['approval_groups'])
        self.assertFalse((self.job/'selection.json').exists())
        self.bridge.search_basic_library_candidates.assert_not_called()
        self.bridge.execute_replacements_and_sync.assert_not_called()

    def test_exact_sku_freeze_select_apply_reopen(self):
        plan = self.freeze()
        action = plan['approval_groups'][0]['actions'][0]
        self.assertEqual(action['target_lcsc_id'], 'C14663')
        data = json.loads((self.job/'selection.json').read_text(encoding='utf-8'))
        self.assertEqual(data['locked_targets'], {'C1': 'C14663'})
        after = deepcopy(self.info)
        after['components'][0]['properties'] = self.device['otherProperty']
        self.bridge.inspect_full_project.side_effect = [self.info, after]
        self.bridge.execute_replacements_and_sync.return_value = dict(drc=self.info['drc'], applied=[
            dict(schematicName='S', pageName='P', designator='C1', supplierPart='C14663')])
        report = planning.apply(self.job, agent=self.agent)
        self.assertEqual([a.new_supplier_part for a in report.verified_actions], ['C14663'])
        payload, = self.bridge.execute_replacements_and_sync.call_args.kwargs['replacements']
        self.assertEqual(payload['targetLcscId'], 'C14663')
        self.assertEqual(self.bridge.open_project_session.call_count, 3)
        self.assertTrue((self.job/'receipt.json').exists())
        self.assertTrue(Path(report.project_dir).is_relative_to(self.job))
        self.bridge.search_basic_library_candidates.assert_not_called()

    def test_wrong_supplier_part_never_falls_back(self):
        self.device['otherProperty']['Supplier Part'] = 'C999'
        self.check_block('TARGET_IDENTITY_UNVERIFIED')

    def test_missing_official_record(self):
        self.bridge.refresh_planned_library_devices.side_effect = LcedaCliError('missing')
        self.check_block('TARGET_IDENTITY_UNVERIFIED')

    def test_missing_rail(self):
        self.check_block('SUPPLY_BOUND_MISSING', rail_limits={})

    def test_solver_derating(self):
        self.check_block('DERATING_UNAVAILABLE', rail_limits={'VIN': 36})

    def test_precise_tolerance(self):
        self.device['otherProperty']['Tolerance'] = '±5%'
        self.check_block('TOLERANCE_DOWNGRADE_BLOCKED')

    def test_resistor_actual_power_exceeded(self):
        self.info['components'][0].update(designator='R1', properties=attrs('C466768', kind='R', Value='100Ω'))
        self.info['nets'] = {'VIN': ['R1.1'], 'GND': ['R1.2']}
        self.device['otherProperty'] = attrs('C14663', BASIC, 'R', Value='100Ω', **{'Power(Watts)': '100mW'})
        self.check_block('RESISTOR_POWER_EXCEEDED')

    def test_archived_decision_cannot_broaden_scope_or_override_role(self):
        decision = self.root/'decision.json'
        decision.write_text(json.dumps(dict(chip_swaps=[dict(designator='U1', target_lcsc_id='C100')],
                                            component_roles={'C1': {'role': 'startup_reset_rc'}})))
        with patch.object(self.agent.router, 'analyze_topology', side_effect=AssertionError), \
                patch.object(self.agent.router, '_save_audit_log'):
            self.check_block('SENSITIVE_CAP_PROTECTED', decision_file=decision)

    def test_switch_node_protected(self):
        self.info['components'].append(dict(designator='U1', primitiveId='u', schematicName='S', pageName='P',
                                            properties={}, pinCoords=[dict(pin='1', name='SW')]))
        self.info['nets']['VIN'].append('U1.1')
        self.check_block('POWER_COMPATIBILITY_BLOCK')

    def test_conflicting_sku_and_ref(self):
        self.check_block('AMBIGUOUS_SOURCE', mapping={'C1': 'C101', 'C466768': 'C14663'})

    def test_fresh_library_drift_prevents_execution(self):
        self.freeze({'C1': 'C14663'}, by='ref')
        self.device['otherProperty']['Voltage Rating'] = '63V'
        with self.assertRaisesRegex(ValueError, 'TARGET_LIBRARY_DRIFT'):
            planning.apply(self.job, agent=self.agent)
        self.bridge.execute_replacements_and_sync.assert_not_called()

    def test_modified_selection_rejected_before_open(self):
        self.freeze()
        path = self.job/'selection.json'
        path.write_text(path.read_text(encoding='utf-8').replace('C14663', 'C999'), encoding='utf-8')
        self.bridge.open_project_session.reset_mock()
        with self.assertRaisesRegex(ValueError, 'INVALID_SELECTION'):
            planning.apply(self.job, agent=self.agent)
        self.bridge.open_project_session.assert_not_called()
