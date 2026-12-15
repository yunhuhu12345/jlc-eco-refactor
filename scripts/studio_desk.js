function openDesk(board,send,{bound=false,archive=false,market=false,name=board.name}={}){
  const root=$('desk'),one=q=>root.querySelector(q),many=q=>[...root.querySelectorAll(q)];
  const money=n=>n==null?'待补价':'¥'+n.toFixed(2),text=(id,s)=>$(id).textContent=s;
  const refs=new Map(board.rows.map(p=>[p.ref,p]));
  const selectedKey='寸金:'+location.pathname+board.id;
  document.body.classList.add('paired');document.body.prepend(root);root.hidden=false;
  text('boardTitle',name);$('boardTitle').title=name;text('binding',bound?'已绑定工程':'单板只读');
  $('upgradeBoard').hidden=bound;$('quantity').append($('batchSize'),' 块');
  $('shopSlot').append($('fullScan'));text('fullScan','查料与备选');
  $('notices').append($('askShop'),$('queryTools'));
  $('inputPrices').append($('ownQuotes').previousElementSibling,$('ownQuotes'),$('reprice'),$('manualStatus'),$('catalogQuote'),$('refreshQuote'));
  $('routeMode').options[1].disabled=!archive;
  text('routeHint',archive?'已指定本地决策文件。归档审查需再次确认，不调用云端。':'未配置 --decision-file，仅可使用免费本地规则。');
  let preset='saving',facet='all',tab='info',focusRef='',zoom=1,center=false,trial=null,plan=null,roles=null,experiments=null;
  let cards=[],index=new Map(),snapshot={},candidates=[],timer,version=0,writing=false,receipt=null,actual=false;
  const chip=()=>preset==='chip',smt=()=>$('buyMode').value==='jlc_smt';
  const reviewRefs=()=>plan?.pending_reviews.map(a=>a.designator).join('、')||'无';
  const showMessage=m=>text('hint',m);
  const tabs={all:'全部',short:'缺料',save:'可降本',risk:'风险保护',chips:'芯片平替'};
  const run=async fn=>{try{await fn()}catch(e){showMessage(e.message);text('planNote',e.message)}};
  function options(id,title){
    for(const k of ['conditions','definitions','inputPrices'])$(k).hidden=k!==id;
    text('optionTitle',title);text('planNote','');$('options').showModal();
  }
  $('dismiss').onclick=()=>$('options').close();
  $('quoteSheet').onclick=()=>options('inputPrices','采购快照 · 本地报价');
  $('rulesBtn').onclick=()=>options('definitions','采购与核验口径');
  $('safety').classList.toggle('gold',bound);
  $('safety').title=bound?'拓扑安全审查':'请先绑定所属工程，再读取拓扑。';
  $('safety').onclick=()=>bound?options('conditions','拓扑安全审查'):showMessage('请先绑定所属工程，再读取拓扑。');
  $('upgradeBoard').onclick=()=>run(async()=>{
    await send('upgrade',{pcb:board.id});location.reload();
  });
  const load=()=>{try{return JSON.parse(sessionStorage.getItem(selectedKey)||'{}')}catch{return {}}};
  const saved=load();
  for(const id of ['batchSize','buyMode','ownQuotes','limits','rate','swap'])if(saved[id]!=null)$(id).value=saved[id];
  function remember(){
    const fields=['batchSize','buyMode','ownQuotes','limits','rate','swap'];
    try{sessionStorage.setItem(selectedKey,JSON.stringify(Object.fromEntries(fields.map(k=>[k,$(k).value]))))}catch{}
  }
  function updateActions(){
    const state=cjDesk.actionState({bound,writing,trial,preset,plan});
    $('csvOut').disabled=!state.canExport;
    $('freeze').disabled=!state.canFreeze;
    $('freeze').title=state.title;
    return state.changed;
  }
  function refresh(){
    const state=budgetUI.snapshot();
    snapshot=cjDesk.snapshot(state.quotes,state.local);candidates=state.candidates;
    const rev=++version;trial=null;clearTimeout(timer);updateActions();
    timer=setTimeout(()=>run(async()=>{
      if(state.busy||writing)return;
      const payload=cjDesk.request($('buyMode').value,+$('batchSize').value,+$('rate').value,preset,snapshot,candidates);
      remember();const result=await send('trial',payload);
      if(rev!==version)return;
      trial=result;paint();
    }),120);
  }
  function paint(){
    cards=cjDesk.decisions(board,trial,roles,plan,chip());index=new Map();
    for(const c of cards)for(const p of c.parts)index.set(p.ref,c);
    const group=cjDesk.chipGroup(plan),chipBtn=one('[data-preset="chip"]');
    chipBtn.disabled=!bound||!group;
    chipBtn.title=!bound?'请先绑定所属工程':!group?'请先完成含芯片的拓扑审查':'联动组不可拆分';
    if(!focusRef)focusRef=board.rows.find(r=>r.ref.startsWith('U'))?.ref||board.rows[0].ref;
    for(const b of many('[data-preset]'))b.classList.toggle('active',b.dataset.preset===preset);
    one('[data-preset="saving"]').textContent=smt()?'SMT 极省':'散料极省';
    text('skuTotal',`${cards.length} 组 · ${board.rows.length} 件`);
    const before=trial?.before||[],after=trial?.after||[];
    const total=lines=>lines.some(x=>x.amount!=null)?money(lines.reduce((s,l)=>s+(l.amount||0),0)):'待询价';
    const count=lines=>lines.some(x=>x.count!=null)?lines.filter(cjDesk.shortage).length:'—';
    const diff=chip()?plan.selection?.estimated_bom_diff:undefined;
    const delta=chip()?(diff?-diff.net_eliminated_extended_sku_types:null):trial?.extended_delta;
    const fee=chip()?(smt()?(delta==null?null:delta*+$('rate').value):0):trial?.feeder_delta_cny;
    $('est').previousSibling.textContent=(trial?.unpriced_refs.length||before.some(l=>l.amount==null))?'已计价小计 · 原板 → 方案':'原板估算 → 方案估算';
    text('est',`${total(before)} → ${chip()?'待核价':total(after)}`);
    text('shortKpi',`${count(before)} → ${chip()?'—':count(after)}${before.some(l=>l.count==null)?' *':''}`);
    text('extKpi',delta==null?'—':`${delta>0?'+':''}${delta} 种`);text('costKpi',money(fee));
    text('coverage',`已计价 ${before.filter(l=>l.amount!=null).length}/${before.length} · ${smt()?'SMT 仓未核验':'手焊免换料费'}`);
    const changed=updateActions();
    showMessage(chip()?`${group.group_id} 不可拆分 · 敏感件逐项确认 ${reviewRefs()}`:
      `${changed} 件建议调整 · ${!bound?'绑定工程后才可审查写板':!group?'芯片档需先完成含芯片的规划':'已完成芯片规划'}${smt()?' · 商城库存快照 ≠ 已核验 SMT 贴片仓库存':''}`);
    drawCards();drawMap();detail();
  }
  function compare(c){
    const p=c.parts[0],state=budgetUI.snapshot(),review=state.reviews.get(p.sku);
    const lines=[...c.lines.values()].map(l=>`${l.code} · 需求 ${l.demand} / 采购 ${l.buy??'—'} · 库存 ${l.count??'未知'} · 起订 ${l.moq??'—'} / 倍数 ${l.step??'—'}`);
    for(const sku of new Set([...c.lines.keys(),...c.targets])){
      const q=snapshot[sku],t=trial?.after.find(l=>l.code===sku);
      if(q?.tiers?.length)lines.push(`${sku} 阶梯价 `+q.tiers.map(v=>`${v.low}–${v.high??'∞'} 件 ¥${v.price}`).join(' / '));
      if(t&&c.targets.has(sku))lines.push(`归并至 ${sku} · ${t.demand} 件 → 采购 ${t.buy} 件 · ${money(t.amount)} · 来源 `+
        [...new Set(board.rows.filter(r=>trial?.targets[r.ref]===sku||r.sku===sku).map(r=>r.sku))].join('、'));
    }
    for(const r of trial?.rejected||[])if(c.parts.some(p=>r.refs.includes(p.ref)))lines.push(`${r.target} 未采用 · ${r.code}`);
    const original=board.passives?.find(a=>a.ref===p.ref)?.attrs;
    const variants=[...(state.library.get(p.sku)||[]),...(board.passives||[]).filter(a=>c.targets.has(a.sku)).map(a=>a.attrs)];
    const fields=['Value','Tolerance','Voltage Rating','Temperature Coefficient','Supplier Footprint'];
    const table=(sku,pairs)=>`<p><b>${esc(sku)}</b>　${pairs.map(([k,x,y])=>`<span class="${x!==y||!y?'warn':''}">${esc(k)} ${esc(x||'—')} → ${esc(y||'—')}</span>`).join(' · ')}</p>`;
    let html=`<p>${esc(c.parts.map(x=>x.ref).join('、'))}</p>`+lines.map(x=>`<p>${esc(x)}</p>`).join('');
    if(original)for(const [sku,a] of new Map(variants.map(a=>[a['Supplier Part'],a])))html+=table(sku,fields.map(k=>[k,original[k],a[k]]));
    for(const opt of review?.options||[])html+=table(opt.quote.code,review.fields.map(([k,v],i)=>[k,v,opt.values[i]]));
    if(review)html+=`<p class="warn">${esc(review.issue||'橙色表示差异或缺失，仅作人工核对。')}</p>`;
    if(/^[LDF]/.test(p.ref))html+=`<button data-review="${esc(p.sku)}">核对同类参数</button>`;
    if(c.chips)html+=cjDesk.chipGroup(plan).actions.map(a=>`<p>${esc(a.designator)} · ${esc(a.old_supplier_part)} → ${esc(a.target_lcsc_id)}</p>`).join('');
    return html;
  }
  function drawCards(){
    const query=$('findPart').value.trim().toLowerCase();
    $('facets').innerHTML=Object.entries(tabs).map(([k,v])=>`<button class="${facet===k?'active':''}" data-facet="${k}">${v} ${cards.filter(c=>k==='all'||c[k]).length}</button>`).join('');
    const list=cards.filter(c=>(facet==='all'||c[facet])&&c.parts.some(p=>[p.ref,p.model,p.sku,p.value,p.name].join(' ').toLowerCase().includes(query)));
    list.sort((x,y)=>($('sortCards').value==='amount'?0:x.priority-y.priority)||y.amount-x.amount||x.key.localeCompare(y.key,'en',{numeric:true}));
    $('cards').innerHTML=list.map(c=>{
      const p=c.parts[0],refs=c.parts.map(x=>x.ref),label=refs.slice(0,5).join(' · ')+(refs.length>5?` +${refs.length-5}`:'');
      const note=[c.empty?'缺货':c.short?'库存不足':c.share>=15?'高成本':'',c.chips?`${c.key} · 整组联动`:c.save?'建议 → '+[...c.targets].join('、'):'',[...c.roles].join(' · ')].filter(Boolean).join(' · ')||p.cls||'待核对';
      return `<article class="choice ${c===index.get(focusRef)?'selected':''}" style="--tone:var(--${c.tone})" data-sku="${esc(c.key)}"><div class="choiceTop"><b>${esc(label)}</b><small>${esc(c.key)}</small><strong>${c.amount?money(c.amount):'待询价'}</strong><button data-go="${esc(p.ref)}">◎ 定位</button></div><div class="choiceMid"><span>${esc([p.model,p.value,p.pkg].filter(Boolean).join(' · ')||p.name||'待核实型号')}</span><div class="barCost"><i style="width:${c.share}%"></i></div><small>${c.share?c.share.toFixed(1)+'%':'—'}</small></div><details><summary>${esc(note)}</summary></details></article>`;
    }).join('')||'<p>没有符合条件的器件。</p>';
    for(const a of many('.choice')){
      const c=index.get(a.querySelector('[data-go]').dataset.go),fold=a.querySelector('details');
      fold.ontoggle=()=>{if(fold.open&&fold.children.length===1)fold.insertAdjacentHTML('beforeend',compare(c))};
      a.onclick=e=>{
        if(e.target.dataset.review)return run(async()=>{
          if(confirm('授权查询该料号的同类参数？仅核对，不自动替换。')){
            await budgetUI.comparePart(e.target.dataset.review);fold.innerHTML=fold.querySelector('summary').outerHTML+compare(c);
          }
        });
        if(e.target.closest('details'))return;
        const i=c.parts.findIndex(p=>p.ref===focusRef);locate(c.parts[(i+1)%c.parts.length].ref);
      };
    }
  }
  function drawMap(){
    const plot=$('boardSvg'),result=actual&&receipt?.pcb_map?.boards?.[0];
    const rows=(result?result.positions.map(([ref,x,y,layer])=>({ref,x,y,layer})):board.rows).filter(r=>Number.isFinite(r.x)&&Number.isFinite(r.y));
    const xy=board.outline,poly=xy?Array.from({length:xy.length/2},(_,i)=>[xy[2*i],xy[2*i+1]]):[];
    const points=poly.length?poly:rows.map(p=>[p.x,p.y]);
    text('projection',xy?'真实板框 · 顶视':'器件中心投影 · 无可用闭合板框');
    if(!points.length){text('mapBadge','缺少坐标');return}
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const x=Math.min(...xs),y=Math.max(...ys),w=Math.max(1,Math.max(...xs)-x),h=Math.max(1,y-Math.min(...ys));
    const W=plot.clientWidth||600,H=plot.clientHeight||300,scale=Math.min((W-52)/w,(H-42)/h)*zoom;
    plot.setAttribute('viewBox',`0 0 ${W} ${H}`);
    const active=rows.find(p=>p.ref===focusRef),cx=center&&active?active.x:x+w/2,cy=center&&active?active.y:y-h/2;
    const at=(a,b)=>[W/2+(a-cx)*scale,H/2-(b-cy)*scale];
    let svg=xy?`<polygon id="outline" points="${poly.map(p=>at(...p).join(',')).join(' ')}" stroke="#9fd6b9" stroke-width="1.6" fill="#174942"/>`:'';
    const used=[];
    const order=rows.slice().sort((a,b)=>Number(b.ref===focusRef)-Number(a.ref===focusRef)||Number(b.ref.startsWith('U'))-Number(a.ref.startsWith('U')));
    const labels=[];
    for(const p of order){
      const [a,b]=at(p.x,p.y),c=index.get(p.ref),on=p.ref===focusRef;
      const tone=result?(Object.hasOwn(receipt.written_targets,p.ref)?(result.chips.some(ch=>ch.ref===p.ref)?'blue':'green'):receipt.pcb_map.protected.includes(p.ref)?'orange':'grey'):c?.tone||'grey';
      const r=on?7:p.ref.startsWith('U')?6:4.5;
      if(on)svg+=`<circle cx="${a}" cy="${b}" r="12" fill="none" stroke="#f3c778" stroke-width="2.5"/>`;
      const shape=p.layer===2?`rect x="${-r}" y="${-r}" width="${2*r}" height="${2*r}" transform="translate(${a} ${b}) rotate(45)"`:`circle cx="${a}" cy="${b}" r="${r}"`;
      svg+=`<${shape} data-point="${esc(p.ref)}" fill="var(--${tone})" stroke="#d3e8e2" stroke-width="1"><title>${esc(p.ref)} · ${esc(result?receipt.written_targets[p.ref]||refs.get(p.ref)?.sku:c?.key)} · ${p.layer===2?'底层':'顶层'}</title></${shape.split(' ')[0]}>`;
      if((on||zoom>1.2||/^[UJLXY]/.test(p.ref)||c?.save)&&used.every(([i,j])=>Math.abs(i-a)>38||Math.abs(j-b)>18)){
        used.push([a,b]);labels.push(`<text x="${a}" y="${b-12}" font-size="12" text-anchor="middle" fill="${on?'#ffd481':'#eaf7f3'}" stroke="#103934" stroke-width="3" paint-order="stroke" pointer-events="none">${esc(p.ref)}</text>`);
      }
    }
    plot.innerHTML=svg+labels.join('');text('mapBadge',`${actual?'实改':'原板'} / ${rows.length} 件　${zoom.toFixed(1)}×`);
  }
  function locate(ref,reverse=false){
    if(!index.has(ref))return;
    focusRef=ref;center=true;tab='info';
    const find=()=>many('.choice').find(a=>a.dataset.sku===index.get(ref).key);
    if(!find()){facet='all';$('findPart').value='';drawCards()}
    for(const a of many('.choice'))a.classList.toggle('selected',a.dataset.sku===index.get(ref).key);
    if(reverse)find()?.scrollIntoView({block:'center'});
    drawMap();detail();
    if(matchMedia('(max-width:1100px)').matches)(reverse?find():$('boardCanvas'))?.scrollIntoView({block:'center'});
  }
  function detail(){
    for(const b of many('[data-tab]'))b.classList.toggle('active',b.dataset.tab===tab);
    const p=refs.get(focusRef),d=roles?.components[focusRef],box=$('insight');
    box.scrollTop=0;
    const list=items=>`<div class="params">${items.map(s=>`<span>${esc(s)}</span>`).join('')}</div>`;
    const proof=experiments?.cards||[];
    if(tab==='info'){
      const contacts=actual&&receipt.contacts_html;
      const group=index.get(focusRef),groupRefs=group?.parts.map(p=>p.ref)||[];
      $('stepRef').disabled=groupRefs.length<2;
      box.innerHTML=`<b>${esc(focusRef)}　${esc(p?.model||p?.value||p?.name)}</b>　<small>${esc(actual&&receipt.written_targets[focusRef]?p.sku+' → '+receipt.written_targets[focusRef]:p?.sku)} · ${p?.layer===2?'底层':'顶层'} · ${p?.angle??'—'}°</small>`+
        list(groupRefs.map(r=>r===focusRef?'◎ '+r:r))+`<p>${esc(d?.protection.join(' / ')||p?.cls)}　${esc(d?.review?.review_conditions||d?.boundary||'单板只读，绑定后查看拓扑及保护边界。')}</p>`+
        list(Object.entries(d?.nets||{}).map(([pin,n])=>`${pin}　${n}`))+
        (roles?`<details><summary>已识别供电轨 · 网名仅供参考</summary>${list(Object.entries(roles.rails).map(([n,v])=>`${n} ${v.nominal_hint_v??'?'} V`))}</details>`:'')+(contacts||'');
      return;
    }
    if(!bound){text('insight','请先绑定所属工程，再执行只读诊断。');return}
    if(!experiments){text('insight','正在校验原工程与焊盘网络…');return}
    const renderChecks=checks=>Object.entries(checks).map(([k,v])=>{
      const freq=v.switching_hz?.map(n=>n/1000+' kHz').join(' → ');
      return `<details class="proof"><summary><b class="${v.status==='PASS'?'yes':v.status==='BLOCKED'?'danger':'warn'}">${esc(v.status)}</b>　${esc(freq||'')} ${esc(v.conclusion)}</summary><p>${esc(v.formula)}</p><code>${esc(JSON.stringify(v))}</code></details>`;
    }).join('');
    if(tab==='power'){
      const power=Object.values(plan?.power_compatibility||{});
      const rows=power.length?power:proof.filter(c=>c.values.checks).map(c=>c.values);
      box.innerHTML=`<b>${power.length?'冻结方案':'只读估算 · 假设新分压电阻 ±1%'} · ${esc(roles?.regulators.map(r=>r.ref+' '+r.model).join('、'))}</b>`+rows.map(r=>renderChecks(r.checks)).join('')||'';
      if(!rows.length)text('insight','当前工程没有可评估的兼容芯片组合。');
      return;
    }
    const evidence=v=>v.parallel_ohm?`${v.actual_v.toFixed(3)} V 对 ${v.target_v.toFixed(2)} V，偏差 ${v.deviation_pct.toFixed(2)}%`:v.absolute_max_v?`输入 ${v.applied_v} V · `+Object.entries(v.absolute_max_v).map(([n,x])=>`${n} ${x} V`).join(' / '):v.proposed_v?`${v.rail} · ${v.target_v} V → ${v.proposed_v} V`:[v.value,v.tolerance,v.package].filter(Boolean).join(' · ');
    box.innerHTML=`<small>只读实验 · ¥0 · 不改变审批或工程</small>`+proof.slice().sort((a,b)=>Number(!!b.values.parallel_ohm)-Number(!!a.values.parallel_ohm)).map(c=>`<article class="proof"><button data-jump="${esc(c.refs[0])}">${esc(c.refs.join(' / '))}</button><b>${esc(c.title)}</b> <small class="${c.status==='BLOCKED'?'danger':'warn'}">${esc(c.status)}</small><p><code>${esc(c.code)}</code> ${esc(evidence(c.values))}</p><small>${esc(c.basis)}</small>${c.values.checks?renderChecks(c.values.checks):''}</article>`).join('')+(proof.length?'':'<p>未找到满足实验条件的拓扑。</p>');
  }
  $('insight').onclick=e=>{if(e.target.dataset.jump)locate(e.target.dataset.jump,true)};
  $('boardSvg').onclick=e=>{const node=e.target.closest('[data-point]');if(node)locate(node.dataset.point,true)};
  $('stepRef').onclick=()=>{const arr=index.get(focusRef).parts;locate(arr[(arr.findIndex(p=>p.ref===focusRef)+1)%arr.length].ref,true)};
  $('plus').onclick=()=>{zoom=Math.min(8,zoom*1.4);drawMap()};$('minus').onclick=()=>{zoom=Math.max(.5,zoom/1.4);drawMap()};
  $('resetView').onclick=()=>{center=false;zoom=1;drawMap()};
  new ResizeObserver(drawMap).observe($('boardCanvas'));
  $('findPart').oninput=$('sortCards').onchange=drawCards;
  $('facets').onclick=e=>{if(e.target.dataset.facet){facet=e.target.dataset.facet;drawCards()}};
  $('tabs').onclick=e=>run(async()=>{
    if(!e.target.dataset.tab)return;
    tab=e.target.dataset.tab;detail();
    if(bound&&tab!=='info'&&!experiments){experiments=await send('counterexample',{limits:$('limits').value});detail()}
  });
  $('presets').onclick=e=>{if(e.target.dataset.preset){preset=e.target.dataset.preset;facet='all';$('findPart').value='';refresh()}};
  $('buyMode').onchange=$('rate').onchange=refresh;
  $('limits').oninput=$('swap').oninput=$('routeMode').onchange=()=>{experiments=plan=null;preset='saving';paint()};
  async function propose(locks){
    if(!bound)return showMessage('请先绑定所属工程。');
    if(writing||budgetUI.snapshot().busy)return showMessage('请等待查价完成。');
    const ai=!locks&&$('routeMode').value==='archive';
    if(ai&&(!archive||!confirm('确认读取启动时指定的归档决策？仅本地复核，不调用付费模型。')))return;
    actual=false;receipt=null;$('mapResult').hidden=true;
    const request={limits:$('limits').value,use_ai:ai};
    if(locks){request.by='ref';request.locked_targets=locks}else request.swap=$('swap').value.trim();
    remember();writing=true;version++;clearTimeout(timer);plan=null;updateActions();
    const controls=many('button,select,input,textarea').filter(n=>!n.disabled);
    controls.forEach(n=>n.disabled=true);text('planNote','正在隔离副本核验，请稍候…');showMessage('正在核验工程、官方库与电气约束…');
    try{
      plan=await send('plan',request);
      if(locks){
        if(!plan.groups||Object.entries(locks).some(([r,v])=>plan.selection?.locked_targets?.[r]!==v)){
          throw Error('未全部通过，保留采购建议。'+plan.risks.map(r=>r.designator+' '+r.code).join('、'));
        }
        location.assign('review');return;
      }
      if(!plan.groups)throw Error(plan.risks.map(r=>r.message).join('、')||'无可审批动作。');
      $('options').close();preset=cjDesk.chipGroup(plan)?'chip':'saving';facet='all';$('findPart').value='';
      tab=preset==='chip'?'power':'info';
      if(!experiments)experiments=await send('counterexample',{limits:request.limits});
    }catch(e){
      const error=e.message;plan=null;preset='saving';
      if(!$('options').open)options('conditions','未冻结写入 · 请复核');
      text('planNote',error);
    }finally{writing=false;controls.forEach(n=>n.disabled=false);refresh()}
  }
  $('planNow').onclick=()=>run(()=>propose(null));
  $('freeze').onclick=()=>run(async()=>{
    if(!bound)return showMessage('请先绑定所属工程，再冻结方案。');
    if(chip()&&cjDesk.chipGroup(plan)){location.assign('review');return}
    const locks=trial?.targets||{};
    if(!Object.keys(locks).length){
      if(preset==='saving'&&plan?.groups&&!cjDesk.chipGroup(plan)){location.assign('review');return}
      return showMessage('本档暂无可冻结目标，请补充报价或生成拓扑审查方案。');
    }
    if(!$('limits').value.trim()){options('conditions','先填供电上界，再冻结锁料');text('planNote','填写后关闭此框，再点击冻结按钮。');return}
    await propose(locks);
  });
  $('csvOut').onclick=()=>{
    const rows=[['采购模式',$('buyMode').value],['方案',preset],['板数',$('batchSize').value],['料号','需求','采购','库存','单价','金额','关联位号']];
    if(chip()){
      rows.push(['芯片组须整组审批，未核价，仅列拟替换动作']);
      for(const g of plan.approval_groups)for(const a of g.actions)rows.push([a.target_lcsc_id,'','','','','',a.designator,g.group_id,a.review_required?'须逐项确认':'']);
    }else for(const l of trial.after)rows.push([l.code,l.demand,l.buy,l.count,l.price,l.amount,board.rows.filter(p=>(trial.targets[p.ref]||p.sku)===l.code).map(p=>p.ref).join('、')]);
    for(const ref of trial.unpriced_refs)rows.push(['未核实料号','','','','','',ref]);
    download(pcbScan.encodeCsv(rows),'寸金采购.csv');
  };
  $('mapResult').onclick=()=>{actual=!actual;text('mapResult',actual?'查看原板':'查看实改');tab='info';drawMap();detail()};
  budgetUI.observe(refresh);

  paint();
  run(async()=>{
    if(bound){
      roles=await send('diagnose',{});
      const result=await send('snapshot',{});
      if(result.verified){receipt=result;$('mapResult').hidden=false}
    }
    if(saved.ownQuotes)$('reprice').click();else refresh();
  });
}
