// Execute the real paired approval page with the archived Rev.B plan and local quotes.
const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync(0, 'utf8');
const nodes = new Map();
const node = () => ({
  children: [], style: {}, value: '', firstElementChild: {firstChild: {nodeType: 3}},
  append(...items) { this.children.push(...items) },
  before() {}, after(item) { nodes.set(item.id, item) }, setAttribute() {}, addEventListener() {}, focus() {},
  querySelectorAll: () => [], showModal() { this.open = true }, close() { this.open = false },
});
function get(key) {
  if (!nodes.has(key)) nodes.set(key, node());
  return nodes.get(key);
}
get('payload').textContent = html.split('id="payload" type="application/json">')[1].split('</script>')[0];
let rows = [];
Object.defineProperty(get('list'), 'innerHTML', {set(s) {
  rows = Array.from(s.matchAll(/data-idx="(\d+)"/g), ([_, idx]) => {
    const main = node();
    return {dataset: {idx}, main, querySelector: key => key === '.item-main' ? main : null};
  });
}});
const doc = {
  getElementById: get, createElement: node, addEventListener() {}, querySelector: () => null,
  querySelectorAll: selector => selector === '#list .item[data-idx]' ? rows : [],
};
const store = {getItem(k) {return this[k]}, setItem(k, v) {this[k] = v}};
const prices = {C49375221:.47, C89358:.20, C25967:.012, C23231:.012, C25804:.008,
                C22809:.008, C14663:.011, C3015156:.015, C15849:.028};
async function fetchQuote(route) {
  assert.equal(route, 'review/prices');
  const items = Object.entries(prices).map(([code, reference]) => ({code, reference}));
  items.push({code:'C466768', issue:'缺价'});
  return {ok:true, json:async()=>({items})};
}
const script = html.split('<script>')[1].split('</script>')[0];
new Function('document', 'fetch', 'sessionStorage', 'location', 'setTimeout', script)(
  doc, fetchQuote, store, {pathname:'/fixture/review'}, ()=>0);
const tags = () => rows.map(r=>r.main.children.at(-1)).filter(Boolean);
const helpers = () => tags().flatMap(tag=>tag.children).filter(btn=>btn.textContent==='补 C466768 原价');
const change = (id,value) => { get(id).value=value; get(id).onchange() };
const toggle = idx => get('list').onclick({target:{closest: s =>
  s==='[data-idx]' ? {dataset:{idx}} : s==='[data-toggle]' ? {} : null}});
const subtitle = () => get('feeBlock').children.at(-1).textContent;

(async()=>{
  assert.equal(get('fee').textContent, '¥40');
  toggle(0); toggle(1); // Only C1 is missing from the five C466768 positions.
  assert.equal(get('fee').textContent, '¥0');
  assert.match(subtitle(), /勾齐 C1 再省 ¥20/);
  assert.doesNotMatch(get('priceTotal').textContent, /C20|C21/);
  change('revMode','hand_solder'); assert.equal(get('fee').textContent,'待查单价');
  assert.doesNotMatch(subtitle(), /勾齐/);
  toggle(1); toggle(0);
  change('revMode','jlc_smt');
  await get('fetchReviewPrices').onclick();
  assert.match(get('priceTotal').textContent, /3\/8/);
  assert.match(subtitle(), /3\/8/);
  get('executeCopy').onclick();
  assert.match(get('modalBody').innerHTML, /3\/8/);
  get('cancel').onclick();
  assert.equal(helpers().length, 5);
  get('search').value='C466768'; get('search').oninput();
  assert.equal(helpers().length, 5, 'search must preserve price controls');
  let stopped = false;
  helpers()[0].onclick({preventDefault(){}, stopPropagation(){stopped=true}});
  assert.ok(stopped);
  for (const value of ['', '-1', 'x', '100001']) {
    get('manualSkuPrice').value=value; get('ok').onclick();
    assert.ok(get('dialog').open); assert.match(get('manualPriceErr').textContent,/有效单价/);
  }
  get('manualSkuPrice').value='0.035'; get('ok').onclick();
  assert.equal(get('fee').textContent,'¥40.39');
  assert.doesNotMatch(subtitle(), /3\/8/);
  assert.match(subtitle(), /含手动补价/);
  assert.equal(tags().filter(t=>t.textContent.includes('含手动补价')).length,5);
  toggle(0); toggle(1);
  assert.match(subtitle(), /勾齐 C1 再省 ¥20/);
  toggle(1); toggle(0);
  change('revMode','hand_solder'); assert.equal(get('fee').textContent,'¥0.390');
  get('save').onclick();
  assert.match(get('modalBody').innerHTML, /手焊免换料费/);
  assert.doesNotMatch(get('modalBody').innerHTML, /预计节省换料费/);
  get('cancel').onclick();
  get('feeBlock').onclick();
  assert.match(get('modalTitle').textContent, /手焊.*SMT/);
  get('cancel').onclick();
  get('revBoards').value='100'; get('revBoards').oninput();
  for (const value of ['0','-1','1.75','','1000001']) {
    get('revBoards').value=value; get('revBoards').oninput(); get('revBoards').onchange();
    assert.equal(String(get('revBoards').value),'100');
    assert.equal(get('fee').textContent,'¥39.00');
  }
  get('revBoards').value='1'; get('revBoards').oninput();
  await get('fetchReviewPrices').onclick();
  assert.equal(get('fee').textContent,'¥0.390','a missing public quote must not erase a manual price');
  get('closeSearch').onclick();
  assert.equal(tags().length,9);
  prices.C89358=90;
  await get('fetchReviewPrices').onclick();
  assert.match(get('priceTotal').textContent,/倒亏/);
  assert.equal(get('fee').style.color,'#b72e30');
  // An extra unchanged instance keeps that feeder in use even after selecting C1.
  const payload = JSON.parse(get('payload').textContent);
  payload.bom.push([['test','extra','Cextra'],['C466768','Extended Part']]);
  get('payload').textContent = JSON.stringify(payload);
  new Function('document', 'fetch', 'sessionStorage', 'location', 'setTimeout', script)(
    doc, fetchQuote, {getItem:()=>null}, {pathname:'/extra/review'}, ()=>0);
  toggle(0); toggle(1);
  assert.doesNotMatch(subtitle(), /再省/);
  await get('fetchReviewPrices').onclick();
  helpers()[0].onclick({preventDefault(){}, stopPropagation(){}});
  get('manualSkuPrice').value='0'; get('ok').onclick();
  await get('fetchReviewPrices').onclick();
  assert.match(subtitle(), /含手动补价/);
  assert.equal(get('fee').textContent, '-¥0.044');
})().catch(e=>{console.error(e); process.exitCode=1});
