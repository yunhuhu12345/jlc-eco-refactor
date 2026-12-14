// Pure BOM arithmetic shared by the extension, offline scan and the paired panel.
const cjBudget=(()=>{
  function group(board){
    const codes=new Map(),unknown=[],models=new Map();
    for(const p of board.rows){
      if(p.bom===false)continue;
      if(p.bom!==true||!/^C\d+$/.test(p.sku)){unknown.push(p.ref);continue}
      if(!codes.has(p.sku))codes.set(p.sku,[]);
      codes.get(p.sku).push(p.ref);
      if(p.model){
        if(!models.has(p.sku))models.set(p.sku,new Set());
        models.get(p.sku).add(p.model);
      }
    }
    return {codes,unknown,models};
  }
  function manual(text,allowed){
    const data=new Map();
    for(const [i,line] of text.split(/\r?\n/).entries()){
      if(!line.trim())continue;
      const cols=line.trim().split(/[,，\t]/).map(v=>v.trim());
      const [code,price='',stock='',moq='',step='',low='',high='']=cols;
      if(code==='立创编号')continue;
      if(!allowed.has(code)||cols.length>7||!cols.slice(1).some(Boolean)||
         (price&&(!/^\d+(\.\d{1,9})?$/.test(price)||!(+price>0&&+price<=1e8)))||
         [stock,moq,step,low,high].some((v,j)=>v&&(!/^\d{1,9}$/.test(v)||+v<(j?1:0)))||
         (high&&+high<(+low||1)))throw Error(`第 ${i+1} 行料号、数量或单价无效`);
      const item=data.get(code)||{tiers:[],source:'手填'};
      for(const [k,v] of Object.entries({count:stock,moq,step}))if(v){
        if(item[k]!=null&&item[k]!==+v)throw Error(`${code} 的库存、起订或倍数冲突`);
        item[k]=+v;
      }
      if(price){
        const from=+low||1,to=+high||null;
        if(item.tiers.some(t=>from<=(t.high??Infinity)&&t.low<=(to??Infinity)))throw Error(`${code} 价格区间重叠`);
        item.tiers.push({low:from,high:to,price:+price});
      }
      data.set(code,item);
    }
    return data;
  }
  function priceFor(code,demand,quotes,local,useReference=false){
      const q=quotes.get(code)||{},m=local.get(code)||{};
      const step=m.step??q.step,moq=m.moq??q.moq;
      const buy=Math.ceil(Math.max(demand,moq||1)/(step||1))*(step||1);
      const match=t=>buy>=t.low&&(t.high==null||buy<=t.high);
      const own=m.tiers?.find(match), live=q.tiers?.filter(match)||[];
      const exact=own||(live.length===1?live[0]:null);
      const tier=exact||(useReference&&Number.isFinite(q.reference)&&q.reference>0?{price:q.reference}:null);
      const count=m.count??q.count;
      const insufficient=count!=null?count<buy:q.stock==='无货';
      const state=count!=null?`${count.toLocaleString('zh-CN')} 件 · ${insufficient?'不足':'够用'}${m.count!=null?'（手填）':''}`:q.stock||'未查';
      const amount=tier?Math.round(tier.price*buy*1e8)/1e8:null;
      const stockUnknown=count==null&&!insufficient;
      const shortage=insufficient&&count!=null?buy-count:null;
      return {code,stockUnknown,shortage,demand,buy,moq,step,state,insufficient,amount,price:tier?.price,source:own?'手填':exact?'商城数量档':tier?'公开参考价':'',count,reference:q.reference,url:q.url,time:q.time,
        hint:tier?'':q.issue|| (q.reference?`参考 ¥${q.reference} · 待核价`:q.tiers?.length?`仅有 ${q.tiers[0].low} 件起的报价，当前数量未匹配`:'待补价')};
  }
  function calc(board,n,quotes,local,fees,useReference=false){
    if(!Number.isSafeInteger(n)||n<1||n>1000000)throw Error('板数请填 1 到 1000000 之间的整数');
    const {codes,unknown,models}=group(board),rows=[];
    let total=0,priced=0,short=0;
    for(const [code,refs] of codes){
      const row=priceFor(code,n*refs.length,quotes,local,useReference);
      if(row.insufficient)short++;
      if(row.amount!=null){total+=row.amount;priced++}
      rows.push({...row,refs,model:[...(models.get(code)||[])].join(' / ')});
    }
    const full=!!rows.length&&priced===rows.length&&!unknown.length;
    const complete=full&&fees.length===4&&fees.every(v=>Number.isFinite(v)&&v>=0);
    return {rows,unknown,priced,short,full,total,grand:complete?total+fees.reduce((a,b)=>a+b,0):null};
  }
  const filters={all:()=>true,short:r=>r.insufficient,missing:r=>r.amount==null,unknown:r=>r.stockUnknown};
  function select(rows,filter,term,sort){
    const search=term.trim().toUpperCase();
    const result=rows.filter(r=>filters[filter](r)&&[r.code,r.model,...r.refs].some(s=>s.toUpperCase().includes(search)));
    if(sort==='cost')result.sort((a,b)=>(b.amount??-1)-(a.amount??-1));
    return result;
  }
  return {group,manual,calc,select,filters,priceFor};
})();
if(typeof module!=='undefined')module.exports=cjBudget;
