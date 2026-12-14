import http.client
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import cunjin


class PassiveScreeningTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'requires Node')
    def test_joint_procurement(self):
        result = subprocess.run(['node', str(ROOT/'tests/joint.cjs')], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf8', 'replace'))

    @unittest.skipUnless(shutil.which('node'), 'requires Node')
    def test_revb_decisions_and_same_facts_from_local_panel(self):
        pcb = ROOT/'examples/case9_revb_4layer_stm32_dual_bus_node/pcb/PCB1.epcb2'
        result = subprocess.run(['node',str(ROOT/'tests/passive.cjs'),str(pcb)],capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr.decode('utf8','replace'))
        scan = json.loads(result.stdout)
        facts = cunjin.passive_facts(pcb,scan)
        self.assertEqual({p['ref']:p for p in facts},{p['ref']:p for p in scan['passives']})
        self.assertEqual(cunjin.passive_facts(pcb,dict(scan,id='other')),[])

    def test_local_facts_match_board_and_do_not_query_store(self):
        job=Mock(scan={'id':'pcb','projectId':'proj','rows':[]},passives=[{'ref':'R1'}],digest='d',manifest='demo')
        with cunjin.panel(job) as server:
            thread=threading.Thread(target=server.serve_forever,args=(0.02,),daemon=True)
            thread.start()
            try:
                def post(**params):
                    conn=http.client.HTTPConnection(server.address,timeout=3)
                    try:
                        body=json.dumps({'factsOnly':True,**params}).encode()
                        conn.request('POST',server.base+'catalog',iter([body]),{'Origin':'https://client','X-Cunjin':'1','Content-Type':'application/json'},encode_chunked=True)
                        r=conn.getresponse();return r.status,json.loads(r.read())
                    finally:conn.close()
                self.assertEqual(post(project='other',pcb='pcb')[0],400)
                self.assertEqual(post(project='proj',pcb='pcb',codes=['C12'])[0],400)
                self.assertEqual(post(project='proj',pcb='pcb'),(200,{'passives':job.passives}))
                job.fresh.assert_called_once()
                job.catalog.fetch.assert_not_called()
                job.plan.assert_not_called();job.apply.assert_not_called()
            finally:server.shutdown();thread.join()

class LivePartsTests(unittest.TestCase):
    def test_link_lookup_is_official_exact_unique_only(self):
        import cunjin_parts as parts
        bridge = Mock()
        def item(sku, library=parts.LCSC_SYS_LIB_UUID):
            attrs={'Supplier Part':sku, 'Supplier':'LCSC','Datasheet':'https://item.szlcsc.com/456.html'}
            return dict(libraryUuid=library,otherProperty=attrs)
        bridge.get_devices_by_lcsc_ids.return_value=[item('C123'),item('C456','other'),item('C14'),item('C14'),item('C77')]
        self.assertEqual(parts.lookup_links(bridge,'s',['C123','C456','C14','C99000001','C99123']),{'C123':'456'})
        bridge.get_devices_by_lcsc_ids.assert_called_once_with('s',['C123','C14','C456','C99123'])

    def test_no_client_supplied_candidate_or_keyword(self):
        job=Mock(sources={'C12':None})
        for data in [dict(source='C14',confirmed=True),dict(source='C12'),dict(source='C12',codes=['C8'],confirmed=True),dict(source='C12',keyword='x',confirmed=True)]:
            with self.assertRaises(ValueError):cunjin.alternatives(job,data,cunjin.PASSIVE_FIELDS)
        job.fresh.assert_not_called()

    def test_every_board_derives_its_own_sources(self):
        a={'Supplier Footprint':'0402','Value':'1uF','Temperature Coefficient':'X5R'}
        for sku in ['C12345','C544332']:
            rows=[dict(ref='C2',sku=sku,bom=True)]
            facts=[dict(ref='C2',sku=sku,attrs=a,conflict=False)]
            self.assertEqual(cunjin.eligible_sources(dict(rows=rows),facts),{sku:('C',a)})
            facts[0]['conflict']=True
            self.assertFalse(cunjin.eligible_sources(dict(rows=rows),facts))
            facts[0]['conflict']=False
            rows[0]['bom']=False
            self.assertFalse(cunjin.eligible_sources(dict(rows=rows),facts))

    def test_wrong_device_identity_never_triggers_price_lookup(self):
        import cunjin_parts as parts
        original={'Supplier Footprint':'0603','Value':'1uF','Temperature Coefficient':'X5R','Footprint':'local'}
        spec={**original,'Supplier':'LCSC','Supplier Part':'C222','Designator':'C?','Manufacturer Part':'abc','JLCPCB Part Class':'Extended Part','Datasheet':'https://item.szlcsc.com/456.html'}
        found=dict(libraryUuid=parts.LCSC_SYS_LIB_UUID,otherProperty=spec,uuid='a')
        job=Mock(sources={'C111':('C',original)},scan={'rows':[dict(sku='C111')]})
        job.bridge.invoke_js.return_value=[found]
        job.bridge.get_devices_by_lcsc_ids.return_value=[dict(found,uuid='b')]
        self.assertFalse(cunjin.alternatives(job,dict(confirmed=True,source='C111'),cunjin.PASSIVE_FIELDS)['candidates'])
        job.catalog.fetch_one.assert_not_called()

    def test_missing_link_resolved_again_each_time(self):
        resolve=Mock(side_effect=[{'C12':'234'},{}])
        api=cunjin.Catalog({},resolve)
        api._page=Mock(side_effect=OSError())
        api.get=Mock(return_value=dict(code='C12',count=500))
        self.assertEqual(api.fetch(['C12'])['items'][0]['count'],500)
        self.assertNotIn('count',api.fetch(['C12'])['items'][0])
        self.assertEqual(resolve.call_count,2)

    def test_only_verified_link_for_board_member_is_remembered(self):
        job=Mock(scan={'rows':[dict(sku='C12',bom=True)]})
        catalog=cunjin.Catalog({})
        catalog.get=Mock(return_value={'code':'C12','issue':'商品编号不匹配'})
        from cunjin_market import query_board
        def check(code,item):return query_board(job,catalog,dict(confirmed=True,codes=[code],productId=item))
        for args in [('C12','0'),('C12','123/44'),('C11','123')]:
            with self.assertRaises(ValueError):check(*args)
        catalog.get.assert_not_called()
        check('C12','123');self.assertEqual(catalog.ids,{})
        catalog.get.return_value={'code':'C12','count':0}
        check('C12','456');self.assertEqual(catalog.ids,{'C12':'456'})
        catalog.get.return_value={'code':'C12','count':120}
        self.assertEqual(catalog.fetch(['C12'])['items'][0]['count'],120)

    @unittest.skipUnless(shutil.which('node'), 'requires Node')
    def test_board_switch_and_new_check_discard_old_market_data(self):
        subprocess.run(['node',str(ROOT/'tests/stock_ui.cjs')],check=True,timeout=10)
