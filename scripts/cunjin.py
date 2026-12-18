"""寸金 local companion. One saved EDA session, one-use approvals, new copies only."""
from __future__ import annotations

import argparse
from getpass import getpass
from base64 import b64encode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'src'))
from build_studio_extension import scan_html
from jlc_eco_refactor.studio import session, agent_desk, byok
from jlc_eco_refactor.studio.catalog import Catalog, Market, catalog_ids, query_board
from jlc_eco_refactor.studio.session import (
    Board, _pcb_inventory, FileInventory, SessionError, PASSIVE_FIELDS, rail_limits, check_board,
    passive_facts, inventory_log, source_digest, load_selection, eligible_sources, alternatives,
    lookup_links, identify_model, restock, review_parts, LcedaCliBridge, resolve_eprj3_dir,
)


class Job(session.Job):
    # Preserve the two legacy script-level dependency injection points.
    editor = True
    _source_digest = staticmethod(lambda path: source_digest(path))
    _load_selection = staticmethod(lambda *paths: load_selection(*paths))

    def _authorize(self, payload, data):
        # Pre-session Python callers could supply a detached approval tuple.
        # Only initialized jobs are accepted by the HTTP panel.
        if hasattr(self, 'approval_token'):
            super()._authorize(payload, data)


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


class LocalPanel(BaseHTTPRequestHandler):
    timeout = 15

    def finish(self):
        # Windows may reset a completed reply when a rejected body is still in flight.
        # Signal EOF first. Discard a bounded tail without parsing or dispatching it.
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(.05)
            self.connection.recv(8192)
        except OSError:
            pass
        finally:
            super().finish()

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
        if route in ('agent/task', 'agent/models', 'agent/presets'):
            # Same-origin GETs from Edge omit Origin. A foreign origin or duplicate is never valid.
            if (self.headers.get_all('Host') != [self.server.address]
                    or self.headers.get_all('X-Cunjin') != ['1']
                    or self.headers.get_all('Origin', []) not in ([], ['http://'+self.server.address])):
                return self.reply({}, status=403)
            if route == 'agent/presets':
                return self.reply(byok.presets())
            if route == 'agent/models':
                return self.reply(self.server.desk.models())
            if isinstance(job, FileInventory):
                return self.reply({}, status=403)
            return self.reply(self.server.desk.snapshot())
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
            with self.server.lock:
                if not job.pending:
                    return self.reply({}, status=409)
                try:
                    text, token = job.review_page()
                except (OSError, ValueError):
                    return self.reply({}, status=409)
                return self.reply(paired_page(text,self.server.review.replace('@@TOKEN@@',token)),'text/html')
        if route=='review' and not pending:
            page = (
                '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>寸金 · 暂无待审批方案</title>'
                '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#eef3f2;color:#102f35;'
                'font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}.box{background:#fff;border:1px solid #d2dfdc;'
                'border-radius:14px;padding:28px 32px;max-width:460px;box-shadow:0 8px 28px #10353210}'
                'h1{margin:0 0 8px;font-size:20px}p{margin:0 0 18px;color:#526b68}'
                'a{display:inline-block;background:#08695e;color:#fff;text-decoration:none;padding:9px 18px;border-radius:8px;font-weight:600}</style></head>'
                '<body><div class="box"><h1>暂无待审批方案</h1>'
                '<p>当前工程还没有冻结可审批的改版方案，或方案已失效。请先返回工作台生成方案后再进入审批页。</p>'
                '<a href="./">← 返回寸金工作台</a></div></body></html>'
            )
            return self.reply(page, 'text/html', status=404)
        result = job.result
        if route=='verified' and result and result.get('verified'):
            text = (Path(result['folder'])/'verified.html').read_text(encoding='utf8')
            folder_json = json.dumps(str(result['folder']), ensure_ascii=False).replace('<', r'\u003c')
            delivery_js = (
                f"const _folder={folder_json};"
                "const _off=document.querySelector('.off');if(_off)_off.hidden=true;"
                "if($('save'))$('save').hidden=true;"
                "const _ret=document.createElement('button');_ret.className='primary';_ret.textContent='← 返回工作台';"
                "_ret.onclick=()=>location.replace('./');$('help')?.before(_ret);"
                "const _bar=document.createElement('section');_bar.className='card';"
                "_bar.style.cssText='margin:0 0 14px;padding:14px 18px;border:1px solid #8fd1bf;background:#effaf6;display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:13px';"
                "_bar.innerHTML=`<strong style=\"color:#08695e\">✓ 改版工程副本已生成</strong>"
                "<code style=\"background:#fff;border:1px solid #cde4dd;padding:4px 8px;border-radius:6px;font-size:12px;overflow-wrap:anywhere\">${esc(_folder)}</code>"
                "<button type=\"button\" class=\"secondary\" id=\"copyOutDir\" style=\"padding:5px 10px;font-size:12px\">复制路径</button>"
                "<span style=\"margin-left:auto;display:flex;gap:8px;flex-wrap:wrap\">"
                "<a class=\"secondary\" href=\"bom_diff.csv\" download=\"bom_diff.csv\" style=\"text-decoration:none;padding:6px 12px;border-radius:8px;border:1px solid #bcd4ce;background:#fff;color:#102f35;font-weight:600\">下载采购差异 CSV</a>"
                "<a class=\"secondary\" href=\"report.html\" target=\"_blank\" rel=\"noreferrer\" style=\"text-decoration:none;padding:6px 12px;border-radius:8px;border:1px solid #bcd4ce;background:#fff;color:#102f35;font-weight:600\">打开离线报告 HTML ↗</a>"
                "<button type=\"button\" class=\"primary\" id=\"backToDesk\" style=\"padding:6px 12px;font-size:13px\">← 返回查看实改地图</button></span>`;"
                "$('history')?.before(_bar);"
                "$('backToDesk').onclick=()=>location.replace('./');"
                "$('copyOutDir').onclick=async()=>{try{await navigator.clipboard.writeText(_folder);toast('已复制副本目录路径')}catch{prompt('请手动复制副本目录路径：',_folder)}};"
            )
            return self.reply(paired_page(text, delivery_js), 'text/html')
        if route=='report.html' and result and result.get('verified'):
            report_file = Path(result['folder'])/'report.html'
            if report_file.is_file():
                return self.reply(report_file.read_bytes(), 'text/html')
        if route=='bom_diff.csv' and result and result.get('verified'):
            csv_file = Path(result['folder'])/'bom_diff.csv'
            if csv_file.is_file():
                data = csv_file.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'text/csv; charset=utf-8')
                self.send_header('Content-Disposition', 'attachment; filename="bom_diff.csv"')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Content-Security-Policy', "frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(data)
                return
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
        configuring = route in ('agent/models','agent/models/delete')
        native = route=='catalog' and origin=='https://client'
        if (any(len(self.headers.get_all(k, [])) != 1 for k in ('Host', 'Origin', 'Content-Type', 'X-Cunjin'))
                or (not configuring and route not in ('agent/chat','agent/cancel','agent/brief','snapshot','diagnose','counterexample','upgrade','trial','plan','apply','quote','catalog','review/prices')) or (not native and origin!='http://'+self.server.address)
                or self.headers.get('Content-Type')!='application/json' or self.headers.get('X-Cunjin')!='1'):
            return self.reply({},status=403)
        file_only = isinstance(self.server.job, FileInventory)
        if file_only and not configuring and (route not in ('catalog','upgrade','trial') or native):
            return self.reply({'code':'BIND_REQUIRED','error':'请先绑定所属工程。'},status=403)
        cancel = route == 'agent/cancel'
        release = not cancel
        if not cancel and not self.server.lock.acquire(blocking=False):
            return self.reply({'code':'BUSY','error':'当前任务尚未结束，请勿重复提交。'},status=409)
        try:
            request=json.loads(self.read_request(route=='catalog'), object_pairs_hook=session._unique_fields)
            if not isinstance(request, dict):
                raise ValueError('请求必须为 JSON 对象。')
            job=self.server.job
            if self.server.demo and not configuring and route not in (
                    'agent/brief', 'agent/chat', 'snapshot', 'diagnose', 'counterexample', 'trial', 'quote'):
                session.DemoJob.reject()
            if configuring:
                result=self.server.desk.configure(request, delete=route.endswith('/delete'))
            elif cancel:
                result=self.server.desk.cancel(request)
            elif route=='agent/brief':
                result=agent_desk.brief(job)
            elif route=='agent/chat':
                result=self.server.desk.chat(job, request)
                release = result['status'] != 'running'
            elif route=='catalog':
                result=session.catalog_request(job, request, native=native, chunked='Transfer-Encoding' in self.headers)
            elif route=='quote':
                market = self.server.job.catalog if self.server.demo else self.server.market
                result=query_board(job,market,request)
            elif route=='upgrade':
                if not isinstance(job, FileInventory):
                    raise SessionError('ALREADY_BOUND', '工程已绑定。', 409)
                job=job.upgrade(request)
                bind(self.server, job)
                result=dict(pcb=job.scan['id'], board_sha256=job.board_sha256, project_sha256=job.digest,
                            components=len(job.all_rows))
            elif route in ('diagnose','counterexample'):
                result=job.diagnose(request, experiments=route=='counterexample')
            elif route=='snapshot':
                result=job.snapshot()
            elif route=='trial':
                result=session.trial(job,request)
            elif route=='plan':
                if set(request) - {'limits','swap','use_ai','locked_targets','by'}:
                    raise ValueError('请核对规划选项。')
                result=job.plan(request.pop('limits',''),request.pop('swap',''),**request)
            elif route=='review/prices':
                result=job.review_prices(request)
            else:
                result=job.apply(request)
        except SessionError as exc:
            return self.reply({'code':exc.code, 'error':str(exc)[:700]},status=exc.status)
        except Exception as exc:
            if configuring:
                return self.reply({'error':'模型配置无效，请检查填写内容。'}, status=400)
            return self.reply(agent_desk.failure(exc),status=400)
        finally:
            if release:
                self.server.lock.release()
        self.reply(result)


def panel(job, key='', *, models_path=None, router_factory=None, user_dir=None):
    if isinstance(job, session.Job) and not hasattr(job, 'approval_token'):
        raise ValueError('请使用完整初始化的工程会话。')
    server=ThreadingHTTPServer(('127.0.0.1',0),LocalPanel)
    server.daemon_threads=False
    server.demo=isinstance(job, session.DemoJob)
    server.market=None if server.demo else Market(key)
    server.lock=threading.Lock()
    project = (job.owner or job.manifest.parent) if isinstance(job, FileInventory) else vars(job).get('root')
    server.desk=agent_desk.Desk(server.lock, models_path, router_factory, user_dir=user_dir, project=project, demo=server.demo)
    server.address=f'127.0.0.1:{server.server_port}'
    server.base='/'+secrets.token_hex(16)+'/'
    server.market_ready=not server.demo and bool(key)
    bind(server, job)
    return server


def bind(server, job):
    common=(HERE/'cunjin_common.js').read_text(encoding='utf8')
    if isinstance(job, FileInventory):
        script=(HERE/'cunjin_file.js').read_text(encoding='utf8')
        info=json.dumps(dict(name=job.manifest.name,id=job.scan['id'],log=job.inventory_log,sources=list(job.sources),modelRefs=list(job.model_rows),
                            allowed=[[x['ref'],x['sku']] for x in job.scan['rows']]),ensure_ascii=False).replace('<',r'\u003c')
        server.home=paired_page(scan_html(),common+script.replace('@@FILE@@',info))
        server.job=job
        return
    script=(HERE/'cunjin_scan.js').read_text(encoding='utf8')
    board = dict(job.scan,**vars(job).get('geometry',{}),passives=vars(job).get('passives', []))
    info=json.dumps(dict(demo=server.demo,marketReady=server.market_ready,edaReady=bool(vars(job).get('eda_ready',True)),archive=bool(vars(job).get('decision_file')),name=Path(job.manifest).stem,sources=list(vars(job).get('sources',{})),board=board,digest=job.digest,project=str(job.manifest)),ensure_ascii=False).replace('<',r'\u003c')
    server.home=paired_page(scan_html(),common+script.replace('@@SESSION@@',info))
    server.review=common+(HERE/'cunjin_review.js').read_text(encoding='utf8')
    server.job=job


def main():
    parser=argparse.ArgumentParser(description='寸金 · 连接打开的 EDA 窗口、已保存工程或单板')
    parser.add_argument('project',nargs='?',type=Path,help='已保存的 .eprj3 工程或 .epcb2 板页（只读启动）')
    parser.add_argument('--out',type=Path,default=HERE.parent/'.jlc_backups'/'cunjin')
    parser.add_argument('--demo', action='store_true', help='免 EDA 只读体验随包 Rev.B 工程')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--ask-key',action='store_true',help='在本机终端输入商城 API Key，本次运行有效')
    parser.add_argument('--decision-file',type=Path,help='仅在明确授权审查时使用本地归档决策')
    args=parser.parse_args()
    if args.demo:
        if args.project or args.ask_key or args.decision_file:
            parser.error('演示只读取随包的 Rev.B 工程，不接受外部工程、密钥或归档决策。')
        job=session.DemoJob()
    elif args.project and args.project.suffix.lower()=='.epcb2':
        if args.ask_key:
            parser.error('单板模式请使用普通启动器，无需商城密钥。')
        job=FileInventory(args.project,args.out,decision_file=args.decision_file)
    else:
        bridge=LcedaCliBridge()
        try:
            sessions=[s for s in bridge.list_sessions() if s.get('status')=='alive' and s.get('path') and Path(s['path']).exists()]
        except agent_desk.LcedaCliError:
            if not args.project:
                sys.exit(
                    '未检测到正在运行的嘉立创 EDA 专业版（半离线模式）。\n'
                    '你可以选择以下任一方式启动寸金：\n'
                    '  1. 打开嘉立创 EDA 专业版（设置 → 系统设置 → 文件存储 → 半离线模式），打开已保存的工程后再双击 scripts/CunJin.cmd；\n'
                    '  2. 直接将已保存的 .eprj3 工程或 .epcb2 单板文件拖到 scripts/CunJin.cmd 上（无需开 EDA 即可只读问答与查价）；\n'
                    '  3. 双击仓库根目录的 CunJin-Demo.cmd，免 EDA 直接体验随包演示工程。'
                )
            sessions=[]
        if args.project:
            target=resolve_eprj3_dir(session.checked_path(args.project))[1]
            sessions=[s for s in sessions if Path(s['path']).resolve() in (target,target.parent)]
        if args.project and not sessions:
            job=Job.saved(args.project,args.out,bridge=bridge,decision_file=args.decision_file)
            try:
                bridge.doctor()
                bridge.ensure_half_offline_mode()
                job.eda_ready = True
            except agent_desk.LcedaCliError:
                job.eda_ready = False
        elif len(sessions)==0:
            sys.exit(
                '当前嘉立创 EDA 中没有已保存的打开工程。\n'
                '请先在 EDA（半离线模式）打开并保存一个本地 .eprj3 工程后重试；\n'
                '或直接将 .eprj3 / .epcb2 文件拖到 scripts/CunJin.cmd 上，或双击根目录 CunJin-Demo.cmd 免 EDA 体验。'
            )
        elif len(sessions)>1:
            opened = '\n'.join(f"  - {s['path']}" for s in sessions)
            sys.exit(
                f'检测到 {len(sessions)} 个已打开的工程窗口，请将目标 .eprj3 文件直接拖到 scripts/CunJin.cmd 上启动：\n{opened}'
            )
        else:
            job=Job(bridge,sessions[0],args.out,decision_file=args.decision_file)
            job.eda_ready = True
    options = {}
    if not args.demo:
        local = os.environ.get('LOCALAPPDATA')
        options = dict(key=getpass('立创商城 API Key（隐藏输入，直接回车跳过）：').strip() if args.ask_key else '',
                       models_path=HERE.parent/'models.local.json', user_dir=Path(local)/'cunjin' if local else None)
    with panel(job, **options) as server:
        url='http://'+server.address+server.base
        mode = '演示模式 · 只读 · 无需 EDA · 云端 ¥0' if args.demo else (
            '单板模式仅在浏览器导出' if isinstance(job, FileInventory) else f'结果目录 {job.output}')
        print('寸金 · 当前工程',job.manifest,'\n'+mode,'\n本机连接地址',url,
              '\n请保持本窗口打开。两小时后停止，按 Ctrl+C 提前结束。',flush=True)
        if not args.no_browser:
            try:
                opened = webbrowser.open(url)
            except Exception:
                opened = False
            if not opened:
                print('未能自动打开浏览器，请复制上方本机连接地址到浏览器地址栏。', flush=True)
        server.timeout=1
        end=time.monotonic()+7200
        while time.monotonic()<end:
            server.handle_request()


if __name__=='__main__':
    try:
        main()
    except agent_desk.LcedaCliError as exc:
        sys.exit(agent_desk.failure(exc)['error'])
    except KeyboardInterrupt:
        pass
