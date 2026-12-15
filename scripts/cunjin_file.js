// File-only service. The transport never accepts a path from the browser.
const single=@@FILE@@;
for(const id of ['clear','live','after','pair'])$(id).hidden=true;
$('before').disabled=true;
$('before').parentElement.hidden=true;
document.querySelector('.local').textContent='●　单板只读';
try{
  const parsed=pcbScan.parse(single.log,single.name);
  single.log='';
  show(parsed,null,`${single.name}　·　单板只读　·　不修改原文件`);
  const allowed=new Map(single.allowed);
  const priced=parsed.rows.filter(p=>p.bom===true&&p.sku);
  const invalid=priced.filter(p=>allowed.get(p.ref)!==p.sku);
  if(parsed.id!==single.id||allowed.size!==priced.length||invalid.length)throw Error('板页料号核对失败，已关闭在线查询。请检查 '+invalid.slice(0,5).map(p=>p.ref).join('、'));
  budgetUI.connect(sendTask,false,single.sources,true,single.modelRefs);
  const upgrade=document.createElement('button');
  upgrade.textContent='绑定所属工程';
  upgrade.onclick=async()=>{
    upgrade.disabled=true;
    try{await sendTask('upgrade',{pcb:single.id});location.reload()}
    catch(e){error(e.message);upgrade.disabled=false}
  };
  document.querySelector('.local').after(upgrade);
}catch(e){error(e.message)}
