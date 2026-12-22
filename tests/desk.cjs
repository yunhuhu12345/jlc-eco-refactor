const assert=require('node:assert/strict');
const desk=require('../scripts/studio_decision.js');
const board={rows:[{ref:'U1',sku:'C1'},{ref:'R1',sku:'C2'},{ref:'R2',sku:'C3'},
                   {ref:'C1',sku:'C4'},{ref:'C2',sku:'C4'}]};
const prices=desk.snapshot(new Map([['C4',{count:20,moq:1,tiers:[{price:.1}]}]]),new Map([['C4',{step:2,tiers:[]}]]));
const original=JSON.stringify(prices);
for(const mode of ['hand_solder','jlc_smt'])for(const preset of ['saving','rescue','chip']){
  const q=desk.request(mode,5,17,preset,prices,[]);
  assert.equal(q.shortages_only,preset==='rescue');assert.equal(q.mode,mode);
  assert.equal(q.quotes,prices);assert.equal(q.quotes.C4.step,2);assert.equal(q.quotes.C4.tiers[0].price,.1);
}
assert.equal(JSON.stringify(prices),original);
const base={bound:true,writing:false,trial:{targets:{}},preset:'saving',plan:null};
function check(overrides,canFreeze,canExport=true){
  const state=desk.actionState({...base,...overrides});
  assert.equal(state.canFreeze,canFreeze);
  assert.equal(state.canExport,canExport);
  assert.ok(state.title.length>0);
  return state.title;
}
const changes={targets:{C1:'C9'}},regular={groups:1,approval_groups:[{kind:'passive'}]};
assert.match(check({bound:false,trial:changes},false),/绑定/);
check({},false);
check({trial:null,plan:regular},false,false);
check({writing:true,trial:changes},false,false);
check({trial:changes},true);
check({preset:'rescue',trial:changes},true);
check({plan:regular},true);
check({preset:'rescue',plan:regular},false);
check({preset:'chip',trial:changes,plan:regular},false);
assert.throws(()=>desk.request('unknown',5,20,'saving',prices,[]));
const trial={before:[{code:'C4',count:3,demand:4,buy:4}],targets:{C1:'C9'},blocked:{}};
const basic=desk.decisions(board,trial,null,null,false);
assert.equal(basic.length,4);assert.equal(basic.at(-1).tone,'orange');assert.equal(basic.at(-1).parts.length,2);
assert.equal(basic.at(-1).short,true);
const caps=basic.at(-1).parts;
assert.equal(desk.cardTarget(caps,'c2').ref,'C2');
assert.equal(desk.cardTarget(caps,'C2','C2').ref,'C2');
assert.equal(desk.cardTarget(caps,'C4','C1').ref,'C2'); // SKU search still cycles.
assert.equal(desk.cardTarget(caps,'','C2').ref,'C1');
assert.equal(desk.cardTarget(['C107','C110','C111'].map(ref=>({ref})),'c111','U1').ref,'C111');
trial.before[0].count=0;
assert.equal(desk.decisions(board,trial,null,null,false).at(-1).tone,'red');
trial.before[0].count=null;
assert.equal(desk.decisions(board,trial,null,null,false).at(-1).tone,'green');
assert(!desk.chipGroup(null));
const group={group_id:'chip-U1',kind:'chip_swap_bundle',actions:board.rows.slice(0,3).map(p=>({designator:p.ref,target_lcsc_id:'C8'}))};
const plan={approval_groups:[group],intercepted_risks:[]};
check({preset:'chip',plan},true);
check({preset:'chip',plan,bound:false},false);
check({plan:{...plan,groups:1}},false);
check({plan,trial:changes},true);
const bundle=desk.decisions(board,trial,null,plan,true);
assert.equal(bundle.length,2);assert.equal(bundle[0].key,'chip-U1');assert.equal(bundle[0].tone,'blue');
assert.deepEqual(bundle[0].parts.map(p=>p.ref),['U1','R1','R2']);
