const assert=require('node:assert/strict'),fs=require('node:fs');
const scan=require('../scripts/studio_scan.js'),budget=require('../scripts/budget.js'),rules=require('../scripts/passive.js');
const sample=scan.parse(fs.readFileSync(process.argv[2],'utf8'),'Rev.B');
const quotes=new Map([['C25804',{reference:.01,moq:1,step:100,count:500}],['C2073738',{reference:26.62,count:0}],['C14663',{reference:.0139,moq:1,step:100,count:200}],['C52923',{reference:.01,count:500}]]);
const rank=(b=sample,n=5,m=new Map(),estimate=true)=>{
  const result=budget.calc(b,n,quotes,m,[],estimate);
  return rules.rank(b,result,(code,demand)=>budget.priceFor(code,demand,quotes,m,estimate)).pairs;
};
const find=(rows,code='C466768')=>rows.find(x=>x.src.row.code===code);
const rows=rank(),adc=find(rows,'C2073738'),cap=find(rows);
assert.ok(adc.divider.includes('49.975%–50.025% → 49.5%–50.5%'));
const shifted=structuredClone(sample);shifted.passives.find(x=>x.ref==='R16').pads[1][1]='VDDA';
assert.equal(find(rank(shifted),'C2073738').divider,'');
assert.equal(adc.status,'不建议替换');assert.equal(adc.delta,null);
assert.deepEqual(adc.src.networks.map(x=>x.nets),[['ADC_IN','ADC_DIV'],['ADC_DIV','GND']]);
assert.deepEqual(adc.details.filter(d=>d.state==='bad').map(d=>d.name),['容差','电阻类型','温漂']);
assert.equal(find(rows,'C3015156').status,'不建议替换');assert.equal(cap.status,'可送审');
assert.equal(cap.merged.demand,55);assert.equal(cap.merged.buy,100);assert.equal(cap.delta,null);
const manual=budget.manual('C466768,0.02,100,1,1\nC14663,0.03,200,1,10,1,49\nC14663,0.01,,,,50',budget.group(sample).codes);
const tier=find(rank(sample,5,manual,false));assert.equal(tier.merged.buy,60);assert.equal(tier.merged.amount,.6);assert.equal(tier.delta,.8);
const short=find(rank(sample,19,manual,false));assert.equal(short.status,'不建议替换');assert.equal(short.delta,null);
assert.equal(find(rank(sample,5,new Map(),false)).delta,null);
for(const modify of [p=>p.pads.pop(),p=>p.pads[0][1]='DCDC_FB',p=>p.attrs.Tolerance='',p=>p.conflict=true]){
 const copy=structuredClone(sample);modify(copy.passives.find(x=>x.ref==='C1'));
 const pair=find(rank(copy,5,manual));assert.equal(pair.status,'需核对');assert.equal(pair.delta,null);
}
const copy=structuredClone(sample);copy.rows.find(x=>x.ref==='C1').bom=false;
assert.equal(find(rank(copy)).merged.demand,50);
const hide=structuredClone(sample);hide.rows.filter(x=>x.sku==='C14663').forEach(x=>x.bom=false);
assert.equal(find(rank(hide)),undefined);
const x=rules.report(rows,5);assert.equal(x.length,rows.length+1);
assert.ok(scan.encodeCsv(x).includes('ADC_DIV'));
process.stdout.write(JSON.stringify(sample));

// Generate a new BOM and an off-board candidate. Never bill a pre-existing MOQ for it.
const source=structuredClone(sample.passives.find(p=>p.ref==='C16'));
source.ref='C987';source.sku=source.attrs['Supplier Part']='C4444';
const generated={rows:[{ref:source.ref,sku:source.sku,bom:true}],passives:[source]};
const candidate={...source.attrs,'Supplier Part':'C5555',Footprint:source.libraryFP};
const lib=new Map([[source.sku,[candidate]]]);
function checkStock(q1,q2){
 const prices=new Map([['C4444',{count:100,reference:.1,moq:1,step:100,...q1}],['C5555',{count:100,reference:.01,moq:1,step:100,...q2}]]);
 const budgeted=budget.calc(generated,5,prices,new Map(),[],true);
 const ranked=rules.rank(generated,budgeted,(code,n)=>budget.priceFor(code,n,prices,new Map(),true),lib);
 return [ranked.pairs[0],rules.diagnose(budgeted,ranked.pairs)[0]];
}
assert.ok(source.libraryFP);
const [off,action]=checkStock();assert.equal(off.dst.row.amount,0);assert.equal(off.merged.buy,100);assert.equal(off.delta,9);assert.equal(action.kind,'料价更低');
assert.equal(checkStock({count:0})[1].kind,'缺货');assert.equal(checkStock({count:2})[1].kind,'库存不足');
assert.equal(checkStock({count:0})[0].delta,null);assert.equal(checkStock({count:undefined})[0].delta,null);
assert.equal(checkStock({},{count:99})[0].status,'不建议替换');
assert.equal(checkStock({},{count:undefined})[0].status,'需核对');
assert.equal(checkStock({},{reference:undefined})[1],undefined);
candidate.Footprint='unverified';assert.equal(checkStock()[0].status,'需核对');
