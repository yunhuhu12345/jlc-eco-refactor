const assert=require('node:assert/strict');
const chat=require('../scripts/studio_chat.js');
assert.deepEqual(chat.limits([{net:'VIN',value:'12.6'},{net:'RAW',value:''}]),{VIN:12.6});
for(const value of ['0','1000','no','Infinity'])assert.throws(()=>chat.limits([{net:'VIN',value}]));
assert.equal(chat.reason('DIVIDER_TOPOLOGY_UNVERIFIED'),'反馈网络未通过核验');
assert.equal(chat.reason('未知'), '未知');
assert.match(chat.estimate({model:'模拟',elapsed_ms:1200,total_tokens:123,estimated_cost_cny:.003}),/1.2 秒 · 123 Token · 参考 ¥0.003/);
assert.match(chat.estimate({model:'模拟',elapsed_ms:1}),/费用未知/);
assert.match(chat.estimate({model:'本地',elapsed_ms:1,total_tokens:0,estimated_cost_cny:0}),/0 Token · 参考 ¥0/);
