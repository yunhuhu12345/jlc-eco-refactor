"""Read-only, bounded searches seeded exclusively by the current saved BOM."""
import re
from collections import Counter
from types import SimpleNamespace
from jlc_eco_refactor.cli_bridge import LCSC_SYS_LIB_UUID, LcedaCliBridge

SEARCH = '''
const {keyword,lib}=__CLI__.args;
const rows=await eda.lib_Device.search(keyword,lib,undefined,undefined,60,__CLI__.args.page || 1);
if(!Array.isArray(rows))throw Error('系统库查询未返回列表');
return rows.map(x=>({libraryUuid:x.libraryUuid,otherProperty:x.otherProperty,uuid:x.uuid,classification:x.classification}));
'''


def search_pages(ctx, keyword):
    """Bounded search. Collapse identical page overlap, keep conflicting records ambiguous."""
    rows = []
    for page in (1,2):
        batch = ctx.bridge.invoke_js(ctx.session, SEARCH, call_args={
            'keyword':keyword,'lib':LCSC_SYS_LIB_UUID,'page':page})
        if not isinstance(batch,list):
            raise ValueError('系统库暂不可用。')
        previous = rows[:]
        rows.extend(r for r in batch[:60] if r not in previous)
        if len(batch)<60:
            break
    return rows


_SMD_PKG = re.compile(
    r'(?:(?:RES|CAP)[-_ ]?SMD[-_ ]?|[RC][-_ ]?)?(0201|0402|0603|0805|1206|1210|1812|2010|2512)'
    r'(?:[-_ ]?[RCL]|(?:\(\d{4}\)))?',
    re.I,
)


def keyword_for(kind, a):
    m_pkg = _SMD_PKG.fullmatch(str(a.get('Supplier Footprint', '')).strip())
    pkg, value = (m_pkg[1] if m_pkg else ''), a.get('Value', '')
    if not pkg:
        return None
    if kind == 'R' and re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,5})?[kKM]?Ω', value):
        if value[-2].isdigit():
            return f'{pkg} {value}'
        tolerance = a.get('Tolerance', '')
        suffix = tolerance[1:] if re.fullmatch(r'±[0-9]{1,2}(?:\.[0-9]{1,4})?%', tolerance) else ''
        return f"{pkg} {value[:-1].upper()} {suffix}".strip()
    dielectric = a.get('Temperature Coefficient', '')
    if (kind == 'C' and re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,5})?[pnuµμ]F', value)
            and dielectric in ('X5R','X7R','X6S','X7S','C0G','NP0')):
        return f'{pkg} {value} {dielectric}'
    return None


def eligible_sources(scan, facts):
    by_ref = {p['ref']:p for p in facts}
    sources = {}
    for row in scan['rows']:
        code, ref = row.get('sku'), row.get('ref')
        if row.get('bom') is not True or not re.fullmatch(r'C[0-9]{1,12}', code or ''):
            continue
        p = by_ref.get(ref)
        if row.get('fitNote') or not p or p['sku'] != code or p['conflict'] or not keyword_for(ref[0], p['attrs']):
            sources[code] = None
            continue
        item = (ref[0], p['attrs'])
        if sources.setdefault(code, item) != item:
            sources[code] = None
    return {k:v for k,v in sources.items() if v}


def product_id(a):
    m = re.fullmatch(r'https://item\.szlcsc\.com/(?:datasheet/[^/?#]+/)?([1-9][0-9]{0,11})\.html', str(a.get('Datasheet')))
    return m[1] if m else None


def shortlist(rows, kind, original, excluded):
    # Fuzzy results can contain unrelated parts, pseudocodes and duplicates.
    def code(row):
        return (row.get('otherProperty') or {}).get('Supplier Part', '')
    counts = Counter(map(code, rows))
    found = []
    for row in rows:
        a = row.get('otherProperty') or {}
        sku = code(row)
        if (row.get('libraryUuid') != LCSC_SYS_LIB_UUID or not row.get('uuid') or counts[sku] != 1
                or not re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}', sku) or sku in excluded
                or a.get('Supplier') != 'LCSC' or a.get('Designator') != kind+'?'
                or a.get('Value') != original['Value'] or not a.get('Manufacturer Part')
                or a.get('Supplier Footprint') != original['Supplier Footprint']
                or a.get('JLCPCB Part Class') not in ('Basic Part','Extended Part')):
            continue
        if kind == 'C' and a.get('Temperature Coefficient') != original['Temperature Coefficient']:
            continue
        def number(s, unit):
            m = re.fullmatch(r'±?([0-9]+(?:\.[0-9]+)?)'+unit, s or '')
            return float(m[1]) if m else None
        def rating(d):
            return number(d.get('Voltage Rated') or d.get('Voltage Rating'), 'V')
        # Only order the shortlist here. The shared JS comparator checks every field again.
        def worse(x,y):
            return x is None or y is None or x > y
        penalty = int(worse(number(a.get('Tolerance'), '%'),number(original.get('Tolerance'), '%')))
        if kind == 'C':
            penalty += worse(rating(original),rating(a))
        else:
            penalty += a.get('Type') != original.get('Type')
            penalty += worse(number(a.get('Temperature Coefficient'), 'ppm/℃'),number(original.get('Temperature Coefficient'), 'ppm/℃'))
        score = (penalty, a.get('Footprint') != original['Footprint'], not product_id(a),
                 a['JLCPCB Part Class'] != 'Basic Part')
        found.append((score, sku, row['uuid']))
    # Spread equal-quality slots across manufacturers before taking duplicates.
    brands = {(r.get('otherProperty') or {}).get('Supplier Part'):
              (r.get('otherProperty') or {}).get('Manufacturer') or '' for r in rows}
    seen = Counter()
    def rank(entry):
        score, sku, _ = entry
        key = (score, brands[sku])
        seen[key] += 1
        return score, seen[key], int(sku[1:])
    return sorted(sorted(found, key=lambda x:int(x[1][1:])), key=rank)


def alternatives(job, request, fields):
    source = request.get('source')
    if (set(request)-{'confirmed','source','project','pcb'} or request.get('confirmed') is not True
            or not isinstance(source,str) or source not in job.sources):
        raise ValueError('只能查询当前板已核对过的阻容。')
    job.fresh()
    kind, original = job.sources[source]
    excluded = {x.get('sku') for x in job.scan['rows']}
    rows = search_pages(job,keyword_for(kind,original))
    picks = shortlist(rows,kind,original,excluded)[:5]
    items = []
    if picks:
        # Check authoritative identities again before touching any product pages.
        ids = {sku:uid for _,sku,uid in picks}
        checked = job.bridge.get_devices_by_lcsc_ids(job.session,list(ids))
        valid = {sku for _,sku,uid in shortlist(checked,kind,original,excluded) if ids.get(sku)==uid}
        for row in checked:
            a = row.get('otherProperty') or {}
            sku = a.get('Supplier Part')
            if sku not in valid:
                continue
            link = product_id(a)
            quote = job.catalog.fetch_one(sku,link)
            if (quote.get('model') and quote['model'] != a.get('Manufacturer Part') or
                    quote.get('package') and quote['package'] != a.get('Supplier Footprint') or
                    quote.get('brand') and a.get('Manufacturer') and quote['brand'] != a['Manufacturer']):
                continue
            attrs = {k:a[k].strip() if isinstance(a.get(k),str) else '' for k in fields}
            identity = {**attrs, **{k:a.get(k) for k in ('Supplier', 'Manufacturer', 'Designator')}}
            device = dict(uuid=row['uuid'], libraryUuid=row['libraryUuid'], otherProperty=identity)
            items.append(dict(attrs=attrs,quote=quote,device=device))
    return dict(source=source,candidates=items)


def lookup_links(bridge, session, codes):
    requested = {c for c in codes if re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}', c)}
    if not requested:
        return {}
    rows = bridge.get_devices_by_lcsc_ids(session, sorted(requested))
    codes = [(r.get('otherProperty') or {}).get('Supplier Part') for r in rows]
    result = {}
    for code, row in zip(codes, rows):
        a = row.get('otherProperty') or {}
        if (code in requested and codes.count(code) == 1 and row.get('libraryUuid') == LCSC_SYS_LIB_UUID
                and a.get('Supplier') == 'LCSC' and product_id(a)):
            result[code] = product_id(a)
    return result


def identify_model(job, request):
    """Read-only evidence. Never attach a supplier code to an unbound part."""
    ref = request.get('identify')
    if 'model_rows' in vars(job):
        row = job.model_rows.get(ref) if isinstance(ref, str) else None
    else:
        row = next((p for p in job.scan['rows'] if p.get('ref') == ref), None)
    if (not row or not isinstance(ref, str) or row.get('bom') is not True
            or set(request) - {'identify','confirmed','project','pcb'} or request.get('confirmed') is not True
            or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._+()/ -]{2,79}', row.get('model') or '')):
        raise ValueError('请核对当前板的制造商型号。')
    job.fresh()
    job = _lookup_context(job)
    model = row['model']
    unavailable = dict(model=model, issue='系统库查询失败')
    try:
        rows = job.bridge.invoke_js(job.session, SEARCH, call_args={'keyword':model,'lib':LCSC_SYS_LIB_UUID})
    except (RuntimeError, OSError):
        return unavailable
    if not isinstance(rows, list):
        return unavailable
    def exact(r):
        a = r.get('otherProperty') or {}
        return (r.get('libraryUuid') == LCSC_SYS_LIB_UUID and r.get('uuid') and a.get('Supplier') == 'LCSC'
                and a.get('Manufacturer Part') == model
                and re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}', a.get('Supplier Part') or ''))
    matches = [r for r in rows if exact(r)]
    issue = dict(model=model, issue='未找到唯一同型号记录')
    if len(matches) != 1 or len(rows) >= 60:
        return issue
    candidate, = matches
    sku = candidate['otherProperty']['Supplier Part']
    if row.get('sku') and row['sku'] != sku:
        return dict(model=model, issue='系统库料号与工程不符')
    try:
        checked = job.bridge.get_devices_by_lcsc_ids(job.session, [sku])
    except (RuntimeError, OSError):
        return unavailable
    if len(checked) != 1 or not exact(checked[0]) or checked[0]['uuid'] != candidate['uuid']:
        return issue
    attrs = checked[0]['otherProperty']
    brand = attrs.get('Manufacturer') or ''
    if (attrs.get('Supplier Part') != sku or not isinstance(brand,str) or not brand.strip()
            or brand != candidate['otherProperty'].get('Manufacturer')):
        return issue
    if row.get('brand') and row['brand'] != brand:
        return dict(model=model, issue='系统库品牌与工程不符')
    tags = candidate.get('classification')
    category = tags[-1] if isinstance(tags,list) and tags and isinstance(tags[-1],str) else ''
    return dict(model=model,brand=brand,category=category)


def _lookup_context(job):
    if hasattr(job, 'bridge'):
        return job
    # Standalone files only borrow a library connection on explicit opt-in.
    # No snapshot, editor operation or project path is sent to the browser.
    bridge = LcedaCliBridge()
    sessions = [s for s in bridge.list_sessions() if s.get('status') == 'alive' and s.get('path')]
    if len(sessions) != 1:
        raise ValueError('查询系统库需有一个已打开的本地 EDA 工程。请保留一个本地工程后重试，原库存查询仍可用。')
    return SimpleNamespace(bridge=bridge, session=sessions[0]['sessionId'], scan=job.scan,
                           sources=job.sources, fresh=job.fresh, catalog=job.catalog)


def _same_part(ctx, original):
    model, brand, package = (original[k] for k in ('model','brand','package'))
    rows = search_pages(ctx,model)
    if not isinstance(rows,list):
        raise ValueError('系统库未返回结果。')
    excluded = {r.get('sku') for r in ctx.scan['rows']}
    def select(items):
        selected = {}
        codes = Counter((x.get('otherProperty') or {}).get('Supplier Part') for x in items)
        for x in items:
            a = x.get('otherProperty') or {}
            code = a.get('Supplier Part')
            if (not isinstance(code,str) or not re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}',code)
                    or code in excluded or codes[code] != 1 or not x.get('uuid')
                    or x.get('libraryUuid') != LCSC_SYS_LIB_UUID or a.get('Supplier') != 'LCSC'
                    or (a.get('Manufacturer Part'),a.get('Manufacturer'),a.get('Supplier Footprint')) != (model,brand,package)):
                continue
            selected[code] = (x['uuid'],product_id(a))
        return selected
    first = select(rows)
    picks = sorted(first,key=lambda c:int(c[1:]))[:5]
    if not picks:
        return []
    checked = select(ctx.bridge.get_devices_by_lcsc_ids(ctx.session,picks))
    items = []
    for sku in picks:
        if sku not in checked or checked[sku][0] != first[sku][0]:
            continue
        quote = ctx.catalog.fetch_one(sku, checked[sku][1])
        if (quote.get('code') == sku and not quote.get('issue') and
                all(quote.get(k) == original[k] for k in ('model','brand','package'))):
            items.append(quote)
    return items


def restock(job, request, fields):
    """Confirmed lookup seeded by the saved BOM only, never by a pasted keyword."""
    code = request.get('restock')
    if (request.get('confirmed') is not True or set(request)-{'confirmed','restock','project','pcb'}
            or not isinstance(code,str) or not re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}',code)):
        raise ValueError('请确认按本板物料查询。')
    rows = [p for p in job.scan['rows'] if p.get('bom') is True and p.get('sku') == code]
    if not rows or any(p.get('conflict') for p in rows):
        raise ValueError('编号不在可查 BOM 内。')
    job.fresh()
    original, = job.catalog.fetch([code])['items']
    job.fresh()
    result = dict(source=code, original=original, candidates=[], same=[])
    if original.get('code') != code or original.get('issue') or original.get('count') is None:
        return dict(result, issue='原料库存未核实，未查备选。')
    identities = getattr(job,'identities',{})
    for p in rows:
        info = identities.get(p['ref'],p)
        for local, remote in [('model','model'),('brand','brand'),('pkg','package')]:
            if info.get(local) and info[local] != original.get(remote):
                field = {'model':'型号','brand':'品牌','pkg':'封装'}[local]
                return dict(result, issue=f"{field}待核对，工程 {info[local]}，商城 {original.get(remote) or '未知'}。暂停推荐。")
    if code in job.sources:
        source_model = job.sources[code][1].get('Manufacturer Part')
        if not source_model or source_model != original.get('model'):
            return dict(result, issue='原料规格记录和商城型号未能匹配，暂停推荐。')
        ctx = _lookup_context(job)
        result.update(alternatives(ctx,dict(source=code, confirmed=True),fields), mode='passive')
        for item in result['candidates']:
            q, a = item['quote'], item['attrs']
            if (q.get('model') != a['Manufacturer Part'] or q.get('package') != a['Supplier Footprint']):
                item['quote'] = dict(code=a['Supplier Part'], issue='未核实商城型号或封装')
    elif (all(original.get(k) and original[k] not in ('-','未知') for k in ('brand','package','model'))
          and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._+()%/ -]{2,79}',original['model'])):
        result.update(same=_same_part(_lookup_context(job),original), mode='same')
    else:
        result.update(issue='缺少可核对的品牌、型号或封装，暂不推荐。')
    job.fresh()
    return result

# Separate from ECO and passive substitutions. These values are for manual review.
REVIEW_FIELDS = {
    '电感': [('Value','电感量'),('Type','结构'),('Tolerance','容差'),('Current Rating','额定电流'),
            ('Current - Saturation(Isat)','饱和电流'),('DC Resistance(DCR)','直流电阻')],
    '磁珠': [('Impedance @ Frequency','阻抗及频率'),('Number of Circuits','路数'),('Tolerance','容差'),
            ('Current Rating','额定电流'),('DC Resistance(DCR)','直流电阻'),('Operating Temperature','工作温度')],
    '二极管': [('Diode Configuration','接法'),('Voltage - DC Reverse(Vr)','反向电压'),('Current - Rectified','整流电流'),
             ('Voltage - Forward(Vf@If)','正向压降及条件'),('Reverse Leakage Current (Ir)','漏电及条件'),
             ('Non-Repetitive Peak Forward Surge Current','浪涌电流'),('Operating Junction Temperature Range','结温')],
}


def _family(a):
    if a.get('Designator') in ('L?', 'FB?'):
        if a.get('Impedance @ Frequency'):
            return '磁珠'
        if re.fullmatch(r'\d+(?:\.\d+)?[pnuµμm]?H', a.get('Value') or ''):
            return '电感'
    if (a.get('Designator') == 'D?' and a.get('Diode Configuration') not in (None,'','-')
            and a.get('Voltage - DC Reverse(Vr)') and a.get('Current - Rectified')):
        return '二极管'
    return ''


def _library_items(rows):
    grouped = {}
    for row in rows:
        a = row.get('otherProperty') or {}
        sku = a.get('Supplier Part')
        if (row.get('libraryUuid') == LCSC_SYS_LIB_UUID and row.get('uuid') and a.get('Supplier') == 'LCSC'
                and re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}', sku or '') and a.get('Manufacturer Part')
                and a.get('Manufacturer') and a.get('Supplier Footprint')):
            grouped.setdefault(sku, []).append((row['uuid'], a))
    return {k:v[0] for k,v in grouped.items() if len(v)==1}


def review_parts(job, request):
    code = request.get('reviewPart')
    if (request.get('confirmed') is not True or set(request)-{'reviewPart','confirmed','project','pcb'}
            or not isinstance(code,str) or not re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}',code)):
        raise ValueError('请按本板物料确认参数对比。')
    rows = [r for r in job.scan['rows'] if r.get('sku') == code and r.get('bom') is True]
    if not rows or any(r.get('conflict') or not re.fullmatch(r'(?:L|[A-Z]*FB|D)\d+[A-Z]*',r['ref']) for r in rows):
        raise ValueError('仅支持本板电感、磁珠和二极管位号。')
    job.fresh()
    ctx = _lookup_context(job)
    def lookup(ids):
        return _library_items(ctx.bridge.get_devices_by_lcsc_ids(ctx.session,ids))
    src = lookup([code]).get(code)
    result = dict(source=code, options=[], fields=[])
    if not src:
        return dict(result,issue='系统库原料身份未核实。')
    a = src[1]
    kind = _family(a)
    if not kind or any(r['ref'].startswith('D') != (kind=='二极管') for r in rows):
        return dict(result,issue='原料规格不属于支持的对比类别。')
    identity = [('model','Manufacturer Part'),('brand','Manufacturer'),('pkg','Supplier Footprint')]
    for row in rows:
        info = getattr(job,'identities',{}).get(row['ref'],row)
        if any(info.get(k) and info[k]!=a[field] for k,field in identity):
            return dict(result,issue='工程与系统库的型号、品牌或封装不一致，请核对原料。')
    pkg = a['Supplier Footprint']
    fields = REVIEW_FIELDS[kind]
    result.update(kind=kind,model=a['Manufacturer Part'],brand=a['Manufacturer'],package=pkg,
                  fields=[[label,a.get(key) or '—'] for key,label in fields])
    if kind=='电感':
        keyword = a['Value']+' '+pkg.replace('SMD,','').removesuffix('mm')
    elif kind=='磁珠':
        keyword = pkg+' '+a['Impedance @ Frequency']
    else:
        keyword = a['Manufacturer Part'].split(',')[0]+' '+pkg.split('(')[0]
    found = _library_items(search_pages(ctx,keyword))
    excluded = {r.get('sku') for r in job.scan['rows']}
    def match(b):
        return (_family(b)==kind and b.get('Supplier Footprint')==pkg
                and b.get(fields[0][0])==a[fields[0][0]]
                and (kind!='二极管' or b.get('Manufacturer Part','').split(',')[0]==a['Manufacturer Part'].split(',')[0]))
    eligible = [sku for sku,(_,b) in found.items() if sku not in excluded and match(b)]
    def order(sku):
        b = found[sku][1]
        return (b.get('Footprint')!=a.get('Footprint'),sum(b.get(k)!=a.get(k) for k,_ in fields),int(sku[1:]))
    picks = sorted(eligible,key=order)[:5]
    checked = lookup(picks) if picks else {}
    for sku in picks:
        if sku not in checked or checked[sku][0]!=found[sku][0]:
            continue
        b = checked[sku][1]
        if not match(b) or any(b.get(k)!=found[sku][1].get(k) for _,k in identity):
            continue
        q = ctx.catalog.fetch_one(sku, product_id(b))
        if (q.get('code')!=sku or q.get('issue') or q.get('model')!=b['Manufacturer Part']
                or q.get('brand')!=b['Manufacturer'] or q.get('package')!=pkg):
            continue
        result['options'].append(dict(quote=q,values=[b.get(k) or '—' for k,_ in fields],
                                      sameFootprint=bool(a.get('Footprint') and b.get('Footprint')==a['Footprint'])))
    job.fresh()
    return result
