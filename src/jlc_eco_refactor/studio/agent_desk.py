"""LocalPanel conversation. Credentials and the background worker stay on the server."""
from copy import deepcopy
from pathlib import Path
import re
import secrets
import threading
import time

from .. import llm_router, pin_to_pin_swap as ptp
from ..cli_bridge import LcedaCliError
from ..electrical_solver import CHIP_KNOWLEDGE
from . import byok, diagnostics
from .session import DemoJob, SessionError, source_digest

STAGES = dict(topology='读取拓扑', rails='确认供电前提', analysis='模型 / 规则分析',
              guards='物理护栏校验', library='官方库查询', approval='生成审批方案')
LOCAL = '本地规则与护栏引擎（免费）'


def failure(exc):
    raw = str(exc)[:700]
    if '当前会话未加载任何工程' in raw or re.search('超时|timed? ?out', raw, re.I):
        message = '工程加载或连接超时。请等嘉立创 EDA 编辑器和元件库加载完成，再重试。'
    elif 'ONLINE' in raw or '全在线' in raw:
        message = '当前嘉立创 EDA 处于「全在线模式」，无法读写本地工程。请在客户端「设置 → 系统设置 → 文件存储」切换为「半离线模式」后重试。'
    elif isinstance(exc, LcedaCliError) or re.search('未启动|connected=false|ECONNREFUSED|客户端|找不到.*EDA', raw, re.I):
        message = '未连接到嘉立创 EDA 专业版。请先启动嘉立创 EDA 专业版并确认为「半离线模式」，然后直接重试。'
    else:
        message = '操作未完成，请核对工程、位号和供电条件后重试。'
    return dict(error=message, detail=raw, code='INVALID_REQUEST')


def saved(job, experiments=False, limits=None):
    # Do not wake an editor or trust an old in-memory view after a disk edit.
    for check in range(2):
        if source_digest(job.root) != job.digest:
            raise SessionError('PROJECT_CHANGED', '工程已经变化，请保存并重新打开。', 409)
        if not check:
            data = diagnostics.inspect_board(job, limits or {}, experiments)
    return data


# Official system-library lookups, 2026-12-15. Search hints only, never approval evidence.
LABELS = {ptp.ISO: '数字隔离器', ptp.RS: 'RS485 收发器', ptp.CAN: 'CAN 收发器',
          ptp.AMP: '运放 / 比较器', ptp.LDO: '固定 LDO', ptp.SW: '高侧 / 负载开关',
          ptp.ADC: '转换器 / 传感器'}
CATALOG = {
    'C12084': [('C496619', '芯力特 SIT65HVD230DR')],
    'C700177': [('C700160', '圣邦微 SGM58031BXMS10G/TR')],
    'C51118': [('C22365427', '美森科 AP2112K-3.3TRG1(MS)')],
    'C176944': [('C22365428', '美森科 AP2112K-1.8TRG1(MS)')],
    'C579376': [('C399513', '纳芯微 NSI8121N0')],
    'C2671345': [('C313015', '芯力特 SIT3485ESA')],
    'C398363': [('C495835', '圣邦微 SGM8631XN5/TR')],
    'C6186': [('C347222', '友台 UMW AMS1117-3.3'), ('C2841608', '长电 CJ1117-3.3')],
    'C58069': [('C347398', '友台 UMW L78M05CDT')],
    'C55136': [('C89855', '航天民芯 MT9700')],
    'C89855': [('C55136', '矽力杰 SY6280AAC')],
}


def large_parts(job):
    for ref, props in job.properties.items():
        if not re.fullmatch(r'(?:U|IC)[0-9]+[A-Z]?', ref):
            continue
        sku = props.get('Supplier Part')
        kind = ptp.category(props)
        if not sku or sku in CHIP_KNOWLEDGE or kind not in LABELS:
            continue
        # Flash shares the firmware review path with converters, but not their display name.
        label = LABELS[kind]
        if kind == ptp.ADC and re.search(r'W25Q\d+|GD25Q\d+|串行闪存|NOR\s*FLASH',
                                         f"{props.get('Manufacturer Part', '')} {props.get('LCSC Part Name', '')}", re.I):
            label = '串行闪存'
        yield dict(ref=ref, sku=sku, model=props.get('Manufacturer Part') or sku,
                   category=kind, label=label, linked=[], pins={},
                   options=[dict(sku=k, model=m) for k,m in CATALOG.get(sku, ())])


def brief(job):
    data = saved(job, True)
    parts = data['components']
    protected = {r: p['protection'] for r, p in parts.items() if p['protection']}
    candidates = [r for r, p in parts.items() if p['extended'] and r not in protected
                  and re.fullmatch('[RC][0-9]+', r)]
    nets = {n for p in parts.values() for n in p['nets'].values()}
    chips = data['regulators']
    for chip in chips:
        chip['linked'] = next((c['refs'][1:] for c in data['cards']
                               if c['code']=='POWER_COMPATIBILITY' and c['refs'][0]==chip['ref']), [])
        chip.update(category='buck', label='降压电源')
        original = CHIP_KNOWLEDGE[chip['sku']]
        chip['options'] = [dict(sku=k, model=t.model, vref_v=t.vref_v) for k, t in CHIP_KNOWLEDGE.items()
                           if k != chip['sku'] and t.vref_v and t.pin_functions == original.pin_functions]
    chips.extend(large_parts(job))
    pins = {c['pins'].get(pin) for c in chips for pin in ('VIN', 'VOUT', 'EN', 'FB')}
    rails = []
    for net in sorted(nets):
        hint = data['rails'].get(net, {}).get('nominal_hint_v')
        if hint == 0 or (hint is None and net not in pins and not re.search(
                r'(^|[_+\-])(VIN|VCC|VDD|VSS|VBAT|VBUS|VOUT|AVDD|DVDD|VEE|PWR|ADC_IN)', net, re.I)):
            continue
        rails.append(dict(net=net, nominal_hint_v=hint, suggested_v=round(hint*1.05, 6) if hint else None))
    chip = next((c['ref'] for c in chips if c['options']), chips[0]['ref'] if chips else None)
    tasks = ['全板稳妥降本', f'全板联合降本（含 {chip} 平替）' if chip else '查看全板保护区', '演练防幻觉物理护栏']
    if isinstance(job, DemoJob):
        tasks = ['@C13 为什么不能改？', '演练物理反证', '查看采购清单']
    return dict(layers=job.layers, components=len(parts), protected=protected, candidates=candidates,
                regulators=chips, rails=rails, tasks=tasks)


def answer(job, ref, rails, *, scope='all'):
    data = saved(job, True, rails)
    parts = data['components']
    if ref:
        if ref not in parts:
            raise SessionError('UNKNOWN_REF', '没有找到这个位号，请从右侧板图重新选择。')
        p = parts[ref]
        nets = '、'.join(f'{pin} 脚接 {net}' for pin, net in p['nets'].items())
        reason = '、'.join(p['protection']) or '未命中自动保护规则'
        note = (p['review'] or {}).get('review_conditions', '')
        text = f"{ref} {p['value']} {p['tolerance']} · {reason}。{p['boundary']}。{note}\n{nets}"
        chip = next((c for c in data['regulators'] if c['ref'] == ref), None)
        if chip:
            text += f"\n{chip['model']} 的反馈基准为 {chip['vref_v']} V。平替需联动检查分压与引脚耐压。"
        cards = [c for c in data['cards'] if ref in c['refs']]
        return dict(status='answer', explanation_zh=text, cards=cards, model_calls=0)
    if scope == 'proof':
        cards = data['cards']
        text = f"基于本板真实焊盘与网络连接，已完成 {len(cards)} 项只读物理反证实验（零改板、零费用）："
        return dict(status='answer', explanation_zh=text, cards=cards, model_calls=0)
    groups = {}
    for r, p in parts.items():
        for role in p['protection']:
            groups.setdefault(role, []).append(r)
    text = '\n'.join(f"{k}（{len(v)} 件）· {'、'.join(v)}" for k, v in groups.items()) or '未识别到自动保护组，仍须核对额定值。'
    cards = [] if scope == 'protected' else data['cards']
    return dict(status='answer', explanation_zh=text, cards=cards, model_calls=0)


def cost_overview(job, *, demo=False):
    info = brief(job)
    by_sku = {}
    for ref in info['candidates']:
        sku = job.properties.get(ref, {}).get('Supplier Part') or '未知料号'
        by_sku.setdefault(sku, []).append(ref)
    sku_lines = [f"{sku} ×{len(refs)}（{'、'.join(refs[:5])}{' 等' if len(refs) > 5 else ''}）"
                 for sku, refs in sorted(by_sku.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    chips = [f"{c['ref']} {c['label']}（{c['model']}）" for c in info['regulators']]
    lines = [
        f"本板共 {info['components']} 件器件，其中 {len(info['candidates'])} 件扩展库阻容（{len(by_sku)} 种料号）可优先评估转基础库：",
        *([f"· {line}" for line in sku_lines[:6]] or ['· 暂未发现可直转基础库的普通扩展阻容。']),
    ]
    if by_sku:
        lines.append(f"若上述扩展料号经官方库核验全部替换，按嘉立创 SMT ¥20/种 估算，换料费最高可省约 ¥{len(by_sku) * 20}（实际需核对耐压、精度与单价）。")
    if chips:
        lines.append(f"大料方面，识别到 {len(chips)} 颗可评估国产平替的芯片：{'、'.join(chips[:5])}{' 等' if len(chips) > 5 else ''}。")
    if demo:
        lines.append("注：单价排行（哪颗料最贵）已提供本地演示参考快照，可切右侧「省钱与采购」查看或点右上角按需联网刷新立创公开价；真实写板请用 scripts/CunJin.cmd 启动完整模式。")
    else:
        lines.append("如需查看「哪颗料最贵」与实时库存，请切到右侧「省钱与采购」点击「查料与备选」；如需自动生成基础库降本方案，直接点上方「全板稳妥降本」。")
    return dict(status='answer', explanation_zh='\n'.join(lines), cards=[], model_calls=0)


def chip_overview(job, *, demo=False):
    info = brief(job)
    mcus = [ref for ref, roles in info['protected'].items() if any('主控' in r for r in roles)]
    lines = []
    if info['regulators']:
        lines.append(f"本板共识别到 {len(info['regulators'])} 颗可评估国产平替的芯片：")
        for c in info['regulators']:
            opts = '、'.join(f"{o['model']}({o['sku']})" for o in c.get('options', [])[:2])
            extra = f" · 预置候选：{opts}" if opts else " · 支持自填立创 C 编号实时核验"
            lines.append(f"· {c['ref']} {c['label']}（{c['model']}）{extra}")
    else:
        lines.append("本板暂未识别到预置可直替的电源或接口芯片，但仍可进行全板扩展阻容转基础库降本。")
    if mcus:
        lines.append(f"注意：{'、'.join(mcus)} 为主控芯片，强耦合固件与外设时钟，护栏禁止自动平替。")
    if demo:
        lines.append("当前为免 EDA 只读演示模式：可直接点击上方芯片胶囊查看焊盘连接与风险依据；真实查官方库与写板请使用完整模式（scripts/CunJin.cmd）。")
    else:
        lines.append("直接点击开场芯片胶囊或右图器件上的「找国产平替」即可逐脚核验，审核通过后仅写入工程副本。")
    return dict(status='answer', explanation_zh='\n'.join(lines), cards=[], model_calls=0)


def help_overview(*, demo=False):
    lines = [
        "寸金使用与排错指引：",
        "1. 查价与成本排行：点右侧「省钱与采购」即可查看整板估算、成本占比和手焊/SMT 换料费差额；联网查立创公开价不需要 API Key，也不需要开 EDA。",
        "2. 规划与改板写副本：需先打开本机「嘉立创 EDA 专业版」，并在「设置 → 系统设置 → 文件存储」切为「半离线模式」；改版只在独立副本执行，绝不修改原工程。",
        "3. 自配云端大模型：点顶部「配置模型 API」支持 10 家厂商预设或自定义中转站，默认使用免费本地规则引擎，每次云端调用前都会二次确认计费。",
    ]
    if demo:
        lines.append("当前为免 EDA 只读演示模式（不会写板、不扣云端费），完整改板请运行根目录的 scripts/CunJin.cmd。")
    return dict(status='answer', explanation_zh='\n'.join(lines), cards=[], model_calls=0)


class Stopped(Exception):
    pass


class Desk:
    def __init__(self, lock, path=None, factory=None, *, user_dir=None, project=None, demo=False):
        self.demo = demo
        self.lock = lock
        self.guard = threading.Lock()
        self.task = dict(status='idle')
        self.ticket = None
        self.factory = factory or llm_router.LlmRouter
        self.configs = {}
        self.storage = {}
        if demo:
            return  # No discovery, including the Windows private store.
        if path and Path(path).is_file():
            try:
                configs = llm_router.load_model_configs(Path(path))
            except ValueError:
                configs = []
            for c in configs:
                labels = (c.vendor_label, c.model)
                if all(re.fullmatch(r'[\w .+():/\-]{1,96}', s) and '://' not in s and
                       not any(t.api_key and t.api_key in s for t in configs) for s in labels):
                    self.configs[secrets.token_hex(8)] = c

        self.store = byok.PrivateStore(user_dir, project)
        for config in self.store.load():
            self._add(config, 'local')

    def _add(self, config, storage):
        key = secrets.token_hex(12)
        self.configs[key] = config
        self.storage[key] = storage
        return key

    def _public(self, key, config):
        row = dict(id=key, vendor=config.vendor_label, model=config.model,
                   available=llm_router.usable_api_key(config.api_key))
        if key in self.storage:
            row.update(storage=self.storage[key], removable=True)
        return row

    def models(self):
        with self.guard:
            return [dict(id='offline', vendor='寸金', model=LOCAL, available=True)] + [
                self._public(k, c) for k, c in self.configs.items()]

    def _local(self, exclude=None):
        return [self.configs[k] for k, storage in self.storage.items() if storage == 'local' and k != exclude]

    def configure(self, req, *, delete=False):
        with self.guard:
            if delete:
                key = req.get('id')
                if set(req) != {'id'} or not isinstance(key, str) or key not in self.storage:
                    raise SessionError('NOT_REMOVABLE', '只能移除自己添加的模型。', 403)
                if self.storage[key] == 'local':
                    self.store.save(self._local(exclude=key))
                del self.configs[key], self.storage[key]
                self.ticket = None
                return dict(removed=True)
            storage = req.get('storage', 'memory')
            if self.demo and storage != 'memory':
                DemoJob.reject()
            if storage not in ('memory', 'local'):
                raise SessionError('INVALID_STORAGE', '请选择有效的保存方式。')
            config = byok.validate({k:v for k,v in req.items() if k != 'storage'})
            for c in self.configs.values():
                if (c.api_key and c.api_key in config.model) or config.api_key in c.model:
                    raise SessionError('INVALID_MODEL', '请核对模型名称。')
                if c.model.casefold() == config.model.casefold() and (
                        c.vendor_label.lower() == config.vendor_label or
                        llm_router.model_endpoint(c.base_url) == llm_router.model_endpoint(config.base_url)):
                    raise SessionError('DUPLICATE_MODEL', '此模型已在列表中，请勿重复添加。', 409)
            if storage == 'local':
                self.store.save(self._local() + [config])
            self.ticket = None
            return self._public(self._add(config, storage), config)


    def snapshot(self):
        with self.guard:
            return deepcopy(self.task)

    def cancel(self, req):
        with self.guard:
            if self.task['status'] != 'running' or self.task['id'] != req.get('id'):
                raise SessionError('STALE_TASK', '任务已结束或发生变化。', 409)
            self.task['stopping'] = True
            return dict(status='stopping')

    def chat(self, job, req):
        if self.demo and (req.get('model_id', 'offline') != 'offline' or req.get('confirmed_cloud')):
            DemoJob.reject()
        q = req.get('question')
        if not isinstance(q, str) or not q.strip() or len(q) > 2000:
            raise SessionError('QUESTION', '请用一两句话说明想做什么。')
        if self.demo and re.search('写板|改板|写入|执行方案|生成方案', q):
            DemoJob.reject()
        ref = req.get('ref', '')
        mention = re.search(r'@([a-z]+\d+[a-z]?)', q, re.I | re.ASCII)
        if mention:
            ref = mention[1].upper()
        rails = req.get('rails', {})
        if not isinstance(rails, dict) or any(type(v) not in (float, int) or not 0 < abs(v) < 1000 for v in rails.values()):
            raise SessionError('RAILS', '请填写有效的供电上界，单位为伏。')
        if not isinstance(ref, str) or (ref and ref not in job.properties):
            raise SessionError('UNKNOWN_REF', '请选择板上的有效位号。')
        if ref and ptp.category(job.properties[ref]) == ptp.MCU and re.search('平替|替换|换料', q):
            return dict(status='answer', explanation_zh=f'{ref} 是主控，需要迁移固件、时钟和外设，不支持自动换料。',
                        cards=[], code='MCU_FIRMWARE_COUPLED')
        if not req.get('swap') and not req.get('locked_targets') and not ref and (
                re.search('报错.*怎么办|连不上|怎么用|使用说明|帮助|教程|半离线', q)
                and not re.search('写板|改板|写入|执行方案|生成方案|全板降本', q)):
            return help_overview(demo=self.demo)
        if not req.get('swap') and not req.get('locked_targets') and not ref and (
                re.search('(哪个|哪些|有什么).*芯片|芯片.*(国产|替代|平替|能换)|能换哪些芯片', q)
                and not re.search('写板|改板|写入|执行方案|生成方案|评估.*平替', q)):
            return chip_overview(job, demo=self.demo)
        if not req.get('swap') and not req.get('locked_targets') and not ref and (
                re.search('最贵|太贵|多少钱|成本|BOM|清单|概览|怎么省|如何省|能省多少|怎么查价|查库存|哪些.*省|哪些.*基础库', q)
                and not re.search('写板|改板|写入|执行方案|生成方案|全板降本|评估.*平替', q)):
            return cost_overview(job, demo=self.demo)
        if not req.get('swap') and not req.get('locked_targets') and '平替' not in q and (
                re.search('为什么|能否|可以吗|反证|保护区|护栏演练|防幻觉|能不能|能换吗|别动|不要动|不改', q)
                or not re.search('平替|降本|省钱|替换|换料|优化|更换|换成', q)):
            if not ref:
                match = re.search(r'\b([A-Z]+\d+[A-Z]?)\b', q, re.I | re.ASCII)
                if match:
                    ref = match[1].upper()
            scope = 'proof' if re.search('反证|护栏演练|防幻觉', q) else ('protected' if re.search('保护区|别动|不要动|不改', q) else 'all')
            return answer(job, ref, rails, scope=scope)
        if self.demo:
            DemoJob.reject()
        info = brief(job)
        swap = req.get('swap', '')
        chips = {c['ref']: c for c in info['regulators']}
        requested = set(re.findall(r'\b(?:U|IC)[0-9]+[A-Z]?\b', q.upper(), re.ASCII))
        if ref:
            requested.add(ref)
        if swap:
            if not isinstance(swap, str) or not re.fullmatch(r'(?:U|IC)[0-9]+[A-Z]?:C[1-9][0-9]{1,11}', swap):
                raise SessionError('CHIP', '请输入有效的立创 C 编号。')
            name, code = swap.split(':')
            source = chips.get(name)
            if (not source or code == source['sku'] or (requested and name not in requested) or
                    source['category'] == 'buck' and code not in {t['sku'] for t in source['options']}):
                raise SessionError('CHIP', '请选择板上芯片与匹配的候选型号。')
        proposals = set()
        if not swap and '平替' in q:
            available = [c for c in chips.values() if not requested or c['ref'] in requested]
            if not available:
                raise SessionError('CHIP', '没有找到可评估的芯片，请从板图选择受支持的大料。')
            if (req.get('model_id', 'offline') != 'offline' and requested and
                    all(c['category'] != 'buck' for c in available) and
                    (len(requested) > 1 or re.search('推荐|提议|建议|帮我找', q))):
                proposals = {c['ref'] for c in available}
            else:
                return dict(status='needs_chip', regulators=available)
        include_basic = req.get('include_basic', False)
        if type(include_basic) is not bool:
            raise SessionError('MODE', '全板联合降本选项无效。')
        if swap:
            chip, sku = swap.split(':')
            if include_basic and not re.search('全板|整板', q):
                q = '全板基础库降本，' + q
            q += f'。{chip} 平替为 {sku}。'
            linked = next(c['linked'] for c in info['regulators'] if c['ref']==chip)
            if linked and req.get('linked') == linked:
                q += '联动核对反馈电阻 ' + '、'.join(linked) + '。'
        if ref and not mention:
            q = f'@{ref} ' + q
        mode = req.get('model_id', 'offline')
        config = self.configs.get(mode)
        if mode != 'offline' and not (config and llm_router.usable_api_key(config.api_key)):
            raise SessionError('MODEL', '此模型尚不可用，请切换免费本地引擎。')
        if req.get('locked_targets') is not None and (swap or config):
            raise SessionError('MODE', '指定料号请使用本地核验。')
        if type(getattr(job, 'bridge', None)).__name__ == 'LcedaCliBridge':
            try:
                job.bridge.doctor()
                job.bridge.ensure_half_offline_mode()
            except LcedaCliError as exc:
                raise SessionError('EDA_NOT_READY', failure(exc)['error'] + '（启动并切换为半离线模式后直接重试即可，右侧只读问答与查价仍可用。）', 409) from exc
        if info['rails'] and not rails and req.get('confirmed_rails') is not True:
            return dict(status='needs_rail_confirmation', rails=info['rails'])
        if rails.keys() - {r['net'] for r in info['rails']}:
            raise SessionError('RAILS', '供电网络与当前工程不一致。')
        if config:
            intent = {k: v for k, v in req.items() if k not in ('confirmed_cloud', 'ticket')}
            if req.get('confirmed_cloud') is not True or not self.ticket or self.ticket != (req.get('ticket'), intent):
                self.ticket = secrets.token_hex(16), intent
                return dict(status='needs_cloud_confirmation', ticket=self.ticket[0], model=config.model)
            self.ticket = None
        task = dict(id=secrets.token_hex(12), status='running', stopping=False,
                    steps=[dict(key=k, title=v, status='running' if k=='topology' else 'pending') for k,v in STAGES.items()])
        with self.guard:
            self.task = task
        start = deepcopy(task)
        threading.Thread(target=self._run, args=(job, q, rails, swap, config, req.get('locked_targets'), proposals),
                         name='studio-plan', daemon=False).start()
        return start

    def _run(self, job, question, rails, swap, config, locked, proposals):
        start = time.monotonic()
        task = self.task

        def progress(stage):
            with self.guard:
                if task['stopping']:
                    raise Stopped
                for step in task['steps']:
                    if step['key'] == stage:
                        step['status'] = 'running'
                        break
                    step['status'] = 'done'

        def cloud(folder):
            return self.factory(config=config, log_dir=folder)

        result = dict(status='error', error='任务中断，请重试。')
        try:
            progress('topology')
            plan = job.plan(rails, swap, use_ai=bool(config), question=question, cloud=cloud if config else None,
                            locked_targets=locked, by='ref', progress=progress, proposal_refs=proposals)
            if locked and any((plan.get('selection') or {}).get('locked_targets', {}).get(r) != sku
                              for r, sku in locked.items()):
                job.pending = job.approval_token = None
                raise SessionError('LOCK_REJECTED', '部分指定料号没有通过核验，请保留采购建议，重新选择。')
            usage = job.agent.plan_summary
            summary = '原板未改动。审批后仅写入新副本。'
            if config and usage.get('explanation_zh'):
                message = usage['explanation_zh'].replace(config.api_key, '（已隐藏）')
                summary += '\n' + message.replace(config.base_url, '（已隐藏）')
            result = dict(status='done' if plan['groups'] else 'blocked', plan=plan, explanation_zh=summary,
                          model=config.model if config else LOCAL, elapsed_ms=round((time.monotonic()-start)*1000),
                          total_tokens=usage.get('total_tokens') if config else 0,
                          estimated_cost_cny=usage.get('estimated_cost_cny') if config else 0)
        except Exception as exc:
            result = dict(status='error', **failure(exc))
            if isinstance(exc, SessionError):
                result.update(error=str(exc), detail=exc.code)
            elif config and not isinstance(exc, LcedaCliError):
                result.update(error='云端方案未完成，请检查模型配置和任务范围。', detail=type(exc).__name__)
        finally:
            with self.guard:
                if task['stopping']:
                    result = dict(status='cancelled', explanation_zh='任务已停止，未生成可执行审批。')
                if result['status'] in ('error', 'cancelled'):
                    job.pending = job.approval_token = None
                for step in task['steps']:
                    if step['status'] == 'running':
                        step['status'] = 'blocked' if result['status']=='cancelled' else result['status']
                task.update(result)
                self.lock.release()
