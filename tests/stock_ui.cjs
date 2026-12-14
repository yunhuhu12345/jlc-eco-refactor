// Test callbacks with synthetic boards, including a response that arrives after a switch.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const dir=path.resolve(__dirname,'../scripts');
const elements=new Map();
function element(){return {value:'',style:{},dataset:{},children:[],classList:{toggle(){}},setAttribute(){},scrollIntoView(){},append(child){this.children.push(child)},replaceChildren(){this.children=[];this.innerHTML='';this.textContent=''}}}
function $(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)}
const makeUI=new Function('$','document','cjBudget','cjPassive','esc','cjJoint','fee','download','pcbScan',fs.readFileSync(path.join(dir,'budget_ui.js'),'utf8')+'\nreturn budgetUI;');
let csv;
const ui=makeUI($,{createElement:element},require('../scripts/budget.js'),require('../scripts/passive.js'),String,require('../scripts/joint.js'),20,data=>csv=data,require('../scripts/studio_scan.js'));
$('batchSize').value='5';$('useReference').checked=true;
const board=code=>({rows:[{ref:'R10',sku:code,bom:true}]});
async function main(){
 let release,requests=[];
 const delayed=async(kind,payload)=>new Promise(resolve=>{release=resolve});
 ui.reset(board('C100'));ui.connect(delayed,false);
 $('catalogQuote').onclick();const old=$('shopYes').onclick();
 ui.reset({rows:[{ref:'R10',sku:'C200',brand:'BrandA',model:'R-01',bom:true}]});release({items:[{code:'C100',count:0}]});await old;
 assert.match($('stockNote').textContent,/0\/1/);
 assert.equal($('stockActions').children.some(x=>x.innerHTML?.includes('C100')),false);
 const send=async(kind,payload)=>{
  requests.push(payload);assert.equal(kind,'catalog');assert.equal(payload.confirmed,true);
  if(payload.source){assert.equal(payload.source,'C200');return {source:'C200',candidates:[]}}
  assert.deepEqual(payload.codes,['C200']);return {items:[requests.length===1?{code:'C200',count:0}:{code:'C200',issue:'无可信响应'}]};
 };
 ui.connect(send,false,['C200']);$('catalogQuote').onclick();assert.equal(requests.length,0);
 await $('shopYes').onclick();assert.match($('stockActions').children[0].innerHTML,/缺货/);assert.match($('stockActions').children[0].innerHTML,/BrandA · R-01/);
 $('catalogQuote').onclick();await $('shopYes').onclick();assert.equal(requests.length,4);
 assert.match($('stockNote').textContent,/0\/1/);assert.doesNotMatch($('priceRows').innerHTML,/0 件 · 不足/);
 const scan=require('../scripts/studio_scan.js');
 const record=(type,id,value)=>JSON.stringify({type,id,ticket:1})+'||'+JSON.stringify(value)+'|';
 const input=[record('DOCHEAD','d',{docType:'DEVICE',uuid:'d'}),record('META','m',{tags:['接口','收发器'],attributes:{Manufacturer:'厂商A','Manufacturer Part':'ABC123','Supplier Footprint':'SOIC-8'}}),
  record('DOCHEAD','p',{docType:'PCB',uuid:'p'}),record('COMPONENT','one',{attrs:{Device:'d',Designator:'U1','Add into BOM':'yes'}}),
  record('COMPONENT','two',{attrs:{Designator:'J1','Add into BOM':'no'}}),record('COMPONENT','three',{attrs:{Designator:'U2','Manufacturer Part':'AX-301','Add into BOM':'yes'}})].join('\n');
 const parts=scan.parse(input,'fixture');
 assert.deepEqual(parts.rows.map(p=>p.brand),['','厂商A','']);
 assert.equal(parts.rows[0].basis,'位号推测');assert.equal(parts.rows[1].category,'收发器');
 assert.match(scan.csv([{ref:'U1',x:parts.rows[1]}],()=>''),/厂商A/);
 assert.equal(require('../scripts/budget.js').group(parts).codes.size,0);
 ui.reset(parts);assert.match($('identityRows').innerHTML,/品牌未知/);assert.doesNotMatch($('identityRows').innerHTML,/J1/);
 let calls=0;ui.connect(async(kind,data)=>{calls++;assert.ok(['U1','U2'].includes(data.identify));return data.identify==='U2'?{model:'AX-301',brand:'TestBrand',category:'运放'}:{model:'ABC123',issue:'未找到唯一同型号记录'}},false);
 $('catalogQuote').onclick();await $('shopYes').onclick();assert.equal(calls,2);assert.match($('identityRows').innerHTML,/TestBrand/);
 assert.equal(parts.rows[2].sku,'');assert.equal(parts.rows[2].brand,'');
 ui.reset(board('C302'));assert.equal($('identityPanel').hidden,true);
const testInput=[record('DOCHEAD','z',{docType:'PCB',uuid:'z'}),
   record('COMPONENT','mark',{attrs:{Designator:'U1',Name:'JLC-QRCODE-5x5','Add into BOM':'yes'}}),
   record('COMPONENT','cap',{attrs:{Designator:'XC2',Value:'10nF',Name:'CAP /NI','Supplier Part':'C100','Add into BOM':'yes'}}),
   record('COMPONENT','bad',{attrs:{Designator:'R5','Add into BOM':'yes','Supplier Part':'C123'}}),
   ...['abc','def'].map(value=>record('ATTR',value,{key:'Footprint',parentId:'bad',value}))].join('\n');
 const sample=scan.parse(testInput,'z');
 assert.equal(sample.rows[1].category,'二维码标记');assert.equal(sample.rows[1].brand,'');
 assert.equal(sample.rows[2].category,'电容');assert.match(sample.rows[2].fitNote,/仍按 BOM/);
 assert.equal(sample.rows[0].sku,'');assert.match(sample.rows[0].conflict,/Footprint/);
 assert.deepEqual([...require('../scripts/budget.js').group(sample).codes.keys()],['C100']);
 ui.reset(sample);ui.connect(async(kind,req)=>{assert.deepEqual(req.codes,['C100']);return {items:[{code:'C100',count:2}]}},false,[],true);
 $('identityFilter').value='conflict';$('identityFilter').onchange();
 assert.match($('identityRows').innerHTML,/R5/);assert.doesNotMatch($('identityRows').innerHTML,/XC2/);
 $('catalogQuote').onclick();await $('shopYes').onclick();assert.match($('stockNote').textContent,/1\/1/);
 const primary={code:'C600',count:0,model:'REG-8',brand:'Maker',package:'SO8',differentModels:['REG-8B']};
 const quote={...primary,code:'C610',count:10,reference:0.12,moq:1,step:5};
 let queries=0;ui.reset(board('C600'));ui.connect(async(kind,data)=>{
   if(data.restock){assert.equal(data.restock,'C600');queries++;return {mode:'same',original:primary,same:[quote],source:'C600',candidates:[]}}
   return {items:[primary]};
 },false,[],true);
 $('catalogQuote').onclick();await $('shopYes').onclick();
 const actions=$('stockActions');actions.children[1].onclick();assert.equal(queries,0);
 await $('shopYes').onclick();assert.equal(queries,1);
 assert.match(actions.children[2].innerHTML,/REG-8B/);assert.match(actions.children[2].children[0].innerHTML,/0.60/);
 $('batchSize').value='11';$('batchSize').oninput();
 assert.match(actions.children[2].children[0].innerHTML,/买 15 件/);assert.match(actions.children[2].children[0].innerHTML,/库存不足/);
 $('catalogQuote').onclick();await $('shopYes').onclick();assert.equal(actions.children.length,2);

 const attrs=(sku,cls)=>({'Supplier Part':sku,'Manufacturer Part':'M'+sku,'JLCPCB Part Class':cls,Value:'10nF',
  Footprint:'fp','Supplier Footprint':'0402',Tolerance:'±5%','Temperature Coefficient':'X7R','Voltage Rating':'50V'});
 const rows=['C1','C2','C3'].map(sku=>({sku,ref:sku,bom:true}));
 const passives=rows.map(p=>({...p,attrs:attrs(p.sku,p.sku==='C3'?'Basic Part':'Extended Part'),pads:[[1,'GND'],[2,'VDD']]}));
 ui.reset({rows,passives});ui.load(rows.map(({sku})=>({code:sku,moq:1,step:1,count:50,reference:sku==='C3'?1:2})));
 assert.match($('jointSummary').textContent,/试换 2 组/);assert.match($('jointRows').innerHTML,/33 → 33/);
 $('jointChoices').children[0].onchange({target:{checked:false}});assert.match($('jointSummary').textContent,/试换 1 组/);
 $('jointFee').checked=true;$('jointFee').onchange();assert.match($('jointSummary').textContent,/预计省 ¥31/);
 $('jointReset').onclick();$('saveJoint').onclick();assert.match(csv,/整板联合试算/);assert.match(csv,/C1、C2/);
 $('jointScales').onclick({target:{dataset:{size:'100'}}});assert.equal($('saveJoint').disabled,true);
 $('batchSize').value='';$('batchSize').oninput();assert.equal($('jointPanel').hidden,true);assert.equal($('saveJoint').onclick,null);
 ui.reset(board('C301'));assert.equal($('jointRows').innerHTML,''); // One explicit confirmation. A paused search resumes without re-fetching finished groups.
 const autoBoard={rows:[{ref:'C1',sku:'C700',bom:true},{ref:'U1',sku:'C600',bom:true},{ref:'U2',sku:'',model:'ABC-456',bom:true}]};
 const events=[];
 $('batchSize').value='10';ui.reset(autoBoard);ui.connect(async(kind,payload)=>{
   assert.equal(payload.confirmed,true);
   if(payload.codes){events.push('board');return {items:[primary,{code:'C700',count:55,moq:1,step:1,reference:2}]}}
   if(payload.identify){events.push(payload.identify);return {model:'ABC-456',brand:'PartCo',category:'运放'}}
   events.push(payload.restock);
   if(payload.restock==='C600'){$('stopShop').onclick();return {mode:'same',source:'C600',original:primary,same:[quote],candidates:[]}}
   return {mode:'passive',source:'C700',original:{code:'C700',count:55,moq:1,step:1,reference:2},same:[],candidates:[]};
 },false,['C700'],true,['U2']);
 $('fullScan').onclick();assert.deepEqual(events,[]);assert.match($('shopPrompt').textContent,/制造商型号/);
 await $('shopYes').onclick();assert.deepEqual(events,['board','C600']);assert.equal($('retryShop').hidden,false);
 $('retryShop').onclick();await $('shopYes').onclick();assert.deepEqual(events,['board','C600','C700','U2']);
 assert.match($('identityRows').innerHTML,/PartCo/);assert.match($('scanVerdict').textContent,/缺 1 种/);
 assert.match($('stockActions').children[0].innerHTML,/同型号现货 C610/);assert.equal($('retryShop').hidden,true);
 $('catalogQuote').onclick();await $('shopYes').onclick();assert.deepEqual(events,['board','C600','C700','U2','board']);
 assert.doesNotMatch($('identityRows').innerHTML,/PartCo/);assert.doesNotMatch($('stockActions').children[0].innerHTML,/同型号现货/);
 ui.reset(board('C600'));ui.connect(async(kind,data)=>{if(data.codes)return {items:[primary]};throw Error('请先打开本地工程')},false,[],true);
 $('fullScan').onclick();await $('shopYes').onclick();assert.match($('marketStatus').textContent,/请先打开本地工程/);
 assert.equal($('retryShop').hidden,false);assert.match($('scanVerdict').textContent,/缺 1 种/);
 let resolveSearch;ui.connect(async(kind,data)=>data.codes?{items:[primary]}:new Promise(resolve=>{resolveSearch=resolve}),false,[],true);
 $('fullScan').onclick();const prior=$('shopYes').onclick();await new Promise(resolve=>setImmediate(resolve));
 ui.reset(board('C701'));resolveSearch({mode:'same',source:'C600',original:primary,same:[quote],candidates:[]});await prior;
 assert.doesNotMatch($('stockNote').textContent,/C600/);assert.equal($('jumpTrial').hidden,true);
 const checks=[];
 ui.reset({rows:[{ref:'L1',sku:'C110',bom:true},{ref:'L2',sku:'C110',bom:true},{ref:'D1',sku:'C120',bom:true}]});
 ui.connect(async(kind,data)=>{
   checks.push(data);
   if(data.codes)return {items:data.codes.map(code=>({code,reference:code==='C110'?2:1,moq:1,step:1,count:90}))};
   assert.equal(data.reviewPart,'C110');
   return {source:'C110',kind:'电感',fields:[['额定电流','6A']],options:[{quote:{code:'C111',reference:1,moq:1,step:1,count:0},values:['3A']}]};
 },false,[],true);
 $('fullScan').onclick();await $('shopYes').onclick();assert.equal(checks.length,2);
 assert.match($('spendRows').innerHTML,/80\.0%/);assert.match($('spendRows').innerHTML,/data-locate="C110"/);
 assert.match($('reviewList').innerHTML,/库存不足/);assert.match($('reviewList').innerHTML,/diffParam/);
 assert.equal($('jointPanel').hidden,true);$('saveQuote').onclick();assert.match(csv,/额定电流 6A → 3A/);
 $('catalogQuote').onclick();await $('shopYes').onclick();assert.equal(checks.length,3);assert.equal($('reviewList').innerHTML,'');

}
main().catch(e=>{console.error(e);process.exitCode=1});
