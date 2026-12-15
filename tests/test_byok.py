"""Loopback BYOK and deterministic review guidance. Never use real provider settings."""
import json
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

import test_agent_desk as chat
import test_studio_session as fixtures
from jlc_eco_refactor import llm_router, workbench
from jlc_eco_refactor.review_advice import review_summary
from jlc_eco_refactor.studio import agent_desk, session


class ModelTests(unittest.TestCase):
    post = fixtures.SessionTests.post
    bind = fixtures.SessionTests.bind
    get = chat.Chat.get

    def setUp(self):
        fixtures.SessionTests.setUp(self)
        self.data = dict(model='test-v1', vendor='custom', base_url='https://mock.invalid/v1', api_key='only-for-fixture')
        self.private = self.root/'private'
        self.factory = Mock()
        self.reload()

    def reload(self, directory=None, path=None):
        self.server.desk = agent_desk.Desk(self.server.lock, path, self.factory, user_dir=directory or self.private,
                                          project=self.project)

    def safe(self, data):
        text = json.dumps(data)
        for key in ['api_key', 'base_url', 'only-for-fixture', 'mock.invalid']:
            self.assertNotIn(key, text)

    def test_presets_and_permissions(self):
        presets = self.get('presets')
        self.assertEqual({r['vendor']: r['base_url'] for r in presets[:-1]}, llm_router.VENDOR_DEFAULT_BASE_URLS)
        self.assertEqual((len(presets), presets[-1]['vendor']), (11, 'custom'))
        self.assertNotIn('api_key', json.dumps(presets))
        self.get('presets', 403, Origin='https://client')
        self.get('presets', 403, **{'X-Cunjin':'0'})
        for route in ['agent/models','agent/models/delete']:
            for key, val in [('Host','invalid'),('Origin','https://client'),('Content-Type','text/plain'),('X-Cunjin','')]:
                self.post(route, status=403, **{key:val})
            with self.server.lock:
                self.assertEqual(self.post(route, status=409)['code'], 'BUSY')
        self.bind()
        self.assertEqual(self.get('presets'), presets)

    def test_memory_and_confirmation(self):
        row = self.post('agent/models',self.data)
        self.safe(row)
        self.assertEqual(row['storage'],'memory')
        self.safe(self.post('agent/models',dict(self.data, storage='local'),409))
        self.assertFalse(self.private.exists())
        self.bind()
        self.assertEqual(row,self.get('models')[-1])
        request = dict(question='全板降本', model_id=row['id'], rails={'VIN_12V':12.6})
        prompt = self.post('agent/chat',request)
        self.safe(prompt)
        self.assertEqual(prompt['status'],'needs_cloud_confirmation')
        self.post('agent/models/delete',dict(id=row['id']))
        self.post('agent/chat',dict(request,confirmed_cloud=True,ticket=prompt['ticket']),400)
        self.factory.assert_not_called()
        self.post('agent/models',self.data)
        self.reload()
        self.assertEqual(len(self.get('models')),1)
        self.assertFalse(self.private.exists())

    def test_local_restart_delete_and_immutable_import(self):
        template=self.root/'test-config.json'
        template.write_text(json.dumps(dict(models=[dict(self.data,model='managed')])),encoding='utf8')
        original=template.read_bytes()
        self.reload(path=template)
        self.post('agent/models',dict(self.data,model='ephemeral'))
        self.safe(self.post('agent/models',dict(self.data,storage='local')))
        path=self.private/'user_models.json'
        self.assertTrue(path.is_file())
        if os.name=='nt':
            self.assertNotIn(self.data['api_key'].encode(),path.read_bytes())
        self.reload(path=template)
        rows=self.get('models')
        self.safe(rows)
        self.assertEqual([r['model'] for r in rows[1:]], ['managed','test-v1'])
        self.assertEqual(rows[-1]['storage'],'local')
        for r in rows[:2]:
            self.safe(self.post('agent/models/delete',dict(id=r['id']),403))
        self.bind()
        self.safe(self.post('agent/models/delete',dict(id=rows[-1]['id'])))
        self.reload(path=template)
        self.assertEqual(len(self.get('models')),2)
        self.assertEqual(template.read_bytes(),original)
        self.assertEqual(session.source_digest(self.project),self.digest)

    def test_reject_invalid_without_echo(self):
        for field in [dict(base_url=s) for s in ('file:///bad','https://mock.invalid/?secret','https://user@mock.invalid',
                                                'https://mock.invalid:99999','not-a-url')]+[
                dict(model=self.data['api_key']),dict(api_key='your-token'),dict(api_key=''),
                dict(storage='project'),dict(path='models.local.json'),dict(model=self.data['base_url'])]:
            self.safe(self.post('agent/models',dict(self.data,**field),400))
        self.assertEqual(len(self.get('models')),1)
        self.assertFalse(self.private.exists())

    def test_no_repository_or_board_write(self):
        other=self.root/'repo'
        (other/'.git').mkdir(parents=True)
        for directory in [self.project/'pcb'/'private', other/'private', fixtures.ROOT/'private-test']:
            self.reload(directory)
            self.safe(self.post('agent/models',dict(self.data, storage='local'),400))
            self.assertFalse(directory.exists())
        self.assertEqual(session.source_digest(self.project),self.digest)

    def test_no_stale_store_overwrite_or_partial_entry(self):
        self.private.mkdir()
        existing=self.private/'user_models.json'
        existing.write_bytes(b'{invalid')
        self.safe(self.post('agent/models',dict(self.data, storage='local'),400))
        self.assertEqual(existing.read_bytes(),b'{invalid')
        self.assertEqual(len(self.get('models')),1)

    def test_log_redaction(self):
        cfg=agent_desk.byok.validate(self.data)
        with patch.object(llm_router,'load_dotenv_file'):
            router=llm_router.LlmRouter(config=cfg,log_dir=self.root/'logs')
        self.safe(router.redact(cfg.api_key+' '+cfg.base_url))


class AdviceTests(unittest.TestCase):
    def setUp(self):
        self.plan=json.loads((fixtures.ARCHIVE/'approval.json').read_text(encoding='utf8'))

    def test_bulk_difference_and_retained_instance(self):
        summary=workbench.workbench_data(self.plan)['advice']
        group=next(g for g in summary['groups'] if 'C16' in g['refs'])
        self.assertEqual(set(group['refs']),{'C16','C23','C30'})
        self.assertEqual(group['label'],'条件可换 · 全选多省 ¥20')
        self.assertIn('16V → 50V',group['changes']['C16'])
        self.plan['board_bom'].append([['Schematic1','Power','C99'],[group['sku'],'Extended Part']])
        self.assertEqual(next(g for g in review_summary(self.plan)['groups'] if 'C16' in g['refs'])['extra_cny'],0)

    def test_sensitive_roles_are_not_default(self):
        a=next(a for g in self.plan['approval_groups'] for a in g['actions'] if a['designator']=='C16')
        for role, text in [('feedback_feedforward','环路'), ('crystal_load','晶振'), ('startup_reset_rc','时序')]:
            a.update(sensitive_role=role,designator='C13')
            advice=review_summary(self.plan)
            self.assertNotIn('C13',advice['defaults']['refs'])
            keep=next(g for g in advice['groups'] if 'C13' in g['refs'])
            self.assertEqual(keep['label'],'建议保留')
            self.assertIn(text,keep['reason'])

    def test_missing_voltage_separate_from_protected(self):
        self.plan['intercepted_risks'] = [dict(code='DESIGNATOR_UNVERIFIED', designator='SHEET1'),
                                          dict(code='POLARIZED_CAP_PROTECTED', designator='C10'),
                                          dict(code='SUPPLY_BOUND_MISSING', designator='C32')]
        result = review_summary(self.plan)
        self.assertEqual(result['missing'], ['C32'])
        self.assertEqual(result['protected'], ['C10'])
        self.assertEqual(result['unverified'], ['SHEET1'])

    def test_default_counts_and_node_report(self):
        self.plan['approval_groups']=[g for g in self.plan['approval_groups'] if g['kind']=='basic_costdown']
        self.plan['review_specs']={'C16':dict(package='0603',old='X7R',new='X7R')}
        summary=review_summary(self.plan)
        self.assertEqual(summary['defaults']['skus'],['C466768'])
        self.assertEqual(summary['defaults']['components'],5)
        self.assertEqual(summary['defaults']['fee_cny'],20)
        subprocess.run(['node',str(fixtures.ROOT/'tests/byok.cjs')],input=json.dumps(summary).encode(),check=True,timeout=10)
