import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import cunjin_market as market


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.product = {'productCode':'C123', 'stockStatus':'充足', 'minBuyNumber':5, 'theRatio':10,
                        'productPriceList':[dict(startPurchasedNumber=1000, endPurchasedNumber=None, productPrice='0.2')]}
        self.body = {'code':200,'result':{'productRecord':self.product}}

    def test_one_tier(self):
        raw = {'content':[{'type':'text', 'text':json.dumps(self.body)}]}
        item = market.parse_product('C123', raw)
        self.assertEqual(item['tiers'], [{'low':1000,'high':None,'price':.2}])
        self.assertEqual(item['stock'], '充足')
        self.assertNotIn('count', item)

    def test_reject_wrong_code(self):
        with self.assertRaises(market.MarketError):
            market.parse_product('C456',{'structuredContent':self.body})

    def test_exclude_bad_price(self):
        self.product.update(productUrl='https://example.invalid',stockStatus='9999')
        self.product['productPriceList'][0]['productPrice']='NaN'
        item=market.parse_product('C123',{'structuredContent':self.body})
        self.assertEqual((item['tiers'],item['stock'],item['url']),([], '未知', ''))

    def test_requires_confirmation_and_board_membership(self):
        job=Mock(scan={'rows':[dict(sku='C123', bom=True),dict(sku='C789',bom=False)]})
        api=Mock()
        for codes, confirmed in [(['C123'],1),(['C123','C123'],True),(['C789'],True),(['C2'],True),([],True)]:
            with self.assertRaises(ValueError):
                market.query_board(job, api, dict(codes=codes,confirmed=confirmed))
        api.fetch.assert_not_called()
        market.query_board(job, api, dict(codes=['C123'],confirmed=True))
        job.fresh.assert_called_once()
        api.fetch.assert_called_once_with(['C123'])

    def test_no_key_no_request(self):
        with patch.object(market.http.client, 'HTTPSConnection') as conn:
            with self.assertRaises(market.MarketError):
                market.Market('').fetch(['C123'])
            conn.assert_not_called()

    def test_transport_protocol(self):
        init = Mock(status=200)
        init.getheader.side_effect=lambda k,*args: 'application/json' if k=='Content-Type' else None
        init.read.return_value=json.dumps({'id':1,'result':{'protocolVersion':'2025-06-18'}}).encode()
        detail = Mock(status=200)
        detail.getheader.return_value='text/event-stream'
        detail.readline.return_value=b'data: '+json.dumps({'id':3,'result':{'structuredContent': self.body}}).encode()+b'\n'
        with patch.object(market.http.client,'HTTPSConnection') as conn:
            conn.return_value.getresponse.side_effect=[init, Mock(status=202),detail]
            item=market.Market('fixture').fetch(['C123'])['items'][0]
            data=json.loads(conn.return_value.request.call_args.args[2])
            self.assertEqual(data['params'],{'name':'get_component_detail','arguments':{'product_code':'C123'}})
            self.assertEqual(item['step'],10)

    @unittest.skipUnless(shutil.which('node'), 'requires Node')
    def test_budget(self):
        subprocess.run(['node','-e',r"""
const {group,manual,calc}=require('./scripts/budget.js'),assert=require('node:assert/strict');
const board={rows:[{ref:'C1',sku:'C123',bom:true},{ref:'C2',sku:'C123',bom:true},{ref:'C3',sku:'C999',bom:false}]};
const quotes=new Map([['C123',{stock:'充足',moq:5,step:10,tiers:[{low:1000,price:.2}]}]]);
const fees=[10,20,0,5], allowed=group(board).codes;
assert.equal(calc(board,2,quotes,new Map(),fees).grand,null);
assert.equal(calc(board,500,quotes,new Map(),fees).grand,235);
const local=manual('C123,0.5,0,1,10,1,999',allowed);
const rows=calc(board,7,quotes,local,fees);
assert.equal(rows.grand,45);assert.equal(rows.rows[0].buy,20);assert.equal(rows.short,1);
assert.equal(calc(board,7,quotes,local,[0,null,0,0]).grand,null);
for(const v of ['C123,0','C123,NaN','C123,0.5\nC123,0.2','C456,1'])assert.throws(()=>manual(v,allowed));
board.rows.push({ref:'J1',sku:'',bom:null});assert.equal(calc(board,7,quotes,local,fees).grand,null);
"""], cwd=ROOT,check=True,timeout=8)

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.product={'productCode':'C12','productId':'44','minBuyNumber':1,'theRatio':100,'isShowPrice':True,'stockNumber':401,'validStockNumber':4}
        self.web={'productRecord':self.product,'totalStockNumber':400,'smtStockNumber':8000}
        self.offer={'priceCurrency':'CNY','price':.13}

    def parse(self):
        metadata={'@graph':[{'@type':'Product','sku':'C12','url':'https://item.szlcsc.com/44.html','offers':self.offer}]}
        web={'props':{'pageProps':{'webData':self.web}}}
        html='<script type="application/ld+json">'+json.dumps(metadata)+'</script><script id="__NEXT_DATA__">'+json.dumps(web)+'</script>'
        return market.parse_catalog('C12','44',html)

    def test_pack_rounded_count_and_reference_price(self):
        row=self.parse()
        self.assertEqual((row['count'],row['step'],row['reference'],row['tiers']),(400,100,.13,[]))
        self.web['totalStockNumber']=0
        self.assertEqual(self.parse()['stock'],'无货')
        self.web.pop('totalStockNumber')
        self.assertNotIn('count',self.parse())

    def test_domestic_identity_comes_only_from_primary_record(self):
        self.product.update(productModel='XYZ8',encapsulationModel='SOP-8',productType='电源')
        self.web['brandVO']={'brandName':'Factory'}
        other={'productModel':'XYZ8A','stockNumber':999999,'productCode':'C999'}
        props=dict(webData=self.web,similarProductRecommend=dict(similarProductList=[other]))
        html='<script id="__NEXT_DATA__">'+json.dumps({'props':{'pageProps':props}})+'</script>'
        item=market.parse_catalog('C12','44',html)
        self.assertEqual((item['brand'],item['model'],item['package']),('Factory','XYZ8','SOP-8'))
        self.assertEqual((item['count'],item['differentModels']),(400,['XYZ8A']))
        self.assertNotIn('C999',str(item))

    def test_currency_and_identity(self):
        self.offer['priceCurrency']='USD'
        self.assertNotIn('reference',self.parse())
        self.product['productCode']='C122'
        with self.assertRaises(market.MarketError): self.parse()

    def test_restrict_sources(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'board.epcb2'
            lines=[]
            for code,link in [('C1','https://item.szlcsc.com/datasheet/ABC/23.html'),('C2','https://example.com/24.html'),('C3','https://item.szlcsc.com/25.html'),('C3','https://item.szlcsc.com/26.html')]:
                lines.append('{"type":"META"}||'+json.dumps(dict(attributes={'Supplier Part':code,'Datasheet':link}))+'|')
            p.write_text('\n'.join(lines),'utf8')
            self.assertEqual(market.catalog_ids(p),{'C1':'23'})
        with patch.object(market.http.client,'HTTPSConnection') as conn:
            self.assertIn('issue',market.Catalog({}).fetch(['C99000001'])['items'][0])
            conn.assert_not_called()

    def test_catalog_always_requeries_and_never_falls_back(self):
        api=market.Catalog({'C12':'44'})
        with patch.object(market.http.client,'HTTPSConnection') as conn,patch.object(market,'parse_catalog',return_value={'code':'C12','count':100}):
            r=conn.return_value.getresponse.return_value
            r.status=200;r.read.return_value=b'abc'
            with patch('time.sleep'):
                api.fetch(['C12'])
                api.fetch(['C12'])
                self.assertEqual(conn.call_count,2)
                r.status=503
                self.assertNotIn('count',api.fetch(['C12'])['items'][0])
                self.assertEqual(conn.call_count,3)

    @unittest.skipUnless(shutil.which('node'),'requires Node')
    def test_explicit_estimate_only(self):
        subprocess.run(['node','-e',r"""
const {calc}=require('./scripts/budget.js'),a=require('node:assert/strict');
const board={rows:[{ref:'R1',sku:'C4',bom:true}]}, q=new Map([['C4',{count:0,step:100,reference:.02}]]);
const run=(local=new Map(),fees=[2,3,0,1],estimate=true)=>calc(board,5,q,local,fees,estimate);
a.equal(run().grand,8);a.equal(run().short,1);a.equal(run().rows[0].source,'公开参考价');
a.equal(run(undefined,undefined,false).grand,null);a.equal(run(undefined,[2,null,0,1]).grand,null);
a.equal(run(new Map([['C4',{count:101,tiers:[{price:.05,low:1}]}]])).grand,11);
"""], cwd=ROOT,check=True,timeout=8)

    def test_readonly_native_origin(self):
        import cunjin as cj
        import threading
        job=Mock(scan={'id':'pcb','projectId':'proj','rows':[{'sku':'C12','bom':True}]},digest='d',manifest='demo')
        job.catalog.fetch.return_value={'items':[]}
        with cj.panel(job) as server:
            thread=threading.Thread(target=server.serve_forever,args=(0.02,),daemon=True);thread.start()
            try:
                def call(route,proj='proj',origin='https://client'):
                    c=market.http.client.HTTPConnection(server.address,timeout=3)
                    try:
                        c.request('POST',server.base+route,json.dumps(dict(confirmed=True,pcb='pcb',project=proj,codes=['C12'])),{'Origin':origin,'X-Cunjin':'1','Content-Type':'application/json'})
                        r=c.getresponse();r.read();return r.status,r.getheader('Access-Control-Allow-Origin')
                    finally:c.close()
                self.assertEqual(call('plan'),(403,None));self.assertEqual(call('apply'),(403,None))
                self.assertEqual(call('catalog',origin='https://other.invalid'),(403,None))
                self.assertEqual(call('catalog','other')[0],400);job.catalog.fetch.assert_not_called()
                self.assertEqual(call('catalog'),(200,'https://client'))
            finally:server.shutdown();thread.join()

class PanelTransferTests(unittest.TestCase):
    @staticmethod
    def read(body, headers=(('Transfer-Encoding','chunked'),), catalog=True):
        import cunjin
        from email.message import Message
        from io import BytesIO
        msg = Message()
        for key, value in headers:
            msg[key] = value
        return cunjin.LocalPanel.read_request(Mock(headers=msg, rfile=BytesIO(body)), catalog)

    def test_streamed_catalog(self):
        self.assertEqual(self.read(b'1\r\n{\r\n1\r\n}\r\n0\r\n\r\n'), b'{}')
        self.assertEqual(len(self.read(b'2000\r\n'+b'a'*8192+b'\r\n0\r\n\r\n')),8192)
        self.assertEqual(len(self.read(b'1\r\na\r\n'*128+b'0\r\n\r\n')),128)

    def test_truncated_and_invalid_chunks(self):
        for raw in (b'2\r\n{',b'1\r\n{xx',b'2\r\n{}\r\n',b'0\r\nx\n',b'2001\r\n',b'Z\r\n',b'1\r\na\r\n'*129+b'0\r\n\r\n'):
            with self.subTest(raw=raw[:8]), self.assertRaises(ValueError):
                self.read(raw)

    def test_fixed_length_and_mixed_headers(self):
        fixed=('Content-Length','2')
        stream=('Transfer-Encoding','chunked')
        self.assertEqual(self.read(b'{}',[fixed],False),b'{}')
        for headers in ([fixed,fixed],[stream,fixed],[stream,stream],[('Content-Length','3')],[('Content-Length','+2')],[]):
            with self.subTest(headers=headers), self.assertRaises(ValueError):
                self.read(b'{}',headers)
        with self.assertRaises(ValueError):
            self.read(b'0\r\n\r\n',catalog=False)

    def test_loopback_eda_stream_requires_board_identity(self):
        import cunjin as cj
        import threading
        job=Mock(scan={'id':'pcb','projectId':'proj','rows':[{'sku':'C12','bom':True}]},digest='d',manifest='demo')
        job.catalog.fetch.return_value={'items':[{'code':'C12'}]}
        with cj.panel(job) as server:
            thread=threading.Thread(target=server.serve_forever,args=(0.02,),daemon=True)
            thread.start()
            try:
                def call(**ids):
                    c=market.http.client.HTTPConnection(server.address,timeout=3)
                    try:
                        body=json.dumps(dict(confirmed=True,codes=['C12'],**ids)).encode()
                        c.request('POST',server.base+'catalog',iter([body[:8],body[8:]]),{'Origin':'http://'+server.address,'X-Cunjin':'1','Content-Type':'application/json'},encode_chunked=True)
                        r=c.getresponse();r.read();return r.status
                    finally:c.close()
                self.assertEqual(call(),400)
                self.assertEqual(call(project='other',pcb='pcb'),400)
                job.catalog.fetch.assert_not_called()
                self.assertEqual(call(project='proj',pcb='pcb'),200)
                job.catalog.fetch.assert_called_once_with(['C12'])
            finally:server.shutdown();thread.join()

    @unittest.skipUnless(shutil.which('node'),'requires Node')
    def test_shortage_unknown_and_filtering(self):
        subprocess.run(['node','-e',r"""
const {calc,select}=require('./scripts/budget.js'),a=require('node:assert/strict');
const rows=[1,2,3,4].map(i=>({ref:'R'+i,model:'TNPU'+i,bom:true,sku:'C'+i}));
const q=new Map([['C1',{stock:'有货'}],['C2',{count:9,step:10,reference:1}],['C3',{count:0,reference:20}],['C4',{count:7}]]);
const result=calc({rows},7,q,new Map(),[0,0,0,0],true);
const view=(f,t='')=>select(result.rows,f,t,'cost').map(x=>x.code);
a.deepEqual(view('short'),['C3','C2']);a.deepEqual(view('unknown'),['C1']);
a.deepEqual(view('missing'),['C1','C4']);a.deepEqual(view('all','tnpu3'),['C3']);
a.equal(result.rows[1].shortage,1);a.equal(result.rows[2].shortage,7);
a.equal(result.rows[0].shortage,null);a.equal(result.grand,null);a.equal(result.total,150);
"""],cwd=ROOT,check=True,timeout=8)

class DirectoryIdentityTests(unittest.TestCase):
    def html(self, code='C12', product=44):
        web=dict(productCode=code,productId=product,stock=111,price=123,
                 alternatePartList=[dict(productCode='C12',productId=100)])
        return '<script id="__NEXT_DATA__">'+json.dumps(dict(query=dict(productCode='C12.html'),props=dict(pageProps=dict(webData=web))))+'</script>'

    def test_directory_rejects_related_or_conflicting_products(self):
        for code,product in [('C13',44),('C12','44/1'),('C12',True),('C12',0)]:
            with self.assertRaises(market.MarketError):
                market.directory_id('C12',self.html(code,product))
        with self.assertRaises(ValueError):
            market.directory_id('C12',self.html()*2)

    def test_directory_is_only_a_locator(self):
        api=market.Catalog({})
        record=dict(productCode='C12',productId='44')
        def domestic():
            data=dict(productRecord=record,totalStockNumber=0)
            return '<script id="__NEXT_DATA__">'+json.dumps(dict(props=dict(pageProps=dict(webData=data))))+'</script>'
        api._page=Mock(side_effect=[self.html(),domestic(),self.html(),OSError()])
        first=api.fetch_one('C12',None)
        self.assertEqual(first['count'],0)
        self.assertNotIn('reference',first)
        self.assertEqual(api._page.call_args.args,('item.szlcsc.com','/44.html'))
        self.assertNotIn('count',api.fetch_one('C12',None))
        self.assertEqual(api._page.call_count,4)
        record['productCode']='C13'
        api._page=Mock(side_effect=[self.html(),domestic()])
        self.assertIn('不匹配',api.fetch_one('C12',None)['issue'])

    def test_directory_rate_limit_stops(self):
        with patch.object(market.http.client,'HTTPSConnection') as conn:
            conn.return_value.getresponse.return_value.status=429
            with self.assertRaises(market.CatalogLimited):market.Catalog({}).fetch(['C123','C222'])
            self.assertEqual(conn.call_count,1)

    def test_brand_match_requires_exact_and_confirmed_identity(self):
        import cunjin_parts as parts
        p=dict(ref='U1',bom=True,model='M-700',sku='')
        job=Mock(scan=dict(rows=[p]))
        row=dict(libraryUuid=parts.LCSC_SYS_LIB_UUID,uuid='d',classification=['芯片','运放'],otherProperty={
            'Manufacturer':'Test','Manufacturer Part':'M-700','Supplier':'LCSC','Supplier Part':'C123'})
        req=dict(identify='U1',confirmed=True)
        near=dict(row,otherProperty={**row['otherProperty'],'Manufacturer Part':'M-700D'})
        def check(rows):
            job.bridge.invoke_js.return_value=rows
            return parts.identify_model(job,req)
        job.bridge.get_devices_by_lcsc_ids.return_value=[row]
        self.assertEqual(check([near,row]),dict(model='M-700',brand='Test',category='运放'))
        self.assertEqual(p['sku'],'')
        for rows in ([near],[row,row],[dict(row,libraryUuid='fake')],[]):
            self.assertNotIn('brand',check(rows))
        job.bridge.get_devices_by_lcsc_ids.return_value=[dict(row,uuid='wrong')]
        self.assertNotIn('brand',check([row]))
        for bad in [dict(req,identify='U2'),dict(req,model='fake'),dict(req,confirmed=1)]:
            with self.assertRaises(ValueError):parts.identify_model(job,bad)
        job.bridge.invoke_js.side_effect=RuntimeError('offline')
        self.assertEqual(check([])['issue'],'系统库查询失败')
        p['bom']=False
        with self.assertRaises(ValueError):check([row])
