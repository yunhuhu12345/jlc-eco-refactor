// Candidate screening only. Nothing here can select, approve or apply an ECO.
const cjPassive=(()=>{
  const clean=s=>typeof s==='string'?s.trim():'';
  const numeric=(s,re)=>{const m=clean(s).match(re);return m&&Number.isFinite(+m[1])?+m[1]:null};
  function nominal(type,value){
    const m=clean(value).replace(/[µμ]/g,'u').match(type==='R'?/^(\d+(?:\.\d+)?)\s*([kKM]?)(?:Ω|ohm)$/:/^(\d+(?:\.\d+)?)\s*([pnum]?)F$/);
    if(!m||+m[1]<=0)return null;
    // Represent capacitance in pF so differently prefixed values share a key.
    const factor=type==='R'?({'':1,k:1e3,K:1e3,M:1e6})[m[2]]:({'':1e12,p:1,n:1e3,u:1e6,m:1e9})[m[2]];
    const n=+m[1]*factor;
    return Number.isFinite(n)&&n>0?type+':'+n:null;
  }
  function summarize(row,byRef){
    const parts=row.refs.map(r=>byRef.get(r));
    if(parts.some(p=>!p||p.sku!==row.code||!p.attrs))return null;
    const {attrs:a}=parts[0],type=row.refs[0][0];
    const key=nominal(type,a.Value);
    if(!key||!['R','C'].includes(type))return null;
    const inconsistent=parts.some(p=>p.conflict||p.ref[0]!==type||JSON.stringify(p.attrs)!==JSON.stringify(a));
    const networks=parts.map(p=>({ref:p.ref,nets:p.pads.map(x=>x[1])}));
    const incomplete=parts.some(p=>p.pads.length!==2||new Set(p.pads.map(x=>x[0])).size!==2||
      p.pads.some(x=>!clean(x[1]))||p.pads[0][1]===p.pads[1][1]);
    const sensitive=networks.some(p=>p.nets.some(n=>/ADC|DAC|(?:^|_)FB(?:_|$)|SENSE|VREF|COMP|XTAL|OSC|CAN[HL]|RS485|USB|BOOT|RST|CLOCK|CLK/i.test(n)));
    const libraryFP=parts.every(p=>p.libraryFP===parts[0].libraryFP)?parts[0].libraryFP:'';
    return {row,type,key,a,libraryFP,networks,incomplete,inconsistent,sensitive};
  }
  // Ideal equal-resistor divider only. Express Vmid/Vin, not ADC accuracy.
  function divider(src,dst){
    if(src.type!=='R'||src.networks.length!==2||src.incomplete||src.inconsistent||dst.inconsistent)return '';
    const [a,b]=src.networks.map(x=>x.nets);
    const common=a.filter(s=>b.includes(s));
    if(common.length!==1||!/(?:^|_)ADC(?:_|$)/i.test(common[0]))return '';
    const ends=[...a,...b].filter(s=>s!==common[0]);
    if(!ends.some(s=>/^(?:A?GND|DGND)$/i.test(s))||!ends.some(s=>/ADC.*IN/i.test(s)))return '';
    const tol=[src,dst].map(p=>numeric(p.a.Tolerance,/^±(\d+(?:\.\d+)?)%$/));
    if(tol.some(t=>t==null||t<=0||t>=100))return '';
    const range=t=>`${+(50-t/2).toFixed(6)}%–${+(50+t/2).toFixed(6)}%`;
    return `理想等阻分压 · 中点占输入的比例 ${range(tol[0])} → ${range(tol[1])}。仅计两只电阻容差反向取极值，不含温漂、负载或 ADC 本身误差。`;
  }
  function compare(src,dst){
    const a=src.a,b=dst.a,blocks=[],checks=[],details=[];
    function test(name,x,y,parse,bad){
      const u=parse(x),v=parse(y);
      const state=u==null||v==null?'missing':bad(u,v)?'bad':'ok';
      if(state==='bad')blocks.push(name+'不满足');
      if(state==='missing')checks.push(name+'待核实');
      details.push({name,x:clean(x)||'未知',y:clean(y)||'未知',state});
    }
    const same=(x,y)=>x!==y,less=(x,y)=>y<x,more=(x,y)=>y>x,text=x=>clean(x)||null;
    test(src.type==='R'?'阻值':'容值',a.Value,b.Value,x=>nominal(src.type,x),same);
    test('封装',a['Supplier Footprint'],b['Supplier Footprint'],text,same);
    const footprint=dst.external?src.libraryFP:a.Footprint;
    if(!clean(footprint)||!clean(b.Footprint)||footprint!==b.Footprint)checks.push('封装库标识不同或缺失，核对焊盘');
    test('容差',a.Tolerance,b.Tolerance,s=>numeric(s,/^±(\d+(?:\.\d+)?)%$/),more);
    const voltage=x=>numeric(x,/^(\d+(?:\.\d+)?)V$/);
    if(src.type==='R'){
      test('电阻类型',a.Type,b.Type,text,same);
      test('温漂',a['Temperature Coefficient'],b['Temperature Coefficient'],s=>numeric(s,/^±(\d+(?:\.\d+)?)ppm\/(?:℃|°C)$/),more);
      const power=s=>{const m=clean(s).match(/^(\d+(?:\.\d+)?)(m?)W$/);return m?+m[1]*(m[2]?1:1000):null};
      test('额定功率',a['Power(Watts)'],b['Power(Watts)'],power,less);
      test('工作电压',a['Voltage-Supply(Max)'],b['Voltage-Supply(Max)'],voltage,less);
      test('工作温度',a['Operating Temperature'],b['Operating Temperature'],s=>clean(s).match(/^(-?\d+)℃~([+-]?\d+)℃$/),(x,y)=>+y[1]>+x[1]||+y[2]<+x[2]);
    }else{
      const dielectric=x=>/^(X[567][RS]|C0G|NP0)$/.test(clean(x))?clean(x):null;
      test('介质',a['Temperature Coefficient'],b['Temperature Coefficient'],dielectric,same);
      const rating=d=>d['Voltage Rated']||d['Voltage Rating'];
      test('耐压',rating(a),rating(b),voltage,less);
      if([a,b].some(d=>d['Voltage Rated']&&d['Voltage Rating']&&d['Voltage Rated']!==d['Voltage Rating']))checks.push('耐压字段冲突');
    }
    if(src.inconsistent||dst.inconsistent)checks.push('同料号规格或实例属性冲突');
    if(src.incomplete||dst.incomplete)checks.push('两端焊盘网络不完整');
    if(src.sensitive)checks.push('敏感网络，核对电路用途及误差预算');
    return {blocks,checks,details};
  }
  function rank(board,budget,priceFor,library=new Map()){
    const uncertain=new Set((board.rows||[]).filter(p=>p.fitNote).map(p=>p.sku));
    const existing=new Set(board.rows?.map(p=>p.sku)||budget.rows.map(r=>r.code));
    const byRef=new Map((board.passives||[]).map(p=>[p.ref,p]));
    const buckets=new Map(),sources=[];
    for(const row of budget.rows){
      const spec=summarize(row,byRef);if(!spec)continue;
      if(!buckets.has(spec.key))buckets.set(spec.key,[]);
      buckets.get(spec.key).push(spec);
      if(library.has(row.code)||row.insufficient||spec.a['JLCPCB Part Class']==='Extended Part')sources.push(spec);
    }
    sources.sort((a,b)=>Number(b.row.insufficient)-Number(a.row.insufficient)||(b.row.amount||0)-(a.row.amount||0));
    const pairs=[];
    let truncated=false;
    for(const src of sources){
      const targets=buckets.get(src.key).filter(x=>x!==src&&x.a['JLCPCB Part Class']==='Basic Part');
      for(const a of library.get(src.row.code)||[]){
        const code=a['Supplier Part'];
        if(existing.has(code)||!/^C(?!99000)[1-9]\d{0,11}$/.test(code)||nominal(src.type,a.Value)!==src.key)continue;
        const row={code,refs:[],model:a['Manufacturer Part'],buy:0,demand:0,amount:0,source:'板外新增'};
        targets.push({a,row,external:true,type:src.type,key:src.key});
      }
      for(const dst of targets){
        if(pairs.length>=300){truncated=true;break}
        const {blocks,checks,details}=compare(src,dst);
        if(uncertain.has(src.row.code)||uncertain.has(dst.row.code))checks.push('含疑似不贴位号，核对装配版本');
        const merged=priceFor(dst.row.code,dst.row.demand+src.row.demand);
        if(merged.insufficient)blocks.push('合并采购后库存不足');
        else if(merged.stockUnknown)checks.push('候选库存数量未知');
        if(merged.moq==null||merged.step==null)checks.push('起订量或购买倍数未知');
        const status=blocks.length?'不建议替换':checks.length?'需核对':'可送审';
        const known=[src.row,dst.row,merged].every(r=>r.amount!=null);
        const comparable=known&&!src.row.insufficient&&!src.row.stockUnknown&&src.row.moq!=null&&src.row.step!=null;
        const delta=status==='可送审'&&comparable?Math.round((src.row.amount+dst.row.amount-merged.amount)*1e8)/1e8:null;
        pairs.push({src,dst,merged,status,checks,blocks,details,delta,divider:divider(src,dst)});
      }
      if(truncated)break;
    }
    pairs.sort((x,y)=>Number(y.src.row.insufficient)-Number(x.src.row.insufficient)||Number(y.status==='可送审')-Number(x.status==='可送审')||(y.delta??-Infinity)-(x.delta??-Infinity));
    return {pairs,truncated,covered:[...buckets.values()].reduce((n,list)=>n+list.length,0)};
  }
  function diagnose(budget,pairs){
    const actions=[],bySource=new Map();
    for(const pair of pairs){
      const code=pair.src.row.code;
      if(!bySource.has(code))bySource.set(code,[]);
      bySource.get(code).push(pair);
    }
    for(const row of budget.rows){
      const options=bySource.get(row.code)||[];
      const cost=p=>p.merged.amount==null?Infinity:p.merged.amount-(p.dst.row.amount||0);
      options.sort((a,b)=>cost(a)-cost(b));
      const ready=options.filter(p=>p.status==='可送审');
      const lower=ready.find(p=>p.delta>0);
      const review=options.find(p=>!p.blocks.length&&!p.merged.stockUnknown&&p.merged.amount!=null&&
        (row.insufficient||row.amount==null||p.merged.amount<row.amount+p.dst.row.amount));
      if(row.insufficient)actions.push({kind:row.count===0?'缺货':'库存不足',row,pair:ready[0]||review||options.find(p=>!p.blocks.length)||options.find(p=>p.dst.external)||options[0]});
      else if(lower)actions.push({kind:'料价更低',row,pair:lower});
      else if(review)actions.push({kind:'待核对',row,pair:review});
    }
    return actions.sort((a,b)=>Number(b.row.insufficient)-Number(a.row.insufficient)||(b.pair?.delta||0)-(a.pair?.delta||0));
  }
  function report(pairs,n){
    return [['板数','原料号','位号','目标料号','结论','规格及库存原因','原料金额','目标原金额','合并需求','合并采购','合并后目标金额','整批物料差额（正为省）','三项金额依据','焊盘网络','规格对比','分压试算','候选来源','库分类','候选库存','候选查询时间','商品页','说明'],
      ...pairs.map(({src,dst,merged,status,checks,blocks,details,delta,divider})=>[n,src.row.code,src.row.refs.join('、'),dst.row.code,status,[...blocks,...checks].join('；'),src.row.amount,dst.row.amount,merged.demand,merged.buy,merged.amount,delta,
        [src.row,dst.row,merged].map(x=>x.source||'缺价').join(' / '),src.networks.map(x=>x.ref+' '+x.nets.join(' ↔ ')).join('；'),details.map(x=>x.name+' '+x.x+' → '+x.y).join('；'),divider,dst.external?'官方系统库':'同板',dst.a['JLCPCB Part Class'],merged.count,merged.time,merged.url,'单组独立试算，未审批，不含换料费及运费'])];
  }
  return {rank,report,diagnose};
})();
if(typeof module!=='undefined')module.exports=cjPassive;
