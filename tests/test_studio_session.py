"""Studio integration tests use loopback, saved Rev.B files and no remote services."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'src')]
import cunjin
from revb_protocol import PROJECT, ARCHIVE, inputs
from jlc_eco_refactor.approval import fingerprint
from jlc_eco_refactor.cli_bridge import DrcSnapshot
from jlc_eco_refactor.llm_router import offline_topology
from jlc_eco_refactor.studio import session
from test_studio_backend import attrs, device


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = Path(shutil.copytree(ROOT/'examples'/PROJECT, self.root/PROJECT))
        self.page = self.project/'pcb/PCB1.epcb2'
        self.output = self.root/'output'
        self.file = session.FileInventory(self.page, self.output)
        self.digest = session.source_digest(self.project)
        server = self.server = cunjin.panel(self.file)
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def post(self, route, request=None, status=200, **headers):
        conn = HTTPConnection(self.server.address, timeout=10)
        try:
            head = {'Origin': 'http://'+self.server.address, 'X-Cunjin': '1', 'Content-Type': 'application/json'}
            head.update(headers)
            conn.request('POST', self.server.base+route, None if headers else json.dumps(request or {}), head)
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, status, data.get('error'))
            return data
        finally:
            conn.close()

    def bind(self):
        result = self.post('upgrade')
        self.assertEqual(result['board_sha256'], self.file.board_sha256)
        self.assertEqual(result['project_sha256'], self.digest)
        self.assertEqual(result['components'], 72)
        job = self.server.job
        job.bridge, job.router = Mock(), Mock()
        return job

    def test_single_board_read_only_then_upgrade(self):
        self.post('apply', status=403)
        self.post('plan', status=403)
        job = self.bind()
        self.assertIsNone(job.session)
        self.post('upgrade', status=409)
        self.assertFalse(self.output.exists())

    def test_saved_manifest_and_live_editor(self):
        saved = session.Job.saved(next(self.project.glob('*.eprj3')), self.output)
        bridge = Mock()
        bridge.invoke_js.side_effect = lambda *_: deepcopy(saved.scan)
        live = session.Job(bridge, dict(sessionId='gui', path=self.project), self.output)
        self.assertEqual(live.digest, saved.digest)
        saved.scan['rows'][0]['angle'] += 90
        with self.assertRaises(session.SessionError):
            live.fresh()

    def test_no_http_paths_or_in_tree_output(self):
        for key in ('project', 'path', 'output', 'decision_file'):
            self.assertEqual(self.post('upgrade', {key: str(self.root)}, 403)['code'], 'UPGRADE_PATH_FORBIDDEN')
        self.file.output = self.project/'sub'
        self.assertEqual(self.post('upgrade', status=400)['code'], 'OUTPUT_INSIDE_PROJECT')
        self.assertEqual(session.source_digest(self.project), self.digest)

    def test_reject_other_project_uuid(self):
        path = next(self.project.glob('*.eprj3'))
        text = path.read_text(encoding='utf-8-sig').replace(self.file.scan['id'], 'wrong')
        path.write_text(text, encoding='utf8')
        self.assertEqual(self.post('upgrade', status=400)['code'], 'BOARD_MISMATCH')

    def test_reject_missing_schematic(self):
        next(self.project.rglob('*.esch2')).unlink()
        self.assertEqual(self.post('upgrade', status=400)['code'], 'SCHEMATIC_MISMATCH')

    def test_reject_mutated_board_and_disk(self):
        for key in ('x', 'y', 'angle', 'layer', 'ref', 'sku'):
            with patch.dict(self.file.all_rows[-1], {key: 'other'}):
                self.assertEqual(self.post('upgrade', status=400)['code'], 'BOARD_MISMATCH')
        self.page.write_bytes(self.page.read_bytes()+b'\n')
        self.assertEqual(self.post('upgrade', status=400)['code'], 'BOARD_CHANGED')

    def test_engineering_tree_changed_before_upgrade(self):
        (self.project/'unrelated').touch()
        self.assertEqual(self.post('upgrade', status=400)['code'], 'PROJECT_CHANGED')

    def test_new_routes_require_local_headers(self):
        self.assertRegex(self.server.base, r'^/[a-f0-9]{32}/$')
        for route in ('upgrade', 'trial', 'plan', 'apply'):
            for k, v in [('Origin', 'https://client'), ('Host', 'remote'), ('Content-Type', 'text/plain'), ('X-Cunjin', '')]:
                self.post(route, status=403, **{k: v})
        self.post('upgrade', status=400, **{'Content-Length': '1000001'})
        self.assertIs(self.server.job, self.file)

    def test_snapshot_fees_and_joint_stock(self):
        quotes = {s: dict(moq=1, step=10, count=60, tiers=[dict(low=1, high=49, price=.03),dict(low=50, price=.01)])
                  for s in ('C466768', 'C14663')}
        for mode, fee in [('hand_solder', 0), ('jlc_smt', -18)]:
            result = self.post('trial', dict(boards=5, mode=mode, feeder_fee=18, quotes=quotes))
            self.assertEqual(result['targets'], dict.fromkeys(('C1','C20','C21','C22','C29'), 'C14663'))
            self.assertEqual(result['feeder_delta_cny'], fee)
            self.assertFalse(result['smt_stock_verified'])
            line, = [p for p in result['after'] if p['code'] == 'C14663']
            self.assertEqual((line['demand'], line['buy'], line['amount']), (55, 60, .6))
            if not fee:
                self.bind()
        quotes['C14663']['count'] = 59
        self.assertNotIn('C14663', self.post('trial', dict(boards=5, quotes=quotes))['targets'].values())

    def test_only_explicit_true_enables_review(self):
        job = self.bind()
        for req in (dict(use_ai=1), dict(use_ai='true'), dict(use_ai=True, locked_targets={'C1':'C14663'}),
                    dict(use_ai=False, decision_file='other.json'), dict(locked_targets={})):
            self.post('plan', req, 400)
        job.router.analyze_topology.assert_not_called()
        job.router = None
        self.assertEqual(self.post('plan', dict(use_ai=True), 400)['code'], 'AI_NOT_CONFIGURED')

    def test_agent_lock_offline_and_router_dispatch(self):
        job = self.bind()
        b = job.bridge
        b.open_project_session.return_value = ('native', True)
        b.validate_eprj3_sources.return_value = [dict(file=p.relative_to(self.project).as_posix(), ok=True, errors=0, warnings=0)
                                                 for p in self.project.rglob('*') if p.suffix in ('.epcb2','.esch2')]
        b.inspect_full_project.return_value = dict(projectId='test', drc=DrcSnapshot(0,0,[],0,[]),
            components=[dict(designator='C1', primitiveId='p1', schematicName='Schematic1', pageName='01_Power',
                             properties=attrs('C466768', Designator='C1'))], nets={'VIN':['C1.1'], 'GND':['C1.2']})
        b.refresh_planned_library_devices.return_value = {'C14663':device('C14663', **{'Voltage Rating':'50V'})}
        b.search_basic_library_candidates.return_value = []
        job.router.analyze_topology.side_effect = lambda digest, **kw: offline_topology(digest)
        args = dict(limits={'VIN':12})
        lock = self.post('plan',dict(args, locked_targets={'C1':'C14663'}))
        self.assertEqual(lock['selection']['locked_targets'], {'C1':'C14663'})
        self.assertEqual(lock['approval_groups'][0]['actions'][0]['target_lcsc_id'], 'C14663')
        b.search_basic_library_candidates.assert_not_called()
        folder = job.pending[0]
        js = subprocess.run(['node', str(ROOT/'tests/workbench_selection.cjs'), str(folder/'review.html')],
                            check=True, capture_output=True, encoding='utf8', timeout=10)
        self.assertEqual(json.loads(js.stdout), lock['selection'])
        job.decision_file = self.root/'unavailable.json'
        self.assertEqual(self.post('plan', dict(args,use_ai=False))['mode'], 'offline')
        job.router.analyze_topology.assert_not_called()
        job.decision_file = None
        self.assertEqual(self.post('plan', dict(args,use_ai=True))['mode'], 'ai')
        job.router.analyze_topology.assert_called_once()
        self.assertEqual(session.source_digest(self.project), self.digest)

    def proposal(self):
        plan = json.loads((ARCHIVE/'approval.json').read_text(encoding='utf8'))
        with patch.object(session.EcoRefactorAgent, 'plan', return_value=plan) as agent:
            response = self.post('plan', dict(limits=inputs('joint'), use_ai=True, swap='U1:C89358'))
        self.assertFalse(agent.call_args.kwargs['use_offline_heuristic'])
        self.assertTrue(agent.call_args.args[0].is_relative_to(self.output))
        return response, dict(confirmed=True, selection=response['selection'],approval_token=response['approval_token'])

    def test_power_evidence_and_sensitive_acknowledgements(self):
        job = self.bind()
        result, payload = self.proposal()
        power = result['power_compatibility']['U1']
        self.assertEqual(power['status'], 'REVIEW_REQUIRED')
        self.assertEqual(power['checks']['nominal_vout_error']['actual_v'], 3.32)
        self.assertTrue(result['intercepted_risks'])
        refs = {a['designator'] for a in result['pending_reviews']}
        self.assertIn('C16', refs)
        plan = json.loads((job.pending[0]/'approval.json').read_text(encoding='utf8'))
        choice, _ = session.make_selection(plan, groups=['basic-C16'], reviews=['C16'])
        choice['acknowledged_reviews'].clear()
        choice.pop('selection_sha256')
        choice['selection_sha256'] = fingerprint(choice)
        self.assertEqual(self.post('apply',dict(payload, selection=choice),400)['code'], 'INVALID_SELECTION')
        self.assertFalse((job.pending[0]/'after').exists())

    def test_invalid_token_tamper_and_stale_seal(self):
        job = self.bind()
        _, old = self.proposal()
        _, payload = self.proposal()
        self.post('apply', old, 409)
        self.post('apply', dict(payload, approval_token='incorrect'), 403)
        self.post('apply', dict(payload, project_sha256='another'), 400)
        self.post('apply', dict(payload, selection_sha256='another'), 400)
        self.post('apply', dict(payload, selection=dict(payload['selection'],selected_group_ids=[])), 400)
        folder = job.pending[0]
        (folder/'approval.json').write_bytes(b'{}')
        self.post('apply', payload, 409)
        self.assertFalse((folder/'after').exists())
        self.assertEqual(session.source_digest(self.project), self.digest)

    def test_disk_change_after_plan(self):
        job = self.bind()
        _, payload = self.proposal()
        (self.project/'added').touch()
        folder = job.pending[0]
        self.assertEqual(self.post('apply', payload,409)['code'], 'PROJECT_CHANGED')
        self.assertFalse((folder/'after').exists())
        self.post('apply',payload,409)

    def test_concurrent_apply_and_replay(self):
        job = self.bind()
        _, payload = self.proposal()
        entered, release = threading.Event(), threading.Event()
        def write(copy, approval, *, selection_file):
            self.assertTrue(copy.is_relative_to(self.output))
            self.assertEqual(session.source_digest(copy), self.digest)
            (copy/'marker').touch()
            entered.set()
            self.assertTrue(release.wait(5))
            return Mock()
        with patch.object(job.agent,'apply',side_effect=write) as execute, patch.object(session,'save_receipt'), \
                patch.object(session,'export_reports'), patch.object(session,'generate'), \
                patch.object(session,'result_summary',return_value={'status':'committed'}), ThreadPoolExecutor(1) as pool:
            first = pool.submit(self.post,'apply',payload)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.post('apply',payload,409)['code'], 'BUSY')
            finally:
                release.set()
            self.assertTrue(first.result()['source_unchanged'])
            self.assertEqual(self.post('apply',payload,409)['code'], 'PLAN_EXPIRED')
            execute.assert_called_once()
        self.assertEqual(session.source_digest(self.project), self.digest)

    def test_review_page_tamper_and_missing_token(self):
        job = self.bind()
        _, payload = self.proposal()
        folder = job.pending[0]
        conn = HTTPConnection(self.server.address, timeout=5)
        try:
            conn.request('GET', self.server.base+'review')
            page = conn.getresponse().read().decode()
            self.assertIn(payload['approval_token'], page)
            self.assertNotIn('@@TOKEN@@', page)
            (folder/'review.html').write_bytes(b'changed')
            conn.request('GET', self.server.base+'review')
            self.assertEqual(conn.getresponse().status, 409)
        finally:
            conn.close()
        del payload['approval_token']
        self.post('apply', payload, 403)
        self.assertFalse((folder/'selection.json').exists())

    def test_reparse_point_rejected_before_copy(self):
        original = Path.lstat
        def junction(path):
            info = original(path)
            if path == self.project/'sch':
                return Mock(st_mode=info.st_mode, st_file_attributes=session.stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return info
        with patch.object(Path, 'lstat', junction):
            self.assertEqual(self.post('upgrade', status=400)['code'], 'UNSAFE_LINK')
        self.assertFalse(self.output.exists())

    def test_diagnostic_requires_binding_and_local_headers(self):
        for route in ('diagnose', 'counterexample'):
            self.assertEqual(self.post(route, status=403, **{'Content-Length':'0'})['code'], 'BIND_REQUIRED')
        self.bind()
        for route in ('diagnose', 'counterexample'):
            self.post(route, status=403, Origin='https://client')
            self.post(route, {'ignore':True}, 400)
            with self.server.lock:
                self.post(route, status=409, **{'Content-Length':'0'})

    def test_counterexamples_are_physical_and_read_only(self):
        job = self.bind()
        self.proposal()
        before = (job.pending, job.approval_token, job.result)
        info = self.post('diagnose')
        self.assertEqual(len(info['components']), 72)
        self.assertIn('反馈前馈', info['components']['C13']['protection'])
        self.assertEqual(info['regulators'][0]['pins']['FB'], 'DCDC_FB')
        cards = self.post('counterexample', {'limits':inputs('joint')})['cards']
        values = {x['code']: x['values'] for x in cards}
        for code, ref in [('POLARIZED_CAP_PROTECTED','C10'), ('PRECISION_RESISTOR_PROTECTED','R15'),
                          ('DIVIDER_TOPOLOGY_UNVERIFIED','C13'), ('OUTPUT_RAIL_LIMIT_EXCEEDED','U1')]:
            self.assertTrue(any(x['code']==code and ref in x['refs'] and x['status']=='BLOCKED' for x in cards))
        divider = values['DIVIDER_TOPOLOGY_UNVERIFIED']
        self.assertAlmostEqual(divider['actual_v'], 1.463, places=3)
        self.assertEqual(divider['target_v'], 3.32)
        pin = values['PIN_ABS_MAX_EXCEEDED']
        self.assertEqual(pin['absolute_max_v'], {'VIN':17, 'EN':17, 'FB':6})
        self.assertEqual(pin['applied_v'], 18)
        checks = values['POWER_COMPATIBILITY']['checks']
        self.assertAlmostEqual(checks['switching_freq_and_inductor_ripple']['ratio'], 7/3)
        self.assertEqual([round(v/1000) for v in checks['feedforward_compensation_shift']['zero_hz']], [229,106])
        self.assertEqual([round(v,4) for v in checks['worst_case_vout_window']['new_window_v']], [3.2008,3.4424])
        self.assertEqual(before, (job.pending, job.approval_token, job.result))
        self.assertEqual(session.source_digest(self.project), self.digest)
        self.assertFalse(job.bridge.mock_calls or job.router.mock_calls)

    def test_all_saved_outlines_match_node(self):
        pages = sorted((ROOT/'examples').glob('*/pcb/*.epcb2'))
        self.assertEqual(len(pages), 10)
        for i, page in enumerate(pages):
            file = session.FileInventory(page)
            js = json.loads(subprocess.check_output(['node', str(ROOT/'tests/outline.cjs')],
                                                     input=file.inventory_log.encode()))
            self.assertEqual(js['outline'], file.scan['outline'])
            self.assertEqual(js['outline_reason'], file.scan['outline_reason'])
            self.assertEqual(bool(js['outline']), i >= 4)
            if i >= 4:
                self.assertEqual(len(js['outline']), 18)
            self.assertNotIn('"type": "BLOB"', file.inventory_log)

    def test_bottom_and_custom_layer_and_safe_fallback(self):
        for path, reason in [([0,0,'L',10,0,10,10,0,0], None), ([0,0,'ARC',10,0,10,10,0,0], 'UNSUPPORTED_PATH'),
                             ([0,0,'L',10,0,10,10,0,1], 'OPEN_OR_DEGENERATE')]:
            rows = [('DOCHEAD',dict(docType='PCB',uuid='p')), ('LAYER',dict(layerId=88, layerType='OUTLINE')),
                    ('POLY',dict(layerId=88,path=path)), ('POLY',dict(layerId=1,path=['unrelated_copper'])),
                    ('COMPONENT',dict(attrs={'Designator':'U1'}, x=2,y=1,angle=90,layerId=2))]
            data = ''.join(json.dumps(dict(type=k,id=str(i)))+'||'+json.dumps(v)+'|\n' for i,(k,v) in enumerate(rows))
            page = self.root/'test.epcb2'
            page.write_text(data, encoding='utf8')
            file = session.FileInventory(page)
            self.assertNotIn('unrelated_copper', file.inventory_log)
            js = json.loads(subprocess.check_output(['node', str(ROOT/'tests/outline.cjs')],input=data.encode()))
            self.assertEqual(js['layer'], 2)
            self.assertEqual(file.all_rows[0]['layer'], 2)
            self.assertEqual(js['outline_reason'], reason)
            self.assertEqual(js['outline'], file.scan['outline'])

    def test_verified_map_requires_bound_commit(self):
        self.assertEqual(self.post('snapshot', status=403)['code'], 'BIND_REQUIRED')
        job = self.bind()
        self.assertEqual(self.post('snapshot'), {'verified': False})
        job.verified_map = dict(verified=True, written_targets={'C1': 'C14663'})
        job.result = {'verified': False}
        self.assertEqual(self.post('snapshot'), {'verified': False})
        job.result = {'verified': True}
        self.assertEqual(self.post('snapshot'), job.verified_map)
        self.post('snapshot', status=403, Origin='https://client')
        with self.server.lock:
            self.post('snapshot', status=409)

    def test_rounded_rect_arc_outlines_and_unbound_auxiliary_pcb(self):
        # 1. Rounded rect 'R' and closed 'ARC' outlines produce valid polygons
        for path in (['R', 0, 100, 200, 100, 0, 10],
                     [100, 0, 'L', 100, 80, 'ARC', 90, 80, 100, 'L', 0, 100, 'L', 0, 0, 'L', 100, 0]):
            rows = [('DOCHEAD', dict(docType='PCB', uuid='p')), ('LAYER', dict(layerId=11, layerType='OUTLINE')),
                    ('POLY', dict(layerId=11, path=path)), ('COMPONENT', dict(attrs={'Designator': 'U1'}, x=50, y=50, angle=0, layerId=1))]
            page = self.root / 'arc_test.epcb2'
            page.write_text(''.join(json.dumps(dict(type=k, id=str(i))) + '||' + json.dumps(v) + '|\n'
                                    for i, (k, v) in enumerate(rows)), encoding='utf8')
            inv = session.FileInventory(page)
            self.assertIsNone(inv.scan['outline_reason'])
            self.assertGreaterEqual(len(inv.scan['outline']), 16)
        # 2. Multi-PCB project with an unbound auxiliary PCB (board == '') binds the sole primary PCB
        aux_proj = self.root / 'aux_proj'
        shutil.copytree(self.project, aux_proj)
        manifest = next(aux_proj.glob('*.eprj3'))
        data = json.loads(manifest.read_text(encoding='utf-8-sig'))
        data['profile']['pcbs']['aux_empty_uuid'] = dict(title='PCB_AUX', board='', uuid='aux_empty_uuid')
        manifest.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        (aux_proj / 'pcb' / 'PCB_AUX.epcb2').write_text(
            '{"type":"DOCHEAD","id":"1"}||{"docType":"PCB","uuid":"aux_empty_uuid"}|\n', encoding='utf-8')
        job = session.Job.saved(aux_proj, self.root / 'aux_out')
        self.assertEqual(job.page.name, 'PCB1.epcb2')
        upgraded = session.FileInventory(aux_proj / 'pcb' / 'PCB1.epcb2').upgrade({'pcb': job.scan['id']})
        self.assertEqual(upgraded.page, job.page)
