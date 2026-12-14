// Pure, read-only joint BOM trial. The original design and the ECO plan are never changed.
const cjJoint=(()=>{
  const from=p=>p.src.row.code,to=p=>p.dst.row.code;
  const round=x=>Math.round(x*1e8)/1e8;
  const priced=r=>Number.isFinite(r.amount)&&r.amount>0&&r.moq>0&&r.step>0;
  const ready=r=>priced(r)&&Number.isSafeInteger(r.count)&&r.count>=r.buy&&!r.insufficient;
  const compare=(a,b)=>a<b?-1:a>b?1:0;
  const better=(a,b)=>a.fixed>b.fixed||a.fixed===b.fixed&&(a.cost<b.cost||a.cost===b.cost&&a.moves.length<b.moves.length);

  // All sources that share a destination (including an existing BOM item) must be solved together.
  function components(options){
    const links=new Map();
    for(const [source,pairs] of options)for(const p of pairs){
      for(const code of [source,to(p)]){
        if(!links.has(code))links.set(code,new Set());
        links.get(code).add(source);links.get(code).add(to(p));
      }
    }
    const seen=new Set(),groups=[];
    for(const code of options.keys()){
      if(seen.has(code))continue;
      const queue=[code],group=[];seen.add(code);
      for(const id of queue){
        if(options.has(id))group.push(id);
        for(const next of links.get(id))if(!seen.has(next)){seen.add(next);queue.push(next)}
      }
      groups.push(group.sort(compare));
    }
    return groups;
  }
  function plan(budget,ranked,price,{rate=0,exclude=new Set(),parts=[],quotes=new Map()}={}){
    if(!Number.isFinite(rate)||rate<0)throw Error('请核对换料费');
    const rows=new Map(budget.rows.map(r=>[r.code,r])),classes=new Map(),ids=new Map(),conflicts=new Set();
    const labels=new Map();
    for(const p of parts){
      if(!rows.has(p.sku)||p.bom!==true)continue;
      if(p.fitNote||p.conflict)conflicts.add(p.sku);
      for(const field of ['brand','model','cls','pkg'])if(p[field]){
        const key=p.sku+field;
        if(labels.has(key)&&labels.get(key)!==p[field])conflicts.add(p.sku);
        labels.set(key,p[field]);
      }
    }
    for(const pair of ranked.pairs)for(const {a,row:{code},external} of [pair.src,pair.dst]){
      const id=JSON.stringify(Object.keys(a).sort().map(k=>[k,a[k]]));
      const quote=quotes.get(code),model=a['Manufacturer Part'];
      const partClass={'Basic Part':'基础库','Extended Part':'扩展库'}[a['JLCPCB Part Class']];
      const expected=labels.get(code+'cls');
      if((ids.has(code)&&ids.get(code)!==id)||a['Supplier Part']!==code||!model||
        (external&&rows.has(code))||(quote?.model&&model!==quote.model)||quote?.issue||
        (quote?.package&&quote.package!==a['Supplier Footprint'])||
        (expected&&partClass&&expected!==partClass)||
        (labels.has(code+'model')&&labels.get(code+'model')!==model))conflicts.add(code);
      ids.set(code,id);classes.set(code,a['JLCPCB Part Class']);
    }
    const extended=code=>Number(classes.get(code)==='Extended Part');
    const options=new Map();let missingClass=false;
    for(const p of ranked.pairs){
      const s=from(p),t=to(p),r=rows.get(s);
      if(p.status!=='可送审'||p.blocks.length||p.checks.length||s===t||!r||conflicts.has(s)||conflicts.has(t))continue;
      if(!ready(r)&&!r.insufficient)continue;
      if(rows.has(t)&&!ready(rows.get(t)))continue;
      if([s,t].some(code=>!['Basic Part','Extended Part'].includes(classes.get(code)))){
        missingClass=true;if(rate)continue;
      }
      if(!options.has(s))options.set(s,[]);
      if(!options.get(s).some(q=>to(q)===t))options.get(s).push(p);
    }
    const eligible=[...options.keys()].sort(compare);
    for(const s of eligible)if(exclude.has(s))options.delete(s);else options.get(s).sort((a,b)=>compare(to(a),to(b)));
    const cache=new Map();
    function quote(code,demand){
      const key=code+'/'+demand;
      if(!cache.has(key))cache.set(key,price(code,demand));
      return cache.get(key);
    }
    function evaluate(moves){
      const removed=new Set(moves.map(from)),targets=new Map();
      let fixed=0,change=0,extra=0;
      for(const p of moves){
        const s=from(p),t=to(p),r=rows.get(s);
        if(removed.has(t))return null; // Neither chains nor cycles imply electrical equivalence.
        if(!targets.has(t))targets.set(t,{demand:rows.get(t)?.demand||0,sources:[],model:p.dst.row.model});
        const group=targets.get(t);group.demand+=r.demand;group.sources.push(s);
        fixed+=Number(r.insufficient);extra-=extended(s);
        // A missing item's price cannot be a saving, even as a tie-breaker.
        if(!r.insufficient)change-=r.amount;
      }
      for(const [t,g] of targets){
        g.row=quote(t,g.demand);
        if(!ready(g.row))return null;
        change+=g.row.amount-(rows.get(t)?.amount||0);
        if(!rows.has(t))extra+=extended(t);
      }
      return {moves,targets,removed,fixed,extra,cost:round(change+extra*rate)};
    }
    let limited=ranked.truncated||false;
    const picks=[];
    for(const group of components(options)){
      let best=evaluate([]);
      function consider(moves){const trial=evaluate(moves);if(trial&&better(trial,best))best=trial}
      const work=group.reduce((n,s)=>n*(1+options.get(s).length),group.length);
      if(work<=40000){
        function visit(i,moves){
          if(i===group.length){consider(moves);return}
          visit(i+1,moves);
          for(const p of options.get(group[i]))visit(i+1,moves.concat(p));
        }
        visit(0,[]);
      }else{
        limited=true;
        group.sort((a,b)=>Number(rows.get(b).insufficient)-Number(rows.get(a).insufficient)||compare(a,b));
        for(const s of group){const prev=best.moves;for(const p of options.get(s))consider(prev.concat(p))}
      }
      picks.push(...best.moves);
    }
    const result=evaluate(picks),after=budget.rows.filter(r=>!result.removed.has(r.code)&&!result.targets.has(r.code));
    for(const [code,g] of result.targets){
      const refs=[...(rows.get(code)?.refs||[]),...g.sources.flatMap(s=>rows.get(s).refs)];
      after.push({...g.row,refs,model:g.model});
    }
    const total=round(after.reduce((sum,r)=>sum+(r.amount||0),0));
    const unverified=after.filter(r=>!ready(r)&&!r.insufficient).length;
    const short=after.filter(r=>r.insufficient).length;
    const complete=!short&&!unverified&&!budget.unknown.length&&![...conflicts].some(code=>rows.has(code))&&!!after.length;
    const comparable=complete&&budget.rows.every(ready);
    const material=comparable?round(budget.total-total):null;
    const feeDiff=round(rate*result.extra);
    return {...result,eligible,limited,missingClass,conflicts:[...conflicts],after,short,unverified,complete,
      total,material,rate,feeDiff,saving:comparable?round(material-feeDiff):null,
      reference:[...budget.rows,...after].some(r=>r.source==='公开参考价')};
  }
  function report(n,budget,r,scales,manual){
    return [['整板联合试算','仅供复核，不修改工程或 BOM'],['板数',n],['原板已计价小计',round(budget.total)],['方案已计价小计',r.total],
      ['原缺料种数',budget.short],['补齐种数',r.fixed],['剩余缺料种数',r.short],['采购条件待查',r.unverified],['未计入位号',budget.unknown.join('、')],['待核对料号',r.conflicts.join('、')],
      ['物料差额（正为省）',r.material??'不可比'],['每种扩展料参考费',r.rate||'不计'],['换料费变动（正为增加）',r.rate?r.feeDiff:'不计'],['整批可比差额（正为省）',r.saving??'不可比'],
      ['含公开参考价',r.reference?'是':'否'],['含手填覆盖',manual?'是':'否'],['搜索',r.limited?'候选截断或启发式':'已列候选内枚举'],['范围','未计裸板、贴装、运费，不代表实际成交或电气批准'],[],
      ['原料号','原位号','目标料号','原料状态','原型号','候选型号','原库别','目标库别'],...r.moves.map(p=>[from(p),p.src.row.refs.join('、'),to(p),p.src.row.state,p.src.row.model,p.dst.row.model,p.src.a['JLCPCB Part Class'],p.dst.a['JLCPCB Part Class']]),[],
      ['方案料号','全部位号','合并来源','需求','采购','起订','倍数','库存','余量','单价','小计','依据','查询时间','型号','商品链接','状态'],
      ...r.after.map(x=>[x.code,x.refs.join('、'),r.targets.get(x.code)?.sources.join('、'),x.demand,x.buy,x.moq,x.step,x.count,x.count==null?'':x.count-x.buy,x.price,x.amount,x.source,x.time,x.model,x.url,x.state]),[],
      ['板数','原板已计价','方案已计价','补齐种数','剩余缺料','换料费变动','整批可比差额','采用组合'],
      ...scales.map(({size,base,trial:t})=>[size,round(base.total),t.total,t.fixed,t.short,t.rate?t.feeDiff:'不计',t.saving??'不可比',t.moves.map(p=>from(p)+' → '+to(p)).join('、')])];
  }
  return {plan,report};
})();
if(typeof module!=='undefined')module.exports=cjJoint;
