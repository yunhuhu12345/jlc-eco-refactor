"""Local companion tests. No EDA processes or external services."""
import copy
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import cunjin as cj


class TestBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = ROOT / 'examples/case9_revb_4layer_stm32_dual_bus_node'
        page, = (cls.root / 'pcb').rglob('*.epcb2')
        inventory = cj._pcb_inventory(page)
        rows = []
        for (_, doc, ref), (x, y, layer, angle) in cj.Board.capture([page], []).placement.items():
            rows.append(dict(ref=ref, x=x+1e-9, y=y, layer=layer, angle=angle-360,
                             sku=inventory.get(ref) or ''))
        cls.live = dict(id=doc, rows=rows)

    def test_rotation_and_rounding(self):
        self.assertEqual(len(self.live['rows']), 72)
        cj.check_board(self.root, self.live)

    def test_reject_changed_or_duplicate_parts(self):
        for key, value in [('x', -100000), ('angle', float('nan')), ('sku', 'wrong'),
                           ('ref', self.live['rows'][1]['ref']), ('layer', -8)]:
            live = copy.deepcopy(self.live)
            live['rows'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                cj.check_board(self.root, live)

    def test_wrong_pcb(self):
        with self.assertRaises(ValueError):
            cj.check_board(self.root, dict(self.live, id='other'))

    def test_limits(self):
        self.assertEqual(cj.rail_limits(' VIN =12.6\n\nVCC=3.5'), {'VIN':12.6, 'VCC':3.5})
        for text in ['a=0', 'VIN', '=5', 'VIN=5\nVIN=3.3', 'a=nan', 'a=inf', 'a=12V']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                cj.rail_limits(text)


class TestApproval(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.approval = self.folder / 'approval.json'
        self.approval.write_bytes(b'{}')
        job = self.job = object.__new__(cj.Job)
        job.agent = Mock()
        job.pending = (self.folder, 'seal', sha256(b'{}').digest())
        job.duplicate = Mock()
        job.read = Mock(return_value={'id':'a'})
        job.scan, job.root, job.digest = job.read(), self.folder, 'original'
        self.payload = dict(confirmed=True, selection=json.dumps({'plan_sha256':'seal'}))

    def test_changed_disk_or_tab(self):
        with patch.object(cj, 'source_digest', return_value='changed'), self.assertRaises(ValueError):
            self.job.fresh()
        self.job.read.return_value = {'id':'b'}
        with self.assertRaises(ValueError):
            self.job.fresh()

    def test_requires_explicit_confirmation_and_matching_plan(self):
        for payload in [dict(self.payload, confirmed=1), dict(self.payload, confirmed=False),
                        dict(self.payload, selection='{"plan_sha256":"old"}')]:
            with self.assertRaises(ValueError):
                self.job.apply(payload)
        self.job.agent.apply.assert_not_called()

    def test_reject_edited_approval(self):
        self.approval.write_bytes(b'{ }')
        with self.assertRaisesRegex(ValueError, '审批单已变化'):
            self.job.apply(self.payload)
        self.job.duplicate.assert_not_called()

    def test_reject_empty_groups(self):
        with patch.object(cj, 'load_selection', return_value=Mock(groups=[])), self.assertRaises(ValueError):
            self.job.apply(self.payload)
        self.job.duplicate.assert_not_called()

    def test_consumed_on_apply_error(self):
        self.job.agent.apply.side_effect = RuntimeError('apply failed')
        decision = Mock(groups=['basic-C1'], plan={'plan_sha256':'seal'})
        with patch.object(cj, 'load_selection', return_value=decision), patch.object(cj, 'source_digest', return_value='original'):
            with self.assertRaises(RuntimeError):
                self.job.apply(self.payload)
            with self.assertRaises(ValueError):
                self.job.apply(self.payload)
        self.job.agent.apply.assert_called_once_with(self.folder/'after', self.approval,
                                                     selection_file=self.folder/'selection.json')


class TestPanel(unittest.TestCase):
    def setUp(self):
        self.job = Mock(scan={'id':'pcb1', 'projectId':'proj', 'name':'</script>'},
                        digest='abc', manifest='board', pending=None, result=None)
        self.job.plan.return_value = {'groups':0}
        server = self.server = cj.panel(self.job)
        thread = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, path, method='GET', origin=None):
        conn = HTTPConnection(self.server.address, timeout=3)
        try:
            headers = {'Origin':origin or 'http://'+self.server.address,
                       'X-Cunjin':'1', 'Content-Type':'application/json'}
            conn.request(method, self.server.base+path, '{"limits":"","swap":""}', headers)
            resp = conn.getresponse()
            return resp.status, resp.read().decode()
        finally:
            conn.close()

    def test_bound_page(self):
        self.assertEqual(self.request('?pcb=pcb1&project=wrong')[0], 409)
        status, html = self.request('?pcb=pcb1&project=proj')
        self.assertEqual(status, 200)
        self.assertNotIn('@@SESSION@@', html)
        self.assertIn(r'\u003c/script>', html)
        script = html.split('<script>', 1)[1].split('</script>', 1)[0]
        self.assertIn('sha256-'+cj.b64encode(sha256(script.encode()).digest()).decode(), html)

    def test_no_get_write_or_foreign_origin(self):
        self.assertEqual(self.request('apply')[0], 404)
        self.assertEqual(self.request('apply', 'POST', 'https://example.invalid')[0], 403)
        self.job.apply.assert_not_called()

    def test_busy_and_plan(self):
        with self.server.lock:
            self.assertEqual(self.request('plan', 'POST')[0], 409)
        self.assertEqual(self.request('plan', 'POST')[0], 200)
        self.job.plan.assert_called_once_with('', '')
