const budgetUI=(()=>{
  const fees=['裸板','贴装及钢网','换料','运费'];
  let board,quotes=new Map(),local=new Map(),requestQuote=null,current,busy=false;
  let filter='all',active=null,pending=null;
  const filterLabels={all:'全部',short:'库存不足',missing:'缺价',unknown:'库存数未知'};
  const yuan=n=>n==null?'待补齐':'¥'+n.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:6});
  const feesNow=()=>fees.map((_,i)=>$('batchFee'+i).value===''?null:+$('batchFee'+i).value);
  const note=t=>$('marketStatus').textContent=t;
  let facts=[],selectedPair='';
  let fileOnly=false,modelRefs=new Set();
  const matches=new Map();
  const modelKey=p=>JSON.stringify([p.sku,p.model,p.brand]);
  function identityRows(){
    const items=[];
    for(const p of board.rows){
      if(p.bom===false&&!p.conflict)continue;
      const issue=[p.conflict,p.fitNote,p.bom===false?'不计 BOM':p.bom!==true?'BOM 状态未知':
        !p.sku?(p.conflict?'暂停计价':'无有效立创编号'):quotes.get(p.sku)?.issue].filter(Boolean).join(' · ');
      if(!issue)continue;
      const m=matches.get(modelKey(p));
      const category=m?.category||p.category||'类别未知',brand=p.brand||m?.brand||'品牌未知';
      const basis=m?.category?'系统库同型号':p.basis;
      items.push([p.ref,category,basis,brand,p.brand?'工程属性':m?.brand?'系统库同型号':'',p.model,p.name,p.value,p.pkg,p.sku,issue,m?.issue]);
    }
    return items;
  }
  let issueFilter='all';
  $('identityFilter').onchange=()=>{issueFilter=$('identityFilter').value;paintIdentities()};
  function paintIdentities(){
    const items=identityRows(),groups=new Map();
    $('identityPanel').hidden=!items.length;
    const reasons={all:'全部',conflict:'属性冲突',fit:'疑似不贴',bom:'BOM 状态未知',sku:'缺编号',query:'查商品失败'};
    const byRef=new Map(board.rows.map(p=>[p.ref,p]));
    const buckets=Object.fromEntries(Object.keys(reasons).map(k=>[k,[]]));
    buckets.all=items;
    for(const item of items){
      const p=byRef.get(item[0]);
      if(p.conflict)buckets.conflict.push(item);
      if(p.fitNote)buckets.fit.push(item);
      if(p.bom==null)buckets.bom.push(item);
      if(p.bom===true&&!p.sku&&!p.conflict)buckets.sku.push(item);
      if(p.sku&&quotes.get(p.sku)?.issue)buckets.query.push(item);
    }
    if(!buckets[issueFilter]?.length)issueFilter='all';
    const picker=$('identityFilter');
    picker.innerHTML=Object.entries(reasons).filter(([k])=>buckets[k].length).map(([k,v])=>`<option value="${k}">${v}（${buckets[k].length}）</option>`).join('');
    picker.value=issueFilter;
    for(const [ref,...fields] of buckets[issueFilter]){
      const key=JSON.stringify(fields);
      if(!groups.has(key))groups.set(key,{fields,refs:[]});
      groups.get(key).refs.push(ref);
    }
    $('identityTitle').textContent=`器件识别 · ${items.length} 个位号待核对`;
    $('identityRows').innerHTML=[...groups.values()].map(({fields,refs})=>{
      const [category,basis,brand,from,model,name,value,pkg,sku,issue,why]=fields;
      return `<tr><td>${refs.map(ref=>`<button data-ref="${esc(ref)}">${esc(ref)}</button>`).join(' ')}</td>
        <td>${esc(category)}<small>${esc(basis||'')}　${esc(value||'')}</small></td>
        <td>${esc(brand)}<small>${esc(from||'')}</small></td><td>${esc(model||'型号未知')}<small>${esc([!model?name:'',pkg,sku].filter(Boolean).join(' · '))}</small></td>
        <td>${esc(issue)}<small>${esc(why||'')}</small></td></tr>`;
    }).join('');
  }
  function identifyQueue(auto=false){
    if(fileOnly&&!auto)return [];
    const queue=new Map();
    for(const p of board.rows)if((!fileOnly||modelRefs.has(p.ref))&&p.bom===true&&!p.conflict&&(!p.sku||quotes.get(p.sku)?.issue)&&
        /^[a-zA-Z0-9][a-zA-Z0-9._+()/ -]{2,79}$/.test(p.model||'')&&!matches.has(modelKey(p)))queue.set(modelKey(p),p);
    return [...queue.values()];
  }
  // A fresh supply search never changes the BOM or the approved ECO plan.
  const reviews=new Map();
  const reviewable=r=>r.refs.every(ref=>/^(?:L|[A-Z]*FB|D)\d+[A-Z]*$/.test(ref))&&!/^C99000/.test(r.code);
  const byCost=()=>current.rows.slice().sort((a,b)=>(b.amount??-1)-(a.amount??-1)||a.code.localeCompare(b.code));
  const leadPart=()=>byCost().find(r=>reviewable(r)&&r.amount>0);
  let reviewCsv=[],expanded=false;
  function paintSpend(){
    const rows=byCost(),show=expanded?rows:rows.slice(0,3);
    $('spend').hidden=!rows.length;
    $('spendMore').hidden=rows.length<=3;$('spendMore').textContent=expanded?'收起排行':`查看全部 ${rows.length} 种`;
    $('spendTitle').textContent=current.priced?'原板成本排行':'按料号定位';
    $('spendNote').textContent=current.priced?'占已计价物料小计，包含缺货项':'查价后按金额排序';
    $('spendRows').innerHTML=show.map(r=>{
      const share=r.amount!=null&&current.total?100*r.amount/current.total:0;
      const label=r.refs.slice(0,4).join('、')+(r.refs.length>4?' 等':'');
      return `<div class="spendRow"><button data-locate="${r.code}" title="在板图中定位">◎ ${esc(label)}</button><span>${esc(r.code)} <small>${esc(r.model||'型号未知')}</small></span><div class="spendTrack"><i style="width:${share}%"></i></div><b>${r.amount==null?'待查价':yuan(r.amount)} <small>${r.amount==null?'':share.toFixed(1)+'%'}</small></b><span>${r.insufficient?'库存不足':r.stockUnknown?'库存未知':'库存够用'}</span>${requestQuote&&reviewable(r)?`<button data-review="${r.code}" ${busy?'disabled':''}>${reviews.has(r.code)?'重新查参数':'查同类参数'}</button>`:''}</div>`;
    }).join('');
    reviewCsv=[];
    $('reviewList').innerHTML=rows.filter(r=>reviews.has(r.code)).map(r=>{
      const data=reviews.get(r.code),title=`${r.code} · ${data.kind||'参数核对'} · ${data.model||r.model||''}`;
      const message=data.issue||(!data.options.length?'未核实到符合条件的同类商品。':'只对比参数，不纳入联合换料。橙色表示不同或缺失，请核对数据手册、焊盘和电路用途。');
      if(!data.options.length)reviewCsv.push([r.code,r.refs.join('、'),title,message]);
      const columns=data.options.map(item=>{
        const q=item.quote,x=cjBudget.priceFor(q.code,r.demand,new Map([[q.code,q]]),new Map(),$('useReference').checked);
        const stocked=x.count!=null&&!x.insufficient&&x.step&&x.moq;
        const why=[x.insufficient?'库存不足':!stocked?'库存或购买条件未齐':x.amount==null?'待补价':x.source,item.sameFootprint?'封装标识相同':'焊盘待核对'].join(' · ');
        reviewCsv.push([r.code,r.refs.join('、'),title,why,q.code,q.brand,q.model,q.package,x.buy,x.count,stocked?x.amount:null,x.source,q.time,data.fields.map(([k,v],i)=>`${k} ${v} → ${item.values[i]}`).join('；'),'仅供人工复核']);
        return {item,head:`<b>${esc(q.code)}</b><small>${esc(q.brand)} · ${esc(q.model)}</small>`,money:`${stocked?yuan(x.amount):'暂不计价'}<small>买 ${x.buy} · 库存 ${esc(x.count??'未知')}<br>${esc(why)}</small>`};
      });
      return `<details open><summary>${esc(title)}　${data.options.length} 个对比项</summary><p>${esc(message)}${r.refs.some(ref=>board.rows.some(p=>p.ref===ref&&p.fitNote))?' 含疑似不贴位号，请核对装配版本。':''}</p>${data.fields.length?`<div class="reviewScroll"><table><thead><tr><th>参数 · ${esc(data.package)}</th><th>原料 ${r.code}<small>${esc(data.brand)}</small></th>${columns.map(c=>`<th>${c.head}</th>`).join('')}</tr></thead><tbody><tr><td>本批物料</td><td>${yuan(r.amount)}<small>${esc(r.state)}</small></td>${columns.map(c=>`<td>${c.money}</td>`).join('')}</tr>${data.fields.map(([key,value],i)=>`<tr><td>${esc(key)}</td><td>${esc(value)}</td>${columns.map(({item})=>`<td class="${item.values[i]!==value||['—','-'].includes(value)?'diffParam':''}">${esc(item.values[i])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:''}</details>`;
    }).join('');
  }
  async function fetchReview(code,send,valid){
    const data=await send('catalog',{confirmed:true,reviewPart:code});
    if(!valid())return;
    if(data.source!==code||!Array.isArray(data.fields)||!Array.isArray(data.options)||data.options.length>5||
       data.options.some(o=>!/^C[1-9]\d{0,11}$/.test(o.quote?.code)||o.values?.length!==data.fields.length))throw Error('参数返回与原料不匹配');
    reviews.set(code,data);
  }
  $('spendMore').onclick=()=>{expanded=!expanded;paintSpend()};
  $('spendRows').onclick=e=>{
    const code=e.target.closest('[data-review]')?.dataset.review;
    if(!code||busy||!requestQuote||!current?.rows.some(r=>r.code===code&&reviewable(r)))return;
    const send=requestQuote,target=board,valid=()=>target===board&&send===requestQuote;
    $('shopPrompt').textContent=`按 ${code} 向系统库核对同类参数，并查最多 5 个商城商品。只发送料号、商品编号、公开型号或规格，不改板。`;
    if(observer&&$('options').open)$('options').close();
    $('askShop').hidden=false;$('askShop').scrollIntoView({block:'nearest'});
    $('shopYes').onclick=async()=>{
      if(busy||!valid())return;
      busy=true;reviews.delete(code);$('askShop').hidden=true;note(`正在查 ${code} 的同类参数…`);render();
      try{await fetchReview(code,send,valid);if(valid())note(`${code} 参数已核对，仅供人工复核。`)}
      catch(e){if(valid())note(e.message)}
      finally{busy=false;if(valid()){render();$('reviewList').scrollIntoView({block:'nearest'})}}
    };
  };
  const searches=new Map();
  let supplyRows=[];
  function supplyDetails(row,pairs){
    const data=searches.get(row.code);
    if(!data)return;
    const box=document.createElement('details');box.className='supplyBox';
    const options=[];
    for(const q of data.same){
      const part=cjBudget.priceFor(q.code,row.demand,new Map([[q.code,q]]),new Map(),$('useReference').checked);
      const why=part.insufficient?'库存不足':part.stockUnknown?'库存未知':part.moq==null||part.step==null?'购买条件不全':'同品牌同型号 · 核对包装与版本';
      options.push({part,why,q,blocked:part.insufficient||part.stockUnknown||part.moq==null||part.step==null});
    }
    for(const item of data.candidates){
      const pair=pairs.find(p=>p.src.row.code===row.code&&p.dst.external&&p.dst.row.code===item.quote.code);
      if(!pair)continue;
      options.push({part:pair.merged,why:[pair.status,...pair.blocks,...pair.checks,...(item.quote.issue?[item.quote.issue]:[])].join(' · '),q:item.quote,blocked:pair.status!=='可送审'});
    }
    options.sort((a,b)=>Number(a.blocked)-Number(b.blocked)||(a.part.amount??Infinity)-(b.part.amount??Infinity));
    const summary=data.issue||(options.length?`复查 ${options.length} 个候选 · 仅试算整组改用，未修改 BOM`:
      data.mode==='passive'?'本次没有可展示的板外阻容，搜索限前 120 条。':'前 120 条内未核实到其他同品牌、同型号、同封装的料号。');
    const near=data.mode==='same'&&data.original.differentModels?.length?'商城相似商品 '+data.original.differentModels.join('、')+' 与原型号不同，已排除。':'';
    if(!options.length)supplyRows.push([row.code,row.refs.join('、'),summary,near]);
    box.innerHTML=`<summary>${esc(row.code)}　${esc(summary)}</summary>${near?`<small>${esc(near)}</small>`:''}`;
    for(const {part,why,q,blocked} of options){
      const line=document.createElement('div');line.className='supplyLine';
      const url=/^https:\/\/item\.szlcsc\.com\/[1-9]\d{0,11}\.html$/.test(q.url)?q.url:'';
      const label=[q.brand,q.model,q.package].filter(Boolean).join(' · ');
      const usable=!blocked&&part.amount!=null;
      line.innerHTML=`<span>${url?`<a href="${esc(url)}" target="_blank" rel="noreferrer">${esc(q.code)} ↗</a>`:esc(q.code)}<small>${esc(label)}</small></span>
        <span>需 ${part.demand} 件 · 买 ${part.buy} 件<small>库存 ${esc(part.count??'未知')}　${q.time?esc(new Date(q.time).toLocaleString()):''}</small></span>
        <span><b style="color:${blocked?'#996020':'#086850'}">${usable?yuan(part.amount):blocked?'暂不计价':'待补价'}</b><small>${esc(why)}${usable?' · '+esc(part.source):''}</small></span>`;
      box.append(line);
      supplyRows.push([row.code,row.refs.join('、'),why,near,q.code,label,part.buy,part.count,usable?part.amount:null,part.source,q.time,url]);
    }
    $('stockActions').append(box);
  }
  // Only the explicit whole-board action may borrow the system library in file mode.
  function supplyQueue(){
    return (current?.rows||[]).filter(r=>!searches.has(r.code)&&!local.has(r.code)&&
      !/^C99000/.test(r.code)&&(r.insufficient||(fileOnly&&sources.includes(r.code)&&!r.stockUnknown)))
      .sort((a,b)=>Number(b.insufficient)-Number(a.insufficient)||(b.amount||0)-(a.amount||0));
  }
  function acceptSupply(code,reply){
    if(reply.source!==code||reply.original?.code!==code||!Array.isArray(reply.same)||!Array.isArray(reply.candidates)||
       reply.same.length+reply.candidates.length>5||reply.same.some(q=>!/^C(?!99000)[1-9]\d{0,11}$/.test(q.code)||board.rows.some(r=>r.sku===q.code)||
         ['brand','model','package'].some(k=>!q[k]||q[k]!==reply.original[k])))throw Error('候选身份不一致，请重新检查。');
    searches.set(code,reply);quotes.set(code,reply.original);
    try{if(reply.mode==='passive')addLibrary(reply,true);else render()}
    catch(e){searches.delete(code);throw e}
  }
  function askSupply(code){
    if(busy||!current||!requestQuote)return;
    const target=board,send=requestQuote;
    $('shopPrompt').textContent=`复查 ${code} 及最多 5 个候选。向嘉立创系统库发送公开型号或阻容规格和料号，向商城及立创公开目录发送商品编号或料号。${fileOnly?'请保持 EDA 只打开一个本地工程，用于查询系统库。':''}不上传工程、位号或用量，不修改设计。`;
    if(observer&&$('options').open)$('options').close();
    $('askShop').hidden=false;$('askShop').scrollIntoView({block:'nearest'});
    $('shopYes').onclick=async()=>{
      if(busy||board!==target||send!==requestQuote)return;
      if(!current?.rows.some(r=>r.code===code&&r.insufficient)||local.has(code)){
        $('askShop').hidden=true;note('缺料状态已变化，请按当前板数重新选择。');return;
      }
      busy=true;$('askShop').hidden=true;note('正在重新核对 '+code+' 的库存和备选…');
      const valid=()=>target===board&&send===requestQuote;
      searches.delete(code);library.delete(code);render();
      const controls=['reprice','fullScan','catalogQuote','refreshQuote','retryShop','verifyLink','pairShop','planNow'].map($).filter(b=>b&&!b.disabled);
      for(const b of controls)b.disabled=true;
      try{
        const reply=await send('catalog',{restock:code,confirmed:true});
        if(!valid())return;
        acceptSupply(code,reply);
        note(reply.issue||`${code} 已复查。${current?.rows.find(r=>r.code===code)?.insufficient?'结果见缺料卡。':'当前板数已无此缺口。'}`);
      }catch(e){if(valid()){searches.delete(code);render();note('未完成备选查询。'+e.message)}}
      finally{busy=false;for(const b of controls)b.disabled=false;if(valid())render()}
    };
  }

  let actionFilter='all';
  function paintOverview(n,seen,lower,trial=null){
    const {rows,short,total,full,priced,unknown}=current;
    const size=rows.length,ready=seen-short,uncertain=size-seen;
    $('overview').hidden=false;
    $('priceTitle').textContent=`原板 · ${n} 块 · ${full?'物料估算':'已计价小计'}`;
    $('priceValue').textContent=priced?yuan(total):'待查价';
    $('priceFoot').textContent=full?`平均 ${yuan(total/n)} / 板${short?' · 含缺料项':''}`:`已计价 ${priced} / ${size} 种${unknown.length?' · 另有 '+unknown.length+' 个位号未计入':''}`;
    const pending=uncertain||unknown.length||!size||rows.some(r=>r.moq==null||r.step==null)||board.rows.some(p=>p.fitNote||p.conflict);
    $('scanVerdict').textContent=busy?'正在核对整板物料…':!seen?'待查库存':short?`原板缺 ${short} 种${trial?.fixed?' · 试换可补齐 '+trial.fixed+' 种':''}`:pending?'已查料号未见缺口，仍有待核对项':'原板库存满足当前用量';
    $('availableBar').style.width=(100*ready/(size||1))+'%';$('shortBar').style.width=(100*short/(size||1))+'%';
    $('stockStats').innerHTML=[['库存够用',seen?ready:'—','enough'],['缺货或不足',seen?short:'—','lack'],['库存未知',uncertain,'notYet'],['单组低价',lower,'cheaper']].map(([title,value,cls])=>`<div class="${cls}"><span>${title}</span><strong>${value}</strong></div>`).join('');
    $('jumpTrial').hidden=!trial?.moves.length;
    if(trial?.moves.length){
      $('jumpTrial').textContent=trial.complete?`方案物料 ${yuan(trial.total)} ↓`:'查看部分试算 ↓';
      $('jumpTrial').onclick=()=>$('jointPanel').scrollIntoView({block:'start'});
    }
  }
  function actionTabs(actions){
    const el=$('actionTabs');el.replaceChildren();el.hidden=!actions.length;
    const groups=[['all','全部',actions.length],['short','缺料',actions.filter(a=>a.row.insufficient).length],['lower','低价',actions.filter(a=>a.kind==='料价更低').length],['check','待核对',actions.filter(a=>a.kind==='待核对').length]];
    if(!groups.some(([key,,count])=>key===actionFilter&&count))actionFilter='all';
    for(const [key,label,count] of groups){
      if(!count)continue;
      const btn=document.createElement('button');btn.textContent=label+' '+count;
      btn.setAttribute('aria-pressed',String(key===actionFilter));
      btn.onclick=()=>{actionFilter=key;render()};el.append(btn);
    }
  }
  function paintActions(pairs,n,open){
    supplyRows=[];
    const {rows,unknown}=current, actions=cjPassive.diagnose(current,pairs);
    const unknownRows=rows.filter(r=>r.stockUnknown),seen=rows.length-unknownRows.length;
    const section=$('stockActions');section.replaceChildren();
    const count=kind=>actions.filter(a=>a.kind===kind).length;
    paintOverview(n,seen,count('料价更低'));actionTabs(actions);
    const times=rows.map(r=>r.time).filter(Boolean).sort();
    $('stockNote').textContent=[`${n} 块板 · 已知库存状态 ${seen}/${rows.length} 种`,times.length?'商城快照起于 '+new Date(times[0]).toLocaleString():'',unknown.length?`另有 ${unknown.length} 个位号未计入`:'',library.size?`已查系统库 ${library.size} 种原料`:'',local.size?'含手填覆盖':'','不含 SMT 仓',library.size?'仅比较本次候选':'',current.rows.some(r=>r.source==='公开参考价')?'含公开参考价':''].filter(Boolean).join('　');
    if(!actions.length){
      const lead=document.createElement('p');lead.textContent=!rows.length&&fileOnly?'没有可查的立创编号。请在器件识别区核对品牌与型号。':!rows.length?'没有可查的立创编号。可在下方查看器件识别，连接助手后可联网核对制造商型号。':!seen?(requestQuote?`设置板数后，点击「一键查料与备选」开始。`:'暂未查库。打开已保存的 PCB 并连接寸金助手，或在下方手填库存。'):'已知库存中未发现缺料，当前没有通过初筛的降本建议。';section.append(lead);
    }
    const descriptions=new Map();
    for(const part of board.rows){
      if(!part.sku||part.bom!==true)continue;
      const label=[part.brand,part.model].filter(Boolean).join(' · ');
      if(!label)continue;
      if(!descriptions.has(part.sku))descriptions.set(part.sku,new Set());
      descriptions.get(part.sku).add(label);
    }
    for(const {kind,row,pair:p} of actions){
      const start=section.children.length;
      const labels=descriptions.get(row.code);
      const label=labels?.size===1?[...labels][0]:labels?.size?'同一编号有不同品牌或型号记录，请复核':'';
      const btn=document.createElement('button');btn.className='stockItem '+(row.insufficient?'red':kind==='料价更低'?'green':'gray');
      const exact=searches.get(row.code)?.same.find(q=>{
        const part=cjBudget.priceFor(q.code,row.demand,new Map([[q.code,q]]),new Map());
        return !q.issue&&!part.insufficient&&!part.stockUnknown&&part.step&&part.moq;
      });
      const target=p&&!p.blocks.length?p.dst.row.code:'';
      const tip=exact?'同型号现货 '+exact.code+' · 请核对包装与版本':row.insufficient?(!target?(library.has(row.code)?'本次未找到合适现货':sources.includes(row.code)?(searches.get(row.code)?.issue||'暂未找到合适现货，系统库待查'):fileOnly?'未找到板内替代，请人工选型':'暂无合格替代，请人工选型'):p.status==='可送审'?'有现货候选，请复核':'有候选，需核对规格或库存'):
        kind==='料价更低'?`整批料价低 ${yuan(p.delta)}${p.dst.a['JLCPCB Part Class']==='Extended Part'?' · 扩展料另核换料费':''}`:p.checks.length?p.checks[0]:'原料报价或采购条件未齐';
      btn.innerHTML=`<b>${kind}</b><span>${esc(row.refs.slice(0,6).join('、'))}${row.refs.length>6?' 等':''} · ${esc(row.code)}${label?`<small>${esc(label)}</small>`:''}<small>需买 ${row.buy} 件　库存 ${esc(row.count??'未知')}${row.shortage?'　缺 '+row.shortage+' 件':''}</small></span><span>${esc(tip)}${target?`<small>→ ${esc(target)}　需买 ${p.merged.buy} 件　库存 ${esc(p.merged.count??'未知')}${p.merged.amount==null?'':'　'+yuan(p.merged.amount)}</small>`:''}</span><span class="mapJump" data-locate="${row.code}">◎ 板图定位</span><span>${p?'查看对比':'查看原料'} ›</span>`;
      btn.onclick=e=>{if(e?.target.closest('[data-locate]'))return;if(!p)return focusRows('all',row.code);$('ideaFold').open=true;open(p);$('ideas').scrollIntoView({block:'start'})};section.append(btn);
      if(row.insufficient&&requestQuote&&!local.has(row.code)&&!/^C99000/.test(row.code)){
        const again=document.createElement('button');again.className='findSupply';again.disabled=busy;
        again.textContent=(searches.has(row.code)?'重新查备选':'查缺料备选')+' · '+row.code;
        again.onclick=()=>askSupply(row.code);section.append(again);supplyDetails(row,pairs);
      }
      const bucket=row.insufficient?'short':kind==='料价更低'?'lower':'check';
      for(let i=start;i<section.children.length;i++)section.children[i].hidden=actionFilter!=='all'&&actionFilter!==bucket;
    }
    if(seen&&unknownRows.length&&actionFilter==='all'){
      const btn=document.createElement('button');btn.className='stockItem gray';btn.textContent=`库存未知 · ${unknownRows.slice(0,3).map(r=>r.refs.slice(0,4).join('、')+' '+r.code).join(' / ')}　查看 ${unknownRows.length} 种 ›`;
      btn.onclick=()=>focusRows('unknown');section.append(btn);
    }
  }
  function addLibrary(data,restocking=false){
    const {source,candidates}=data;
    if((!restocking&&!sources.includes(source))||!Array.isArray(candidates)||candidates.length>5)throw Error('请核对系统库查询结果。');
    const codes=cjBudget.group(board).codes;
    for(const {attrs,quote} of candidates){
      if(!quote||!attrs||attrs['Supplier Part']!==quote.code||codes.has(quote.code)||!/^C(?!99000)[1-9]\d{0,11}$/.test(quote.code))throw Error('候选料号不匹配。');
    }
    devices.set(source,candidates.map(item=>item.device).filter(Boolean));
    library.set(source,candidates.map(x=>x.attrs));load(candidates.map(x=>x.quote));
  }
  let sources=[],library=new Map(), observer=null;
  const devices=new Map();
  function attach(target,send,data,eligible=[]){
    if(board!==target||send!==requestQuote||!Array.isArray(data))return false;
    excluded.clear();reviews.clear();expanded=false;searches.clear();matches.clear();sources=eligible;facts=data;render();return true;
  }
  const excluded=new Set();
  function clearJoint(){
    $('jointScales').onclick=null;$('jointPanel').hidden=true;$('saveJoint').disabled=true;$('saveJoint').onclick=null;
    for(const id of ['jointSummary','jointRows','jointChoices','jointScales','jointNote'])$(id).replaceChildren();
  }
  $('jointRate').value=String(fee);
  $('jointReset').onclick=()=>{excluded.clear();render()};
  $('jointFee').onchange=()=>{$('jointRate').disabled=!$('jointFee').checked;render()};
  $('jointRate').oninput=render;
  function paintJoint(n,ranked){
    if(!ranked.pairs.length)return;
    // Don't run four more searches after every network batch on large boards.
    if(busy){
      $('jointPanel').hidden=false;$('jointTable').hidden=true;
      $('jointSummary').textContent='正在查料，查询结束或暂停后自动联合试算。';return;
    }
    $('jointPanel').hidden=false;
    const withFee=$('jointFee').checked,rate=withFee?+$('jointRate').value:0;
    if(withFee&&(!$('jointRate').value||!Number.isFinite(rate)||rate<=0||rate>1e6)){
      $('jointTable').hidden=true;$('jointSummary').textContent='请填写大于 0 且不超过 1000000 的换料费，或取消勾选。';return;
    }
    const ref=$('useReference').checked;
    const price=(code,demand)=>cjBudget.priceFor(code,demand,quotes,local,ref);
    function scenario(size){
      const base=size===n?current:cjBudget.calc(board,size,quotes,local,[],ref);
      const list=size===n?ranked:cjPassive.rank({passives:facts,rows:board.rows},base,price,library);
      return {size,base,trial:cjJoint.plan(base,list,price,{rate,exclude:excluded,parts:board.rows,quotes})};
    }
    const scales=[...new Set([1,5,10,100,n])].sort((a,b)=>a-b).map(scenario);
    const r=scales.find(x=>x.size===n).trial;
    paintOverview(n,current.rows.filter(x=>!x.stockUnknown).length,cjPassive.diagnose(current,ranked.pairs).filter(a=>a.kind==='料价更低').length,r);
    const signed=x=>x>0?'+'+yuan(x):x<0?'−'+yuan(-x):yuan(0);
    const savings=r.saving==null?(current.short?'原板缺料，不计节省':'数据待核对，不计节省'):
      r.moves.length?`整批预计省 ${yuan(r.saving)} · 每板 ${yuan(r.saving/n)}`:'当前范围内没有更省的组合';
    const subtotal=(rows,value)=>rows.some(x=>x.amount!=null)?yuan(value):'待补价';
    $('jointSummary').textContent=`${n} 块 · 试换 ${r.moves.length} 组 · 补齐 ${r.fixed} 种 · 仍缺 ${r.short} 种　${savings}\n`+
      `已计价物料 ${subtotal(current.rows,current.total)} → ${subtotal(r.after,r.total)}　`+
      (r.material==null?'':`物料差额 ${yuan(r.material)}　`)+(rate?`换料费变动 ${signed(r.feeDiff)}`:'未计换料费');
    const byCode=new Map(current.rows.map(x=>[x.code,x]));
    for(const code of new Set([...r.eligible,...excluded])){
      const label=document.createElement('label');
      label.innerHTML=`<input type="checkbox" ${excluded.has(code)?'':'checked'}> ${esc(code)}`;
      label.onchange=e=>{if(e.target.checked)excluded.delete(code);else excluded.add(code);render()};
      $('jointChoices').append(label);
    }
    $('jointReset').disabled=!excluded.size;
    $('jointTable').hidden=!r.targets.size;
    $('jointRows').innerHTML=[...r.targets].map(([code,g])=>{
      const x=g.row,prev=byCode.get(code);
      const sources=g.sources.map(s=>`${esc(s)} · ${esc(byCode.get(s).refs.join('、'))}`).join('<br>');
      return `<tr><td data-label="原料 / 位号">${sources}</td><td data-label="目标料号"><b>${esc(code)}</b><small>${esc(g.model)}${prev?' · 原有 '+prev.demand+' 件':''}</small></td><td data-label="需求 → 采购">${x.demand} → ${x.buy}<small>起订 ${x.moq} · 倍数 ${x.step}</small></td><td data-label="库存 → 余量">${x.count} → ${x.count-x.buy}</td><td data-label="目标小计">${yuan(x.amount)}<small>${esc(x.source)}</small></td></tr>`;
    }).join('');
    $('jointNote').textContent=[!r.eligible.length?'当前没有符合规格、身份和采购条件的组合，可展开候选对比查看原因':'',r.unverified?`${r.unverified} 种价格、库存或购买条件未齐`:'',current.unknown.length?`${current.unknown.length} 个位号未计入`:'',r.conflicts.length?`待核对 ${r.conflicts.slice(0,6).join('、')}`:'',rate&&r.missingClass?'库别不明的组合已跳过':'',r.reference?'含公开参考价，未核实成交价':'',local.size?'含手填覆盖':'',scales.some(x=>x.trial.limited)?'候选截断或使用近似搜索，不保证最优':'仅比较已列候选','不含裸板、贴装和运费。下单前复核电路和库存。'].filter(Boolean).join(' · ');
    $('jointScales').innerHTML=scales.map(({size,base,trial:t})=>`<tr><td><button data-size="${size}" aria-pressed="${size===n}">${size} 块</button></td><td>${subtotal(base.rows,base.total)}</td><td>${subtotal(t.after,t.total)}</td><td>${t.fixed} / ${t.short}</td><td>${rate?signed(t.feeDiff):'不计'}</td><td>${t.saving==null?'不可比':yuan(t.saving)}</td></tr>`).join('');
    $('jointScales').onclick=e=>{const size=e.target.dataset.size;if(size){$('batchSize').value=size;render()}};
    $('saveJoint').disabled=busy||!r.moves.length;
    $('saveJoint').onclick=()=>{if(!busy&&r.moves.length)download(pcbScan.encodeCsv(cjJoint.report(n,current,r,scales,local.size)),`CunJin-joint-${n}.csv`)};
  }
  function paintIdeas(n){
    const {pairs,truncated,covered}=cjPassive.rank({passives:facts,rows:board.rows},current,
      (code,demand)=>cjBudget.priceFor(code,demand,quotes,local,$('useReference').checked),library);
    $('ideas').hidden=false;$('ideaBox').hidden=$('saveIdeas').hidden=!pairs.length;
    $('ideaStats').textContent=!facts.length?'缺少已保存的阻容规格。请拖入 .epcb2 或连接新版助手。':
      `已识别 ${covered} 种阻容 · ${truncated?'只展示前 ':''}${pairs.length} 组对比 · ${pairs.filter(p=>p.status==='可送审').length} 组可送审`;
    $('ideaList').replaceChildren();$('ideaDetail').replaceChildren();
    paintActions(pairs,n,open);
    paintJoint(n,{pairs,truncated});
    if(!pairs.length)return;
    const key=p=>p.src.row.code+'>'+p.dst.row.code;
    const badge=p=>`<span class="ideaBadge ${p.blocks.length?'ideaFail':p.checks.length?'ideaWait':'ideaReview'}">${p.status}</span>`;
    const refs=r=>esc(r.refs.slice(0,8).join('、'))+(r.refs.length>8?` 等 ${r.refs.length} 件`:'');
    function open(p){
      selectedPair=key(p);
      for(const btn of $('ideaList').children){const active=btn.dataset.pair===selectedPair;btn.classList.toggle('active',active);btn.setAttribute('aria-pressed',String(active))}
      const {src,dst,merged,delta,blocks,checks,details}=p,x=src.row,y=dst.row;
      const why=[...blocks,...checks];
      const money=blocks.length?'已排除，不计节省':checks.length?'条件待核实，暂不计节省':delta==null?'原料缺货或数据未齐，不计节省':
        `${[x,y,merged].some(r=>r.source==='公开参考价')?'参考价试算':'按报价试算'} · 整批物料${delta>=0?'少付':'多付'} ${yuan(Math.abs(delta))}`;
      const evidence=src.networks.map(item=>esc(item.ref)+'　'+esc(item.nets.join(' ↔ ')||'未读到网络'));
      $('ideaDetail').innerHTML=`<div class="row">${badge(p)}<b>${esc(x.code)} → ${esc(y.code)}</b><span class="grow"></span><button id="inspectSource">查看原料</button>${dst.external?(merged.url&&/^https:\/\/item\.szlcsc\.com\/[0-9]+\.html$/.test(merged.url)?`<a href="${esc(merged.url)}" target="_blank" rel="noreferrer">商城商品页 ↗</a>`:''):'<button id="inspectTarget">查看候选</button>'}</div>
        <small>${dst.external?'官方系统库':'同板'} · ${dst.a['JLCPCB Part Class']==='Basic Part'?'基础库':'扩展库'} · ${merged.time?esc(new Date(merged.time).toLocaleString()):'未取得商城快照'}　${esc(x.model)} → ${esc(y.model)}</small>
        <p><b>${refs(x)}</b>　${why.length?esc(why.join(' · ')):'已比较的字段满足初筛。仍需按位号复核电路用途、工作条件和封装。'}</p>
        <div class="ideaFacts">${details.map(r=>`<div class="${r.state}"><small>${r.name}${r.state==='bad'?' · 不满足':r.state==='missing'?' · 待核实':''}</small>${esc(r.x)}${r.x!==r.y?' → '+esc(r.y):''}</div>`).join('')}</div>
        ${p.divider?`<p><b>${esc(p.divider.split('。')[0])}</b><br><small>${esc(p.divider.split('。')[1])}。</small></p>`:''}
        <div class="ideaMoney"><b>${money}</b><br>候选需求 ${y.demand} → ${merged.demand} 件　采购 ${y.buy} → ${merged.buy} 件　库存 ${esc(merged.state)}<br>原料 ${yuan(x.amount)} ＋ 候选原金额 ${yuan(y.amount)} → 合并后 ${yuan(merged.amount)}${merged.source?' · '+esc(merged.source):''}</div>
        <details ${src.sensitive?'open':''}><summary>查看原料焊盘网络 · ${evidence.length} 个位号</summary><div>${evidence.join('<br>')}</div></details>`;
      $('inspectSource').onclick=()=>focusRows('all',x.code);if($('inspectTarget'))$('inspectTarget').onclick=()=>focusRows('all',y.code);
    }
    for(const p of pairs){
      const btn=document.createElement('button');btn.dataset.pair=key(p);
      btn.innerHTML=`${badge(p)}${refs(p.src.row)}<small>${esc(p.src.row.code)} → ${esc(p.dst.row.code)}</small>`;
      btn.onclick=()=>open(p);$('ideaList').append(btn);
    }
    open(pairs.find(p=>key(p)===selectedPair)||pairs[0]);
    $('saveIdeas').onclick=()=>download(pcbScan.encodeCsv(cjPassive.report(pairs,n)),'CunJin-candidates.csv');
  }

  function reset(p,compare){
    excluded.clear();clearJoint();
    if(active)active.stop=true;
    actionFilter='all';pending=null;filter='all';$('retryShop').hidden=$('stopShop').hidden=$('shopProgress').hidden=true;
    $('priceSort').value='cost';$('moneyDetails').open=false;
    $('linkStatus').textContent=$('linkUrl').value='';$('linkCheck').hidden=true;
    sources=[];library.clear();$('ideaFold').open=$('costFold').open=false;
    facts=p?.passives||[];selectedPair='';$('ideas').hidden=true;
    fileOnly=false;issueFilter='all';
    board=p;reviews.clear();expanded=false;searches.clear();matches.clear();$('identityPanel').open=true;quotes.clear();local.clear();current=null;requestQuote=null;
    $('askShop').hidden=$('fullScan').hidden=$('catalogQuote').hidden=$('refreshQuote').hidden=true;
    if(!p)return;
    $('batchFees').innerHTML=fees.map((v,i)=>`<label>${v}（整批 ¥） <input id="batchFee${i}" type="number" min="0" step="0.01" style="width:96px" placeholder="待填"></label>`).join('');
    $('versionLabel').textContent=compare?' · B 版':'';
    $('ownQuotes').value=$('findPrice').value=$('manualStatus').textContent='';note('');
    $('marketNote').textContent='本地估算 · 可粘贴单价和库存。用寸金本机助手可查商城公开库存和参考价。';
    render();
  }
  function render(){
    $('spend').hidden=true;reviewCsv=[];clearJoint();$('overview').hidden=$('actionTabs').hidden=true;
    if(!board)return;
    $('ideas').hidden=true;for(const id of ['stockActions','stockStats','stockNote'])$(id).replaceChildren();
    const n=+$('batchSize').value,fees=feesNow();current=null;
    $('saveQuote').disabled=true;$('costFocus').hidden=true;$('priceRows').replaceChildren();$('budgetStats').replaceChildren();$('priceFilters').replaceChildren();$('priceCount').textContent='';
    if(fees.some(v=>v!=null&&(!Number.isFinite(v)||v<0)))return $('budgetNote').textContent='请核对费用，不能为负数。';
    try{current=cjBudget.calc(board,n,quotes,local,fees,$('useReference').checked)}catch(e){if(observer)observer();$('costFold').open=true;$('budgetNote').textContent=e.message;return}
    if(observer){observer();return}
    paintIdentities();
    const {rows,priced,unknown,short,full,total,grand}=current;
    const fitCount=board.rows.filter(p=>p.fitNote).length;
    const estimated=rows.filter(r=>r.source==='公开参考价').length;
    const label=estimated?'参考':'预算';
    const stats=[['已计价料号',`${priced} / ${rows.length}`],[full?(estimated?'整批元件参考费':'整批元件费'):'已计价小计',priced?yuan(total):'待询价'],['整批'+label,yuan(grand)],[grand==null&&full?'单板元件均摊':'单板'+label,yuan(grand!=null?grand/n:full?total/n:null)]];
    $('budgetStats').innerHTML=stats.map(([k,v])=>`<div><span>${k}</span><b style="font-size:21px">${v}</b></div>`).join('');
    $('budgetNote').textContent=[fitCount?`${fitCount} 个位号疑似不贴，数量仍按 BOM 计算。请先核对装配表。`:'',estimated?`${estimated} 种按公开参考价估算，未核实小批量价`:'',unknown.length?`${unknown.length} 个位号缺料号或 BOM 状态，未计入（${unknown.slice(0,8).join('、')}）`:'',!full?`${rows.length-priced} 种待补价`:'',short?`${short} 种缺货或数量不足，预算仍含已计价的缺货项`:'',fees.includes(null)?'请填齐整批费用，免收项填 0。贴装报价如已含换料，请勿重复计算。':'','仅供估算，库存与结算价请在下单前核对。'].filter(Boolean).join('　');
    const top=rows.reduce((best,r)=>r.amount>(best?.amount??0)?r:best,null);
    if(top){
      const share=(100*top.amount/total).toFixed(1);
      $('costFocus').hidden=false;
      $('costFocus').innerHTML=`<div class="row"><b>最大成本项</b><button id="jumpCost">${esc(top.code)} · ${esc(top.refs.slice(0,5).join('、'))} ↘</button><b>${yuan(top.amount)}</b><span>占已计价物料 ${share}%</span>${top.insufficient?`<strong style="color:#ad3928">库存不足 · 需采购 ${top.buy} 件${top.shortage!=null?'，缺 '+top.shortage+' 件':''}</strong>`:''}</div><div class="bar"><i style="width:${share}%"></i></div>`;
      $('jumpCost').onclick=()=>focusRows('all',top.code);
    }
    for(const [key,label] of Object.entries(filterLabels)){
      const count=rows.filter(cjBudget.filters[key]).length;
      const btn=document.createElement('button');btn.textContent=`${label} ${count}`;
      btn.dataset.filter=key;btn.setAttribute('aria-pressed',String(key===filter));
      btn.className=key===filter?'active':key==='short'&&count?'warn':'';
      btn.onclick=()=>focusRows(key);$('priceFilters').append(btn);
    }
    const missingLinks=rows.filter(r=>!r.url||r.stockUnknown);
    const selected=$('linkSku').value;
    $('linkCheck').hidden=!requestQuote||!missingLinks.length;
    $('linkSku').innerHTML=missingLinks.map(r=>`<option value="${esc(r.code)}">${esc(r.code)}</option>`).join('');
    if(missingLinks.some(r=>r.code===selected))$('linkSku').value=selected;
    paintRows();paintIdeas(n);paintSpend();$('saveQuote').disabled=false;
  }
  function focusRows(key,term=''){
    filter=key;$('findPrice').value=term;$('moneyDetails').open=true;render();
    $('costFold').open=true;$('findPrice').scrollIntoView({block:'center'});
  }
  function paintRows(){
    if(!current)return;
    const rows=cjBudget.select(current.rows,filter,$('findPrice').value,$('priceSort').value);
    $('priceScroll').scrollTop=0;
    $('priceCount').textContent=`显示 ${rows.length} / ${current.rows.length} 种 · 导出含全部`;
    $('priceRows').innerHTML=rows.map(r=>`<tr class="${r.insufficient?'short':''}"><td>${r.url&&/^https:\/\/item\.szlcsc\.com\/[0-9]+\.html$/.test(r.url)?`<a href="${esc(r.url)}" target="_blank" rel="noreferrer">${esc(r.code)}</a>`:`<a href="https://so.szlcsc.com/global.html?k=${encodeURIComponent(r.code)}" target="_blank" rel="noreferrer">${esc(r.code)} · 搜商城 ↗</a>`}<small>${esc(r.model)}</small><small>${esc(r.refs.join('、'))}</small></td><td>${r.demand} → ${r.buy}</td><td>${esc(r.moq??'—')} / ${esc(r.step??'—')}</td><td style="color:${r.insufficient?'#be3d2e':'#415975'}">${esc(r.state)}${r.shortage!=null?`<br>缺 ${r.shortage} 件`:r.stockUnknown?' · 数量未知':''}</td><td>${r.price?`${esc(r.price)} · ${r.source}`:esc(r.hint)}</td><td>${r.amount==null?'—':yuan(r.amount)}</td><td>${r.time?esc(new Date(r.time).toLocaleString()):'—'}</td></tr>`).join('');
    if(!rows.length)$('priceRows').innerHTML='<tr><td colspan="7">没有符合当前条件的料号</td></tr>';
  }
  $('verifyLink').onclick=async()=>{
    if(busy||!requestQuote||!current)return;
    const code=$('linkSku').value,send=requestQuote,target=board;
    const match=$('linkUrl').value.trim().match(/^https:\/\/item\.szlcsc\.com\/([1-9]\d{0,11})\.html(?:[?#].*)?$/);
    if(!match)return $('linkStatus').textContent='请粘贴立创商城商品详情链接。';
    busy=true;$('verifyLink').disabled=true;$('linkStatus').textContent='正在核对 '+code;
    try{
      const reply=await send('catalog',{confirmed:true,codes:[code],productId:match[1]});
      if(board!==target||send!==requestQuote)return;
      const item=reply.items?.[0];
      if(item?.code!==code||item.url!=='https://item.szlcsc.com/'+match[1]+'.html'||item.issue)throw Error(item?.issue||'商品与料号不一致。');
      local.delete(code);load([item]);$('linkUrl').value='';
      $('linkStatus').textContent=code+' 已核对。';note(code+' 已按商城商品页更新，本次连接内记住链接。');
    }catch(e){if(board===target&&send===requestQuote)$('linkStatus').textContent=e.message}
    finally{busy=false;$('verifyLink').disabled=false;if(board===target&&send===requestQuote)render()}
  };
  $('clearPrices').onclick=()=>focusRows('all');
  $('findPrice').oninput=$('priceSort').onchange=paintRows;
  $('useReference').onchange=$('batchFees').oninput=$('batchSize').oninput=render;
  $('reprice').onclick=()=>{
    try{local=cjBudget.manual($('ownQuotes').value,cjBudget.group(board).codes);$('manualStatus').textContent=`已采用 ${local.size} 种本地数据`;render()}
    catch(e){$('manualStatus').textContent=e.message+'，保留上次数据'}
  };
  $('saveQuote').onclick=()=>{
    if(!current)return;
    const q=current;
    const report=[['板数',+$('batchSize').value],['已计价料号',q.priced,q.rows.length],['参考价项数',q.rows.filter(r=>r.source==='公开参考价').length],['已计价小计',q.priced?q.total.toFixed(6):'待补齐'],...fees.map((s,i)=>[s,feesNow()[i]??'未填']),['整批估算',q.grand?.toFixed(6)??'待补齐'],['单板估算',q.grand==null?'待补齐':(q.grand/+$('batchSize').value).toFixed(6)],['库存不足',q.short],['未计入位号',q.unknown.join('、')],['立创编号','位号','需求','采购','起订','倍数','库存','单价','小计','来源','查询时间','公开参考单价','库存件数','商品链接','型号','缺口件数','库存数未知','缺价说明'],...q.rows.map(r=>[r.code,r.refs.join('、'),r.demand,r.buy,r.moq,r.step,r.state,r.price,r.amount,r.source,r.time,r.reference,r.count,r.url,r.model,r.shortage,r.stockUnknown?'是':'否',r.hint])];
    report.push([],['待核对位号','类别','类别依据','品牌','品牌依据','型号','工程名称','标称值','封装','立创编号','原因','型号核验'],...identityRows());
    if(reviewCsv.length)report.push([],['原料号','位号','参数对比','复核说明','候选','品牌','型号','封装','采购','库存','物料金额','价格依据','时间','原料 → 候选','用途'],...reviewCsv);
    if(supplyRows.length)report.push([],['缺料编号','位号','核对结论','排除原因','候选编号','候选身份','采购件数','库存件数','整组改用金额','价格依据','查询时间','商品页'],...supplyRows);
    download('\uFEFF'+report.map(row=>row.map(v=>'"'+String(v??'').replace(/^[\s]*[=+@-]/,"'$&").replaceAll('"','""')+'"').join(',')).join('\r\n'),'CunJin-budget.csv');
  };
  function connect(send,ready,eligible=[],inventoryOnly=false,allowedRefs=[]){
    modelRefs=new Set(allowedRefs);$('fullScan').hidden=false;
    fileOnly=inventoryOnly;excluded.clear();reviews.clear();expanded=false;searches.clear();matches.clear();
    $('catalogQuote').textContent=fileOnly?'仅查库存与价格':'检查阻容与库存';
    sources=eligible;library.clear();quotes.clear();
    pending=null;$('retryShop').hidden=$('askShop').hidden=true;note('');
    requestQuote=send;$('refreshQuote').hidden=!ready;$('catalogQuote').hidden=false;render();
    $('marketNote').textContent=fileOnly?'查备选与型号需打开一个本地 EDA 工程。仅查价无需打开。':'自动查库存、找缺料备选并比较阻容价格。结果仅供复核。';
  }
  function load(items,kind='catalog'){
    for(const item of items){
      if(searches.has(item.code)){searches.delete(item.code);library.delete(item.code)}
      const prev=quotes.get(item.code)||{};
      if(item.issue){quotes.set(item.code,{...item,tiers:[]});continue}
      const merged=kind==='catalog'?{...item,tiers:prev.tiers||[]}:{...prev,...item,issue:''};
      if(kind==='quote'&&prev.count!=null){
        if(item.stock==='无货')merged.count=0;
        else if(item.stock==='有货'&&prev.count===0)delete merged.count;
        merged.time=prev.time;
      }
      quotes.set(item.code,merged);
    }
    render();
  }
  function promptShop(kind,codes=[...cjBudget.group(board).codes.keys()],auto=false){
    if(!requestQuote||busy||!current)return;
    if(auto&&codes!==pending?.codes&&!codes.length&&!board.rows.some(p=>p.bom===true&&!p.conflict&&p.model&&(!fileOnly||modelRefs.has(p.ref))))return note('没有可查询的立创编号或制造商型号。');
    if(!codes.length&&(!sources.length||fileOnly)&&!auto&&(fileOnly||kind!=='catalog'||!board.rows.some(p=>p.bom===true&&/^[a-zA-Z0-9][a-zA-Z0-9._+()/ -]{2,79}$/.test(p.model||''))))return note('没有可查询的立创编号或制造商型号。');
    const catalog=kind==='catalog',target=board,send=requestQuote;
    $('shopPrompt').textContent=(catalog?`访问立创商城公开商品页，最多 ${codes.length} 种，发送数字商品编号。缺链接时向嘉立创系统库及立创公开目录（www.lcsc.com）发送立创编号，库存与参考价仅取国内商城。未匹配商品时向嘉立创系统库发送制造商型号以核对品牌。${sources.length?`另按 ${sources.length} 种阻容规格查嘉立创系统库，每种最多核对 5 个板外候选及商城库存。`:``}`:`向立创商城发送 ${codes.length} 个立创编号，可能占用账号额度。`)+'不上传工程、位号或用量。'+(catalog&&local.size?'完整检查会暂停手填覆盖，保留输入内容。':'');
    if(fileOnly)$('shopPrompt').textContent=`只查本板 ${codes.length} 种料号。向立创商城发送商品编号，缺链接时向立创公开目录发送 C 编号。不上传板页、位号或数量。完整检查会清空上次结果与手填覆盖。`;
    if(auto)$('shopPrompt').textContent=`按当前板数查库存、缺料备选和阻容价格，每组最多 5 个候选。另查已计价电感、磁珠或二极管中金额最高一组的参数，仅供人工核对。立创商城及立创公开目录只接收商品编号或料号。嘉立创系统库接收料号、阻容规格或制造商型号，需保持本地工程打开。不上传板页、位号或用量。${codes===pending?.codes?'继续未完成的项目。':'完整查询会重置旧结果和手填覆盖。'}`;
    if(observer&&$('options').open)$('options').close();
    $('askShop').hidden=false;$('askShop').scrollIntoView({block:'nearest'});
    $('shopYes').onclick=async()=>{
      if(busy||!current||board!==target||send!==requestQuote)return;
      if(catalog&&codes.length===cjBudget.group(board).codes.size&&codes!==pending?.codes){
        actionFilter='all';excluded.clear();reviews.clear();expanded=false;searches.clear();matches.clear();library.clear();quotes.clear();local.clear();$('manualStatus').textContent='';render();
      }
      const run={stop:false};active=run;busy=true;pending=null;
      $('askShop').hidden=$('retryShop').hidden=true;
      const buttons=[$('fullScan'),$('batchSize'),$('catalogQuote'),$('refreshQuote'),$('verifyLink'),$('reprice'),$('planNow'),$('pairShop')].filter(b=>b&&!b.disabled);
      for(const b of buttons)b.disabled=true;
      const progress=$('shopProgress'),stop=$('stopShop');
      progress.max=Math.max(1,codes.length);progress.value=0;progress.hidden=false;
      stop.hidden=codes.length<=5&&!auto&&!(catalog&&!fileOnly&&sources.length);stop.disabled=false;
      stop.onclick=()=>{run.stop=true;stop.disabled=true;note('本批完成后暂停，已查结果保留。')};
      let done=0;const retry=[];
      const valid=()=>board===target&&send===requestQuote;
      try{
        while(done<codes.length&&!run.stop){
          const batch=codes.slice(done,done+5);
          stop.hidden=done+5>=codes.length&&!auto&&!(catalog&&!fileOnly&&sources.length);
          note(`正在查价 ${done} / ${codes.length}`);
          const {items}=await send(kind,{codes:batch,confirmed:true});
          if(!valid())return;
          if(!Array.isArray(items)||items.length!==batch.length||new Set(items.map(x=>x.code)).size!==batch.length||items.some(x=>!batch.includes(x.code)))throw Error('返回的料号不完整，请重试。');
          load(items,kind);done+=items.length;progress.value=done;
          for(const item of items)if(item.retryable)retry.push(item.code);
        }
        if(auto&&valid()&&!run.stop&&current){
          const queue=supplyQueue();
          progress.max=progress.value+queue.length||1;
          for(const [i,r] of queue.entries()){
            if(!valid()||run.stop)break;
            stop.hidden=false;note(`${r.insufficient?'查缺料备选':'查阻容比价'} ${i+1} / ${queue.length} · ${r.code}`);
            const reply=await send('catalog',{restock:r.code,confirmed:true});
            if(!valid())return;
            acceptSupply(r.code,reply);progress.value++;
          }
        }
        if(catalog&&valid()&&!run.stop&&current){
          const parts=identifyQueue(auto);progress.max=Math.max(1,progress.value+parts.length+(fileOnly?0:sources.length));
          for(const [i,p] of parts.entries()){
            if(run.stop||!valid())break;
            stop.hidden=false;note(`正在核对型号 ${i+1} / ${parts.length} · ${p.model}`);
            const data=await send('catalog',{identify:p.ref,confirmed:true});
            if(!valid())return;
            if(data.model!==p.model)throw Error('返回的型号不一致，请重新连接助手。');
            matches.set(modelKey(p),data);progress.value++;paintIdentities();
          }
        }
        if(catalog&&!fileOnly&&valid()&&!run.stop&&current&&sources.length){
          const queue=current.rows.filter(r=>sources.includes(r.code)&&!library.has(r.code)&&!searches.has(r.code))
            .sort((a,b)=>Number(b.insufficient)-Number(a.insufficient)||(b.amount||0)-(a.amount||0));
          progress.max=progress.value+queue.length;stop.hidden=false;
          for(const [i,row] of queue.entries()){
            if(run.stop||!valid())break;
            note(`正在查嘉立创系统库 ${i+1} / ${queue.length} · ${row.code}`);
            const data=await send('catalog',{source:row.code,confirmed:true});
            if(!valid())return;
            if(data.source!==row.code)throw Error('系统库返回的原料号不一致。');
            addLibrary(data);progress.value++;
          }
        }
        if(auto&&valid()&&!run.stop&&current){
          const top=leadPart();
          if(top&&!reviews.has(top.code)){
            stop.hidden=false;progress.max=progress.value+1;note('正在核对成本大户参数 · '+top.code);
            await fetchReview(top.code,send,valid);if(!valid())return;progress.value++;
          }
        }
        const available=[...cjBudget.group(board).codes.keys()].filter(code=>quotes.get(code)?.count!=null).length;

        note(`${run.stop||done<codes.length?'已暂停':'查询结束'} · 本次已处理 ${done} / ${codes.length} 种，当前取得库存件数 ${available} 种。${auto?'已复查 '+searches.size+' 组。'+(matches.size?'核对 '+matches.size+' 个型号。':''):''}库存为查询时快照。`);
      }catch(e){if(valid())note(`已处理 ${done} 种，查询中止。${e.message}`)}
      finally{
        active=null;busy=false;for(const b of buttons)b.disabled=false;
        if(valid())render();
        progress.hidden=stop.hidden=true;
        const remaining=new Set(auto&&valid()?supplyQueue().map(r=>r.code):[]);
        if(catalog&&!fileOnly)for(const code of sources)if(!library.has(code)&&!searches.has(code))remaining.add(code);
        const top=auto&&valid()&&current&&leadPart();
        if(top&&!reviews.has(top.code))remaining.add(top.code);
        const left=remaining.size;
        const unverified=catalog&&valid()?identifyQueue(auto).length:0;
        if(valid()&&(retry.length||done<codes.length||left||unverified)){
          pending={kind,auto,codes:retry.concat(codes.slice(done))};
          $('retryShop').textContent=`继续查询（原料 ${pending.codes.length} · 识别 ${unverified} · 选型 ${left}）`;$('retryShop').hidden=false;
        }
      }
    };
  }
  $('retryShop').onclick=()=>{if(pending)promptShop(pending.kind,pending.codes,pending.auto)};
  $('shopNo').onclick=()=>{$('askShop').hidden=true};
  $('fullScan').onclick=()=>promptShop('catalog',undefined,true);
  $('catalogQuote').onclick=()=>promptShop('catalog');
  $('refreshQuote').onclick=()=>promptShop('quote');
  function snapshot(){
    const bySku=new Map();
    for(const key of library.keys())for(const row of devices.get(key)||[])bySku.set(row.otherProperty['Supplier Part'],row);
    return {quotes,local,library,reviews,busy,candidates:[...bySku.values()]};
  }
  return {reset,connect,load,attach,snapshot,observe:fn=>{observer=fn},
    comparePart:code=>fetchReview(code,requestQuote,()=>true)};
})();
