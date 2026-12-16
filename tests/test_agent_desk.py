"""No user configuration or remote network needed."""
from http.client import HTTPConnection
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

import test_studio_session as fixtures
from jlc_eco_refactor.cli_bridge import LcedaCliBridge, LcedaCliError, open_inspected
from jlc_eco_refactor.studio.agent_desk import Desk, failure
from jlc_eco_refactor.studio import session


class ColdStart(unittest.TestCase):
    def test_wait_for_nonempty_documents(self):
        b = Mock()
        b.invoke_js.side_effect = LcedaCliError('timeout')
        with self.assertRaises(LcedaCliError):
            LcedaCliBridge.inspect_full_project(b, 'test')
        js = b.invoke_js.call_args.args[1]
        self.assertIn('i < 160', js)
        self.assertIn('!proj.data.length', js)
        self.assertGreaterEqual(b.invoke_js.call_args.kwargs['timeout_ms'], 90000)

    def test_retry_only_new_headless(self):
        err = LcedaCliError('[EXECUTION_ERROR] 当前会话未加载任何工程')
        for new, headless, count in [(True,True,2), (False,True,1), (True,False,1)]:
            b = Mock()
            b.open_project_session.return_value = ('id', new)
            b.close_session.return_value = True
            b.inspect_full_project.side_effect = err
            with self.assertRaises(LcedaCliError):
                open_inspected(b, '.', headless=headless)
            self.assertEqual(b.open_project_session.call_count, count)
            self.assertEqual(b.close_session.call_count, count if new else 0)
        b.open_project_session.side_effect = [('old', True), ('fresh', True)]
        b.inspect_full_project.side_effect = [err, {'ok': True}]
        self.assertEqual(open_inspected(b, '.', headless=True), ('fresh', True, {'ok': True}))
        b.close_session.assert_called_with('old', destroy=True)

    def test_messages(self):
        for raw, hint in [('ONLINE','半离线'),('未启动','启动'),('当前会话未加载任何工程','超时')]:
            result = failure(LcedaCliError(raw))
            self.assertIn(hint, result['error'])
            self.assertEqual(raw, result['detail'])


class Chat(unittest.TestCase):
    setUp = fixtures.SessionTests.setUp
    post = fixtures.SessionTests.post
    bind = fixtures.SessionTests.bind

    def get(self, name='task', status=200, **headers):
        conn = HTTPConnection(self.server.address, timeout=5)
        try:
            conn.request('GET', self.server.base+'agent/'+name, headers={'X-Cunjin':'1', **headers})
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            return json.loads(response.read())
        finally:
            conn.close()

    def finish_task(self):
        for _ in range(300):
            task = self.get()
            if task['status'] != 'running':
                return task
            time.sleep(.02)
        self.fail('worker timeout')

    def test_read_only_and_security(self):
        for route in ('chat','cancel','brief'):
            self.post('agent/'+route, status=403)
        self.get(status=403)
        self.get('models', 403, Origin='https://client')
        self.get('models', 403, **{'X-Cunjin':''})
        job = self.bind()
        info = self.post('agent/brief')
        self.assertEqual((info['layers'], info['components'], len(info['tasks'])), (4,72,3))
        self.assertIn('C13', info['protected'])
        self.assertEqual(info['regulators'][0]['options'][0]['sku'], 'C89358')
        for ref in ['U1','R15','C13']:
            answer = self.post('agent/chat', dict(question='@'+ref+' 为什么不能改？'))
            self.assertIn(ref, answer['explanation_zh'])
            self.assertTrue(answer['cards'])
        self.assertFalse(job.bridge.mock_calls or job.router.mock_calls)
        self.post('plan', dict(question='test', cloud=True), 400)

    def test_cloud_ticket_rails_and_summary(self):
        job = self.bind()
        path = self.root/'test.json'
        path.write_text(json.dumps(dict(models=[dict(vendor='Mock', model='trial', base_url='https://example.invalid/v1',
                                                    api_key='temporary-fixture')])), encoding='utf8')
        factory = Mock()
        self.server.desk = Desk(self.server.lock, path, factory)
        models = self.get('models')
        self.assertEqual(models[0]['id'], 'offline')
        for row in models:
            self.assertEqual(set(row), {'id','vendor','model','available'})
        self.assertNotRegex(json.dumps(models), 'api_key|base_url|temporary-fixture|example.invalid')
        req = dict(question='全板稳妥降本', model_id=models[1]['id'])
        rails = self.post('agent/chat', req)
        self.assertEqual(rails['status'], 'needs_rail_confirmation')
        self.assertEqual(next(r['suggested_v'] for r in rails['rails'] if r['net']=='VIN_12V'), 12.6)
        req['rails'] = {'VIN_12V':12.6}
        challenge = self.post('agent/chat', req)
        self.assertEqual(challenge['status'], 'needs_cloud_confirmation')
        factory.assert_not_called()
        req.update(confirmed_cloud=True, ticket=challenge['ticket'])
        plan = json.loads((fixtures.ARCHIVE/'approval.json').read_text(encoding='utf8'))
        def stub(agent, before, **kw):
            self.assertEqual(kw['question'], req['question'])
            self.assertFalse(kw['use_offline_heuristic'])
            agent.router.plan_ask({}, kw['question'], {})
            agent.plan_summary = dict(total_tokens=52, estimated_cost_cny=.005, explanation_zh='模拟分析')
            agent.progress('analysis')
            agent.progress('approval')
            return plan
        with patch.object(session.EcoRefactorAgent, 'plan', stub):
            self.assertEqual(self.post('agent/chat',req)['status'], 'running')
            result = self.finish_task()
        self.assertEqual(result['status'], 'done', result.get('detail'))
        self.assertEqual((result['total_tokens'], result['estimated_cost_cny']), (52,.005))
        self.assertTrue(all(s['status']=='done' for s in result['steps']))
        self.assertEqual(self.post('agent/chat', req)['status'], 'needs_cloud_confirmation')
        factory.return_value.plan_ask.assert_called_once()
        self.assertIsNotNone(job.pending)

    def test_cancel_busy_and_stale(self):
        job = self.bind()
        entered, resume = threading.Event(), threading.Event()
        def pause(*args, **kw):
            kw['progress']('analysis')
            entered.set()
            resume.wait(5)
            kw['progress']('guards')
        with patch.object(job, 'plan', pause):
            task = self.post('agent/chat', dict(question='全板降本', rails={'VIN_12V':12.6}))
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.get()['steps'][2]['status'], 'running')
            self.assertEqual(self.post('plan',status=409)['code'], 'BUSY')
            self.post('agent/cancel', dict(id='wrong'),409)
            self.post('agent/cancel', dict(id=task['id']))
            resume.set()
            self.assertEqual(self.finish_task()['status'], 'cancelled')
            self.assertIsNone(job.pending)

    def test_real_plan_dispatches_to_stub_only(self):
        job = self.bind()
        path = self.root/'sandbox.json'
        path.write_text(json.dumps(dict(models=[dict(vendor='Mock', model='demo', base_url='https://example.invalid/v1',
                                                    api_key='temporary-fixture')])), encoding='utf8')
        factory = Mock()
        self.server.desk = Desk(self.server.lock, path, factory)
        b = job.bridge
        b.open_project_session.return_value = ('native', True)
        b.inspect_full_project.return_value = dict(projectId='test', drc=fixtures.DrcSnapshot(0,0,[],0,[]),
            components=[dict(designator='C1', primitiveId='p1', schematicName='Schematic1', pageName='01_Power',
                             properties=fixtures.attrs('C466768', Designator='C1'))], nets={'VIN_12V':['C1.1'], 'GND':['C1.2']})
        b.validate_eprj3_sources.return_value = [dict(file=p.relative_to(self.project).as_posix(), ok=True, errors=0, warnings=0)
                                                for p in self.project.rglob('*') if p.suffix in ('.epcb2','.esch2')]
        b.search_basic_library_candidates.return_value = []
        def ask(digest, question, context, **kwargs):
            decision, audit = fixtures.offline_topology(digest)
            decision.update(chip_swaps=[], explanation_zh='测试通过', run_basic_costdown=True)
            return decision, dict(audit, total_tokens=321, estimated_cost_cny=.02)
        factory.return_value.plan_ask.side_effect = ask
        req = dict(question='全板降本', model_id=self.get('models')[1]['id'], rails={'VIN_12V':12.6})
        prompt = self.post('agent/chat', req)
        self.post('agent/chat', dict(req, confirmed_cloud=True, ticket=prompt['ticket']))
        result = self.finish_task()
        self.assertEqual(result['status'], 'blocked', result.get('detail'))
        self.assertEqual(result['total_tokens'], 321)
        self.assertIn('测试通过', result['explanation_zh'])
        factory.return_value.plan_ask.assert_called_once()

    def test_chat_node_and_paired_page(self):
        import subprocess
        subprocess.run(['node', str(fixtures.ROOT/'tests/agent_chat.cjs')], check=True, timeout=10)
        for html in [self.server.home, self.bind() and self.server.home]:
            self.assertNotRegex(html, 'NET=V|U位号:C编号|--decision-file|@@CHAT_JS@@')
            for tag in ('question','messages','engine','stopChat','views','boardSvg'):
                self.assertIn(f'id="{tag}"', html)

    def test_chip_picker_and_unknown_rails(self):
        self.bind()
        req = dict(question='评估 U1 芯片国产平替')
        choice = self.post('agent/chat', req)
        self.assertEqual(choice['status'], 'needs_chip')
        self.assertEqual(set(choice['regulators'][0]['linked']), {'R1','R2'})
        self.post('agent/chat', dict(req, swap='U1:C123456'), 400)
        req.update(swap='U1:C89358', rails={})
        result = self.post('agent/chat', req)
        self.assertEqual(result['status'], 'needs_rail_confirmation')
        self.assertIsNone(next(r['suggested_v'] for r in result['rails'] if r['net']=='VIN_RAW'))
        self.assertIn('22pF',self.post('agent/chat',dict(question='C13 能否替换'))['explanation_zh'])

    def test_large_chip_context_and_catalog(self):
        job = self.bind()
        chips = {c['ref']: c for c in self.post('agent/brief')['regulators']}
        self.assertEqual(set(chips), {'U1','U2','U5','U6','U7','U8','U9'})
        self.assertEqual(chips['U2']['options'][0]['sku'], 'C22365428')
        for ref in chips:
            choice = self.post('agent/chat', dict(question=f'@{ref} 有没有国产平替？'))
            self.assertEqual(choice['regulators'], [chips[ref]])
        self.assertEqual(self.post('agent/chat', dict(question='@U3 国产平替'))['code'], 'MCU_FIRMWARE_COUPLED')
        req = dict(question='有没有国产平替', ref='U9')
        for bad in ['U5:C399513','U9:C398363','U9:C12:fake','U9:C0',123]:
            self.post('agent/chat',dict(req,swap=bad),400)
        self.assertEqual(self.post('agent/chat',dict(req,swap='U9:C28437'))['status'], 'needs_rail_confirmation')
        self.assertFalse(job.bridge.mock_calls or job.router.mock_calls)

    def test_cloud_multi_ic_preview_is_scoped_and_guarded(self):
        from test_pin_to_pin import device, ptp
        job = self.bind()
        path = self.root/'test.json'
        path.write_text(json.dumps(dict(models=[dict(vendor='Mock', model='demo', base_url='https://example.invalid/v1',
                                                    api_key='temporary-fixture')])), encoding='utf8')
        factory = Mock()
        self.server.desk = Desk(self.server.lock, path, factory)
        bridge = job.bridge
        bridge.get_devices_by_lcsc_ids.return_value = []
        bridge.open_project_session.return_value = ('native', True)
        bridge.validate_eprj3_sources.return_value = [dict(file=p.relative_to(self.project).as_posix(), ok=True, errors=0, warnings=0)
                                                      for p in self.project.rglob('*') if p.suffix in ('.epcb2','.esch2')]
        parts, devices, nets = [], {}, {}
        for ref, kind, sku, target, page in [('U2',ptp.LDO,'C176944','C22365428','01_Power'),
                                            ('U9',ptp.AMP,'C398363','C28437','03_Bus_Analog')]:
            original = devices[sku] = device(kind,sku)
            candidate = devices[target] = device(kind,target)
            if ref == 'U9':
                candidate['pins']['1'] = 'IN+'
            else:
                nets = {'SYS_3V3':['U2.1','U2.3'], 'GND':['U2.2'], 'AUX_1V8':['U2.5']}
            parts.append(dict(designator=ref, primitiveId=ref, schematicName='Schematic1', pageName=page,
                              properties=original['otherProperty'], pinCoords=[dict(pin=k,name=v) for k,v in original['pins'].items()]))
        bridge.inspect_full_project.return_value = dict(projectId='test', drc=fixtures.DrcSnapshot(0,0,[],0,[]),
                                                       components=parts, nets=nets)
        bridge.refresh_planned_library_devices.side_effect = lambda sid,ids: {i:devices[i] for i in ids}
        bridge.get_device_pin_names.side_effect = lambda sid,d:d['pins']
        bridge.footprint_pads.return_value = [dict(padNumber=str(i), shape='RECT', rotation=90, layerIds=[1],
            width=23.622,height=39.37,x=x,y=y) for i,(x,y) in enumerate([(43.307,-37.395),(43.307,-.005),
                (43.307,37.395),(-43.313,37.405),(-43.313,-37.405)],1)]
        checked = []
        def ask(digest, question, context, **kwargs):
            decision, audit = fixtures.offline_topology(digest)
            decision.update(chip_swaps=[dict(designator='U2',target_lcsc_id='C22365428'),
                                        dict(designator='U9',target_lcsc_id='C28437')],
                            explanation_zh='两项建议，须核验', run_basic_costdown=False)
            for outside in ['U1','U3','U5']:
                with self.assertRaisesRegex(ValueError,'IC_PROPOSAL_SCOPE'):
                    kwargs['validator'](dict(decision,chip_swaps=[dict(designator=outside,target_lcsc_id='C99999')]))
            checked.extend(context['ic_proposals'])
            return kwargs['validator'](decision),dict(audit,total_tokens=220,estimated_cost_cny=.01)
        factory.return_value.plan_ask.side_effect = ask
        req = dict(question='推荐 U2 和 U9 国产平替', model_id=self.get('models')[1]['id'], rails={'SYS_3V3':3.5})
        prompt = self.post('agent/chat', req)
        self.assertEqual(prompt['status'],'needs_cloud_confirmation')
        factory.assert_not_called()
        self.post('agent/chat', dict(req, confirmed_cloud=True, ticket=prompt['ticket']))
        task = self.finish_task()
        self.assertEqual(task['status'], 'done', task)
        self.assertEqual(checked,['U2','U9'])
        self.assertEqual(task['total_tokens'],220)
        plan = task['plan']
        self.assertIsNone(plan['selection'])
        self.assertEqual([g['group_id'] for g in plan['approval_groups']],['chip-U2'])
        self.assertTrue(plan['pending_reviews'][0]['review_required'])
        self.assertIn(('U9','PINOUT_INCOMPATIBLE'),[(r['designator'],r['code']) for r in plan['risks']])
        self.assertEqual(self.post('agent/chat',req)['status'],'needs_cloud_confirmation')
        factory.return_value.plan_ask.assert_called_once()

    def test_joint_basic_flag_and_review_prices_route(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from jlc_eco_refactor.studio.catalog import CatalogLimited
        # Unbound single-board mode rejects review/prices with 403
        self.post('review/prices', {'confirmed': True}, 403)
        self.post('upgrade', {})
        job = self.server.job
        # Reject non-boolean include_basic
        self.post('agent/chat', dict(question='评估 U1 平替', swap='U1:C89358', include_basic='yes', rails={'VIN_12V':12.6}), 400)
        # include_basic=True prepends board-wide basic costdown scope to single-chip request
        captured = {}
        def fake_plan(rails, swap='', **kw):
            captured['question'] = kw.get('question')
            return dict(groups=0, risks=[], approval_groups=[], pending_reviews=[], review_summary={},
                        selection=None, board_bom=[], sku_bundles=[])
        job.plan = fake_plan
        job.agent = Mock(plan_summary={})
        self.post('agent/chat', dict(question='评估 U1 芯片国产平替', swap='U1:C89358', include_basic=True, rails={'VIN_12V':12.6}))
        task = self.finish_task()
        self.assertEqual(task['status'], 'blocked')
        self.assertIn('全板基础库降本', captured['question'])
        self.assertIn('U1 平替为 C89358', captured['question'])
        # review/prices requires pending approval and explicit confirmation
        self.post('review/prices', {'confirmed': True}, 409)
        raw = (fixtures.ROOT/'benchmarks'/'v0.13_release'/'approval.json').read_bytes()
        with TemporaryDirectory(dir=self.root) as folder:
            approval = Path(folder)/'approval.json'
            approval.write_bytes(raw)
            job.pending = (Path(folder), 'seal', sha256(raw).digest())
            self.post('review/prices', {'confirmed': False}, 400)
            self.post('review/prices', {'confirmed': True, 'extra': 1}, 400)
            seen = []
            def fake_fetch(codes):
                seen.extend(codes)
                if len(seen) == 2:
                    raise CatalogLimited('rate limit')
                return {'items': [dict(code=codes[0], reference=0.42, count=100)]}
            job.catalog = Mock(fetch=fake_fetch)
            res = self.post('review/prices', {'confirmed': True})
            self.assertTrue(res['limited'])
            self.assertEqual(len(res['items']), 2)
            self.assertEqual(res['items'][0]['reference'], 0.42)
            # Tampering with approval.json invalidates review/prices with 409
            approval.write_bytes(raw + b' ')
            self.post('review/prices', {'confirmed': True}, 409)
