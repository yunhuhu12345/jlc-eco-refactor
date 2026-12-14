import base64
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from cunjin import FileInventory, panel, restock, PASSIVE_FIELDS
from cunjin_parts import LCSC_SYS_LIB_UUID


def row(kind, uid, data, ticket=1):
    return json.dumps(dict(type=kind, id=uid, ticket=ticket)) + '||' + json.dumps(data) + '|\n'


def attr(uid, key, value):
    return row('ATTR', uid, dict(parentId='a', key=key, value=value))


def component(uid, ref, **extra):
    return row('COMPONENT', uid, dict(attrs={'Device':'lib','Designator':ref, **extra}))


class FileInventoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'test.epcb2'
        self.text = (row('DOCHEAD', 'lib', dict(docType='DEVICE', uuid='lib')) +
                     row('META', 'lib', dict(private='omit-me', attributes={
                         'Supplier Part':'C123', 'Add into BOM':'yes', 'Manufacturer':'</script>'})) +
                     row('DOCHEAD', 'p', dict(docType='PCB', uuid='p')) +
                     component('a','r1') + component('b','R2', **{'Add into BOM':'no'}) +
                     component('c','U1', **{'Supplier Part':'C456'}))

    def read(self, tail=''):
        self.path.write_text(self.text + tail, encoding='utf8')
        return FileInventory(self.path)

    def test_bom_conflicts_and_deletions(self):
        pair = attr('x','Footprint','one') + attr('y','Footprint','two')
        self.assertEqual(self.read(pair).scan['rows'], [])
        job = self.read(pair + row('ATTR','y',None,2) + attr('y','Footprint','two'))
        self.assertEqual(job.scan['rows'], [dict(ref='R1',sku='C123',bom=True)])
        self.assertNotIn('omit-me', job.inventory_log)
        self.assertEqual(self.read(row('COMPONENT','a',None,2)).scan['rows'], [])

    def test_duplicate_reference_and_unrelated_attributes(self):
        with self.assertRaises(ValueError):
            self.read(component('d','R1'))
        with self.assertRaises(ValueError):
            self.read(attr('x','Designator','R4') + attr('y','Designator','R5'))
        self.assertEqual(len(self.read(attr('x','custom','1')+attr('y','custom','2')).scan['rows']),1)

    def test_file_model_lookup_without_price_binding(self):
        from cunjin_parts import identify_model
        job = self.read(row('COMPONENT', 'u', {'attrs':{'Designator':'U4','Add into BOM':'yes','MPN':'ABC-456'}}))
        self.assertEqual([p['ref'] for p in job.scan['rows']], ['R1'])
        rec = dict(libraryUuid=LCSC_SYS_LIB_UUID, uuid='u', classification=['IC','运放'], otherProperty={
            'Manufacturer Part':'ABC-456', 'Manufacturer':'PartCo','Supplier':'LCSC','Supplier Part':'C612'})
        ctx = SimpleNamespace(bridge=Mock(),session='test')
        ctx.bridge.invoke_js.return_value=[rec]
        ctx.bridge.get_devices_by_lcsc_ids.return_value=[rec]
        with patch('cunjin_parts._lookup_context',return_value=ctx) as borrow:
            for req in [dict(identify='R2',confirmed=True),dict(identify='U4'),dict(identify='U4',confirmed=True,model='DEF')]:
                with self.assertRaises(ValueError):
                    identify_model(job,req)
            borrow.assert_not_called()
            result=identify_model(job,dict(identify='U4',confirmed=True))
            self.assertEqual(result,dict(model='ABC-456',brand='PartCo',category='运放'))
            self.assertEqual(ctx.bridge.invoke_js.call_args.kwargs['call_args']['keyword'],'ABC-456')
            ctx.bridge.invoke_js.return_value=[rec,rec]
            self.assertNotIn('brand',identify_model(job,dict(identify='U4',confirmed=True)))
        self.assertEqual(job.scan['rows'],[dict(ref='R1',sku='C123',bom=True)])


    def test_review_only_uses_confirmed_board_id_and_verified_product(self):
        import cunjin_parts as parts
        board=dict(ref='L1',sku='C101',bom=True,model='L-A')
        job=SimpleNamespace(scan={'rows':[board]},bridge=Mock(),session='local',catalog=Mock(),fresh=Mock())
        def record(code,model):
            return dict(libraryUuid=LCSC_SYS_LIB_UUID,uuid=code,otherProperty={'Supplier':'LCSC',
                'Supplier Part':code,'Manufacturer Part':model,'Manufacturer':'Lab','Designator':'L?',
                'Supplier Footprint':'0603','Value':'10uH','Current Rating':'2A'})
        src,dst=record('C101','L-A'),record('C102','L-B')
        req=dict(reviewPart='C101',confirmed=True)
        for bad in [dict(req,keyword='x'),dict(req,confirmed=1),dict(req,reviewPart='C999')]:
            with self.assertRaises(ValueError):parts.review_parts(job,bad)
        job.bridge.get_devices_by_lcsc_ids.assert_not_called()
        job.bridge.invoke_js.return_value=[src,dst]
        job.bridge.get_devices_by_lcsc_ids.side_effect=[[src],[dict(dst,uuid='incorrect')],[src],[dst],[src],[dst]]
        self.assertEqual(parts.review_parts(job,req)['options'],[])
        job.catalog.fetch_one.assert_not_called()
        job.catalog.fetch_one.return_value=dict(code='C102',model='L-B',brand='Lab',package='0402')
        self.assertEqual(parts.review_parts(job,req)['options'],[])
        job.catalog.fetch_one.return_value['package']='0603'
        result=parts.review_parts(job,req)
        self.assertEqual(result['kind'],'电感')
        self.assertEqual(len(result['options']),1)
        self.assertNotIn('candidates',result)
        self.assertEqual(board['sku'],'C101')
        self.assertEqual(parts._family({'Designator':'D?','Type':'ESD'}),'')
        self.assertEqual(parts._family({'Designator':'L?','Impedance @ Frequency':'120Ω@100MHz'}),'磁珠')

    def test_max_two_library_pages_and_stable_equal_scores(self):
        import cunjin_parts as parts
        job=SimpleNamespace(bridge=Mock(),session='local')
        job.bridge.invoke_js.side_effect=[list(range(60)),list(range(50,110))]
        self.assertEqual(parts.search_pages(job,'term'),list(range(110)))
        self.assertEqual([c.kwargs['call_args']['page'] for c in job.bridge.invoke_js.call_args_list],[1,2])
        attrs={'Value':'10nF','Supplier Footprint':'0402','Temperature Coefficient':'X7R','Footprint':'fp',
               'Manufacturer Part':'abc','Designator':'C?','Supplier':'LCSC','JLCPCB Part Class':'Basic Part'}
        rows=[dict(libraryUuid=LCSC_SYS_LIB_UUID,uuid=c,otherProperty={**attrs,'Supplier Part':c}) for c in ['C20','C3']]
        self.assertEqual([c for _,c,_ in parts.shortlist(rows,'C',attrs,set())],['C3','C20'])
        self.assertEqual(parts.shortlist(rows,'C',attrs,set()),parts.shortlist(rows[::-1],'C',attrs,set()))
        third=dict(rows[0],uuid='C90',otherProperty={**attrs,'Manufacturer':'Other','Supplier Part':'C90'})
        self.assertEqual([c for _,c,_ in parts.shortlist(rows+[third],'C',attrs,set())],['C3','C90','C20'])


    def test_browser_payload_and_policy(self):
        with panel(self.read()) as server:
            page = server.home
            self.assertNotIn('@@FILE@@',page)
            self.assertEqual(page.count('</script>'),2)
            code = page.split('<script>')[1].split('</script>')[0]
            self.assertIn(base64.b64encode(hashlib.sha256(code.encode()).digest()).decode(),page)
            self.assertIn("connect-src 'self'",page)

    def test_service_only_accepts_confirmed_current_bom(self):
        with panel(self.read()) as server:
            fetch = server.job.catalog.fetch = Mock(return_value={'items':[]})
            thread = threading.Thread(target=server.serve_forever, args=(.02,))
            thread.start()
            def post(route='catalog', **params):
                conn = HTTPConnection(server.address, timeout=5)
                try:
                    conn.request('POST', server.base + route, json.dumps(params), {
                        'Origin':'http://'+server.address,'Content-Type':'application/json','X-Cunjin':'1'})
                    response = conn.getresponse()
                    response.read()
                    return response.status
                finally:
                    conn.close()
            try:
                for route in ['plan','apply','quote']:
                    self.assertEqual(post(route),403)
                for extra in ({'restock':'C123'},{'source':'C123'},{'identify':'R1'},{'factsOnly':True}):
                    self.assertEqual(post(confirmed=True,codes=['C123'],**extra),400)
                self.assertEqual(post(codes=['C123']),400)
                self.assertEqual(post(confirmed=True,codes=['C456']),400)
                self.assertEqual(post(confirmed=True,codes=['C123']),200)
                self.path.write_text(self.text+'\n',encoding='utf8')
                self.assertEqual(post(confirmed=True,codes=['C123']),400)
                fetch.assert_called_once_with(['C123'])
            finally:
                server.shutdown()
                thread.join()

    def test_non_component_pad_records_do_not_break_inventory(self):
        tail = row('PAD_NET', '["PAD_NET","a",1]', {'padNet':'GND'})
        self.assertEqual(self.read(tail).scan['rows'][0]['ref'],'R1')

    def test_restock_query_is_derived_only_from_current_bom(self):
        job = self.read()
        job.catalog.fetch = Mock()
        for req in [{'restock':'C123'}, {'restock':'C123','confirmed':1},
                    {'restock':'C456','confirmed':True}, {'restock':'C123','confirmed':True,'model':'other'}]:
            with self.assertRaises(ValueError):
                restock(job,req,PASSIVE_FIELDS)
        job.catalog.fetch.assert_not_called()
        job.catalog.fetch.return_value={'items':[dict(code='C123',count=0,model='XYZ',brand='other')]}
        with patch('cunjin_parts.LcedaCliBridge') as cli:
            answer=restock(job,dict(restock='C123',confirmed=True),PASSIVE_FIELDS)
            self.assertIn('品牌',answer['issue'])
            cli.assert_not_called()

    def test_exact_mpn_needs_two_matching_library_records_and_catalog(self):
        original = dict(code='C123',model='ABC-10',brand='Factory',package='SOP-8',count=0)
        row0 = dict(ref='U1',sku='C123',bom=True,brand='Factory',model='ABC-10',pkg='SOP-8')
        job = SimpleNamespace(bridge=Mock(),session='test',fresh=Mock(),catalog=Mock(),sources={},scan={'rows':[row0]})
        job.catalog.fetch.return_value={'items':[original]}
        record = dict(libraryUuid=LCSC_SYS_LIB_UUID,uuid='x',otherProperty={
            'Supplier':'LCSC','Supplier Part':'C321','Manufacturer':'Factory',
            'Manufacturer Part':'ABC-10','Supplier Footprint':'SOP-8'})
        req=dict(restock='C123',confirmed=True)
        def lookup():
            return restock(job,req,PASSIVE_FIELDS)['same']
        job.bridge.get_devices_by_lcsc_ids.return_value=[record]
        for key,value in [('Manufacturer Part','ABC-10A'),('Manufacturer','X'),('Supplier Footprint','SSOP-8'),('Supplier Part','C123')]:
            job.bridge.invoke_js.return_value=[dict(record,otherProperty={**record['otherProperty'],key:value})]
            self.assertFalse(lookup())
        job.bridge.invoke_js.return_value=[record,record]
        self.assertFalse(lookup())
        job.bridge.invoke_js.return_value=[record]
        job.bridge.get_devices_by_lcsc_ids.return_value=[dict(record,uuid='wrong')]
        self.assertFalse(lookup())
        job.catalog.fetch_one.assert_not_called()
        job.bridge.get_devices_by_lcsc_ids.return_value=[record]
        job.catalog.fetch_one.return_value=dict(original,code='C321',package='SSOP-8')
        self.assertFalse(lookup())
        job.catalog.fetch_one.return_value=dict(original,code='C321',count=20)
        self.assertEqual(lookup()[0]['count'],20)
        self.assertEqual(job.scan['rows'][0]['sku'],'C123')

    def test_optional_library_requires_unambiguous_session(self):
        job=self.read()
        job.catalog.fetch=Mock(return_value={'items':[dict(code='C123',model='ABC',brand='</script>',package='QFP',count=0)]})
        with patch('cunjin_parts.LcedaCliBridge') as bridge:
            for records in [[],[{'path':'one','status':'alive'},{'path':'two','status':'alive'}]]:
                bridge.return_value.list_sessions.return_value=records
                with self.assertRaisesRegex(ValueError,'本地 EDA'):
                    restock(job,dict(restock='C123',confirmed=True),PASSIVE_FIELDS)
            bridge.return_value.invoke_js.assert_not_called()
