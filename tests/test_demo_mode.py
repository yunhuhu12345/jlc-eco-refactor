"""Exercise the real packaged design and loopback server without EDA or user settings."""
from contextlib import ExitStack, redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import sys
import threading
import unittest
from unittest.mock import patch

import test_agent_desk as chat
import test_studio_session as fixtures
from cunjin import agent_desk, byok, session
import cunjin


class DemoTests(unittest.TestCase):
    post = fixtures.SessionTests.post
    get = chat.Chat.get

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for module, entry in [(cunjin, 'LcedaCliBridge'), (session, 'LcedaCliBridge'),
                              (agent_desk.llm_router, 'LlmRouter'), (byok, 'PrivateStore'),
                              (agent_desk.llm_router, 'load_model_configs'), (cunjin, 'Market'),
                              (session, 'catalog_request'), (cunjin, 'query_board')]:
            forbidden = stack.enter_context(patch.object(module, entry, side_effect=AssertionError(entry)))
            self.addCleanup(forbidden.assert_not_called)
        job = session.DemoJob()
        self.addCleanup(lambda: self.assertEqual(session.source_digest(job.root), job.digest))
        self.server = stack.enter_context(cunjin.panel(job))
        thread = threading.Thread(target=self.server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def test_entry_and_browser_fallback(self):
        for error in (None, OSError('no browser')):
            output = StringIO()
            with patch.object(sys, 'argv', ['cunjin.py', '--demo']), redirect_stdout(output), \
                    patch.object(cunjin.webbrowser, 'open', return_value=False, side_effect=error), \
                    patch.object(cunjin.ThreadingHTTPServer, 'handle_request', side_effect=KeyboardInterrupt), \
                    patch.object(cunjin, 'panel', wraps=cunjin.panel) as start:
                with self.assertRaises(KeyboardInterrupt):
                    cunjin.main()
                self.assertIsInstance(start.call_args.args[0], session.DemoJob)
                self.assertEqual(start.call_args.kwargs, {})
            self.assertIn('http://127.0.0.1:', output.getvalue())
            self.assertIn('复制', output.getvalue())

    def test_read_only_project(self):
        conn = HTTPConnection(self.server.address, timeout=5)
        self.addCleanup(conn.close)
        conn.request('GET', self.server.base)
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        html = response.read().decode()
        self.assertIn('"demo": true', html)
        self.assertIn('演示模式 · 只读 · 无需 EDA · 云端 ¥0', html)
        self.assertTrue(self.server.job.geometry['outline'])
        info = self.post('agent/brief')
        self.assertEqual((info['layers'], info['components']), (4, 72))
        self.assertEqual({c['ref'] for c in info['regulators']}, {'U1','U2','U5','U6','U7','U8','U9'})
        self.assertTrue(self.post('diagnose')['read_only'])
        cards = self.post('counterexample')['cards']
        self.assertIn('POWER_COMPATIBILITY', {c['code'] for c in cards})
        for ref in ['C13', 'U1', 'U2', 'U5', 'U9']:
            answer = self.post('agent/chat', dict(question=f'@{ref} 为什么不能改？'))
            self.assertIn(ref, answer['explanation_zh'])
            self.assertEqual((answer['status'], answer['model_calls']), ('answer', 0))
        cost = self.post('agent/chat', dict(question='这块板最贵的是什么？怎么省钱？'))
        self.assertEqual((cost['status'], cost['model_calls']), ('answer', 0))
        self.assertIn('扩展库阻容', cost['explanation_zh'])
        prot = self.post('agent/chat', dict(question='查看全板保护区'))
        self.assertEqual((prot['status'], prot['cards']), ('answer', []))
        proof = self.post('agent/chat', dict(question='演练物理反证'))
        self.assertTrue(proof['cards'])
        conn2 = HTTPConnection(self.server.address, timeout=5)
        self.addCleanup(conn2.close)
        conn2.request('GET', self.server.base + 'review')
        r404 = conn2.getresponse()
        self.assertEqual(r404.status, 404)
        self.assertIn('暂无待审批方案', r404.read().decode())
        for mode in ['hand_solder', 'jlc_smt']:
            result = self.post('trial', dict(mode=mode, boards=3))
            self.assertEqual(result['mode'], mode)
            self.assertTrue(result['after'])

    def test_demo_deny_by_default(self):
        self.post('agent/brief', status=403, Origin='https://client')
        self.get('models', 403, **{'X-Cunjin': '0'})
        with self.server.lock:
            self.post('trial', status=409)
        for route in ['plan', 'apply', 'upgrade', 'catalog', 'quote', 'agent/cancel', 'review/prices']:
            result = self.post(route, status=403)
            self.assertEqual(result['code'], 'DEMO_READ_ONLY')
            self.assertIn('scripts/CunJin.cmd', result['error'])
        for q in ['全板降本', '请写板', '评估 U2 平替', '帮我把阻容都换成基础库']:
            self.post('agent/chat', dict(question=q, confirmed_rails=True), 403)
        for action in [self.server.job.plan, self.server.job.apply, self.server.job.duplicate]:
            with self.assertRaises(session.SessionError):
                action({})
        self.assertIsNone(self.server.job.output)
        self.assertIsNone(self.server.job.bridge)

    def test_byok_is_memory_only_even_with_explicit_cloud_consent(self):
        self.assertEqual(len(self.get('presets')), 11)
        self.assertEqual([r['id'] for r in self.get('models')], ['offline'])
        payload = dict(vendor='custom', model='demo', api_key='temporary-fixture', base_url='https://demo.invalid/v1')
        self.post('agent/models', dict(payload, storage='local'), 403)
        added = self.post('agent/models', payload)
        self.assertEqual(added['storage'], 'memory')
        self.assertNotIn('temporary-fixture', str(self.get('models')))
        result = self.post('agent/chat', dict(question='全板降本', model_id=added['id'],
                                              confirmed_cloud=True, confirmed_rails=True), 403)
        self.assertIn('不会改板或扣费', result['error'])
        self.assertEqual(self.get()['status'], 'idle')
        self.assertTrue(self.post('agent/models/delete', dict(id=added['id']))['removed'])
