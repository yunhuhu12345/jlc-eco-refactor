const execute=document.createElement('button'),back=document.createElement('button');
back.className='secondary';back.textContent='重新规划';back.onclick=()=>location.replace('./');
execute.className='primary';execute.id='executeCopy';execute.textContent='执行到新副本';
$('save').textContent='导出';$('save').className='secondary';$('save').after(execute);
$('help').before(back);
const badge=document.querySelector('.off');if(badge)badge.hidden=true;
execute.onclick=()=>{
  if(!chosen.size){toast('请先选择需要执行的审批组');return}
  const refs=chosenActions().map(a=>a.designator),t=totals();
  modal('确认在新副本上执行',`<p>${esc(data.name)}　·　${esc(data.project.slice(0,12))}</p><p>本次选择 <b>${refs.length} 件</b>，预计节省换料费 <b>¥${t.estimated_saved_feeder_fee_cny}</b>。</p><p>${refs.map(esc).join('、')}</p><p>程序会重新核对工程和选择单，再在独立副本同步原理图与 PCB，保存重开并检查。</p>${[...chosen].some(chip)?'<div class="warning">含芯片联动改版，须另行验证上电、纹波与稳定性。</div>':''}<p id="outcome" role="status"></p>`,'确认执行',async()=>{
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
