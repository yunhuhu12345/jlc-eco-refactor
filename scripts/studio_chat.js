// UI helpers shared with the offline Node contract tests.
const cjChat = (()=>{
  function estimate(task){
    const cost=task.estimated_cost_cny;
    return [task.model, (task.elapsed_ms/1000).toFixed(1)+' 秒', (task.total_tokens??'未知')+' Token',
      cost==null?'费用未知':`参考 ¥${cost}`].join(' · ');
  }
  function reason(code){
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
      return `<div><span class="rec ${g.role==='regulator_output_bulk'?'conditional':''}">${escape(g.label)}</span><b>${names(g.refs)}</b>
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

  return {estimate,reason,limits,report};
})();
if(typeof module!=='undefined')module.exports=cjChat;

function conversation({bound,board,send,view,busy,onPlan,load,canStart,proof}){
  const stream=$('messages'),field=$('question');
  let ref='',working=false,current='',lastRails={},activeCard;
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
    if(r)field.focus({preventScroll:true});
  }
  function retire(){
    activeCard?.querySelectorAll('button,input,select').forEach(b=>b.disabled=true);
    activeCard=null;
  }
  function railCard(req,rows){
    const card=activeCard=bubble(`<h3>请确认供电电压上界</h3><p>填写可能出现的最高电压（V）。网名仅供参考，不确定可留空，相关替换会受限。</p>
      <button data-fill>按 +5% 预填参考值</button><div class="railGrid">${rows.map((r,i)=>`<label>${esc(r.net)} <small>${r.nominal_hint_v==null?'待核对':r.nominal_hint_v+' V'}</small><input type="number" step="any" data-rail="${i}" placeholder="未知" value="${lastRails[r.net]??''}"></label>`).join('')}</div>
      <small data-validation></small><div class="bubbleActions"><button data-continue class="cta">确认并继续</button><button data-abort>取消</button></div>`,'rails');
    const inputs=[...card.querySelectorAll('input')];
    card.querySelector('[data-fill]').onclick=()=>inputs.forEach((el,i)=>{if(!el.value&&rows[i].suggested_v!=null)el.value=rows[i].suggested_v});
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
    const options=chips.flatMap(c=>c.options.map(t=>({linked:c.linked,id:c.ref+':'+t.sku,label:`${c.ref} ${c.model} → ${t.model} · ${t.sku}${c.linked.length?' · 联动 '+c.linked.join('、'):''}`})));
    if(!options.length)return bubble('当前没有引脚匹配的内置候选。请核对原件封装和引脚定义。');
    const card=activeCard=bubble(`<h3>选择要评估的平替</h3>仅按引脚初筛，仍须核对反馈和耐压。<br><select aria-label="芯片与平替">${options.map(o=>`<option value="${esc(o.id)}">${esc(o.label)}</option>`).join('')}</select><div class="bubbleActions"><button class="cta">继续核验</button></div>`);
    const select=card.querySelector('select');
    const match=options.find(o=>o.id.startsWith((req.ref||req.question.match(/U\d+/i)?.[0]?.toUpperCase())+':'));
    if(match)select.value=match.id;
    card.querySelector('button').onclick=()=>{retire();dispatch({...req,swap:select.value,linked:options[select.selectedIndex].linked})};
  }
  function cloudCard(req,result){
    const card=activeCard=bubble(`<h3>确认发送到 ${esc(result.model)}？</h3><p>问题、工程拓扑摘要和器件参数会发送到所选服务商，按实际用量计费，可能包含纠错重试。已发出的调用无法撤回。</p><div class="bubbleActions"><button>改用免费本地引擎</button><button class="cta">同意发送并计费</button></div>`);
    card.querySelector('button').onclick=()=>{retire();$('engine').value='offline';$('engine').onchange();dispatch({...req,model_id:'offline'})};
    card.querySelector('.cta').onclick=()=>{retire();dispatch({...req,ticket:result.ticket,confirmed_cloud:true})};
  }
  function showAnswer(result){
    const evidence=result.cards.map(c=>{
      const v=c.values;
      const fact=v.parallel_ohm?`误换后 ${v.actual_v.toFixed(3)} V，目标 ${v.target_v.toFixed(2)} V`:v.applied_v?`${v.applied_v} V 超过 EN 上限 ${v.absolute_max_v.EN} V`:c.basis;
      return `<p><b>${esc(c.title)}</b><br>${esc(fact)}</p>${details('技术依据',c.code+' · '+JSON.stringify(v))}`;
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
    if(!locked&&/缺货|实时查价|查料|采购清单/.test(question)){view('buy');$('fullScan').click();return}
    if(!bound){
      if(/绑定/.test(question))return $('upgradeBoard').click();
      return bubble('请先点顶部「绑定所属工程」，即可核对焊盘、供电和替换风险。');
    }
    if(!selected&&/防幻觉|物理反证/.test(question))view('guard',false);
    return dispatch({question,ref:selected,model_id:locked?'offline':$('engine').value,...(locked?{locked_targets:locked}:{})});
  }
  $('pill').onclick=()=>context('');$('askRef').onclick=()=>ask('能否替换？',ref);$('whyRef').onclick=()=>ask('为什么不能改？',ref);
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
  let presets=[],models=[];
  function renderModels(selected){
    engine.options.length=1;
    $('myModels').replaceChildren();
    for(const m of models.slice(1)){
      const label=`${m.vendor} · ${m.model}`;
      const option=new Option(label+(m.available?'':'（未配置）'),m.id);
      option.disabled=!m.available;engine.add(option);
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
      models.push(row);renderModels(row.id);dialog.close();
    });
  };
  async function start(){
    models=await get('models');renderModels('offline');

    const info=bound?await send('agent/brief',{}):null;
    const tasks=info?.tasks||['查实时缺货与省钱方案','绑定所属工程解锁 AI 改板','查看采购清单'];
    if(bound){
      const protectedRefs=Object.keys(info.protected),chip=info.regulators.find(c=>c.options.length);
      bubble(`<h3>已读完这块${info.layers?' '+info.layers+' 层':''}板</h3>我会先找能省钱的用料，再核对电气风险。<div class="facts"><span><b>${info.components}</b>板上器件</span><span><b>${info.rails.length}</b>待核对电压</span><span><b>${protectedRefs.length}</b>受保护器件</span></div>
        <p>${info.candidates.length} 件扩展阻容可尝试转基础库。${chip?`${esc(chip.ref)} 可评估 ${esc(chip.options[0].model)} 平替。`:''}</p>
        <details><summary>查看供电与保护清单</summary><p>${esc(info.rails.map(r=>r.net).join('、'))}</p><p>${esc(protectedRefs.join('、'))}</p></details>`,'intro');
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
