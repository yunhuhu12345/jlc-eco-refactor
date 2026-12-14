const session=@@SESSION@@;
show(session.board,null,'当前 PCB · '+session.board.id.slice(0,12)+'　/　已保存工程 · '+session.digest.slice(0,12));
for(const id of ['clear','live','after','pair'])$(id).hidden=true;
$('before').disabled=true;
$('before').parentElement.hidden=true;
document.querySelector('.local').textContent='●　原工程只读';
const workflow=document.createElement('section');
workflow.className='card pad';
workflow.style.marginTop='12px';
workflow.innerHTML=`<div class="row"><div class="grow"><h2>01　核对工程　→　02　审阅方案　→　03　验证副本</h2>
  <div style="overflow-wrap:anywhere" class="sub">${esc(session.project)}</div></div><button class="primary" id="planNow">生成降本方案</button></div>
  <p style="margin:10px 0 6px">请先在 EDA 保存全部文档。按已保存的原理图和 PCB 规划，只写入新副本。</p>
  <details id="conditions"><summary style="cursor:pointer;color:#2458bd">填写供电上界与芯片目标（可选）</summary>
    <div class="row" style="align-items:start;margin-top:10px"><label class="grow">各网络工作电压上界（V）<br>
      <textarea id="limits" style="width:100%;border:1px solid #dbe3ef;border-radius:8px;padding:8px" rows="4" placeholder="每行填 网络名=电压上界，须由设计者确认"></textarea></label>
    <label class="grow">目标芯片（留空仅做基础库降本）<br><input id="swap" style="width:100%" placeholder="U位号:C编号 或 U位号:C编号:vref=数值,vout=数值"><br><small>默认保留覆铜。指定芯片后将按现有改版流程重建覆铜并验证。</small></label></div>
  </details><div role="status" id="message" style="margin-top:8px" class="blue"></div><div id="barriers"></div>`;
$('results').after(workflow);
budgetUI.connect(sendTask,session.marketReady,session.sources);
const inputKey='cunjin:'+location.pathname+session.digest;
try{
  const saved=sessionStorage.getItem(inputKey);
  if(saved!==null){$('limits').value=saved;$('conditions').open=!!saved}
}catch{}
$('planNow').onclick=async()=>{
  $('planNow').disabled=true;$('message').textContent='正在复制已保存工程、核对供电与官方库，通常需要数十秒。请保持原工程打开。';$('barriers').replaceChildren();
  try{
    try{sessionStorage.setItem(inputKey,$('limits').value)}catch{}
    const result=await sendTask('plan',{limits:$('limits').value,swap:$('swap').value.trim()});
    if(result.groups){location.replace('review');return}
    $('message').textContent='本次没有可批准的替换项。请检查拦截原因和已确认的工作条件。';
    $('conditions').open=true;
    $('barriers').innerHTML=`<details open><summary>查看 ${result.risks.length} 条核对记录</summary><div style="max-height:180px;overflow:auto">${result.risks.map(r=>`<p><b>${esc(r.designator)}</b>　${esc(r.message)}</p>`).join('')}</div></details>`;
  }catch(e){$('message').textContent='未完成规划。'+e.message}
  finally{$('planNow').disabled=false}
};
