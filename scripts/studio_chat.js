// UI helpers shared with the offline Node contract tests.
const cjChat = (()=>{
  function estimate(task){
    const cost=task.estimated_cost_cny;
    return [task.model, (task.elapsed_ms/1000).toFixed(1)+' 秒', (task.total_tokens??'未知')+' Token',
      cost==null?'费用未知':`参考 ¥${cost}`].join(' · ');
  }
  function reason(code){
    if(code==='PINOUT_INCOMPATIBLE')return '引脚定义或方向不一致，不能直替';
    if(code==='PACKAGE_INCOMPATIBLE')return '封装、体宽或脚距不匹配';
    if(code==='PAD_CONTACT_UNVERIFIED')return '焊盘重叠或焊线接触余量未通过';
    if(code==='IC_CATEGORY_MISMATCH')return '功能类别不一致或资料不足';
    if(code==='FIXED_VOUT_MISMATCH')return '固定输出电压不符或缺失';
    if(code==='OUTPUT_CURRENT_UNVERIFIED')return '输出电流不足或无法确认';
    if(code==='SUPPLY_BOUND_MISSING')return '请补充电压上界或核实网络连接';
    if(!/^[A-Z][A-Z0-9_]+$/.test(code))return code;
    if(/DIVIDER|FEEDBACK/.test(code))return '反馈网络未通过核验';
    if(/VOLT|DERATING|RAIL|SUPPLY|PIN_ABS/.test(code))return '供电或耐压条件不满足';
    if(/POWER|STRESS/.test(code))return '需核对功耗和电气应力';
    if(/DIELECTRIC/.test(code))return '电容介质或温区不满足';
    if(/PRECI|TOLERANCE/.test(code))return '精度不足，保留原件';
    if(/TARGET|LIBRARY|CANDIDATE/.test(code))return '未找到符合要求的库料';
    if(/POLAR|TANTAL/.test(code))return '有极性器件，保留原件';
    return '需人工复核，保留原件';
  }
  function limits(rows){
    const result={};
    for(const {net,value} of rows){
      if(value==='')continue;
      if(!(Math.abs(+value)>0&&Math.abs(+value)<1000))throw Error('请检查 '+net+' 的电压上界。');
      result[net]=+value;
    }
    return result;
  }
  function report(summary,escape){
    const {defaults:d,groups,protected:kept,missing,unverified}=summary;
    const names=refs=>escape(refs.join('、')||'无');
    const rows=groups.map(g=>{
      const changes=[...new Set(Object.values(g.changes).filter(Boolean))];
      return `<div><span class="rec ${g.label.startsWith('条件可换')?'conditional':''}">${escape(g.label)}</span><b>${names(g.refs)}</b>
        <div class="advice">${escape(changes.join('；'))}${changes.length?'。':''}${escape(g.reason)}</div></div>`;
    }).join('');
    return `<section class="planSection"><b>默认已选 · 审批后可写入</b>
      ${d.skus.length} 种扩展料号，共 ${d.components} 颗器件 · <strong>${d.fee_cny<0?'预计增加换料费':'预计省换料费'} ¥${Math.abs(d.fee_cny)}</strong><br>${names(d.refs)}
      <br><small>按嘉立创 SMT 整板净变化估算，手焊不计换料费。</small></section>
      ${rows?`<section class="planSection"><b>需你拍板 · 尚未选入</b>${rows}<small>增量按默认方案估算，同组只计一次，仍须逐颗确认。</small></section>`:''}
      ${kept.length||missing.length||unverified.length?`<section class="planSection"><b>护栏暂缓项</b>${kept.length?`受保护原件 · ${names(kept)}`:''}
        ${missing.length?`<p>供电上界未确认或连接证据不足 · ${names(missing)}<br>请核对电压上界和网络连接后重新规划。</p>`:''}
        ${unverified.length?`<p>位号或连接待核实 · ${names(unverified)}</p>`:''}</section>`:''}`;
  }

  function chipTarget(chip,option,custom){
    const sku=custom.trim().toUpperCase()||option;
    if(!/^C[1-9][0-9]{1,11}$/.test(sku)||sku===chip.sku)throw Error('请填写与原件不同的有效立创 C 编号。');
    if(chip.category==='buck'&&!chip.options.some(o=>o.sku===sku))throw Error('请选用已知反馈拓扑的候选。');
    return {swap:chip.ref+':'+sku,linked:chip.linked};
  }
  return {estimate,reason,limits,report,chipTarget};
})();
if(typeof module!=='undefined')module.exports=cjChat;

function conversation({bound,demo=false,board,send,view,busy,onPlan,load,canStart,proof,select}){
  const stream=$('messages'),field=$('question');
  let ref='',working=false,current='',lastRails={},activeCard,chipRefs=new Set(),protectedRefs=new Set();
  const roundJson=obj=>JSON.stringify(obj,(k,v)=>typeof v==='number'&&!Number.isInteger(v)?+v.toFixed(3):v);
  const down=()=>stream.scrollTop=stream.scrollHeight;
  function bubble(html,cls=''){
    const node=document.createElement('div');node.className='bubble '+cls;
    node.innerHTML=html;stream.append(node);down();return node;
  }
  const details=(title,raw)=>`<details><summary>${esc(title)}</summary><code>${esc(raw)}</code></details>`;
  const fail=e=>bubble(`<h3>暂时未完成</h3>${esc(e.message||e.error)}${e.detail?details('技术详情',e.detail):''}`,'error');
  const get=async route=>{
    const res=await fetch('agent/'+route,{headers:{'X-Cunjin':'1'}});
    if(!res.ok)throw Error('无法读取任务，请重新连接工作台。');
    return res.json();
  };
  function context(r){
    ref=r;$('context').hidden=!ref;$('pill').textContent='@'+ref+' ×';
    if($('whyRef'))$('whyRef').hidden=!!(bound&&r&&!protectedRefs.has(r));
    if($('swapRef'))$('swapRef').hidden=!(bound&&!demo&&chipRefs.has(r));
    if(r)field.focus({preventScroll:true});
  }
  function retire(){
    activeCard?.querySelectorAll('button,input,select').forEach(b=>b.disabled=true);
    activeCard=null;
  }
  function railCard(req,rows){
    const prefilled=rows.filter(r=>r.nominal_hint_v!=null).length;
    const unknownCount=rows.length-prefilled;
    const hintText=`共 ${rows.length} 条网络（已按网名标称值 +5% 预填 ${prefilled} 条${unknownCount?`，另有 ${unknownCount} 条标橙待核对`:''}）。可直接修改，不确定的留空则保守保护。`;
    const isSignal=n=>/(^|[_+\-])(FB|ADC_IN|VREF|SENSE)/i.test(n);
    const card=activeCard=bubble(`<h3>请确认电源轨与关键节点电压上界</h3><p>${hintText}</p>
      <div class="railActions"><button data-fill>恢复 +5% 参考值</button><button data-clear>清空全部</button></div><div class="railGrid">${rows.map((r,i)=>{
        const initVal=lastRails[r.net]??(r.suggested_v??'');
        const sig=isSignal(r.net);
        const tag=r.nominal_hint_v==null?`<small class="warn">${sig?'关键节点 · ':''}待核对</small>`:`<small>${r.nominal_hint_v} V${sig?' · 关键节点':' → 预填'}</small>`;
        return `<label>${esc(r.net)} ${tag}<input type="number" step="any" data-rail="${i}" placeholder="未知（留空保守保护）" value="${initVal}"></label>`;
      }).join('')}</div>
      <small data-validation></small><div class="bubbleActions"><button data-continue class="cta">确认并继续</button><button data-abort>取消</button></div>`,'rails');
    const inputs=[...card.querySelectorAll('input')];
    card.querySelector('[data-fill]').onclick=()=>inputs.forEach((el,i)=>{if(rows[i].suggested_v!=null)el.value=rows[i].suggested_v});
    card.querySelector('[data-clear]').onclick=()=>inputs.forEach(el=>{el.value=''});
    card.querySelector('[data-abort]').onclick=retire;
    card.querySelector('[data-continue]').onclick=()=>{
      try{
        if(inputs.some(el=>!el.reportValidity()))return;
        const rails=cjChat.limits(inputs.map((el,i)=>({net:rows[i].net,value:el.value})));
        lastRails=rails;retire();dispatch({...req,rails,confirmed_rails:true});
      }catch(e){card.querySelector('[data-validation]').textContent=e.message}
    };
  }
  function chipCard(req,chips){
    const single=chips.length===1;
    const chipLabel=c=>c.ref+' · '+c.label+' · '+c.model;
    const card=activeCard=bubble(`<h3>评估芯片国产平替</h3>
      <label>板上芯片${single?`<div class="lockedChip">${esc(chipLabel(chips[0]))}</div>`:''}<select data-source${single?' hidden':''}>${chips.map(c=>`<option>${esc(chipLabel(c))}</option>`).join('')}</select></label>
      <label>官方库候选<select data-target></select></label>
      <label>或输入任意嘉立创 C 编号实时核验<input data-custom maxlength="13" placeholder="自填料号优先" autocomplete="off"></label>
      <label class="check"><input type="checkbox" data-basic checked> 同时把全板扩展阻容转为基础库（合并省更多换料费）</label>
      <p data-note></p><small data-validation role="alert"></small>
      <div class="bubbleActions"><button class="cta" data-verify>继续核验</button></div>`,'chipPicker');
    const source=card.querySelector('[data-source]'),target=card.querySelector('[data-target]'),custom=card.querySelector('[data-custom]');
    const currentChip=()=>chips[Math.max(0,source.selectedIndex)],warning=card.querySelector('[data-validation]');
    source.onchange=()=>{
      const c=currentChip(),buck=c.category==='buck';
      custom.value='';warning.textContent='';custom.parentElement.hidden=buck;
      target.innerHTML=c.options.map(t=>`<option value="${esc(t.sku)}">${esc(t.model+' · '+t.sku)}</option>`).join('')||'<option value="">未收录可靠候选，请自填料号</option>';
      target.disabled=!c.options.length;
      card.querySelector('[data-note]').textContent=buck?'降压电源需校验已知 Vref 与反馈分压拓扑，暂仅支持已建档候选。将同步核验反馈电阻 '+c.linked.join('、')+' 与引脚耐压。':
        '候选仅供查库。将核对类别、封装、每个引脚和供电，最后由你逐颗复核。'+
        (c.category==='programmable_adc_ic'?'请同时核对寄存器和固件驱动。':'')+
        (c.sku==='C2671345'?' Rev.B 上 C313015 曾触发间距违规并回滚。':'');
      down();
    };
    source.onchange();
    card.querySelector('[data-verify]').onclick=()=>{
      try{
        const choice=cjChat.chipTarget(currentChip(),target.value,custom.value);
        const include_basic=card.querySelector('[data-basic]').checked;
        retire();dispatch({...req,...choice,include_basic});
      }catch(e){warning.textContent=e.message}
    };
  }
  function cloudCard(req,result){
    const card=activeCard=bubble(`<h3>确认发送到 ${esc(result.model)}？</h3><p>问题、工程拓扑摘要和器件参数会发送到所选服务商，按实际用量计费，可能包含纠错重试。已发出的调用无法撤回。</p><div class="bubbleActions"><button>改用免费本地引擎</button><button class="cta">同意发送并计费</button></div>`);
    card.querySelector('button').onclick=()=>{retire();$('engine').value='offline';$('engine').onchange();dispatch({...req,model_id:'offline'})};
    card.querySelector('.cta').onclick=()=>{retire();dispatch({...req,ticket:result.ticket,confirmed_cloud:true})};
  }
  function showAnswer(result){
    const evidence=result.cards.map(c=>{
      const v=c.values||{};
      const refsPrefix=c.refs?.length?c.refs.join('、')+' · ':'';
      const fact=v.parallel_ohm?`若误换将并联原分压，实际输出跌至 ${v.actual_v.toFixed(3)} V（目标 ${v.target_v.toFixed(2)} V，偏差 ${Math.abs(v.deviation_pct).toFixed(1)}%）`:
        v.applied_v?`外加 ${v.applied_v} V 超过 EN 绝对上限 ${v.absolute_max_v?.EN} V，禁止替换`:
        v.proposed_v?`${v.rail} 目标 ${v.target_v} V，拒绝擅自改为 ${v.proposed_v} V`:
        v.checks?`${c.basis}（涉及 ${Object.keys(v.checks).length} 项兼容性核验，可切右侧「物理护栏 → 电源兼容风险」看明细）`:
        [v.value,v.tolerance,v.package].filter(Boolean).length?`${[v.value,v.tolerance,v.package].filter(Boolean).join(' · ')} — ${c.basis}`:c.basis;
      return `<p><b>${esc(refsPrefix+c.title)}</b><br>${esc(fact)}</p>${details('技术依据',c.code+' · '+roundJson(v))}`;
    }).join('');
    bubble(`<h3>根据原板焊盘与网络</h3><p>${esc(result.explanation_zh)}</p>${evidence}<small>只读分析 · 本地完成 · ¥0</small>`,'answer');
  }
  function approve(t){
    const p=t.plan;
    const risks=p.risks.map(r=>`<p>${esc(r.designator)} · ${esc(cjChat.reason(r.code))}</p>${details('技术详情',r.code+' · '+r.message)}`).join('');
    const card=bubble(`<h3>${p.groups?'方案已就绪':'暂无可安全替换的器件'}</h3><small>${esc(cjChat.estimate(t))}</small><p>${esc(t.explanation_zh)}</p>
      ${cjChat.report(p.review_summary,esc)}
      ${risks?`<details><summary>护栏已拦截 ${p.risks.length} 项 · 查看原因</summary>${risks}</details>`:''}
      ${p.groups?'<div class="bubbleActions"><button class="cta" data-review-plan>审阅方案并写入副本 →</button></div>':''}`,'ready');
    if(p.groups)card.querySelector('[data-review-plan]').onclick=()=>location.assign('review');
  }
  async function poll(t){
    current=t.id;$('stopChat').hidden=false;$('stopChat').disabled=false;$('stopChat').textContent='停止';
    const box=bubble('','progressCard');
    const labels={pending:'等待',running:'进行中',done:'完成',blocked:'已停止',error:'未完成'};
    for(;;){
      if(t.id!==current)throw Error('任务已更新，请刷新工作台。');
      box.innerHTML=`<ol class="timeline">${t.steps.map(s=>`<li class="${s.status}">${esc(s.title)}<small>${labels[s.status]}</small></li>`).join('')}</ol>`;
      if(t.status!=='running')break;
      down();
      await new Promise(resolve=>setTimeout(resolve,550));t=await get('task');
    }
    if(t.status==='error')return fail(t);
    if(t.status==='cancelled')return bubble(esc(t.explanation_zh));
    onPlan(t.plan,lastRails);approve(t);
  }
  async function dispatch(req){
    if(working)return;
    if(!canStart())return bubble('查价仍在进行，请等本批结束后再试。');
    working=true;busy(true);$('sendChat').disabled=$('engine').disabled=$('configureModel').disabled=true;
    try{
      const r=await send('agent/chat',req);
      if(r.status==='needs_rail_confirmation')railCard(req,r.rails);
      else if(r.status==='needs_cloud_confirmation')cloudCard(req,r);
      else if(r.status==='needs_chip')chipCard(req,r.regulators);
      else if(r.status==='answer'){showAnswer(r);if(!req.ref&&/防幻觉|物理反证/.test(req.question))proof(r.cards)}
      else if(r.status==='running'){
        stream.querySelectorAll('[data-review-plan]').forEach(b=>{b.disabled=true;b.textContent='已被新任务取代'});
        onPlan(null,req.rails||{});await poll(r);
      }
    }catch(e){fail(e)}finally{
      current='';working=false;busy(false);$('sendChat').disabled=$('engine').disabled=$('configureModel').disabled=false;$('stopChat').hidden=true;down();
    }
  }
  function ask(question,selected='',locked=null){
    if(!question.trim()||working)return;
    retire();bubble(esc((selected?'@'+selected+' ':'')+question),'user');
    field.value='';context('');
    if(!locked&&/缺货|实时查价|查料|采购清单/.test(question)){
      view('buy');
      if(!demo)$('fullScan').click();
      bubble(`已为你切到右侧「省钱与采购」视图（共 ${board.rows.length} 颗器件）。${demo?'当前已载入演示参考快照（非实时商城价），可直接查看成本排行、同板归并与手焊/SMT 省钱对比，或点右上角「联网刷新立创公开价」。':'已为你展开查料确认条，点确认即可联网查询实时库存与单价。'}`,'answer');
      return;
    }
    if(!bound){
      if(/绑定/.test(question))return $('upgradeBoard').click();
      return bubble('请先点顶部「绑定所属工程」，即可核对焊盘、供电和替换风险。');
    }
    if(!selected&&/防幻觉|物理反证/.test(question))view('guard',false);
    return dispatch({question,ref:selected,model_id:locked?'offline':$('engine').value,...(locked?{locked_targets:locked}:{})});
  }
  $('pill').onclick=()=>context('');$('askRef').onclick=()=>ask('能否替换？',ref);$('whyRef').onclick=()=>ask('为什么不能改？',ref);
  if($('swapRef'))$('swapRef').onclick=()=>ask('有没有国产平替？',ref);
  $('sendChat').onclick=()=>ask(field.value.trim(),ref);
  field.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&!e.shiftKey){e.preventDefault();$('sendChat').click()}};
  $('stopChat').onclick=async()=>{
    $('stopChat').disabled=true;$('stopChat').textContent='正在安全停止…';
    try{await send('agent/cancel',{id:current})}catch(e){fail(e)}
  };
  $('safety').onclick=()=>ask(bound?'查看全板保护区':'绑定所属工程');
  if(!bound)$('safety').hidden=true;
  $('engine').onchange=()=>{retire();$('engineState').textContent=$('engine').value==='offline'?'本地分析 · 免费':'云端规划 · 发送前需确认'};
  const dialog=$('modelDialog'),engine=$('engine'),vendor=$('modelVendor');
  if(demo){
    $('modelStorage').options[1].remove();
    dialog.querySelector('p').textContent='仅演示内存配置，退出即清除。请使用虚构密钥，演示不会调用模型。';
    dialog.querySelector('small').textContent='演示期间只使用免费本地引擎。';
    $('modelSave').textContent='临时添加';
    field.placeholder='试试点右图的器件，或输入「@C13 为什么不能改？」';
  }
  let presets=[],models=[];
  function renderModels(selected){
    engine.options.length=1;
    $('myModels').replaceChildren();
    for(const m of models.slice(1)){
      const label=`${m.vendor} · ${m.model}`;
      const option=new Option(label+(demo?'（仅展示）':m.available?'':'（未配置）'),m.id);
      option.disabled=demo||!m.available;engine.add(option);
      if(!m.removable)continue;
      const row=document.createElement('div'),remove=document.createElement('button');
      row.textContent=label+(m.storage==='local'?' · 本机保存':' · 本次有效');
      remove.textContent='删除';remove.type='button';
      remove.onclick=()=>changeModel(async()=>{
        await send('agent/models/delete',{id:m.id});
        models=models.filter(x=>x.id!==m.id);
        renderModels(engine.value===m.id?'offline':engine.value);
      });
      row.append(remove);$('myModels').append(row);
    }
    if(!$('myModels').children.length)$('myModels').textContent='暂未添加。';
    engine.value=selected;engine.onchange();
  }
  async function changeModel(fn){
    const controls=[...dialog.querySelectorAll('button,select,input')];
    controls.forEach(el=>el.disabled=true);$('modelError').textContent='';
    try{await fn()}catch(e){$('modelError').textContent=e.message}
    finally{controls.forEach(el=>el.disabled=false)}
  }
  vendor.onchange=()=>{
    const preset=presets[vendor.selectedIndex];
    $('modelUrl').value=preset.base_url;$('modelName').value=preset.model;
    $('modelKey').value='';$('modelError').textContent='';
  };
  $('configureModel').onclick=async()=>{
    try{
      if(!presets.length){
        presets=await get('presets');
        for(const p of presets)vendor.add(new Option(p.vendor==='custom'?'自定义中转站':p.vendor,p.vendor));
      }
      vendor.selectedIndex=0;vendor.onchange();$('modelStorage').value='memory';dialog.showModal();
    }catch(e){fail(e)}
  };
  $('modelClose').onclick=()=>dialog.close();
  dialog.onclose=()=>{$('modelKey').value='';$('modelUrl').value='';$('modelName').value=''};
  $('modelForm').onsubmit=e=>{
    e.preventDefault();
    const request={vendor:vendor.value,model:$('modelName').value,base_url:$('modelUrl').value,
      api_key:$('modelKey').value,storage:$('modelStorage').value};
    $('modelKey').value='';
    changeModel(async()=>{
      const row=await send('agent/models',request);
      models.push(row);renderModels(demo?'offline':row.id);dialog.close();
    });
  };
  async function start(){
    models=await get('models');renderModels('offline');

    const info=bound?await send('agent/brief',{}):null;
    const tasks=info?.tasks||['查实时缺货与省钱方案','绑定所属工程解锁 AI 改板','查看采购清单'];
    if(bound){
      chipRefs=new Set((info.regulators||[]).map(c=>c.ref));
      const protectedList=Object.keys(info.protected);
      protectedRefs=new Set(protectedList);
      const opening=demo?'这是一个免 EDA 只读演示副本。你可以直接点器件、问 Agent、查看 7 颗大料与物理护栏反证；真实写板需要连接本机嘉立创 EDA 工程并经过人工审批。':'我会先找能省钱的用料，再核对电气风险。';
      const chipBlock=info.regulators.length?`<b>${info.regulators.length} 颗芯片可评估国产平替</b><div class="chipRefs">${info.regulators.map(c=>`<button data-chip="${esc(c.ref)}" title="${esc(c.model)}">${esc(c.ref+' '+c.label)}</button>`).join('')}</div>`:
        '<p>未识别到预设可直替电源/接口芯片，可直接做全板阻容基础库降本，或点击右图器件提问。</p>';
      bubble(`<h3>已读完这块${info.layers?' '+info.layers+' 层':''}板</h3>${opening}<div class="facts"><span><b>${info.components}</b>板上器件</span><span><b>${info.rails.length}</b>电压/关键网</span><span><b>${protectedList.length}</b>受保护器件</span></div>
        <p>${info.candidates.length} 件扩展阻容可尝试转基础库。</p>
        ${chipBlock}
        <details><summary>查看供电与保护清单</summary><p>${esc(info.rails.map(r=>r.net).join('、'))}</p><p>${esc(protectedList.join('、'))}</p></details>`,'intro').querySelectorAll('[data-chip]').forEach(b=>b.onclick=()=>{if(select)select(b.dataset.chip);ask(demo?'能否替换？':'有没有国产平替？',b.dataset.chip)});
    }else bubble(`<h3>已读取 ${board.rows.length} 件器件</h3><p>现在可以查价、看库存和导出采购清单。绑定所属工程后，我还能核对电路并规划改板。</p><p>审批通过后只会写入新副本。</p>`,'intro');
    stream.insertAdjacentHTML('beforeend','<small>选一项开始，或直接告诉我你的需求</small><div class="shortcuts"></div>');
    tasks.forEach((q,i)=>{
      const b=document.createElement('button');b.dataset.quick=i;b.innerHTML=`<b>${['↘','◇','◎'][i]}</b>${esc(q)}`;
      b.onclick=()=>!bound&&i===2?view('buy'):ask(q);stream.querySelector('.shortcuts').append(b);
    });
    await load();
  }
  return {context,ask,fail,start};
}
