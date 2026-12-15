"""Build a local EasyEDA Pro snapshot viewer. Never package caller-provided HTML."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from jlc_eco_refactor.eprj3_parser import ProjectSnapshot
from jlc_eco_refactor.workbench import generate
from jlc_eco_refactor.electrical_solver import JLC_EXTENDED_FEEDER_FEE_CNY

# SDK conventions: easyeda/easyeda-api-sdk extension.json, config/esbuild.common.ts,
# build/utils.ts. The host sees only generated page numbers in executable code.
ENTRY = '''var edaEsbuildExportName = (() => {
  const api = { activate() {} };
  for (let n = 1; n <= COUNT; n++) {
    api['openBoard' + n] = () => eda.sys_IFrame.openIFrame(
      '/boards/' + n + '.html', 1200, 760, 'eco_studio_' + n,
      {title: '寸金 · 离线快照 · 不读取当前工程', maximizeButton: true, minimizeButton: true});
  }
  return api;
})();
'''


def scan_html():
    folder = Path(__file__).parent
    template = (folder / 'studio_scan.html').read_text(encoding='utf-8')
    core = (folder / 'studio_scan.js').read_text(encoding='utf-8')
    for token, filename in [('@@DESK_STYLE@@','studio_desk.css'), ('@@DECISION@@','studio_decision.js'),
                            ('@@CHAT_JS@@','studio_chat.js'), ('@@DESK_JS@@','studio_desk.js'), ('@@BUDGET@@','budget.html'), ('@@COST@@','budget.js'), ('@@PASSIVE@@','passive.js'), ('@@JOINT@@','joint.js'), ('@@BUDGET_UI@@','budget_ui.js')]:
        template = template.replace(token, (folder / filename).read_text(encoding='utf8'))
    page = template.replace('@@CORE@@', core).replace('@@FEE@@', f'{JLC_EXTENDED_FEEDER_FEE_CNY:g}')
    script = page.split('<script>', 1)[1].split('</script>', 1)[0]
    digest = b64encode(sha256(script.encode()).digest()).decode()
    return page.replace('@@HASH@@', digest).replace('@@DATA@@', '[]')


def build(boards, output, scan=False):
    output = Path(output).resolve()
    if not (boards or scan) or output.suffix.lower() != '.eext':
        raise ValueError('需要 --scan 或至少一份快照，以及新的 .eext 文件')
    if output.exists():
        raise FileExistsError(output)
    items, files = [], {'LICENSE': (ROOT / 'LICENSE').read_bytes()}
    for n, (label, approval, project, receipt, after) in enumerate(boards, 1):
        if not label.strip() or any(c in label for c in '<>&\r\n') or len(label) > 48:
            raise ValueError('请输入简短的菜单文字')
        project, receipt, after = [Path(p) if p != '-' else None for p in (project, receipt, after)]
        for path in (project, after):
            if path and output.is_relative_to(ProjectSnapshot(path).project_dir.resolve()):
                raise ValueError('扩展必须保存在工程目录之外')
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / 'view.html'
            generate(Path(approval), project, page, receipt, after)
            files[f'boards/{n}.html'] = page.read_bytes()
        items.append(dict(id=f'ecoBoard{n}', title='审批快照 · ' + label, registerFn=f'openBoard{n}'))
    manifest = dict(name='eco-studio-snapshot', uuid='25fe91864168410b8c46bfb59ee30324',
                    displayName='寸金 离线快照', description='仅审阅打包时的冻结数据，不读写当前工程。',
                    publisher='yunhuhu12345', version='0.1.0', engines={'eda': '^4.1.128'},
                    license='MIT', categories='Other', keywords=['ECO'], activationEvents={},
                    entry='./dist/index', dependentExtensions={},
                    headerMenus={area: [dict(id='ecoStudio' + area, title='寸金', menuItems=items)]
                                 for area in ('home', 'sch', 'pcb')})
    entry = ENTRY.replace('COUNT', str(len(items)))
    if scan:
        files['boards/scan.html'] = scan_html().encode()
        manifest.update(displayName='寸金 · PCB 降本助手', version='0.15.0',
                        description='本地盘点和整板预算，连接寸金助手后可审阅方案并执行到独立副本。')
        menus = manifest['headerMenus']
        menus['pcb'][0]['menuItems'] = [dict(id='ecoScan', title='当前 PCB · 盘点、预算与降本', registerFn='openScan'), *items]
        if not items:
            del menus['home'], menus['sch']
        entry = entry.replace('return api;', '''api.openScan = () => eda.sys_IFrame.openIFrame(
    '/boards/scan.html', 1200, 760, 'eco_studio_scan',
    {title: '寸金 · 物料盘点与采购预算', maximizeButton: true, minimizeButton: true});
  return api;''')
    files['extension.json'] = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    files['dist/index.js'] = entry.encode()
    with ZipFile(output, 'x') as archive:
        for name, content in files.items():
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED, compresslevel=9)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='构建 寸金 离线快照扩展原型')
    parser.add_argument('--board', action='append', nargs=5, default=[],
                        metavar=('LABEL', 'APPROVAL', 'PROJECT', 'RECEIPT', 'AFTER'),
                        help='可重复。工程、回执或实改副本可用 - 省略')
    parser.add_argument('--scan', action='store_true', help='在 PCB 菜单添加只读物料盘点入口')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.scan and not args.board and args.out.suffix.lower() == '.html':
            with args.out.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(scan_html())
        else:
            build(args.board, args.out, args.scan)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError) as exc:
        parser.error(str(exc))
    print(f'已生成本地文件，未安装或启动宿主。{args.out}')
