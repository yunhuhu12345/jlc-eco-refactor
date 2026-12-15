async function sendTask(name,payload){
  const response=await fetch(name,{method:'POST',headers:{'Content-Type':'application/json','X-Cunjin':'1'},body:JSON.stringify(payload)});
  const result=await response.json();
  if(!response.ok)throw Object.assign(Error(result.error||'会话已结束，请重新启动寸金。'),{detail:result.detail||result.code});
  return result;
}
