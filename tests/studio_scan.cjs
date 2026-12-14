const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const scan = require('../scripts/studio_scan.js');
const root = path.join(__dirname,'../examples');
const read = name => scan.parse(fs.readFileSync(path.join(root,name,'pcb/PCB1.epcb2'),'utf8'),name);
const rev = read('case9_revb_4layer_stm32_dual_bus_node');
const power = read('case7_routed_dcdc_chip_swap');
assert.equal(rev.rows.length,72);
assert.equal(scan.summary(rev).groups.size,26);
assert.equal(scan.summary(rev).unknown,0);
assert.equal(scan.summary(power).unknown,1);
assert.equal(scan.compare(power,power).net,null);
assert.throws(()=>scan.compare(rev,power),/UUID/);
const subset=rev.rows.filter(p=>p.sku==='C466768');
assert.equal(subset.length,5);
const change=n=>({...rev,rows:rev.rows.map(p=>subset.slice(0,n).includes(p)?{...p,sku:'C14663',cls:'基础库'}:p)});
assert.equal(scan.compare(rev,change(4)).net,0);
assert.equal(scan.compare(rev,change(5)).net,1);
assert.equal(scan.compare(change(5),rev).net,-1);
assert.equal(scan.compare(rev,change(5)).changed.size,5);
const record=(type,id,ticket,data)=>JSON.stringify({type,id,ticket})+'||'+(data?JSON.stringify(data):'')+'|';
const data=[record('DOCHEAD','p',1,{docType:'PCB',uuid:'p'}),
  record('COMPONENT','a',2,{attrs:{Designator:'R1'}}),record('COMPONENT','a',1,{attrs:{Designator:'R2'}}),
  record('COMPONENT','b',2,null),record('COMPONENT','b',2,{attrs:{Designator:'R3'}})].join('\n');
assert.deepEqual(scan.parse(data,'test').rows.map(r=>r.ref),['R1']);
assert.throws(()=>scan.parse(data+'\n'+record('COMPONENT','c',3,{attrs:{Designator:'r1'}}),'test'),/重复/);
assert.throws(()=>scan.parse(data+'\n'+record('DELETE_DOC','p',3,null),'test'),/文档/);
const csv=scan.csv([{ref:'R1',x:{sku:'C1',model:'=SUM(1,2)',x:-12.5,angle:90}}],()=> '换料');
assert.ok(csv.includes('"\'=SUM(1,2)"') && csv.includes('"-12.5"') && csv.includes('"90"'));
const doc={documentType:3,tabId:'t',uuid:'p',parentProjectUuid:'project'};
const api={dmt_SelectControl:{getCurrentDocumentInfo:async()=>doc},
  dmt_Project:{getCurrentProjectInfo:async()=>({uuid:'project',friendlyName:'Test'})},
  pcb_PrimitiveComponent:{getAll:async()=>[{
    getState_OtherProperty:()=>({'JLCPCB Part Class':'Basic Part'}),getState_SupplierId:()=> 'C14663',
    getState_Designator:()=> 'C1',getState_AddIntoBom:()=>true,getState_ManufacturerId:()=> 'model',
    getState_X:()=>123,getState_Y:()=>45,getState_Rotation:()=>90,getState_Layer:()=>1
  }]}};
async function largeFileTest(){
  // Large skipped payload followed by real records. Use repeated slices rather
  // than allocating a single contiguous >64 MiB string in the test runner.
  const mib=1024*1024, padding=Buffer.alloc(mib,65);
  const model=record('DOCHEAD','p',1,{docType:'PCB',uuid:'p'})+'\r\n';
  const prefix=Buffer.from(model+'{"type":"BLOB"}||');
  const line=record('COMPONENT','a',1,{attrs:{Designator:'R1'}});
  const tail=Buffer.from('|\r\n'+line+'\r\n'+record('COMPONENT','b',1,{attrs:{Designator:'C1'}}));
  const blob=new Blob([prefix,...Array(80).fill(padding),tail]);
  const file={size:blob.size,name:'large.epcb2',slice(a,b){assert.ok(b-a<=mib);return blob.slice(a,b)}};
  let last=0;
  const board=await scan.parseFile(file,(done,total)=>{assert.ok(done>last && done<=total);last=done});
  assert.equal(last,file.size);
  assert.deepEqual(board.rows.map(p=>p.ref),['C1','R1']);
  let stop=false;
  assert.equal(await scan.parseFile(file,()=>{stop=true},()=>stop),null);
  await assert.rejects(scan.parseFile({name:'index.eprj3',size:32}),/工程索引/);
  await assert.rejects(scan.parseFile({name:'empty.epcb2',size:0}),/为空/);
  // Split a delimiter, CRLF and a multibyte model string across byte boundaries.
  const utf=record('DOCHEAD','dev',1,{docType:'DEVICE',uuid:'dev'})+'\r\n'+
    record('META','m',1,{attributes:{'Manufacturer Part':'六层板型号'}})+'\r\n'+model+
    record('COMPONENT','c',1,{attrs:{Designator:'C1',Device:'dev'}});
  for(const at of [utf.indexOf('||')+1,utf.indexOf('\n'),utf.indexOf('六')+1]){
    const split=new Blob([' '.repeat(mib-at),utf]);
    const parsed=await scan.parseFile({name:'split.EPCB2',size:split.size,slice:(a,b)=>split.slice(a,b)});
    assert.equal(parsed.rows[0].model,'六层板型号');
  }
}
(async()=>{
  await largeFileTest();
  const result=await scan.live(api);
  assert.equal(result.rows[0].sku,'C14663');
  assert.equal(result.rows[0].cls,'基础库');
  let n=0;
  api.dmt_SelectControl.getCurrentDocumentInfo=async()=>({...doc,uuid:String(++n)});
  await assert.rejects(scan.live(api),/切换/);
  api.dmt_SelectControl.getCurrentDocumentInfo=async()=>({...doc,documentType:1});
  await assert.rejects(scan.live(api),/PCB 编辑页/);
  api.dmt_SelectControl.getCurrentDocumentInfo=async()=>({...doc,parentProjectUuid:'other'});
  await assert.rejects(scan.live(api),/归属/);
  const inventories=[];
  for(const name of process.argv.slice(2)){
    const blob=new Blob([fs.readFileSync(path.join(root,name,'pcb/PCB1.epcb2'))]);
    const parsed=await scan.parseFile({name:'PCB1.epcb2',size:blob.size,slice:(a,b)=>blob.slice(a,b)});
    assert.deepEqual(parsed.rows,read(name).rows);
    inventories.push(parsed.rows.map(p=>[p.ref,p.sku]));
  }
  console.log(JSON.stringify(inventories));
})().catch(error=>{console.error(error);process.exitCode=1});
const singleGroups=scan.bySku(rev);
assert.equal(singleGroups.length,26);
assert.deepEqual(singleGroups.find(g=>g.code==='C466768').before,subset.map(p=>p.ref));
assert.equal(scan.bySku(rev,change(4)).find(g=>g.code==='C466768').state,'减少仍用');
assert.equal(scan.bySku(rev,change(5)).find(g=>g.code==='C466768').state,'消失');
assert.equal(scan.bySku(change(5),rev).find(g=>g.code==='C466768').state,'新增');
assert.deepEqual(scan.issues(power.rows.find(p=>p.ref==='J1')),['缺库分类']);
assert.deepEqual(scan.issues({bom:null}),['缺有效料号','缺库分类','BOM 状态未知']);
assert.deepEqual(scan.issues({bom:false}),[]);
assert.equal(scan.bySku({rows:[{sku:'C1',ref:'R1',cls:'扩展库',bom:null},{sku:'C2',ref:'R2',cls:'扩展库',bom:false}]}).length,0);
assert.ok(scan.groupCsv([{code:'C10',before:['=A1','C3'],after:[],state:'消失'}],true).includes("'="));
assert.equal(scan.hostReady({}),false);
assert.equal(scan.hostReady(api),true);
