const execute=document.createElement('button'),back=document.createElement('button');
back.className='secondary';back.textContent='重新规划';back.onclick=()=>location.replace('./');
execute.className='primary';execute.id='executeCopy';execute.textContent='执行到新副本';
$('save').textContent='导出';$('save').className='secondary';$('save').after(execute);
$('help').before(back);
const badge=document.querySelector('.off');if(badge)badge.hidden=true;
const executeBottom=document.createElement('button');
executeBottom.className='primary';executeBottom.id='executeCopyBottom';
executeBottom.style.cssText='width:100%;margin-top:10px;padding:11px 14px;font-size:14px;justify-content:center';
executeBottom.textContent='执行已选器件到新副本 →';
executeBottom.onclick=()=>execute.click();
document.querySelector('.changes .foot')?.after(executeBottom);

const skuSet=[...new Set(actions.flatMap(a=>[a.old_supplier_part,a.target_lcsc_id]).filter(c=>/^C[1-9]\d{0,11}$/i.test(c||'')))];
const unitQuotes=new Map();
let revBoards=1,revMode='jlc_smt',priceLoading=false,priceQueried=false;
try{
  const deskPrefix=location.pathname.replace(/review$/,'');
  const deskKey=Object.keys(sessionStorage).find(k=>k.startsWith('寸金:'+deskPrefix));
  if(deskKey){
    const s=JSON.parse(sessionStorage.getItem(deskKey)||'{}');
    if(+s.batchSize>=1)revBoards=Math.min(1000000,Math.floor(+s.batchSize));
    if(s.buyMode==='hand_solder'||s.buyMode==='jlc_smt')revMode=s.buyMode;
  }
  const cached=JSON.parse(sessionStorage.getItem('寸金报价:'+deskPrefix)||'{}');
  for(const code of skuSet){
    const item=cached[code];
    if(item&&(item.reference!=null||item.count!=null))unitQuotes.set(code,item);
  }
  if(skuSet.length&&unitQuotes.size)priceQueried=true;
}catch{}

const priceBar=document.createElement('section');
priceBar.className='card';
priceBar.id='priceBar';
priceBar.style.cssText='margin:0 0 14px;padding:12px 16px;border:1px solid #c4e3db;background:#f7fcfa;display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:13px';
priceBar.innerHTML=`<strong style="color:#08695e">元件单价与综合成本</strong>
  <label style="display:inline-flex;align-items:center;gap:5px">生产 <input id="revBoards" type="number" min="1" max="1000000" value="${revBoards}" style="width:68px;padding:4px 6px;border:1px solid #bcd4ce;border-radius:6px;text-align:center"> 块</label>
  <select id="revMode" aria-label="采购方式" style="padding:4px 8px;border:1px solid #bcd4ce;border-radius:6px;background:white">
    <option value="jlc_smt">嘉立创 SMT（计换料费）</option>
    <option value="hand_solder">手焊散料（免换料费）</option>
  </select>
  <button class="${priceQueried&&unitQuotes.size>=skuSet.length?'secondary':'primary'}" id="fetchReviewPrices" style="padding:6px 12px;font-size:13px">${priceQueried&&unitQuotes.size>=skuSet.length?'刷新单价':priceQueried?`补查剩余 ${skuSet.length-unitQuotes.size} 种变动料号单价`:`联网查这 ${skuSet.length} 种变动料号单价`}</button>
  <span id="priceTotal" style="margin-left:auto;font-weight:600"></span>`;
$('intent').before(priceBar);
$('revMode').value=revMode;

function openManualPrice(sku){
  modal(`手动补录 ${sku} 单价`,
    `<p>本次未查到 <b>${esc(sku)}</b> 的公开参考价。可在立创商城核对后填入单颗单价，所有同料号器件将一起重算。</p>`+
    `<p><a href="https://so.szlcsc.com/global.html?k=${encodeURIComponent(sku)}" target="_blank" rel="noopener noreferrer" style="color:#08695e;font-weight:600">在立创商城搜索 ${esc(sku)} ↗</a></p>`+
    `<label style="display:block;margin-top:10px">单颗参考单价（元 / 颗）：<input id="manualSkuPrice" type="number" min="0" step="0.0001" placeholder="例如 0.035" style="width:140px;margin-left:6px;padding:6px 8px;border:1px solid #bcd4ce;border-radius:6px"></label>`+
    `<p id="manualPriceErr" style="color:#b72e30;font-size:12px;margin-top:6px"></p>`,
    '填入并重算',()=>{
      const raw=parseFloat($('manualSkuPrice')?.value||'');
      if(!Number.isFinite(raw)||raw<0||raw>100000){
        if($('manualPriceErr'))$('manualPriceErr').textContent='请输入 0 ~ 100000 之间的有效单价。';
        return;
      }
      const prev=unitQuotes.get(sku)||{code:sku};
      const next={...prev,code:sku,reference:raw,manual:true};
      unitQuotes.set(sku,next);
      try{
        const deskPrefix=location.pathname.replace(/review$/,'');
        const key='寸金报价:'+deskPrefix;
        const cached=JSON.parse(sessionStorage.getItem(key)||'{}');
        cached[sku]=next;
        sessionStorage.setItem(key,JSON.stringify(cached));
      }catch{}
      $('dialog')?.close();
      paintPricing();
      toast(`已补录 ${sku} 单价 ¥${raw}，整板净省已重算`);
    });
  setTimeout(()=>$('manualSkuPrice')?.focus(),30);
}
function appendManualHelpers(tag,skus){
  for(const sku of skus.slice(0,2)){
    const btn=document.createElement('button');
    btn.type='button';
    btn.textContent=`补 ${sku} 原价`;
    btn.style.cssText='margin-left:6px;padding:1px 7px;font-size:11px;border:1px solid #9ec7bd;border-radius:4px;background:#fff;color:#08695e;cursor:pointer;vertical-align:middle';
    btn.onclick=e=>{e.preventDefault();e.stopPropagation();openManualPrice(sku)};
    const link=document.createElement('a');
    link.href='https://so.szlcsc.com/global.html?k='+encodeURIComponent(sku);
    link.target='_blank';link.rel='noopener noreferrer';
    link.textContent='查商城 ↗';
    link.style.cssText='margin-left:5px;font-size:11px;color:#0b6e63;text-decoration:underline';
    link.onclick=e=>e.stopPropagation();
    tag.append(btn,link);
  }
}
const fmtY=n=>'¥'+Math.abs(n).toFixed(Math.abs(n)<1&&n!==0?3:2);
function calcNet(){
  const t=totals(),feeder=revMode==='jlc_smt'?t.estimated_saved_feeder_fee_cny:0;
  let oldSum=0,newSum=0,priced=0,missing=0,manual=false;
  for(const a of chosenActions()){
    const qo=unitQuotes.get(a.old_supplier_part),qn=unitQuotes.get(a.target_lcsc_id);
    if(qo?.reference!=null&&qn?.reference!=null){
      oldSum+=qo.reference*revBoards;newSum+=qn.reference*revBoards;priced++;
      if(qo.manual||qn.manual)manual=true;
    }else missing++;
  }
  const matSave=oldSum-newSum,net=feeder+matSave;
  const total=priced+missing;
  const note=(missing?` · 仅对比 ${priced}/${total} 件`:'')+(manual?' · 含手动补价':'');
  return {feeder,oldSum,newSum,matSave,net,priced,missing,total,note};
}
function feederCompletion(){
  const skus=new Set(chosenActions().filter(a=>a.old_part_class==='Extended Part').map(a=>a.old_supplier_part));
  for(const sku of skus){
    const rest=groups.filter(g=>!chosen.has(g)&&!blocked(g)&&g.actions.some(a=>a.old_supplier_part===sku));
    if(!rest.length)continue;
    // Unchanged or protected instances elsewhere in the BOM can keep a feeder in use.
    const next=totals([...chosen,...rest]);
    if(!next.eliminated_skus.includes(sku)||next.estimated_saved_feeder_fee_cny<=0)continue;
    const refs=rest.flatMap(g=>g.actions.filter(a=>a.old_supplier_part===sku).map(a=>a.designator));
    const label=refs.slice(0,3).join('、')+(refs.length>3?` 等 ${refs.length} 件`:'');
    return ` · ${rest.some(needs)?'复核后':''}勾齐 ${label} 再省 ¥${next.estimated_saved_feeder_fee_cny} 换料费`;
  }
  return '';
}
const feeBlock=$('feeBlock');
let feeLabelNode=null,feeSub=null;
if(feeBlock){
  const headDiv=feeBlock.firstElementChild;
  if(headDiv&&headDiv.firstChild&&headDiv.firstChild.nodeType===3)feeLabelNode=headDiv.firstChild;
  feeSub=document.createElement('div');
  feeSub.id='feeSub';
  feeSub.style.cssText='font-size:12px;color:#526b68;margin-top:2px;font-weight:500';
  feeBlock.append(feeSub);
}
function paintPricing(){
  const c=calcNet(),box=$('priceTotal');
  if(executeBottom){
    executeBottom.disabled=!chosen.size;
    executeBottom.textContent=chosen.size?`确认以上 ${c.total} 件，执行到新副本 →`:'请先在上方勾选要替换的器件';
  }
  const feederTip=revMode==='jlc_smt'&&c.feeder===0?feederCompletion():'';
  const feeEl=$('fee');
  if(feeEl){
    if(priceQueried&&c.priced){
      if(feeLabelNode)feeLabelNode.textContent=c.net<0?`⚠️ 综合倒亏（${revBoards} 块） `:`综合预计净省（${revBoards} 块） `;
      feeEl.textContent=c.net<0?`-${fmtY(c.net)}`:fmtY(c.net);
      feeEl.style.color=c.net<0?'#b72e30':'#08695e';
      if(feeSub){
        const matPart=c.matSave>=0?`物料省 ${fmtY(c.matSave)}`:`物料多花 ${fmtY(c.matSave)}`;
        const feePart=revMode==='jlc_smt'?`换料费 ${c.feeder>=0?'省':'增'} ${fmtY(c.feeder)}`:'手焊免换料费';
        feeSub.textContent=`${matPart} · ${feePart}${c.note}${feederTip}`;
        feeSub.style.color=c.net<0?'#b72e30':feederTip?'#9c5a08':'#08695e';
      }
    }else if(revMode==='hand_solder'){
      if(feeLabelNode)feeLabelNode.textContent='预计省物料费 ';
      feeEl.textContent='待查单价';
      feeEl.style.color='#526b68';
      if(feeSub){feeSub.textContent='手焊免换料费 · 点下方查单价';feeSub.style.color='#526b68'}
    }else{
      if(feeLabelNode)feeLabelNode.textContent='预计节省换料费 ';
      const saved=c.feeder;
      feeEl.textContent=saved<0?`-¥${Math.abs(saved)}`:`¥${saved}`;
      feeEl.style.color=saved<0?'#b72e30':'';
      if(feeSub){
        feeSub.textContent=feederTip?feederTip.slice(3):'点下方查单价查看物料费差额';
        feeSub.style.color=feederTip?'#9c5a08':'#526b68';
      }
    }
  }
  if(!priceQueried){
    if(revMode==='hand_solder'){
      box.style.color='#526b68';
      box.textContent='手焊散料免换料费 — 点左侧按钮查立创单价，直接对比元件本身省了多少';
    }else if(!c.total){
      box.style.color='#526b68';
      box.textContent='当前未勾选替换项 — 点左侧按钮可查变动料号单价';
    }else if(c.feeder===0){
      box.style.color='#9c5a08';
      box.textContent=`当前换料费省 ¥0${feederTip} · 点左侧按钮查元件单价`;
    }else{
      box.style.color='#08695e';
      box.textContent=`已预计${c.feeder>=0?'省':'增'}换料费 ${fmtY(c.feeder)} · 建议点左侧按钮查单价，防止元件变贵倒亏`;
    }
  }else if(!c.total){
    box.style.color='#526b68';box.textContent='当前未勾选任何替换项';
  }else if(!c.priced){
    box.style.color='#9c5a08';box.textContent='暂未取到所选器件的公开单价，仅显示换料费变化';
  }else{
    const missingSkus=[...new Set(chosenActions().flatMap(a=>{
      const m=[];
      if(unitQuotes.get(a.old_supplier_part)?.reference==null)m.push(a.old_supplier_part);
      if(unitQuotes.get(a.target_lcsc_id)?.reference==null)m.push(a.target_lcsc_id);
      return m;
    }).filter(Boolean))];
    const partial=c.missing?`（已对比 ${c.priced}/${c.total} 件，${missingSkus.slice(0,2).join('、')} 暂未查到参考价）`:'';
    const matTxt=c.matSave>=0?`物料省 ${fmtY(c.matSave)}`:`物料多花 ${fmtY(c.matSave)}`;
    const feeTxt=revMode==='jlc_smt'?`换料费 ${c.feeder>=0?'省':'增'} ${fmtY(c.feeder)}`:'手焊免换料费';
    if(c.net<0){
      box.style.color='#b72e30';
      box.textContent=`⚠️ 综合倒亏 ${fmtY(c.net)}（${feeTxt}，${matTxt}${partial}）— 请谨慎替换！`;
    }else{
      box.style.color='#08695e';
      box.textContent=`综合预计净省 ${fmtY(c.net)}（${feeTxt}，${matTxt}${partial}）${feederTip}`;
    }
  }
  for(const row of document.querySelectorAll('#list .item[data-idx]')){
    row.querySelector('.unit-tag')?.remove();
    const g=groups[+row.dataset.idx];if(!g||!priceQueried)continue;
    let go=0,gn=0,okOld=true,okNew=true;
    for(const a of g.actions){
      const qo=unitQuotes.get(a.old_supplier_part),qn=unitQuotes.get(a.target_lcsc_id);
      if(qo?.reference!=null)go+=qo.reference;else okOld=false;
      if(qn?.reference!=null)gn+=qn.reference;else okNew=false;
    }
    const tag=document.createElement('div');
    tag.className='unit-tag';
    tag.style.cssText='font-size:12px;margin-top:3px;font-family:Consolas,"Microsoft YaHei",sans-serif';
    const oos=g.actions.some(a=>unitQuotes.get(a.target_lcsc_id)?.count===0);
    const inStock=g.actions.every(a=>(unitQuotes.get(a.target_lcsc_id)?.count||0)>0);
    const stockNote=oos?' · ⚠️ 新料商城无货（库存 0）':inStock?' · 新料有货':'';
    const hasManual=g.actions.some(a=>unitQuotes.get(a.old_supplier_part)?.manual||unitQuotes.get(a.target_lcsc_id)?.manual);
    const manualNote=hasManual?'（含手动补价）':'';
    if(!okOld&&!okNew){
      const miss=[...new Set(g.actions.map(a=>a.old_supplier_part).filter(Boolean))];
      tag.style.color='#64738a';tag.textContent='原件与新料均暂未查到公开参考价';
      if(miss.length)appendManualHelpers(tag,miss);
    }else if(!okOld&&okNew){
      const miss=[...new Set(g.actions.filter(a=>unitQuotes.get(a.old_supplier_part)?.reference==null).map(a=>a.old_supplier_part))];
      tag.style.color=oos?'#b72e30':'#08695e';
      tag.textContent=`新料单价：${fmtY(gn)} / 套（${revBoards} 块共 ${fmtY(gn*revBoards)}）${stockNote} · 原件 ${miss.join('、')} 无公开目录价`;
      appendManualHelpers(tag,miss);
    }else if(okOld&&!okNew){
      const miss=[...new Set(g.actions.filter(a=>unitQuotes.get(a.target_lcsc_id)?.reference==null).map(a=>a.target_lcsc_id))];
      tag.style.color='#9c5a08';
      tag.textContent=`原件单价：${fmtY(go)} / 套${manualNote} · 新料 ${miss.join('、')} 暂未查到公开价${stockNote}`;
    }else{
      const delta=(gn-go)*revBoards;
      if(delta>0.0005||oos){
        tag.style.color='#b72e30';tag.style.fontWeight='600';
        tag.textContent=(delta>0.0005?`⚠️ 单价更贵：${fmtY(go)} → ${fmtY(gn)} / 套（${revBoards} 块多花 ${fmtY(delta)}）`:
          `单价：${fmtY(go)} → ${fmtY(gn)} / 套（${revBoards} 块物料省 ${fmtY(-delta)}）`)+manualNote+stockNote;
      }else{
        tag.style.color='#08695e';
        tag.textContent=`单价：${fmtY(go)} → ${fmtY(gn)} / 套（${revBoards} 块物料省 ${fmtY(-delta)}）`+manualNote+stockNote;
      }
    }
    row.querySelector('.item-main')?.append(tag);
  }
}
// Filters, search and clearing the search box rebuild the list without a full render.
const origRenderList=renderList;
renderList=function(){origRenderList();paintPricing()};
$('search').oninput=renderList;
const origRender=render;
render=function(){origRender();if(page!=='home')paintPricing()};
$('revBoards').oninput=()=>{
  const n=Number($('revBoards').value);
  if(Number.isInteger(n)&&n>=1&&n<=1000000){revBoards=n;paintPricing()}
};
$('revBoards').onchange=()=>{
  if(Number($('revBoards').value)!==revBoards){
    $('revBoards').value=revBoards;
    toast(`请输入 1 至 1000000 的整数，已恢复为 ${revBoards} 块`);
  }
};
$('revMode').onchange=()=>{revMode=$('revMode').value;paintPricing()};
$('fetchReviewPrices').onclick=async()=>{
  if(priceLoading||!skuSet.length)return;
  priceLoading=true;$('fetchReviewPrices').disabled=true;$('fetchReviewPrices').textContent=`正在查 ${skuSet.length} 种变动料号公开价…`;
  try{
    const res=await sendTask('review/prices',{confirmed:true});
    for(const item of res.items||[]){
      const previous=unitQuotes.get(item.code);
      // A refresh may update stock without finding a public price. Keep even a manual zero.
      unitQuotes.set(item.code,previous?.manual&&item.reference==null
        ?{...item,reference:previous.reference,manual:true}:item);
    }
    priceQueried=true;paintPricing();
    $('fetchReviewPrices').className='secondary';
    $('fetchReviewPrices').textContent=res.limited?'部分限流 · 重新查单价':'刷新单价';
  }catch(e){
    $('priceTotal').style.color='#b72e30';$('priceTotal').textContent='单价查询失败：'+e.message;
    $('fetchReviewPrices').textContent=`重试查 ${skuSet.length} 种变动料号单价`;
  }finally{priceLoading=false;$('fetchReviewPrices').disabled=false}
};
paintPricing();

execute.onclick=()=>{
  if(!chosen.size){toast('请先选择需要执行的审批组');return}
  const refs=chosenActions().map(a=>a.designator),t=totals(),c=calcNet();
  const oosRefs=priceQueried?chosenActions().filter(a=>unitQuotes.get(a.target_lcsc_id)?.count===0).map(a=>a.designator):[];
  const oosWarning=oosRefs.length?`<div class="warning" style="background:#ffeae8;color:#a52325;border-color:#f2b6b7">⚠️ 警告：所选目标料号在立创商城查询时显示库存为 0（涉及 ${oosRefs.map(esc).join('、')}），请确认备货渠道。</div>`:'';
  const costWarning=priceQueried&&c.priced&&c.net<0?`<div class="warning" style="background:#ffeae8;color:#a52325;border-color:#f2b6b7">⚠️ 警告：按当前 ${revBoards} 块板参考单价测算，本次替换综合多花 <b>${fmtY(c.net)}</b>（元件变贵超过了省下的换料费），请确认是否仍要执行。</div>`:'';
  const feeLine=revMode==='jlc_smt'?`预计节省换料费 <b>¥${t.estimated_saved_feeder_fee_cny}</b>`:'手焊散料（免换料费）';
  modal('确认在新副本上执行',`<p>${esc(data.name)}　·　${esc(data.project.slice(0,12))}</p><p>本次选择 <b>${refs.length} 件</b>，${feeLine}${priceQueried&&c.priced?`，${revBoards} 块综合${c.net>=0?'净省':'多花'} <b>${fmtY(c.net)}</b>${c.note}`:''}。</p><p>${refs.map(esc).join('、')}</p>${costWarning}${oosWarning}<p>程序会重新核对工程和选择单，再在独立副本同步原理图与 PCB，保存重开并检查。</p>${[...chosen].some(chip)?'<div class="warning">含芯片联动改版，须另行验证上电、纹波与稳定性。</div>':''}<p id="outcome" role="status"></p>`,'确认执行',async()=>{
    const ok=$('ok'),msg=$('outcome');ok.disabled=true;execute.disabled=true;back.disabled=true;
    const dialog=$('dialog');dialog.oncancel=e=>e.preventDefault();$('cancel').hidden=true;$('close').hidden=true;
    msg.textContent='正在核对原板、生成副本并重开验证。请保持 EDA 和本地助手运行。';
    try{
      const result=await sendTask('apply',{selection:await selection(),confirmed:true,approval_token:'@@TOKEN@@'});
      const success=result.status==='committed'&&result.verified;
      const status=success?`副本已保存并通过重开核验，共写入 ${result.written} 件。`:result.status==='rolled_back'?'执行未通过，已回滚。':result.status==='committed'?'副本已写入，报告或复验未完成。请勿重复执行。':'未写入任何器件。';
      msg.textContent=status+(result.source_unchanged?' 原工程指纹未变。':' 请检查原工程变化。')+(result.export_error||'')+' 结果目录 '+result.folder;
      msg.style.overflowWrap='anywhere';
      if(success){back.textContent='返回查看实改地图';ok.textContent='查看副本核验报告';ok.disabled=false;ok.onclick=()=>location.replace('verified')}
      else ok.hidden=true;
    }catch(e){msg.textContent='未获得完成确认。请先核对本地结果目录，避免重复执行。'+e.message;ok.hidden=true}
    finally{back.disabled=false;dialog.oncancel=null;$('cancel').hidden=false;$('cancel').textContent='关闭';$('close').hidden=false}
  });
};
