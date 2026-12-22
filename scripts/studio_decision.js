// Decision view: purchase snapshots are local. Only /plan may produce write authority.
const cjDesk=(()=>{
  function snapshot(quotes,local){
    const data=new Map(quotes);
    for(const [code,m] of local){
      const prev=data.get(code)||{};
      data.set(code,{...prev,...m,tiers:m.tiers.length?m.tiers:prev.tiers,issue:'',stock:m.count==null?prev.stock:undefined});
    }
    return Object.fromEntries(data);
  }
  function request(mode,boards,fee,preset,prices,devices){
    if(!['rescue','saving','chip'].includes(preset))throw Error('未知采购方案。');
    if(!['hand_solder','jlc_smt'].includes(mode)||!Number.isInteger(boards)||boards<1||boards>1000000||!Number.isFinite(fee)||fee<0)throw Error('请核对生产板数及换料费。');
    return {mode,boards,feeder_fee:fee,quotes:prices,candidates:devices,shortages_only:preset==='rescue'};
  }
  function chipGroup(plan){return plan?.approval_groups.find(g=>g.kind==='chip_swap_bundle')}
  function actionState({bound,writing,trial,preset,plan}){
    const group=chipGroup(plan),changed=Object.keys(trial?.targets||{}).length;
    const canExport=!writing&&Boolean(trial);
    const canFreeze=bound&&canExport&&(preset==='chip'?Boolean(group):
      changed>0||(preset==='saving'&&Boolean(plan?.groups)&&!group));
    const title=!bound?'请先绑定所属工程，再冻结方案。':writing?'正在核验工程，请稍候。':
      !trial?'请先完成采购试算。':canFreeze?'审阅方案并确认写入独立副本。':
      preset==='chip'?'请先生成芯片联动方案。':'本档暂无可冻结目标，请补充报价或生成拓扑审查方案。';
    return {canExport,canFreeze,title,changed};
  }
  const shortage=r=>r&&r.count!=null&&r.count<(r.buy??r.demand);
  function decisions(board,trial,diagnosis,plan,chip){
    const cards=new Map(),lines=new Map(trial?.before.map(l=>[l.code,l])||[]);
    const link=chip&&chipGroup(plan),bundle=new Set(link?link.actions.map(a=>a.designator):[]);
    const risks=new Map(plan?.intercepted_risks.map(r=>[r.designator,r.code])||[]);
    const sums=[...lines.values()].reduce((s,l)=>s+(l.amount||0),0);
    for(const p of board.rows){
      const ref=p.ref,key=bundle.has(ref)?link.group_id:p.sku||'@'+ref;
      if(!cards.has(key))cards.set(key,{key,parts:[],roles:new Set(),targets:new Set(),chips:bundle.has(ref),lines:new Map()});
      const c=cards.get(key),l=lines.get(p.sku),info=diagnosis?.components[ref];
      c.parts.push(p);if(l)c.lines.set(p.sku,l);
      const target=chip?plan?.approval_groups.flatMap(g=>g.actions).find(a=>a.designator===ref)?.target_lcsc_id:trial?.targets[ref];
      if(target)c.targets.add(target);
      for(const r of info?.protection||[])c.roles.add(r);
      const warning=risks.get(ref)||p.conflict||p.fitNote;
      if(warning){c.roles.add(warning);c.block=true}
      if(trial?.blocked[ref]&&!info?.protection?.length)c.roles.add(trial.blocked[ref]);
    }
    for(const c of cards.values()){
      c.amount=[...c.lines.values()].reduce((s,v)=>s+(v.amount||0),0);
      c.share=sums?100*c.amount/sums:0;
      c.short=[...c.lines.values()].some(shortage);
      c.empty=[...c.lines.values()].some(l=>l.count===0);
      c.risk=!!c.roles.size||c.share>=15;
      c.save=!!c.targets.size&&!c.chips;
      c.priority=c.short||c.block?0:c.chips?1:c.save?2:c.risk?3:4;
      c.tone=c.empty||c.block?'red':c.chips?'blue':c.short||c.risk?'orange':c.save||c.parts[0].cls==='基础库'?'green':'grey';
    }
    return [...cards.values()];
  }
  function cardTarget(parts,query,focusRef){
    const ref=query.trim().toLowerCase();
    const exact=parts.find(p=>p.ref.toLowerCase()===ref);
    if(exact)return exact;
    const i=parts.findIndex(p=>p.ref===focusRef);
    return parts[(i+1)%parts.length];
  }
  return {snapshot,request,chipGroup,actionState,shortage,decisions,cardTarget};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=cjDesk;
