// File-only service. The transport never accepts a path from the browser.
const single=@@FILE@@;
for(const id of ['clear','live','after','pair'])$(id).hidden=true;
$('before').disabled=true;
$('before').parentElement.hidden=true;
document.querySelector('.local').textContent='●　单板只读';
try{
  const parsed=pcbScan.parse(single.log,single.name);
  single.log='';
  budgetUI.reset(parsed,false);
  const allowed=new Map(single.allowed);
  const priced=parsed.rows.filter(p=>p.bom===true&&p.sku);
  const invalid=priced.filter(p=>allowed.get(p.ref)!==p.sku);
  if(parsed.id!==single.id||allowed.size!==priced.length||invalid.length)throw Error('板页料号核对失败，已关闭在线查询。请检查 '+invalid.slice(0,5).map(p=>p.ref).join('、'));
  budgetUI.connect(sendTask,false,single.sources,true,single.modelRefs);
  openDesk(parsed,sendTask,{name:single.name});
}catch(e){error(e.message)}
