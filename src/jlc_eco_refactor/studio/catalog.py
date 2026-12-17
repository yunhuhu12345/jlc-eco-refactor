"""Read-only LCSC catalog and MCP pricing for the active saved board."""
from datetime import datetime, timezone
import http.client
import json
import math
import re
from urllib.parse import urlsplit


class MarketError(ValueError):
    pass


def positive(n):
    if isinstance(n, str) and re.fullmatch(r'[0-9]{1,10}', n):
        n = int(n)
    return n if type(n) is int and 0 < n <= 10**9 else None


def parse_product(code, response):
    body = response.get('structuredContent')
    if not body:
        texts = [v['text'] for v in response.get('content', []) if v.get('type') == 'text']
        if len(texts) != 1:
            raise MarketError('商城未返回唯一商品详情。')
        body = json.loads(texts[0])
    if not isinstance(body, dict) or body.get('code', 200) not in (200, '200'):
        raise MarketError('商城未返回有效报价，请核对授权及查询额度。')
    product = body.get('result', body).get('productRecord') or {}
    if product.get('productCode') != code:
        raise MarketError('返回的立创编号不匹配。')
    state = product.get('stockStatus')
    url = product.get('productUrl') or ''
    if urlsplit(url).netloc != 'item.szlcsc.com' or not url.startswith('https://item.szlcsc.com/'):
        url = ''
    tiers = []
    for row in product.get('productPriceList') or []:
        low = positive(row.get('startPurchasedNumber'))
        end = row.get('endPurchasedNumber')
        high = positive(end)
        try:
            price = float(str(row.get('productPrice')))
        except (ValueError, TypeError):
            continue
        if low and (end is None or high and high >= low) and math.isfinite(price) and 0 < price <= 10**8:
            tiers.append(dict(low=low, high=high, price=price))
    return dict(code=code, stock=state if state in ('有货','无货','充足') else '未知',
                moq=positive(product.get('minBuyNumber')), step=positive(product.get('theRatio')),
                tiers=tiers, url=url, time=datetime.now(timezone.utc).isoformat(timespec='seconds'))


class Market:
    def __init__(self, key):
        self._key = key
        self.session = None
        self.counter = 0
        self.version = '2025-06-18'

    def call(self, method, params, notice=False):
        self.counter += 1
        payload = dict(jsonrpc='2.0', method=method, params=params)
        if not notice:
            payload['id'] = self.counter
        headers = {'Authorization':'Bearer '+self._key, 'Content-Type':'application/json',
                   'Accept':'application/json, text/event-stream', 'MCP-Protocol-Version':self.version}
        if self.session:
            headers['Mcp-Session-Id'] = self.session
        conn = http.client.HTTPSConnection('agent.szlcsc.com', timeout=12)
        try:
            conn.request('POST', '/mcp', json.dumps(payload), headers)
            r = conn.getresponse()
            if r.status in (401,403):
                raise MarketError('商城授权失败，请在本机启动器重新输入有效的 API Key。')
            if r.status == 429:
                raise MarketError('商城请求已限流，请稍后再试。')
            if r.status not in (200,202,204):
                raise MarketError('商城服务暂不可用，请稍后重试。')
            if notice:
                return
            if method == 'initialize':
                self.session = r.getheader('Mcp-Session-Id')
            if 'text/event-stream' in r.getheader('Content-Type',''):
                size = 0
                while size < 2_000_000:
                    line = r.readline(2_000_001)
                    size += len(line)
                    if not line:
                        break
                    if line.startswith(b'data:'):
                        msg = json.loads(line[5:])
                        if msg.get('id') == self.counter:
                            break
                else:
                    raise MarketError('商城响应过大。')
                if not line:
                    raise MarketError('商城响应中断。')
            else:
                msg = json.loads(r.read(2_000_001))
            if msg.get('id') != self.counter or msg.get('error') or msg.get('result',{}).get('isError'):
                raise MarketError('商城未完成查询，请检查授权及查询额度。')
            return msg['result']
        finally:
            conn.close()

    def fetch(self, codes):
        if not self._key:
            raise MarketError('请使用「寸金-联网查价」启动器并在本机输入商城 API Key。')
        try:
            if not self.counter:
                data = self.call('initialize',dict(protocolVersion=self.version,capabilities={},
                                  clientInfo=dict(name='cunjin',version='0.15.0')))
                if data.get('protocolVersion') not in (self.version, '2024-11-05'):
                    raise MarketError('商城协议版本不兼容。')
                self.version = data['protocolVersion']
                self.call('notifications/initialized',{},True)
            items = []
            for code in codes:
                resp = self.call('tools/call',dict(name='get_component_detail',arguments={'product_code':code}))
                items.append(parse_product(code,resp))
            return {'items':items}
        except MarketError:
            self.counter, self.session = 0, None
            raise
        except Exception:
            self.counter, self.session = 0, None
            raise MarketError('无法读取商城数据。请检查网络或稍后重试。') from None


def query_board(job, market, request):
    allowed = {p['sku'] for p in job.scan['rows'] if p.get('bom') is True and re.fullmatch(r'C[0-9]+', p.get('sku') or '')}
    codes = request.get('codes')
    if (request.get('confirmed') is not True or not isinstance(codes,list) or not 1 <= len(codes) <= 5
            or any(not isinstance(s,str) or s not in allowed for s in codes) or len(set(codes)) != len(codes)):
        raise ValueError('请核对当前板的立创编号并确认查询。')
    job.fresh()
    if 'productId' in request:
        if not isinstance(market,Catalog) or len(codes)!=1 or not isinstance(request['productId'],str) or not re.fullmatch(r'[1-9][0-9]{0,11}',request['productId']):
            raise ValueError('请填写有效的商城商品链接。')
        code = codes[0]
        item = market.fetch_one(code,request['productId'])
        if not item.get('issue'):
            # Store only the verified mapping in this job, never prices or stock.
            market.ids[code] = request['productId']
        return {'items':[item]}
    return market.fetch(codes)

# Public catalog pages: no account, redirects, cookies, or arbitrary URLs.
def catalog_ids(path):
    pairs = {}
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if '"Datasheet"' not in line or '"META"' not in line:
                continue
            try:
                outer, raw = line.split('||', 1)
                if json.loads(outer).get('type') != 'META':
                    continue
                attrs = json.loads(raw.strip().removesuffix('|')).get('attributes') or {}
                code, url = attrs.get('Supplier Part'), attrs.get('Datasheet')
                match = re.fullmatch(r'https://item\.szlcsc\.com/(?:datasheet/[^/?#]+/)?([1-9]\d{0,11})\.html', str(url))
                if match and re.fullmatch(r'C\d+', str(code)):
                    pairs.setdefault(code, set()).add(match[1])
            except (ValueError, AttributeError):
                continue
    return {k: next(iter(v)) for k,v in pairs.items() if len(v)==1}


def parse_catalog(code, item_id, html):
    def data(tag):
        found = re.findall(r'<script\b[^>]*"'+re.escape(tag)+r'"[^>]*>(.*?)</script>', html, re.S)
        return [json.loads(s) for s in found]
    page, = data('__NEXT_DATA__')
    props = page['props']['pageProps']
    web = props['webData']
    product = web['productRecord']
    if product.get('productCode') != code or str(product.get('productId')) != item_id:
        raise MarketError('商品编号不匹配')
    url = f'https://item.szlcsc.com/{item_id}.html'
    result = dict(code=code, url=url, time=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                  tiers=[], step=positive(product.get('theRatio')), moq=positive(product.get('minBuyNumber')),
                  stock='未知')
    # Only the primary domestic listing can supply identity and inventory.
    def label(value):
        return value.strip() if isinstance(value, str) and 0 < len(value) <= 120 else ''
    brand = web.get('brandVO')
    result.update(model=label(product.get('productModel')), package=label(product.get('encapsulationModel')),
                  brand=label(brand.get('brandName')) if isinstance(brand, dict) else '',
                  category=label(product.get('productType')))
    similar = props.get('similarProductRecommend')
    related = similar.get('similarProductList') if isinstance(similar, dict) else None
    if isinstance(related, list):
        # Names are evidence of exclusions only. Never use related prices or links.
        result['differentModels'] = [label(x.get('productModel')) for x in related[:12]
            if isinstance(x, dict) and label(x.get('productModel')) not in ('', result['model'])][:2]
    # Total is expressed in individual purchasable pieces. Do not add SMT stock,
    # use the unrounded warehouse count or mistake a pack count for pieces.
    count = web.get('totalStockNumber')
    if type(count) is int and 0 <= count <= 10**12:
        result.update(count=count,stock='有货' if count else '无货')
    if product.get('hasStockNow') == 'no':
        result.update(count=0,stock='无货')
    if product.get('isShowPrice') is True:
        offers = [p.get('offers') for doc in data('application/ld+json') if isinstance(doc,dict)
                  for p in doc.get('@graph',[doc]) if p.get('@type')=='Product' and p.get('sku')==code and p.get('url')==url]
        if len(offers)==1 and isinstance(offers[0],dict) and offers[0].get('priceCurrency')=='CNY':
            raw = str(offers[0].get('price'))
            if re.fullmatch(r'\d+(?:\.\d{1,9})?', raw) and 0 < float(raw) <= 10**8:
                result['reference'] = float(raw)
    return result


def directory_id(code, html):
    """Read only the primary product. Ignore recommendations, stock and FX prices."""
    raw, = re.findall(r'<script\b[^>]*"__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    page = json.loads(raw)
    web = page['props']['pageProps'].get('webData')
    if not web:
        raise MarketError('公开目录未匹配商品')
    item_id = str(web.get('productId'))
    if (web.get('productCode') != code or page.get('query', {}).get('productCode') != code + '.html'
            or not re.fullmatch(r'[1-9][0-9]{0,11}', item_id)):
        raise MarketError('公开目录编号不匹配')
    return item_id


class CatalogLimited(MarketError):
    pass


class Catalog:
    def __init__(self, ids, resolve=None):
        self.ids = ids
        self.resolve = resolve
        self.last = 0

    def _page(self, host, path):
        import time
        time.sleep(max(0, self.last + 0.35 - time.monotonic()))
        self.last = time.monotonic()
        conn = http.client.HTTPSConnection(host, timeout=9)
        try:
            conn.request('GET', path,headers={'Accept':'text/html','Cache-Control':'no-cache','User-Agent':'CunJin/0.15 catalog reader'})
            response = conn.getresponse()
            if response.status in (403,429):
                raise CatalogLimited('商城暂不允许继续查询，请稍后再试。')
            if response.status != 200:
                raise ValueError('unavailable')
            body = response.read(3000001)
            if len(body)>3000000:
                raise ValueError('oversize')
            return body.decode('utf8')
        finally:
            conn.close()

    def get(self, code, item_id):
        if not re.fullmatch(r'[1-9][0-9]{0,11}', item_id):
            raise MarketError('无有效商品编号')
        return parse_catalog(code, item_id, self._page('item.szlcsc.com', '/' + item_id + '.html'))

    def fetch_one(self, code, item_id):
        via_directory = not item_id
        if via_directory and not re.fullmatch(r'C(?!99000)[1-9][0-9]{0,11}', code):
            return dict(code=code, issue='无可核验的立创编号')
        try:
            if via_directory:
                # The public LCSC directory supplies an ID only. Domestic product
                # code and ID must both match before accepting any quote.
                page = self._page('www.lcsc.com', '/product-detail/' + code + '.html')
                item_id = directory_id(code, page)
            item = self.get(code, item_id)
            if via_directory:
                item['viaDirectory'] = True
            return item
        except CatalogLimited:
            raise
        except MarketError as exc:
            return dict(code=code, issue=str(exc))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
            return dict(code=code, issue='商品页暂不可用' if item_id else '公开目录查询失败',retryable=True)

    def fetch(self, codes):
        missing = [code for code in codes if code not in self.ids]
        extra = {}
        if missing and self.resolve:
            try:
                extra = self.resolve(missing)
            except (RuntimeError, ValueError, OSError):
                pass  # Still query the parts with known links.
        items = []
        for code in codes:
            item = self.fetch_one(code, self.ids.get(code) or extra.get(code))
            m = re.fullmatch(r'https://item\.szlcsc\.com/([1-9][0-9]{0,11})\.html', str(item.get('url') or ''))
            if m and not item.get('issue'):
                self.ids[code] = m[1]
            items.append(item)
        return {'items': items}
