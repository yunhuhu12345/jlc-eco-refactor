const assert=require('node:assert/strict');
const budget=require('../scripts/budget.js'),passive=require('../scripts/passive.js'),joint=require('../scripts/joint.js');
const attrs=(code,cls='Extended Part')=>({'Supplier Part':code,'Manufacturer Part':'M'+code,'JLCPCB Part Class':cls,
  Footprint:'fp','Supplier Footprint':'0402',Value:'10nF',Tolerance:'±5%','Temperature Coefficient':'X7R','Voltage Rating':'50V'});
const q=(price,count=500)=>({moq:1,step:1,count,tiers:[{low:1,price}]});
function make({n=6,count=30,existing=false,sensitive=false,fit=false,missing=false,one=false}={}){
  const codes=one?['C1']:existing?['C1','C2','C3']:['C1','C2'];
  const rows=codes.map((sku,i)=>({ref:'C'+(i+1),bom:true,sku,fitNote:fit&&i===0?'DNP':'',model:'M'+sku}));
  const passives=rows.map(({ref,sku},i)=>({ref,sku,attrs:attrs(sku,sku==='C3'?'Basic Part':'Extended Part'),libraryFP:'fp',pads:[[1,'GND'],[2,sensitive&&i===0?'VREF':'VCC']]}));
  if(missing)rows.push({ref:'U1',bom:true,sku:''});
  rows.push({ref:'C9',bom:false,sku:'C3'});
  const board={rows,passives},quotes=new Map([['C1',q(1)],['C2',q(1)],['C3',{count,step:5,moq:10,tiers:[{low:1,high:14,price:1.1},{low:15,price:0.4}]}]]);
  if(!existing)rows.pop();
  const library=new Map(existing?[]:codes.map(c=>[c,[attrs('C3')]]));
  function run(opts={},alter=()=>{}){
    const base=budget.calc(board,n,quotes,new Map(),[]),price=(c,d)=>budget.priceFor(c,d,quotes,new Map());
    const ranked=passive.rank(board,base,price,library);alter(ranked);
    const before=JSON.stringify([board,base,ranked]);
    const result=joint.plan(base,ranked,price,{parts:rows,quotes,...opts});
    assert.equal(JSON.stringify([board,base,ranked]),before);return result;
  }
  return {quotes,run,library,board};
}
// Neither individual swap saves money. The shared 15-piece tier does.
const shared=make(),r=shared.run({rate:20});
assert.deepEqual([r.moves.length,r.after.length,r.after[0].demand,r.after[0].buy,r.after[0].amount],[2,1,12,15,6]);
assert.deepEqual([r.material,r.feeDiff,r.saving],[6,-20,26]);
assert.equal(shared.run({exclude:new Set(['C1'])}).moves.length,0);
assert.deepEqual(shared.run({rate:20},x=>x.pairs.reverse()).after,r.after);
const existing=make({existing:true}).run({rate:20});
assert.deepEqual([existing.after[0].demand,existing.after[0].buy,existing.after[0].refs.length,existing.feeDiff],[18,20,3,-40]);
const scarce=make({count:10});
for(const c of ['C1','C2'])scarce.quotes.get(c).count=0;
const limited=scarce.run();assert.deepEqual([limited.fixed,limited.short,limited.saving],[1,1,null]);
scarce.library.get('C2').push(attrs('C4'));scarce.quotes.set('C4',q(4));
const fixed=scarce.run();assert.deepEqual([fixed.fixed,fixed.short,fixed.saving,fixed.total],[2,0,null,35]);
const mismatch=make();mismatch.quotes.get('C3').package='0603';assert.equal(mismatch.run().moves.length,0);
const wrongClass=make();wrongClass.board.rows[0].cls='基础库';assert.equal(wrongClass.run().moves.length,0);
const conflict=make();conflict.library.get('C2')[0]['Manufacturer Part']='other';assert.equal(conflict.run().moves.length,0);
for(const field of ['count','moq','step','tiers']){const x=make();delete x.quotes.get('C3')[field];assert.equal(x.run().moves.length,0)}
for(const field of ['fit','sensitive'])assert.equal(make({[field]:true}).run({rate:20}).moves.some(p=>p.src.row.code==='C1'),false);
assert.equal(make({missing:true}).run().saving,null);
const feeOnly=make({one:true});feeOnly.library.get('C1')[0]['JLCPCB Part Class']='Basic Part';
assert.equal(feeOnly.run().moves.length,0);assert.equal(feeOnly.run({rate:20}).saving,15);
const unknown=make();for(const pair of unknown.library.values())pair[0]['JLCPCB Part Class']='';
assert.equal(unknown.run({rate:20}).moves.length,0);
const chain=make({existing:true});chain.quotes.set('C3',q(.5));chain.quotes.set('C2',q(.8));
const links=chain.run({},ranked=>{const [a,b]=ranked.pairs.sort((x,y)=>x.src.row.code.localeCompare(y.src.row.code));a.dst=b.src;ranked.pairs.push({...b,dst:a.src})});
assert.equal(links.moves.length,1);
const large=make();for(let i=10;i<30;i++){
 const sku='C'+i;large.quotes.set(sku,q(1));large.library.set(sku,[attrs('C3')]);
 large.board.rows.push({ref:sku,bom:true,sku});large.board.passives.push({...large.board.passives[0],ref:sku,sku,attrs:attrs(sku)});
}
assert.equal(large.run().limited,true);
