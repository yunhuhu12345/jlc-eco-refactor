"""寸金 local companion. One saved EDA session, one-use approvals, new copies only."""
from __future__ import annotations

import argparse
from getpass import getpass
from cunjin_market import Market, query_board, Catalog, catalog_ids
from base64 import b64encode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'src'))
from build_studio_extension import scan_html
from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from cunjin_parts import eligible_sources, alternatives, lookup_links, identify_model, restock, review_parts
from jlc_eco_refactor.eco_equivalence import Board
from jlc_eco_refactor.eprj3_parser import ProjectSnapshot, resolve_eprj3_dir, parse_v3_log_stream
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, result_summary, parse_chip_swap_arg
from jlc_eco_refactor.report_export import save_receipt, export_reports, write_artifact
from jlc_eco_refactor.review import load_selection
from jlc_eco_refactor.workbench import generate
from jlc_eco_refactor.workbench_history import _pcb_inventory


def rail_limits(text):
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, sep, value = line.rpartition('=')
        name = name.strip()
        if not name or not sep or name in result:
            raise ValueError('供电上界应每行写一个网络，格式 NET=V，不可重复。')
        try:
            voltage = float(value.strip())
        except ValueError:
            raise ValueError(f'{name} 的上界应填写数字，单位为 V。') from None
        if not 0 < abs(voltage) < 1000:
            raise ValueError('供电上界无效，请填写确切工作电压上界。')
        result[name] = voltage
    return result


def check_board(root, live):
    pages = list((root / 'pcb').rglob('*.epcb2'))
    if len(pages) != 1 or not list((root / 'sch').rglob('*.esch2')):
        raise ValueError('当前联动模式需要一个 PCB 文档及其原理图。多板工程可使用独立盘点。')
    positions = Board.capture(pages, []).placement
    inventory = _pcb_inventory(pages[0])
    if (not live['rows'] or len(positions) != len(live['rows'])
            or len({p['ref'] for p in live['rows']}) != len(positions)):
        raise ValueError('PCB 数量或器件数量发生变化，请保存后重新启动。')
    for part in live['rows']:
        ref = part['ref']
        pos = positions.get((pages[0], live['id'], ref))
        if not pos or (inventory.get(ref) or '') != part['sku']:
            raise ValueError(f'{ref} 与磁盘 PCB 身份或料号不一致，请保存后重新启动。')
        if (part['layer'] != pos[2] or not all(type(part.get(k)) in (int, float) and math.isfinite(part[k])
                                             for k in ('x', 'y', 'angle'))
                or not math.isclose(part['x'], pos[0], rel_tol=0, abs_tol=1e-6)
                or not math.isclose(part['y'], pos[1], rel_tol=0, abs_tol=1e-6)
                or abs(math.remainder(part['angle']-pos[3], 360)) > 1e-6):
            raise ValueError(f'{ref} 的位置、层或角度与磁盘不符，请保存后重新启动。')


PASSIVE_FIELDS = ('Supplier Part', 'JLCPCB Part Class', 'Manufacturer Part', 'Value', 'Supplier Footprint', 'Footprint', 'Tolerance', 'Temperature Coefficient', 'Voltage Rated', 'Voltage Rating', 'Voltage-Supply(Max)', 'Power(Watts)', 'Operating Temperature', 'Type')


def passive_facts(path, scan, *, docs=None):
    """Saved PCB facts for read-only screening. Never used to authorize changes."""
    if docs is None:
        docs = parse_v3_log_stream(path.read_text(encoding='utf-8-sig'))
    board, = [d for d in docs if d.doc_type == 'PCB']
    if board.doc_uuid != scan['id']:
        return []
    devices, attrs, pads, conflicts = {}, {}, {}, set()
    footprints = {}
    for doc in docs:
        if doc.doc_type == 'FOOTPRINT':
            for (kind, _), (_, value) in doc.records.items():
                if kind == 'META':
                    m = re.fullmatch(r'([a-f0-9]{32})\|0819f05c4eef4c71ace90d822a990e87',str(value.get('source')))
                    footprints[doc.doc_uuid] = m[1] if m and doc.doc_uuid not in footprints else ''
        if doc.doc_type == 'DEVICE':
            for (kind, _), (_, value) in doc.records.items():
                if kind == 'META':
                    if doc.doc_uuid in devices:
                        return []
                    devices[doc.doc_uuid] = value.get('attributes') or {}
    for (kind, uid), (_, value) in board.records.items():
        if kind == 'ATTR':
            parent, key = value['parentId'], value['key']
            fields = attrs.setdefault(parent, {})
            if key in fields and fields[key] != value.get('value'):
                conflicts.add(parent)
            fields[key] = value.get('value')
        elif kind == 'PAD_NET':
            try:
                pad_id = json.loads(uid)
            except ValueError:
                continue
            if not isinstance(pad_id, list) or len(pad_id) != 4 or pad_id[0] != 'PAD_NET':
                continue
            _, parent, pin, _ = pad_id
            pads.setdefault(parent, []).append([str(pin), str(value.get('padNet') or '').strip()])
    live = {row['ref']:row for row in scan['rows']}
    result = []
    for (kind, uid), (_, component) in board.records.items():
        if kind != 'COMPONENT':
            continue
        a = {**(component.get('attrs') or {}), **attrs.get(uid,{})}
        ref = str(a.get('Designator') or '').strip().upper()
        if not re.fullmatch(r'[RC][0-9]+',ref) or ref not in live:
            continue
        d = devices.get(a.get('Device'), {})
        specs = {k:d[k].strip() if isinstance(d.get(k),str) else '' for k in PASSIVE_FIELDS}
        code = specs['Supplier Part']
        if not code or live[ref]['sku'] != code:
            continue
        conflict = uid in conflicts or any(a.get(k) is not None and str(a[k]).strip()!=specs[k] for k in PASSIVE_FIELDS)
        result.append(dict(ref=ref, sku=code, attrs=specs, libraryFP=footprints.get(specs['Footprint'],''), conflict=conflict, pads=sorted(pads.get(uid,[]))))
    return result


def source_digest(root):
    if any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)() for p in root.rglob('*')):
        raise ValueError('工程目录中存在链接，请使用独立工程副本。')
    return ProjectSnapshot(root).compute_tree_digest()


class Job:
    def __init__(self, bridge, session, output):
        self.bridge = bridge
        self.agent = EcoRefactorAgent(bridge=bridge)
        self.session = session['sessionId']
        self.root, self.manifest = resolve_eprj3_dir(session['path'])
        if len(list(self.root.glob('*.eprj3'))) != 1 or output.resolve().is_relative_to(self.root):
            raise ValueError('请使用独立单工程目录，输出须在工程外。')
        self.digest = source_digest(self.root)
        self.scan = self.read()
        check_board(self.root, self.scan)
        self.passives = passive_facts(next((self.root/'pcb').rglob('*.epcb2')), self.scan)
        self.sources = eligible_sources(self.scan,self.passives)
        self.catalog = Catalog(catalog_ids(next((self.root/'pcb').rglob('*.epcb2'))),
                               lambda codes: lookup_links(self.bridge, self.session, codes))
        self.output = output.resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.pending = None
        self.result = None

    def read(self):
        code = (HERE/'studio_scan.js').read_text(encoding='utf8').split('if (typeof module')[0]
        return self.bridge.invoke_js(self.session, code + '\nreturn await pcbScan.live(eda);')

    def fresh(self):
        if self.read() != self.scan or source_digest(self.root) != self.digest:
            raise ValueError('工程或当前 PCB 已变化。请保存工程并重新启动寸金。')

    def duplicate(self, path):
        self.fresh()
        shutil.copytree(self.root, path, symlinks=True)
        if source_digest(path) != self.digest:
            raise ValueError('复制期间工程内容变化，已停止。')

    def plan(self, text, swap=''):
        limits = rail_limits(text)
        if swap and not re.fullmatch(r'U\d+:C\d+(?::vref=\d+(?:\.\d+)?(?:,vout=\d+(?:\.\d+)?)?)?',swap):
            raise ValueError('芯片目标格式为 U位号:C编号，可附加 :vref=数值,vout=数值。')
        self.pending = self.result = None
        folder = Path(tempfile.mkdtemp(prefix='ECO-', dir=self.output))
        before = folder/'before'
        self.duplicate(before)
        plan = self.agent.plan(before, use_offline_heuristic=True, rail_limits=limits,
                               chip_swaps=[parse_chip_swap_arg(swap)] if swap else [], preserve_pours=not swap)
        if plan['project_sha256'] != self.digest:
            raise ValueError('审批单与盘点工程不符。')
        self.fresh()
        approval = folder/'approval.json'
        write_artifact(approval,json.dumps(plan,ensure_ascii=False,indent=2))
        generate(approval,before,folder/'review.html')
        self.pending = (folder, plan['plan_sha256'], sha256(approval.read_bytes()).digest())
        return {'groups':len(plan['approval_groups']), 'risks':plan['intercepted_risks'], 'plan':plan['plan_sha256']}

    def apply(self, payload):
        if not self.pending or payload.get('confirmed') is not True:
            raise ValueError('请先生成方案并确认写入新副本。')
        folder, seal, approval_digest = self.pending
        choice = payload['selection']
        if not isinstance(choice,str) or json.loads(choice)['plan_sha256'] != seal:
            raise ValueError('已更换方案，请重新审阅。')
        approval = folder/'approval.json'
        if sha256(approval.read_bytes()).digest() != approval_digest:
            raise ValueError('审批单已变化，请重新规划。')
        selected = folder/'selection.json'
        write_artifact(selected,choice)
        decision = load_selection(approval,selected)
        if not decision.groups or decision.plan['plan_sha256'] != seal:
            raise ValueError('选择单无效或未选择任何组。')
        after = folder/'after'
        self.pending = None
        self.duplicate(after)
        self.fresh()
        if sha256(approval.read_bytes()).digest() != approval_digest or selected.read_bytes() != choice.encode():
            raise ValueError('审批单或选择单已变化，请重新规划。')
        report = self.agent.apply(after,approval,selection_file=selected)
        status = result_summary(report)
        receipt = folder/'receipt.json'
        status.update(folder=str(folder), source_unchanged=False)
        try:
            save_receipt(receipt,report,'')
            export_reports(report,argparse.Namespace(html_out=folder/'report.html',bom_diff_out=folder/'diff.csv'))
            if status['status']=='committed':
                generate(approval,folder/'before',folder/'verified.html',receipt,after)
                status['verified'] = True
        except Exception as exc:
            status['export_error'] = str(exc)
        try:
            status['source_unchanged'] = source_digest(self.root) == self.digest
        except (OSError, ValueError) as exc:
            status['source_error'] = str(exc)
        self.result = status
        return status


def paired_page(html, script):
    old = html.split('<script>',1)[1].split('</script>',1)[0]
    marker = '})();'
    body, sep, tail = old.rpartition(marker)
    if not sep:
        raise ValueError('模板缺少应用入口')
    new = body + '\n' + script + '\n' + sep + tail
    def digest(s):
        return b64encode(sha256(s.encode()).digest()).decode()
    return html.replace(old,new,1).replace(digest(old),digest(new),1).replace("default-src 'none';", "default-src 'none'; connect-src 'self';",1)


INVENTORY_FIELDS = frozenset(PASSIVE_FIELDS + (
    'Designator', 'Device', 'DeviceName', 'Add into BOM', 'Manufacturer', 'Brand', '品牌',
    '制造商', '厂商', '制造商型号', '型号', 'MPN', 'Category', '分类', '器件类别', 'Name',
    'Origin Footprint', 'Package', '封装', 'LCSC Part Name', 'Function', 'Description', '描述'))


def inventory_log(path):
    """Keep ticket history and tombstones, omit copper, models and unrelated attributes."""
    lines = []
    doc = None
    def select(data, keys):
        return {k: v for k, v in data.items() if k in keys}
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            head, sep, body = line.partition('||')
            if not sep:
                raise ValueError('PCB 文件格式不完整。')
            header = select(json.loads(head), ('type', 'id', 'ticket'))
            kind = header['type']
            if kind in ('DOCHEAD', 'DOCTYPE'):
                data = select(json.loads(body.strip().removesuffix('|')), ('docType','type','uuid','docUuid'))
                doc = data.get('docType') or data.get('type')
            elif kind == 'DELETE_DOC' and doc:
                doc = data = None
            elif (doc in ('DEVICE','FOOTPRINT') and kind == 'META') or (
                    doc == 'PCB' and kind in ('COMPONENT','ATTR','PAD_NET')):
                raw = body.strip().removesuffix('|').strip()
                data = json.loads(raw) if raw else None
                if data is not None and data != '':
                    if kind == 'META':
                        data = select(data, ('attributes','source','tags','title'))
                        data['attributes'] = select(data.get('attributes') or {}, INVENTORY_FIELDS)
                    elif kind == 'COMPONENT':
                        data = select(data, ('attrs','x','y','angle','layerId'))
                        data['attrs'] = select(data.get('attrs') or {}, INVENTORY_FIELDS)
                    elif kind == 'ATTR':
                        # Keep a superseding record even if its new key is irrelevant.
                        data = select(data, ('parentId','key','value')) if data.get('key') in INVENTORY_FIELDS else None
                    else:
                        data = select(data, ('padNet',))
            else:
                continue
            lines.append(json.dumps(header)+'||'+json.dumps(data)+'|')
    return '\n'.join(lines)


class FileInventory:
    """Read-only .epcb2 launch. Never opens EDA or creates an ECO agent."""
    def __init__(self, path):
        self.manifest = path.resolve(strict=True)
        if self.manifest.suffix.lower() != '.epcb2' or not self.manifest.is_file():
            raise ValueError('请选择已保存的 .epcb2 板页。')
        self.digest = self.fingerprint()
        # Retain only inventory records. The web view uses the same scanner as
        # the extension. Independently derive the server's query allowlist here.
        self.inventory_log = inventory_log(self.manifest)
        docs = parse_v3_log_stream(self.inventory_log)
        pcbs = [d for d in docs if d.doc_type == 'PCB']
        if len(pcbs) != 1 or not pcbs[0].doc_uuid:
            raise ValueError('一个 .epcb2 文件需要包含一张 PCB。')
        pcb = pcbs[0]
        devices = {}
        for doc in docs:
            if doc.doc_type != 'DEVICE':
                continue
            for (kind, _), (_, meta) in doc.records.items():
                if kind == 'META':
                    if doc.doc_uuid in devices:
                        raise ValueError('器件库记录身份不唯一。')
                    devices[doc.doc_uuid] = meta.get('attributes') or {}
        attrs, conflicts = {}, set()
        for (kind, _), (_, item) in pcb.records.items():
            if kind != 'ATTR':
                continue
            parent, key = item['parentId'], item['key']
            fields = attrs.setdefault(parent, {})
            if key in fields and fields[key] != item.get('value'):
                if key == 'Designator':
                    raise ValueError('同一器件存在多个位号。')
                conflicts.add(parent)
            fields[key] = item.get('value')
        rows = []
        self.identities = {}
        self.model_rows = {}
        seen = set()
        for (kind, uid), (_, item) in pcb.records.items():
            if kind != 'COMPONENT':
                continue
            a = {**(item.get('attrs') or {}), **attrs.get(uid,{})}
            ref = str(a.get('Designator') or '').strip().upper()
            if not ref or ref in seen:
                raise ValueError('位号空缺或重复，无法可靠配对。')
            seen.add(ref)
            if uid in conflicts:
                continue
            link = json.loads(a['DeviceName']).get('uuid') if a.get('DeviceName') else None
            if link and a.get('Device') and link != a['Device']:
                continue
            d = devices.get(a.get('Device') or link, {})
            bom = a.get('Add into BOM')
            if bom is None:
                bom = d.get('Add into BOM')
            if not (bom is True or str(bom).strip().lower() == 'yes'):
                continue
            orig = str(d.get('Supplier Part') or '').strip().upper()
            code = orig if a.get('Supplier Part') is None else str(a['Supplier Part']).strip().upper()
            if re.fullmatch(r'C[1-9][0-9]{0,11}', orig) and orig != code:
                continue
            def identity(*keys):
                return next((x[k].strip() for x in (a,d) for k in keys
                             if isinstance(x.get(k),str) and x[k].strip()), '')
            self.identities[ref] = dict(model=identity('Manufacturer Part','制造商型号','MPN','型号'),
                                        brand=identity('Manufacturer','Brand','品牌','制造商','厂商'),
                                        pkg=identity('Supplier Footprint','Origin Footprint','Package','封装'))
            # System-library identification is separate from the priced BOM allowlist.
            known = bool(re.fullmatch(r'C[1-9][0-9]{0,11}', code))
            info = self.identities[ref]
            if info['model'] and info['model'].lower() not in ('n/a', 'none', 'null', 'undefined'):
                self.model_rows[ref] = dict(ref=ref, sku=code if known else '', bom=True, **info)
            if known:
                rows.append(dict(ref=ref, sku=code, bom=True))
        self.scan = dict(id=pcb.doc_uuid,rows=rows)
        self.catalog = Catalog(catalog_ids(self.manifest))
        self.sources = eligible_sources(self.scan, passive_facts(self.manifest, self.scan, docs=docs))
        self.fresh()

    def fingerprint(self):
        h = sha256()
        with self.manifest.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024*1024), b''):
                h.update(chunk)
        return h.hexdigest()

    def fresh(self):
        if self.fingerprint() != self.digest:
            raise ValueError('文件已变化，请把该板页重新拖到寸金启动器。')



class LocalPanel(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self,*args):
        pass  # Never log the per-launch URL or board data.

    def reply(self,data,kind='application/json',status=200):
        if not isinstance(data, bytes):
            data = (json.dumps(data,ensure_ascii=False,allow_nan=False) if kind=='application/json' else data).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"frame-ancestors 'none'")
        if self.route() == 'catalog' and self.headers.get('Origin')=='https://client':
            self.send_header('Access-Control-Allow-Origin','https://client')
            self.send_header('Access-Control-Allow-Methods','POST')
            self.send_header('Access-Control-Allow-Headers','Content-Type, X-Cunjin')
            self.send_header('Vary','Origin')
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        if self.headers.get('Host') == self.server.address and self.path.startswith(self.server.base):
            return self.path[len(self.server.base):]
        return None

    def do_GET(self):
        job = self.server.job
        route = self.route()
        if isinstance(job, FileInventory) and route != '':
            return self.reply({}, status=404)
        if route and route.startswith('?'):
            expected=urlencode({'pcb':job.scan['id'],'project':job.scan['projectId']})
            if route!='?'+expected:
                return self.reply('连接地址与当前工程不匹配，请检查已打开的 PCB。','text/plain',409)
            route=''
        if route=='':
            return self.reply(self.server.home,'text/html')
        pending = job.pending
        if route=='review' and pending:
            text = (pending[0]/'review.html').read_text(encoding='utf8')
            return self.reply(paired_page(text,self.server.review),'text/html')
        result = job.result
        if route=='verified' and result and result.get('verified'):
            return self.reply((Path(result['folder'])/'verified.html').read_bytes(),'text/html')
        if route=='result' and result:
            return self.reply(result)
        self.reply({},status=404)

    def do_OPTIONS(self):
        if self.route()=='catalog' and self.headers.get('Origin')=='https://client':
            return self.reply(b'',status=204)
        self.reply({},status=403)

    def read_request(self, catalog):
        limit = 8192 if catalog else 1_000_000
        transfers = self.headers.get_all('Transfer-Encoding', [])
        lengths = self.headers.get_all('Content-Length', [])
        if not transfers:
            if len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,9}', lengths[0]):
                raise ValueError('请求长度无效')
            length = int(lengths[0])
            if not 0 < length <= limit:
                raise ValueError('请求大小超出范围')
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError('请求不完整')
            return data
        if not catalog or len(transfers) != 1 or transfers[0].lower() != 'chunked' or lengths:
            raise ValueError('不支持的请求格式')
        # EDA may stream a POST without supplying a Content-Length.
        body = bytearray()
        for index in range(129):
            header = self.rfile.readline(32)
            if not re.fullmatch(rb'[0-9A-Fa-f]{1,8}\r\n',header):
                raise ValueError('查价请求分块格式无效')
            size = int(header,16)
            if index == 128 and size:
                break
            if len(body)+size > limit:
                raise ValueError('请求大小超出范围')
            body.extend(self.rfile.read(size))
            if self.rfile.read(2)!=b'\r\n':
                raise ValueError('查价请求不完整')
            if not size:
                return body
        raise ValueError('查价请求分块过多')

    def do_POST(self):
        route = self.route()
        origin = self.headers.get('Origin')
        native = route=='catalog' and origin=='https://client'
        if (route not in ('plan','apply','quote','catalog') or (not native and origin!='http://'+self.server.address)
                or self.headers.get('Content-Type')!='application/json' or self.headers.get('X-Cunjin')!='1'):
            return self.reply({},status=403)
        file_only = isinstance(self.server.job, FileInventory)
        if file_only and (route != 'catalog' or native):
            return self.reply({},status=403)
        if not self.server.lock.acquire(blocking=False):
            return self.reply({'error':'当前任务尚未结束，请勿重复提交。'},status=409)
        try:
            request=json.loads(self.read_request(route=='catalog'))
            job=self.server.job
            if route == 'catalog' and isinstance(request,dict) and ('restock' in request or 'reviewPart' in request):
                if (native or 'pcb' in request or 'project' in request) and (
                        file_only or request.get('pcb') != job.scan['id'] or request.get('project') != job.scan['projectId']):
                    raise ValueError('请重新连接当前 PCB。')
                result = review_parts(job, request) if 'reviewPart' in request else restock(job, request, PASSIVE_FIELDS)
            elif file_only and isinstance(request, dict) and set(request) == {'identify','confirmed'}:
                result = identify_model(job, request)
                job.fresh()
            elif file_only:
                if not isinstance(request, dict) or set(request) - {'codes','confirmed','productId'}:
                    raise ValueError('单板模式只支持当前文件的料号查价。')
                result=query_board(job, job.catalog, request)
                job.fresh()
            elif route=='catalog':
                # The desktop client can also send a loopback Origin.
                paired = native or 'pcb' in request or 'project' in request or 'Transfer-Encoding' in self.headers
                if paired and (request.get('pcb')!=job.scan['id'] or request.get('project')!=job.scan['projectId']):
                    raise ValueError('连接地址与当前 PCB 不匹配。')
                if request.get('factsOnly') is True:
                    if not paired or set(request) != {'factsOnly','project','pcb'}:
                        raise ValueError('请重新连接当前 PCB。')
                    job.fresh()
                    result={'passives':job.passives}
                    if 'sources' in vars(job):
                        result['sources']=list(job.sources)
                elif 'identify' in request:
                    result=identify_model(job,request)
                elif 'source' in request:
                    result=alternatives(job,request,PASSIVE_FIELDS)
                else:
                    result=query_board(job,job.catalog,request)
            elif route=='quote':
                result=query_board(job,self.server.market,request)
            elif route=='plan':
                result=job.plan(request['limits'],request['swap'])
            else:
                result=job.apply(request)
        except Exception as exc:
            return self.reply({'error':str(exc)[:700]},status=400)
        finally:
            self.server.lock.release()
        self.reply(result)


def panel(job, key=''):
    server=ThreadingHTTPServer(('127.0.0.1',0),LocalPanel)
    server.daemon_threads=False
    server.job=job
    server.market=Market(key)
    server.lock=threading.Lock()
    server.address=f'127.0.0.1:{server.server_port}'
    server.base='/'+secrets.token_hex(16)+'/'
    common=(HERE/'cunjin_common.js').read_text(encoding='utf8')
    if isinstance(job, FileInventory):
        script=(HERE/'cunjin_file.js').read_text(encoding='utf8')
        info=json.dumps(dict(name=job.manifest.name,id=job.scan['id'],log=job.inventory_log,sources=list(job.sources),modelRefs=list(job.model_rows),
                            allowed=[[x['ref'],x['sku']] for x in job.scan['rows']]),ensure_ascii=False).replace('<',r'\u003c')
        server.home=paired_page(scan_html(),common+script.replace('@@FILE@@',info))
        return server
    script=(HERE/'cunjin_scan.js').read_text(encoding='utf8')
    board = dict(job.scan,passives=vars(job).get('passives', []))
    info=json.dumps(dict(marketReady=bool(key),sources=list(vars(job).get('sources',{})),board=board,digest=job.digest,project=str(job.manifest)),ensure_ascii=False).replace('<',r'\u003c')
    server.home=paired_page(scan_html(),common+script.replace('@@SESSION@@',info))
    server.review=common+(HERE/'cunjin_review.js').read_text(encoding='utf8')
    return server


def main():
    parser=argparse.ArgumentParser(description='寸金 · 连接已保存、已打开的本地 PCB')
    parser.add_argument('project',nargs='?',type=Path,help='打开的工程目录或独立 .epcb2 板页（只读查价）')
    parser.add_argument('--out',type=Path,default=HERE.parent/'.jlc_backups'/'cunjin')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--ask-key',action='store_true',help='在本机终端输入商城 API Key，本次运行有效')
    args=parser.parse_args()
    if args.project and args.project.suffix.lower()=='.epcb2':
        if args.ask_key:
            parser.error('单板模式请使用普通启动器，无需商城密钥。')
        job=FileInventory(args.project)
    else:
        bridge=LcedaCliBridge()
        sessions=[s for s in bridge.list_sessions() if s.get('status')=='alive' and s.get('path') and Path(s['path']).exists()]
        if args.project:
            target=resolve_eprj3_dir(args.project)[1]
            sessions=[s for s in sessions if Path(s['path']).resolve() in (target,target.parent)]
        if len(sessions)!=1:
            parser.error('请先在 EDA 打开已保存的 PCB，多个窗口时请将目标 .eprj3 文件拖到启动脚本上。')
        job=Job(bridge,sessions[0],args.out)
    key = getpass('立创商城 API Key（隐藏输入，直接回车跳过）：').strip() if args.ask_key else ''
    with panel(job, key) as server:
        url='http://'+server.address+server.base
        print('寸金 · 当前工程',job.manifest,'\n结果目录',getattr(job,'output','单板模式仅在浏览器导出'),'\n本机连接地址',url,'\n两小时后停止，按 Ctrl+C 提前结束。',flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.timeout=1
        end=time.monotonic()+7200
        while time.monotonic()<end:
            server.handle_request()


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
