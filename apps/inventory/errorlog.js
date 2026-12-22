// 管理员的系统错误日志：API 进程最近的失败（时间、方法、接口模板、状态码、错误编号）。
// 默认只列需要排查的报错；密码错误、登录过期、并发冲突等正常拒绝（expected）要在筛选里选择才显示。
// 与「操作记录」不同，这里不是业务操作，只用于按成员反馈的错误编号追查问题。
import {$, api, admin, notify, title, esc, showError} from './ui.js'

const clock=at=>new Date(at).toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
const lineOf=f=>`${clock(f.at)}  ${f.status}  ${f.method} ${f.route}  错误编号 ${f.request_id}`
const groups={'':'需要排查的报错','expected':'正常拒绝','all':'全部记录'}

export async function errorLog(show,navigate){
  if(!admin())return navigate('tasks')
  let list=await api('/admin/errors'), loaded=Date.now(), busy=false
  if(!show(title('DIAGNOSTICS','错误日志','需要排查的系统报错，可按成员反馈的错误编号查找。','<button id="errlog-refresh">刷新</button>')+
    `<p class="info">密码错误、登录过期、多人同时修改和操作过快属于正常拒绝，默认不显示，可在筛选中查看。两类各保留最近 200 条，服务重启或更新后清空。记录只有时间、方法、接口模板、状态码和错误编号，不含提交内容和账号。仓库、地点和账号的业务操作请看「操作记录」。</p>
    <div class="errlog-tools"><input type="search" id="errlog-q" placeholder="按错误编号或接口搜索" aria-label="按错误编号或接口搜索" autocomplete="off">
      <select id="errlog-status" aria-label="按类别或状态筛选"></select><small class="muted" id="errlog-count"></small></div>
    <p class="error" id="errlog-error"></p>
    <div class="panel"><table class="errlog"><thead><tr><th>时间</th><th>状态</th><th>方法与接口</th><th>错误编号</th><th></th></tr></thead><tbody id="errlog-rows"></tbody></table></div>`))return
  const q=$('#errlog-q'), pick=$('#errlog-status')
  // 筛选项：报错、正常拒绝、全部，再加上列表里出现过的具体状态码。
  const fillStatus=()=>{
    const now=pick.value, codes=[...new Set(list.map(f=>f.status))].sort((a,b)=>a-b)
    pick.innerHTML=[...Object.entries(groups),...codes.map(c=>[String(c),'HTTP '+c])].map(([v,l])=>`<option value="${v}">${l}</option>`).join('')
    pick.value=[...pick.options].some(o=>o.value===now)?now:''
  }
  // 默认视图里按完整编号搜索时，正常拒绝也能找到。
  const byId=(term,f)=>term.length>=8&&f.request_id.toLowerCase().startsWith(term)
  const render=()=>{
    const term=q.value.trim().toLowerCase().replace(/^错误编号\s*/,''), s=pick.value
    const rows=list.filter(f=>(!term||f.request_id.toLowerCase().includes(term)||f.route.toLowerCase().includes(term))
      &&(s==='all'||(s?s==='expected'?f.expected:f.status===+s:!f.expected||byId(term,f))))
    $('#errlog-count').textContent=`显示 ${rows.length} 条 · 读取于 ${clock(loaded).slice(11)}`
    $('#errlog-rows').innerHTML=rows.map(f=>`<tr><td>${esc(clock(f.at))}</td><td class="s${String(f.status)[0]}"><b>${f.status}</b></td>
      <td><code>${esc(f.method)} ${esc(f.route)}</code></td><td><code>${esc(f.request_id)}</code></td>
      <td><button type="button" data-copy="${esc(f.request_id)}">复制</button></td></tr>`).join('')
      ||`<tr><td colspan="5" class="empty">${term||s?'没有匹配的记录':'没有需要排查的报错'}</td></tr>`
  }
  q.oninput=render
  pick.onchange=render
  $('#errlog-refresh').onclick=async e=>{
    const b=e.currentTarget
    if(busy)return
    busy=true;b.disabled=true;$('#errlog-error').textContent=''
    try{list=await api('/admin/errors');loaded=Date.now();fillStatus();render()}
    catch(err){showError($('#errlog-error'),err)}
    finally{busy=false;b.disabled=false}
  }
  $('#errlog-rows').onclick=async e=>{
    const id=e.target.closest('[data-copy]')?.dataset.copy
    const f=id&&list.find(x=>x.request_id===id)
    if(!f)return
    try{await navigator.clipboard.writeText(lineOf(f));notify('已复制错误信息。')}
    catch{notify('浏览器不允许复制，请手动选择错误编号。')}
  }
  fillStatus()
  render()
}
