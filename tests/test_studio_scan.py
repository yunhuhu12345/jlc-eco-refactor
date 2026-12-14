"""Offline inventory, snapshot package compatibility and host adapter tests."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_studio_extension as extension
from jlc_eco_refactor.workbench_history import _pcb_inventory


class StudioScanTests(unittest.TestCase):
    def test_standalone_page_integrity(self):
        page = extension.scan_html()
        code = page.split('<script>')[1].split('</script>')[0]
        digest = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", page)
        self.assertIn('type="application/json">[]</script>', page)
        self.assertNotIn('@@', page)
        self.assertNotIn('case9_revb', page)

    def test_scan_only_package(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'scan.eext'
            extension.build([], out, scan=True)
            with ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(set(z.namelist()), {'extension.json', 'boards/scan.html', 'dist/index.js', 'LICENSE'})
                self.assertEqual(z.read('boards/scan.html').decode(), extension.scan_html())
                menus = json.loads(z.read('extension.json'))['headerMenus']
                self.assertEqual(set(menus), {'pcb'})
                self.assertEqual(menus['pcb'][0]['menuItems'][0]['registerFn'], 'openScan')
                self.assertIn(b'/boards/scan.html', z.read('dist/index.js'))
            with self.assertRaises(FileExistsError):
                extension.build([], out, scan=True)

    def test_scan_plus_frozen_plan(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'mixed.eext'
            extension.build([('Demo', ROOT / 'benchmarks/v0.13_release/approval.json', '-', '-', '-')], out, scan=True)
            with ZipFile(out) as z:
                menus = json.loads(z.read('extension.json'))['headerMenus']
                self.assertEqual([len(menus[k][0]['menuItems']) for k in ('pcb','sch','home')], [2,1,1])

    @unittest.skipUnless(shutil.which('node'), 'Node required for browser logic')
    def test_node_parser_and_host_adapter(self):
        boards = sorted((ROOT / 'examples').glob('case*/pcb/PCB1.epcb2'))
        self.assertGreaterEqual(len(boards), 10)
        result = subprocess.run(['node', str(ROOT / 'tests/studio_scan.cjs'), *[p.parents[1].name for p in boards]],
                                capture_output=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        inventories = json.loads(result.stdout)
        self.assertEqual(len(inventories), len(boards))
        for path, rows in zip(boards, inventories):
            with self.subTest(board=path.parents[1].name):
                self.assertEqual(dict(rows), _pcb_inventory(path))

    @unittest.skipUnless(shutil.which('node'), 'Node required for simulated host')
    def test_pcb_menu_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'both.eext'
            extension.build([('Demo', ROOT / 'benchmarks/v0.13_release/approval.json', '-', '-', '-')], out, scan=True)
            with ZipFile(out) as z:
                manifest = json.loads(z.read('extension.json'))
                items = manifest['headerMenus']['pcb'][0]['menuItems']
                self.assertEqual([m['registerFn'] for m in items], ['openScan', 'openBoard1'])
                entry = z.read('dist/index.js').decode()
                code = "const calls=[]; const eda={sys_IFrame:{openIFrame(...a){calls.push(a)}}};\n" + entry
                code += "\nedaEsbuildExportName.openScan();edaEsbuildExportName.openBoard1();console.log(JSON.stringify(calls));"
                result = subprocess.run(['node'],input=code,capture_output=True,encoding='utf-8',timeout=10,check=True)
                calls = json.loads(result.stdout)
                self.assertEqual([args[0] for args in calls], ['/boards/scan.html','/boards/1.html'])
                self.assertNotEqual(calls[0][3], calls[1][3])
                for args in calls:
                    self.assertIn(args[0][1:], z.namelist())
