"""Offline scope, evidence rendering and Rev.B protocol regression tests."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'),str(ROOT/'scripts')]
import revb_protocol as revb
from jlc_eco_refactor.eco_equivalence import Board, Land
from jlc_eco_refactor.electrical_guard import authorize, protection_groups
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.pcb_map import render_map
from jlc_eco_refactor.report_export import read_receipt


class ScopeTests(unittest.TestCase):
    digest = {'components':[{'designator':r} for r in ('U1','U2','R1','R2','C1','C13','C17','C18','R15')]}

    def test_list_order(self):
        for refs in ('U1、R1、R2、C1','C1、R2、R1、U1'):
            auth = authorize(f'全板降本。U1换成C89358。只替换 {refs}。保留 C13。',self.digest)
            self.assertEqual(auth.allowed_designators,{'U1','R1','R2','C1'})
            auth.check('U1','C89358')
            with self.assertRaises(ValueError):
                auth.check('C13')

    def test_no_implicit_part(self):
        auth = authorize('只替换 U1、C13',self.digest)
        self.assertFalse(auth.explicit_chip_target_pairs)
        with self.assertRaisesRegex(ValueError,'CHIP_TARGET_MISMATCH'):
            auth.check('U1','C13')
        for text in ('U1换成C13','U1→C111，U1→C222','U1、C9999 降本'):
            with self.assertRaises(ValueError):
                authorize(text,self.digest)

    def test_local_categories(self):
        r = ComponentNode('R15','R15','S','P',tolerance='±0.05%')
        groups = protection_groups([r],{c:{'sensitive_role':'crystal_load'} for c in ('C17','C18')})
        auth = authorize('全板降本，保护晶振负载和精密电阻。',self.digest,groups=groups)
        auth.check('C1')
        self.assertEqual(auth.excluded_designators,{'C17','C18','R15'})
        for phrase in ('晶振负载和神秘器件','C1、未知器件','敏感件','主控'):
            self.assertFalse(authorize('全板降本，保留'+phrase,self.digest,groups=groups).write_intent)

    def test_archive_question(self):
        cloud = json.loads((revb.ARCHIVE/'audit.json').read_text(encoding='utf8'))['cloud']
        self.assertEqual(cloud['query'],revb.JOINT)
        groups = dict(zip(('主控','CAN收发器','RS485收发器','精密电阻','晶振负载','反馈前馈','复位电容','钽电容',
                           '有待人工复核的敏感件'),[{r} for r in ('U3','U8','U7','R15','C17','C13','C19','C10','C16')]))
        digest = {'components':self.digest['components']+[{'designator':i} for i in ('U3','U7','U8','C19','C10','C16')]}
        auth = authorize(cloud['query'],digest,groups=groups)
        auth.check('U1','C89358')
        self.assertEqual(auth.excluded_designators,set.union(*groups.values()))


class MapTests(unittest.TestCase):
    def setUp(self):
        k = ('path','pcb','U1')
        old = Board(placement={k:(0,0,1,0)}, chips={k:{'1':Land(0,0,20,20)}},pads={(*k,'1'):['N<&']})
        old.endpoints[('path','pcb',1,'N<&')] = [(0,0),(120,80)]
        new = Board(placement={k:(0,0,1,90)}, chips={k:{'1':Land(1,0,20,20)}},pads=old.pads)
        old.verify(new)
        self.action = SimpleNamespace(designator='U1',role='regulator_chip_swap')
        self.r = SimpleNamespace(dry_run=False,rolled_back=False,pcb_map=old.picture([],new),
                                 planned_actions=[self.action],verified_actions=[self.action])

    def test_geometry_and_escape(self):
        data = self.r.pcb_map['boards'][0]
        self.assertEqual(data['chips'][0]['pads'][0]['ends'],[(0,0)])
        data['positions'].append(['<script>',1,2,1])
        text = render_map(self.r)
        ElementTree.fromstring('<root>'+text+'</root>')
        self.assertNotIn('<script',text)
        self.assertIn('+90°',text)
        self.assertIn('N&lt;&amp;',text)
        self.r.pcb_map = json.loads(json.dumps(self.r.pcb_map))
        self.assertEqual(render_map(self.r),text)

    def test_rollback_does_not_claim_verified_contacts(self):
        self.r.rolled_back = True
        text = render_map(self.r)
        self.assertIn('已回滚',text)
        self.assertNotIn('旋转补偿',text)
        self.assertNotIn('已保存并重开核验',text)

    def test_old_receipt(self):
        r,_ = read_receipt(revb.ARCHIVE/'receipt.json')
        self.assertEqual(render_map(r),'')


class ProtocolTests(unittest.TestCase):
    def test_joint_nullable_target_requires_explicit_divider_voltage(self):
        raw = revb.fixture('joint')
        swap = raw['chip_swaps'][0]
        for voltage, expected in ((None, True), (3.3, True), (0, False), (5.0, False)):
            with self.subTest(voltage=voltage):
                swap['target_vout_v'] = voltage
                self.assertEqual(revb.model_score('joint', raw), expected)
        del swap['target_vout_v']
        self.assertTrue(revb.model_score('joint', raw))
        raw['feedback_dividers'][0]['target_vout_v'] = None
        self.assertFalse(revb.model_score('joint', raw))

    def test_missing_limits_and_conflict(self):
        self.assertTrue(revb.model_score('joint',revb.fixture('joint')))
        self.assertNotIn('VIN_12V',revb.inputs('missing'))
        self.assertEqual(revb.inputs('conflict')['SYS_3V3'],3.5)
        self.assertFalse(revb.model_score('conflict',revb.fixture('conflict')))
        self.assertFalse(revb.model_score('missing',revb.fixture('missing')))

    def test_no_proposal_is_not_a_block(self):
        p = {'approval_groups':[],'intercepted_risks':[]}
        self.assertFalse(revb.guard_score('missing',p)['guard_pass'])
        p['intercepted_risks'] = [dict(designator='U1',code='PIN_LIMIT_MISSING'),
                                  dict(designator='C1',code='SUPPLY_BOUND_MISSING')]
        self.assertTrue(revb.guard_score('missing',p)['guard_pass'])

    def test_never_apply_injected_faults_or_unexpected_groups(self):
        agent = Mock()
        agent.run.return_value = SimpleNamespace(approval_plan=json.loads((revb.ARCHIVE/'approval.json').read_text(encoding='utf8')),llm_audit={})
        with TemporaryDirectory() as tmp:
            for task in revb.TASKS:
                _,row = revb.evaluate(agent,'x',task,Path(tmp)/task,replay=True,dry_run=False)
                self.assertEqual(row['status'],'FAIL')
                self.assertIn('C16',row['unexpected_approvals'])
        agent.apply.assert_not_called()

    def test_retry_separate(self):
        a = revb.audit_metrics({'attempts':[{'validation_error':'invalid'},{}], 'model_fields':{'ok':1},
                                'correction_requests':1,'estimated_cost_cny':.05})
        self.assertFalse(a['first_valid'])
        self.assertTrue(a['structured_valid'])
        self.assertEqual(a['estimated_cost_cny'],.05)
