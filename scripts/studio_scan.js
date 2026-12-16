// Shared by the standalone page, extension iframe and Node regression tests.
const pcbScan = (() => {
  'use strict';
  const clean = v => typeof v === 'string' ? v.trim() : '';
  const sku = v => /^C[1-9]\d{0,11}$/i.test(clean(v)) ? clean(v).toUpperCase() : '';
  const partClass = v => clean(v) === 'Basic Part' ? '基础库' : clean(v) === 'Extended Part' ? '扩展库' : '';
  const included = v => v === true || clean(v).toLowerCase() === 'yes' ? true :
    v === false || clean(v).toLowerCase() === 'no' ? false : null;
  const specFields=["Supplier Part", "JLCPCB Part Class", "Manufacturer Part", "Value", "Supplier Footprint", "Footprint", "Tolerance", "Temperature Coefficient", "Voltage Rated", "Voltage Rating", "Voltage-Supply(Max)", "Power(Watts)", "Operating Temperature", "Type"];
  // Descriptive only. Neither reference guesses nor tag names authorize a swap.
  const identityFields=['Manufacturer','Brand','品牌','制造商','厂商','制造商型号','型号','MPN','Category','分类','器件类别',
    'Name','Origin Footprint','Package','封装','LCSC Part Name','Function','Description','描述'];
  const refTypes=new Map(Object.entries({R:'电阻',C:'电容',L:'电感',D:'二极管',Q:'晶体管',U:'集成电路',IC:'集成电路',
    J:'连接器',CN:'连接器',LED:'发光二极管',F:'保险丝',SW:'开关',Y:'晶体或振荡器',FB:'磁珠',TP:'测试点'}));
  function identify(ref,attrs,meta={}){
    const text=v=>/^(?:=|[-?]+$|n\/?a$|none$|null$|undefined$|未知$)/i.test(clean(v))?'':clean(v);
    const first=(obj,keys)=>keys.map(k=>text(obj[k])).find(Boolean)||'';
    const d=meta.attributes||{},field=(...keys)=>first(attrs,keys)||first(d,keys);
    const modelKeys=['Manufacturer Part','制造商型号','MPN','型号'];
    const model=field(...modelKeys),local=first(attrs,modelKeys),lib=first(d,modelKeys);
    const brandKeys=['Manufacturer','Brand','品牌','制造商','厂商'];
    const brand=first(attrs,brandKeys)||(local&&lib&&local!==lib?'':first(d,brandKeys));
    const pkg=field('Supplier Footprint','Origin Footprint','Package','封装')||text(meta.packageName);
    const value=field('Value'),name=field('Name')||text(meta.title);
    const tags=Array.isArray(meta.tags)?meta.tags.map(text).filter(Boolean):[];
    const category=field('器件类别','Category','分类')||tags.at(-1);
    const spec=field('LCSC Part Name')||field('Description','描述');
    const kind=(field('Type')+' '+field('Function')+' '+spec).match(/(?:厚膜电阻|薄膜电阻|贴片电阻|陶瓷电容|贴片电容|肖特基二极管|稳压二极管|发光二极管|磁珠|功率电感|降压型|升压型|运算放大器|自恢复保险丝|晶体振荡器|排针|排母)/)?.[0];
    const detail=[name,pkg,value].join(' ');
    const named=[[/二维码|\bQR[-_ ]?CODE\b/i,'二维码标记'],[/\btest[-_ ]point\b/i,'测试点'],
      [/\b(?:mounting|M\d+(?:\.\d+)?)\s*[-_ ]?HOLE(?=\W|_|$)/i,'安装孔'],[/\bPOWER CONN\b/i,'电源连接器'],
      [/\bAUDIO\b.*\bJACK\b/i,'音频插座'],[/\bCHOKE\b/i,'扼流圈'],
      [/\bFERRITE[ _-]+BEAD\b/i,'磁珠'],[/\bRESISTOR\b|^R-?(?:0201|0402|0603|0805|1206)(?=\W|_|$)/i,'电阻'],
      [/^CAP(?:ACITOR)?\b/i,'电容'],[/^DIODE(?=\W|_|$)/i,'二极管'],[/^HEADER\s*\d+X\d+/i,'排针或排母'],
      [/^FAN\s+1X\d+/i,'风扇连接器'],[/^(?:USB[0-9.]* CONN?\b|CONN? USB)/i,'USB 连接器'],[/^CONN? HDMI/i,'HDMI 连接器']].find(([pattern])=>pattern.test(detail))?.[1];
    const unit=/^\d+(?:\.\d+)?\s*(?:p|n|u|µ|μ|m)?F$/i.test(value)?'电容':
      /^\d+(?:\.\d+)?\s*[kKMm]?Ω$/.test(value)?'电阻':/^\d+(?:\.\d+)?\s*(?:n|u|µ|μ|m)?H$/i.test(value)?'电感':'';
    const guess=refTypes.get(clean(ref).toUpperCase().match(/^([A-Z]+)\d+$/)?.[1]);
    return {model,brand,pkg,value,name,category:category||kind||named||unit||guess||'',
      basis:category?'工程分类':kind?'规格描述':named?'名称或封装推测':unit?'单位推测':guess?'位号推测':'类别未知'};
  }
  function board(id, name, rows) {
    if (rows.length > 10000) throw Error('当前版本支持最多 10000 个器件。');
    if (!clean(id)) throw Error('缺少 PCB 文档标识，无法可靠配对。');
    if (!rows.length) throw Error('这张 PCB 没有器件，请检查工程的 pcb 目录中是否还有其他板页。');
    const refs = new Set(), classes = new Map();
    for (const row of rows) {
      row.ref = clean(row.ref).toUpperCase();
      if (!row.ref || refs.has(row.ref)) throw Error('位号空缺或重复，无法可靠配对。');
      refs.add(row.ref);
      if(row.bom===true&&[row.name,row.value].some(v=>/(?:\/\s*(?:NI|NC)|\bDNP|\bDNI|不贴|不装)\s*$/i.test(v||'')))
        row.fitNote='疑似不贴标记，仍按 BOM 计入';
      if (!Number.isFinite(row.x) || !Number.isFinite(row.y)) row.x = row.y = null;
      if (row.sku && row.cls) {
        if (classes.has(row.sku) && classes.get(row.sku) !== row.cls) throw Error('同一料号的库分类冲突，请核对库数据。');
        classes.set(row.sku, row.cls);
      }
    }
    rows.sort((a,b) => a.ref.localeCompare(b.ref,'en',{numeric:true}));
    return {id, name:clean(name) || 'PCB', rows};
  }
  // Fold only the records used by this view. Keep tombstones so that an older
  // ticket or a same-ticket update cannot resurrect a deleted component.
  function logReader(name) {
    const docs = [];
    let doc, head, header = '', body = [], skip = false;
    function wanted(type) {
      if (type === 'DOCHEAD' || type === 'DOCTYPE') return true;
      return doc && (type === 'DELETE_DOC' || (['DEVICE','FOOTPRINT'].includes(doc.kind) && type === 'META') ||
        (doc.kind === 'PCB' && (type === 'COMPONENT' || type === 'ATTR' || type === 'PAD_NET' || type === 'LAYER' || type === 'POLY')));
    }
    function commit(record, raw) {
      const {type} = record;
      if (type === 'DOCHEAD' || type === 'DOCTYPE') {
        const h = JSON.parse(raw);
        doc = {kind:h.docType || h.type, id:h.uuid || h.docUuid || record.id, records:new Map()};
        docs.push(doc);
        return;
      }
      if (type === 'DELETE_DOC') { docs.pop(); doc = null; return; }
      const id = String(record.id ?? type), key = type + '/' + id, ticket = record.ticket ?? 0;
      if (!Number.isSafeInteger(ticket)) throw Error('无法核对日志版本。');
      const last = doc.records.get(key);
      if (last && (last.ticket > ticket || (last.ticket === ticket && !last.value))) return;
      let value = raw ? JSON.parse(raw) : null;
      if (value && (typeof value !== 'object' || Array.isArray(value))) throw Error('器件记录格式异常。');
      if (value && type === 'LAYER') {
        value={layerType:value.layerType,layerId:value.layerId};
      } else if (value && type === 'POLY') {
        value={layerId:value.layerId,path:Array.isArray(value.path)&&value.path.length<=8192?value.path:null};
      } else if (value && type === 'COMPONENT') {
        const {attrs,x,y,layerId,angle}=value;
        value={attrs,x,y,layerId,angle};
      } else if(value && type==='PAD_NET'){
        value={padNet:clean(value.padNet)};
      } else if (value && type === 'ATTR') {
        const {key,parentId,value:field}=value;
        value={key,parentId,value:field};
      } else if (value && type === 'META') {
        const attributes = {};
        for (const k of [...specFields,...identityFields,'Add into BOM']) {
          attributes[k] = value.attributes?.[k];
        }
        value={attributes,source:value.source,tags:value.tags,title:value.title};
      }
      doc.records.set(key,{ticket,type,id,value});
    }
    // Ignore unneeded payloads as soon as their header is complete, even if a
    // single copper fill or BLOB record spans many file chunks.
    function fragment(piece) {
      if (skip) return;
      if (!head) {
        const rest = header + piece;
        const i = rest.indexOf('||');
        if (i < 0) {
          if (rest.length > 1024 * 1024) throw Error('日志头缺少分隔符或过长，请选择 V3 .epcb2。');
          header = rest;
          return;
        }
        head = JSON.parse(rest.slice(0,i));
        header = '';
        if (!wanted(head.type)) { skip = true; return; }
        piece = rest.slice(i+2);
      }
      if (piece) body.push(piece);
    }
    function endLine() {
      if (!head && header.trim()) throw Error('日志记录不完整，请选择已保存的 V3 .epcb2。');
      if (head && !skip) {
        const raw = body.join('').trim();
        commit(head, raw.endsWith('|') ? raw.slice(0,-1).trim() : raw);
      }
      head = null; header = ''; body = []; skip = false;
    }
    function push(text) {
      let pos = 0;
      for (;;) {
        const end = text.indexOf('\n',pos);
        if (end < 0) { if (pos < text.length) fragment(text.slice(pos)); return; }
        fragment(text.slice(pos,end));
        endLine();
        pos = end+1;
      }
    }
    return {push, finish(){endLine(); return inventory(docs,name)}};
  }
  function parse(text,name) {
    const reader=logReader(name);
    reader.push(text);
    return reader.finish();
  }
  async function parseFile(file, progress=()=>{}, cancelled=()=>false) {
    if (!file.name.toLowerCase().endsWith('.epcb2')) {
      if (/\.eprj3$/i.test(file.name)) throw Error('这是工程索引。请拖入工程目录，或打开旁边的 pcb 文件夹选择 .epcb2。');
      throw Error('暂不能读取该格式。请从目录化工程的 pcb 文件夹选择 .epcb2，压缩包请先解压。');
    }
    if (!file.size) throw Error('所选文件为空。请检查板页是否已保存。');
    const reader=logReader(file.name), decoder=new TextDecoder('utf-8',{fatal:true});
    const chunkSize=1024*1024;
    for (let offset=0; offset<file.size; offset+=chunkSize) {
      if (cancelled()) return null;
      const end=Math.min(offset+chunkSize,file.size);
      const bytes=await file.slice(offset,end).arrayBuffer();
      if (cancelled()) return null;
      if (bytes.byteLength!==end-offset) throw Error('文件读取不完整，请重新选择已保存的副本。');
      reader.push(decoder.decode(bytes,{stream:end<file.size}));
      progress(end,file.size);
    }
    return reader.finish();
  }
  function geometry(pcb){
    const records=[...pcb.records.values()].filter(r=>r.value);
    const layers=new Set(records.filter(r=>r.type==='LAYER'&&r.value.layerType==='OUTLINE'&&r.value.layerId!=null).map(r=>r.value.layerId));
    if(!layers.size)layers.add(11);
    const paths=records.filter(r=>r.type==='POLY'&&layers.has(r.value.layerId));
    const fallback=outline_reason=>({outline:null,outline_reason});
    if(paths.length!==1)return fallback(paths.length?'MULTIPLE_OUTLINES':'NO_OUTLINE');
    const p=paths[0].value.path;
    if(!Array.isArray(p)||!p.length)return fallback('UNSUPPORTED_PATH');
    const num=v=>typeof v==='number'&&Number.isFinite(v);
    let pts=null;
    if(p[0]==='R'&&p.length===7&&p.slice(1).every(num)){
      const [,x,y,w,h,rot,radius]=p;
      if(w>0&&h>0&&radius>=0){
        const r=Math.min(radius,w/2,h/2),loc=[];
        if(r<=1e-6)loc.push([0,0],[w,0],[w,-h],[0,-h],[0,0]);
        else{
          for(const [cx,cy,a0,a1] of [[w-r,-r,90,0],[w-r,-h+r,0,-90],[r,-h+r,-90,-180],[r,-r,180,90]])
            for(let k=0;k<=6;k++){const a=(a0+(a1-a0)*k/6)*Math.PI/180;loc.push([cx+r*Math.cos(a),cy+r*Math.sin(a)])}
          loc.push(loc[0]);
        }
        const rad=rot*Math.PI/180,c=Math.cos(rad),s=Math.sin(rad);
        pts=loc.map(([px,py])=>[x+px*c-py*s,y+px*s+py*c]);
      }
    }else if(p.length>=5&&num(p[0])&&num(p[1])){
      pts=[[p[0],p[1]]];
      for(let i=2;i<p.length;){
        const cmd=p[i];
        if(cmd==='L'){
          i++;if(i+1>=p.length||!num(p[i])||!num(p[i+1])){pts=null;break}
          while(i+1<p.length&&num(p[i])&&num(p[i+1])){pts.push([p[i],p[i+1]]);i+=2}
        }else if(cmd==='ARC'&&i+3<p.length&&num(p[i+1])&&num(p[i+2])&&num(p[i+3])){
          const deg=p[i+1],x2=p[i+2],y2=p[i+3],[x1,y1]=pts.at(-1),dx=x2-x1,dy=y2-y1,chord=Math.hypot(dx,dy);
          if(!(Math.abs(deg)>0&&Math.abs(deg)<360)){pts=null;break}
          if(chord<1e-9)pts.push([x2,y2]);
          else{
            const rad=deg*Math.PI/180,t=Math.tan(rad/2);
            if(Math.abs(t)<1e-9){pts=null;break}
            const h=(chord/2)/t,cx=(x1+x2)/2-dy/chord*h,cy=(y1+y2)/2+dx/chord*h,r=Math.hypot(x1-cx,y1-cy),a0=Math.atan2(y1-cy,x1-cx);
            const steps=Math.max(4,Math.min(24,Math.ceil(Math.abs(deg)/15)));
            for(let k=1;k<steps;k++){const a=a0+rad*k/steps;pts.push([cx+r*Math.cos(a),cy+r*Math.sin(a)])}
            pts.push([x2,y2]);
          }
          i+=4;
        }else{pts=null;break}
      }
    }
    if(!pts||pts.length<4)return fallback('UNSUPPORTED_PATH');
    if(Math.hypot(pts[0][0]-pts.at(-1)[0],pts[0][1]-pts.at(-1)[1])>0.1)return fallback('OPEN_OR_DEGENERATE');
    pts[pts.length-1]=pts[0];
    let area=0;
    for(let i=1;i<pts.length;i++)area+=pts[i-1][0]*pts[i][1]-pts[i-1][1]*pts[i][0];
    if(Math.abs(area)<1e-6)return fallback('OPEN_OR_DEGENERATE');
    return {outline:pts.flatMap(([x,y])=>[+x.toFixed(4),+y.toFixed(4)]),outline_reason:null};
  }
  function inventory(docs,name) {
    const pcbs = docs.filter(d => d.kind === 'PCB');
    if (pcbs.length !== 1) throw Error('请选择只包含一个 PCB 文档的 .epcb2 文件。');
    const libraryFP=new Map(),packageNames=new Map();
    for(const d of docs)if(d.kind==='FOOTPRINT')for(const {value} of d.records.values()){
      const source=String(value?.source||'').match(/^([a-f0-9]{32})\|0819f05c4eef4c71ace90d822a990e87$/);
      packageNames.set(d.id,clean(value?.title));
      libraryFP.set(d.id,libraryFP.has(d.id)?'':source?.[1]||'');
    }
    const [pcb] = pcbs, devices = new Map(), attrs = new Map(), duplicates=new Map();
    for (const d of docs) if (d.kind === 'DEVICE') {
      for (const {value} of d.records.values()) if (value) {
        if (!d.id || devices.has(d.id)) throw Error('器件库记录身份不唯一。');
        devices.set(d.id,value);
      }
    }
    for (const {type,value:a} of pcb.records.values()) if (type === 'ATTR' && a &&
        ['Designator','Device','DeviceName','Add into BOM',...specFields,...identityFields].includes(a.key)) {
      if (!attrs.has(a.parentId)) attrs.set(a.parentId, Object.create(null));
      const target = attrs.get(a.parentId);
      if (Object.hasOwn(target,a.key) && target[a.key] !== a.value) {
        if (a.key==='Designator') throw Error('同一器件存在多个位号，无法可靠配对。');
        if(!duplicates.has(a.parentId))duplicates.set(a.parentId,new Set());
        duplicates.get(a.parentId).add(a.key);
      }
      target[a.key] = a.value;
    }
    const rows = [],passives=[],pads=new Map();
    for(const {type,id,value} of pcb.records.values())if(type==='PAD_NET'&&value){
      let entry;
      try{entry=JSON.parse(id)}catch{continue}
      if(!Array.isArray(entry)||entry.length!==4||entry[0]!=='PAD_NET')continue;
      const [,parent,pin]=entry;
      if(!pads.has(parent))pads.set(parent,[]);
      pads.get(parent).push([String(pin),value.padNet]);
    }
    for (const {type,id,value:v} of pcb.records.values()) if (type === 'COMPONENT' && v) {
      const a = {...v.attrs,...attrs.get(id)};
      const duplicate=duplicates.get(id);
      if(duplicate)for(const k of duplicate)delete a[k];
      const linked = a.DeviceName && JSON.parse(a.DeviceName)?.uuid;
      if (linked && a.Device && linked !== a.Device) throw Error('器件库 UUID 冲突。');
      const deviceId = a.Device || linked;
      const meta=devices.get(deviceId)||{},d=meta.attributes||{};
      const localCode=sku(a['Supplier Part']),libCode=sku(d['Supplier Part']);
      const mismatch=localCode && libCode && localCode!==libCode;
      const reason=[duplicate?'重复属性冲突 · '+[...duplicate].join('、'):'',
        mismatch?'料号冲突 · PCB '+localCode+' / 库 '+libCode:''].filter(Boolean).join(' · ');
      // Quarantine ambiguous records in file inventory only. Never pick a winner
      // for pricing, passive comparisons, or A/B savings.
      const code = reason?'':sku(a['Supplier Part'] ?? d['Supplier Part']);
      const cls = code && code===libCode ? partClass(a['JLCPCB Part Class'] ?? d['JLCPCB Part Class']) : '';
      const ref=clean(a.Designator).toUpperCase();
      if(/^[RC]\d+$/.test(ref)&&code&&code===sku(d['Supplier Part'])){
        const specs=Object.fromEntries(specFields.map(k=>[k,clean(d[k])]));
        const conflict=specFields.some(k=>a[k]!=null&&clean(a[k])!==specs[k]);
        passives.push({ref,sku:code,attrs:specs,libraryFP:libraryFP.get(specs.Footprint)||'',conflict,pads:(pads.get(id)||[]).sort()});
      }
      const description=identify(ref,a,reason?{}:{...meta,packageName:packageNames.get(a.Footprint||d.Footprint)});
      rows.push({ref:a.Designator,sku:code,cls,...description,...(reason?{conflict:reason}:{}),
        bom:duplicate?.has('Add into BOM')?null:included(a['Add into BOM'] ?? d['Add into BOM']), x:v.x, y:v.y, layer:v.layerId, angle:v.angle});
    }
    return {...board(pcb.id, name, rows),...geometry(pcb),passives};
  }
  function hostReady(api) {
    return typeof api?.dmt_SelectControl?.getCurrentDocumentInfo==='function' &&
      typeof api?.dmt_Project?.getCurrentProjectInfo==='function' && typeof api?.pcb_PrimitiveComponent?.getAll==='function';
  }
  async function live(api) {
    if (!hostReady(api)) throw Error('未获取完整的 EDA 读取接口。');
    async function identity() {
      const doc = await api.dmt_SelectControl.getCurrentDocumentInfo();
      if (doc?.documentType !== 3 || !doc.uuid || !doc.tabId) throw Error('请先打开目标 PCB 编辑页。');
      const project = await api.dmt_Project.getCurrentProjectInfo();
      if (!project?.uuid || project.uuid !== doc.parentProjectUuid) throw Error('无法核实当前工程和 PCB 的归属。');
      return {doc, project, key: JSON.stringify([project.uuid,doc.uuid,doc.tabId])};
    }
    const start = await identity();
    const components = await api.pcb_PrimitiveComponent.getAll();
    if (!Array.isArray(components)) throw Error('宿主未返回器件清单。');
    const rows = components.map(c => {
      const extra = c.getState_OtherProperty() || {};
      const code = sku(c.getState_SupplierId()), other = sku(extra['Supplier Part']);
      if (code && other && code !== other) throw Error('器件供应商料号冲突。');
      return {ref:c.getState_Designator(), sku:code || other, cls:partClass(extra['JLCPCB Part Class']),
        ...identify(c.getState_Designator(),{...extra,'Manufacturer Part':clean(c.getState_ManufacturerId())||extra['Manufacturer Part'],
          Manufacturer:clean(c.getState_Manufacturer?.())||extra.Manufacturer,Name:clean(c.getState_Name?.())||extra.Name},
          {packageName:extra.Footprint}), bom:included(c.getState_AddIntoBom()), x:c.getState_X(),
        y:c.getState_Y(), layer:c.getState_Layer(), angle:c.getState_Rotation()};
    });
    if ((await identity()).key !== start.key) throw Error('读取期间切换了工程或文档，已丢弃结果。');
    return {...board(start.doc.uuid, start.project.friendlyName, rows),projectId:start.project.uuid,tabId:start.doc.tabId};
  }
  function issues(p) {
    if (!p || p.bom === false) return [];
    if (p.conflict) return ['属性冲突'];
    const result = [];
    if (p.fitNote) result.push('核对贴装');
    if (!p.sku) result.push('缺有效料号');
    if (!p.cls) result.push('缺库分类');
    if (p.bom == null) result.push('BOM 状态未知');
    return result;
  }
  const missing = p => issues(p).length > 0;
  // A group is a purchasing identity, never a claim of electrical equivalence.
  function bySku(first, second) {
    const a = summary(first).groups, b = second ? summary(second).groups : new Map();
    const result = [];
    for (const code of new Set([...a.keys(), ...b.keys()])) {
      const before = a.get(code) || [], after = b.get(code) || [];
      const state = !second ? (before.length === 1 ? '单件' : '共用') :
        !before.length ? '新增' : !after.length ? '消失' :
        before.length > after.length ? '减少仍用' : before.length < after.length ? '用量增加' : '数量相同';
      result.push({code, before, after, state});
    }
    const priority = row => second ? ['消失','新增','减少仍用','用量增加','数量相同'].indexOf(row.state) : row.before.length;
    return result.sort((l,r)=>priority(l)-priority(r) || l.code.localeCompare(r.code,'en',{numeric:true}));
  }
  function summary(b) {
    const groups = new Map();
    for (const p of b.rows) if (p.bom === true && p.sku && p.cls === '扩展库') {
      if (!groups.has(p.sku)) groups.set(p.sku, []);
      groups.get(p.sku).push(p.ref);
    }
    return {groups, unknown:b.rows.filter(missing).length, excluded:b.rows.filter(p=>p.bom===false).length};
  }
  function compare(a,b) {
    if (a.id !== b.id) throw Error('PCB 文档 UUID 不同，已拒绝跨板对比。');
    const left = new Map(a.rows.map(p=>[p.ref,p])), right = new Map(b.rows.map(p=>[p.ref,p]));
    const changed = new Map(), unresolved = new Set();
    for (const ref of new Set([...left.keys(),...right.keys()])) {
      const x = left.get(ref), y = right.get(ref);
      const flags = [];
      if (!x || !y) flags.push(x?'移除':'新增');
      else {
        if (x.sku && y.sku && x.sku !== y.sku) flags.push('换料');
        if (x.cls !== y.cls) flags.push('库别');
        if (x.bom !== y.bom) flags.push('BOM');
        if (['x','y','layer','angle'].some(k=>Number.isFinite(x[k]) && Number.isFinite(y[k]) && x[k]!==y[k])) flags.push('位置或角度');
      }
      if ((x && missing(x)) || (y && missing(y))) unresolved.add(ref);
      if (flags.length) changed.set(ref, flags);
    }
    const old = summary(a).groups, current = summary(b).groups;
    const gone = [...old.keys()].filter(k=>!current.has(k)), added = [...current.keys()].filter(k=>!old.has(k));
    return {changed, unresolved, gone, added, net:unresolved.size ? null : gone.length-added.length};
  }
  function encodeCsv(rows) {
    const quote=v=>{let s=String(v??'');if(typeof v==='string' && /^[\s\u0000-\u001f]*[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
    return '\uFEFF'+rows.map(r=>r.map(quote).join(',')).join('\r\n');
  }
  function groupCsv(groups, compareMode) {
    const header = compareMode ? ['扩展料号','A 数量','A 位号','B 数量','B 位号','已知记录变化'] : ['扩展料号','数量','位号','使用情况'];
    return encodeCsv([header,...groups.map(g=>[g.code,g.before.length,g.before.join('、'),
      ...(compareMode?[g.after.length,g.after.join('、')]:[]),g.state])]);
  }
  function csv(visible, status) {
    const labels=['料号','库别','型号','品牌','器件类别','类别依据','封装','标称值','工程名称','冲突明细','装配提示','计入 BOM','X (mil)','Y (mil)','层','角度 (°)'];
    const fields=p=>[p?.sku,p?.cls,p?.model,p?.brand,p?.category,p?.basis,p?.pkg,p?.value,p?.name,p?.conflict,p?.fitNote,p?.bom,p?.x,p?.y,p?.layer,p?.angle];
    const rows=[['位号',...labels.map(s=>'A '+s),...labels.map(s=>'B '+s),'状态'],
      ...visible.map(r=>[r.ref,...fields(r.x),...fields(r.y),status(r)])];
    return encodeCsv(rows);
  }
  return {parse, parseFile, hostReady, live, summary, compare, missing, issues, bySku, groupCsv, csv, encodeCsv};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = pcbScan;
