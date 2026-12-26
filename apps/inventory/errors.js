// 前端错误中心：统一提示、最近错误列表、复制和反馈。只记录原因、时间、状态码、错误编号和去掉编号的接口模板，
// 不记录令牌、密码、请求正文、完整地址或查询参数。列表只存在本标签页的 sessionStorage，关闭标签页即清空。
import {esc, state, dialog} from './ui.js'

const KEY='hub-errors', MAX=30, SAME=10000
const pageNames={tasks:'任务',stock:'库存',needs:'需求',make:'制造',ship:'运输',aim:'炮击',list:'仓库管理',detail:'仓库详情',archive:'操作记录',
  accounts:'账号管理',errors:'错误日志',feedback:'反馈',guide:'操作手册',items:'物品自定义',devices:'同步工具与设备',case:'CASE'}
const kinds={api:'接口错误',network:'网络错误',timeout:'请求超时',script:'页面脚本错误',refresh:'后台刷新失败'}

let log=[]
try{log=JSON.parse(sessionStorage.getItem(KEY)||'[]').filter(x=>x&&x.id)}catch{log=[]}
const keep=()=>{try{sessionStorage.setItem(KEY,JSON.stringify(log))}catch{}}

/** 去掉地址、令牌和长串，截短。错误信息来自浏览器或本站，不含请求正文，但仍按最坏情况处理。 */
export function scrub(text,limit=240){
  return String(text??'').replace(/[a-z][a-z0-9+.-]*:\/\/[^\s'"）)]+/gi,'[地址]').replace(/\b(?:fh[a-z]_|Bearer\s+)[^\s'"]+/gi,'[凭据]')
    .replace(/[A-Za-z0-9_\-+/=]{28,}/g,'[已隐藏]').replace(/\s+/g,' ').trim().slice(0,limit)
}
const clock=at=>new Date(at).toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
const zone=()=>{const m=-new Date().getTimezoneOffset();return 'UTC'+(m<0?'-':'+')+Math.floor(Math.abs(m)/60)+(m%60?':'+String(Math.abs(m)%60).padStart(2,'0'):'')}

/** 把任意异常整理成一条记录；同一个异常只记一次，相同错误 10 秒内合并计数。 */
export function logError(e,kind){
  if(e?.logId){const old=log.find(x=>x.id===e.logId);if(old)return old}
  const at=e?.at||Date.now()
  const entry={id:Math.random().toString(36).slice(2,10),at,count:1,page:pageNames[state.page]||state.page||'',
    kind:kind||e?.kind||(e?.status?'api':'script'),message:scrub(e?.message||e||'未知错误',300),
    status:e?.status||0,code:scrub(e?.code||'',60),requestId:/^[0-9a-f-]{8,64}$/i.test(e?.requestId||'')?e.requestId:'',
    method:e?.method||'',route:e?.route||'',where:scrub(e?.where||'',120)}
  const sig=[entry.kind,entry.status,entry.code,entry.route,entry.message].join('|')
  const same=log.find(x=>x.sig===sig&&at-x.last<SAME&&!entry.requestId)
  if(same){same.count++;same.last=at;keep();if(e&&typeof e==='object')e.logId=same.id;return same}
  Object.assign(entry,{sig,last:at})
  log.unshift(entry)
  log.length=Math.min(log.length,MAX)
  keep()
  if(e&&typeof e==='object')try{e.logId=entry.id}catch{}
  return entry
}

/** 可复制、可写进反馈的纯文本，不带任何提交内容。 */
export function reportText(x){
  return ['Foxhole Hub 错误信息',`时间：${clock(x.at)}（${zone()}）${x.count>1?`，${x.count} 次`:''}`,x.page&&`页面：${x.page}`,`类型：${kinds[x.kind]||x.kind}`,`原因：${x.message}`,
    x.status?`HTTP 状态：${x.status}`:'HTTP 状态：无（请求未到达服务器或没有响应）',x.requestId?`错误编号：${x.requestId}`:'错误编号：无',
    x.route&&`接口：${x.method} ${x.route}`,x.code&&`错误码：${x.code}`,x.where&&`位置：${x.where}`].filter(Boolean).join('\n')
}
/** 一行摘要：时间 · HTTP 状态 · 错误编号。 */
export const metaText=x=>[clock(x.at).slice(11),x.status?'HTTP '+x.status:kinds[x.kind],x.requestId?'编号 '+x.requestId.slice(0,12):x.kind==='api'?'无错误编号':''].filter(Boolean).join(' · ')

async function copy(text,button){
  let ok=false
  try{await navigator.clipboard.writeText(text);ok=true}catch{
    // 剪贴板接口不可用时（非安全上下文或被拒绝）退回到选中文本。
    const area=Object.assign(document.createElement('textarea'),{value:text,readOnly:true,className:'err-copy'})
    ;(button?.closest('dialog')||document.body).append(area);area.select()
    try{ok=document.execCommand('copy')}catch{}
    area.remove()
  }
  if(button){const was=button.textContent;button.textContent=ok?'已复制':'复制失败，请手动选择';setTimeout(()=>button.textContent=was,1800)}
}

// 弹出提示。打开弹窗时页面其他部分不可点，提示框移到当前弹窗里，关闭弹窗后再放回页面。
let box, alertNode, current=null
function host(){
  const top=[...document.querySelectorAll('dialog[open]')].pop()
  const target=top||document.body
  if(box.parentNode!==target)target.append(box)
}
export function showAlert(e){
  const x=logError(e)
  if(e&&typeof e==='object')try{e.reported=true}catch{}
  current=x
  host()
  alertNode.innerHTML=`<div class="err-main"><b>${esc(x.message)}${x.count>1?` <small>×${x.count}</small>`:''}</b><small class="err-meta" title="${esc(x.requestId)}">${esc(metaText(x))}</small></div>
    <div class="err-acts"><button type="button" data-err-copy>复制</button><button type="button" data-err-feedback>反馈</button><button type="button" data-err-list>最近错误${log.length>1?` (${log.length})`:''}</button></div>
    <button type="button" class="icon err-close" data-err-close aria-label="关闭提示">×</button>`
  alertNode.hidden=false
  return x
}
const hideAlert=()=>{alertNode.hidden=true;current=null}

/** 在表单里显示错误：原因加上一行时间、状态码和编号，可打开详情。 */
export function formError(node,e){
  if(!node)return
  const x=logError(e)
  if(e&&typeof e==='object')try{e.reported=true}catch{}
  node.innerHTML=`${esc(x.message)}<small class="err-meta">${esc(metaText(x))} <button type="button" class="link" data-err-open="${x.id}">详情与反馈</button></small>`
}

// 错误中心用独立的弹窗，叠在当前弹窗之上，不会清掉正在编辑的内容。
let center
function openCenter(focus=''){
  hideAlert()
  center.innerHTML=`<div class="modal-head"><h2 id="err-title">最近的错误</h2><button class="icon" data-err-x aria-label="关闭">×</button></div>
    <p class="sub">只保存在本标签页，最多 ${MAX} 条，关闭标签页后清空。不含密码、令牌、提交的内容和完整地址。反馈时附上错误编号，管理员可以据此查找服务器记录。</p>
    <div class="err-list">${log.length?log.map(x=>`<div class="err-item${x.id===focus?' on':''}" data-id="${x.id}"><div><b>${esc(x.message)}${x.count>1?` <small>×${x.count}</small>`:''}</b>
      <small class="err-meta">${esc(clock(x.at))} · ${esc(kinds[x.kind]||x.kind)}${x.status?' · HTTP '+x.status:''}${x.page?' · '+esc(x.page):''}</small>
      ${x.route?`<small class="err-meta">${esc(x.method+' '+x.route)}${x.code?' · '+esc(x.code):''}</small>`:''}
      <small class="err-meta err-id">${x.requestId?'错误编号 '+esc(x.requestId):'无错误编号（请求没有到达服务器或不是接口错误）'}</small></div>
      <div class="err-acts"><button type="button" data-err-copy="${x.id}">复制</button><button type="button" data-err-feedback="${x.id}">反馈</button></div></div>`).join(''):'<p class="muted">本标签页还没有记录到错误。</p>'}</div>
    <div class="footer">${log.length?'<button type="button" data-err-clear>清空列表</button>':''}<button type="button" class="primary" data-err-x>关闭</button></div>`
  center.setAttribute('aria-labelledby','err-title')
  if(!center.open)center.showModal()
  center.querySelector(`.err-item[data-id="${focus}"]`)?.scrollIntoView({block:'nearest'})
}

/** 反馈表单预先填好错误信息，由用户补充、确认后才提交。 */
function openFeedback(x){
  hideAlert()
  const {api}=uiApi
  center.innerHTML=`<div class="modal-head"><h2 id="err-title">反馈这个错误</h2><button class="icon" data-err-x aria-label="关闭">×</button></div>
    <form class="err-form"><p class="sub">下面的错误信息不含密码和提交的内容，可以删改。请在最前面补充当时在做什么。确认后点「提交反馈」才会发送给管理员。</p>
    <label>内容<textarea name="text" required maxlength="2000" rows="10">当时在做：\n\n${esc(reportText(x))}</textarea></label>
    <label>联系方式（选填）<input name="contact" maxlength="100" placeholder="游戏名或其他方便追问的方式"></label>
    <p role="alert" class="error"></p><div class="footer"><button type="button" data-err-back>返回列表</button><button class="primary" type="submit">提交反馈</button></div></form>`
  if(!center.open)center.showModal()
  const form=center.querySelector('form'), area=form.elements.text
  area.focus();area.setSelectionRange(6,6)
  form.onsubmit=async ev=>{
    ev.preventDefault()
    const button=form.querySelector('[type=submit]'), err=form.querySelector('.error')
    if(button.disabled)return
    button.disabled=true;err.textContent=''
    try{
      await api('/feedback','POST',{kind:'bug',text:area.value.trim(),contact:form.elements.contact.value.trim()})
      center.close()
      uiApi.notify('已提交反馈，感谢。')
    }catch(e){
      // 反馈本身失败时只在这里提示，不再弹出新的提示，避免循环。
      err.textContent=e.message+(e.requestId?`（编号 ${e.requestId.slice(0,12)}）`:'')+' 内容仍在，可以复制后稍后再试。'
      button.disabled=false
    }
  }
}

const find=id=>log.find(x=>x.id===id)||current
function onClick(e){
  const b=e.target.closest?.('button')
  if(!b)return
  const d=b.dataset
  if('errClose' in d)return hideAlert()
  if('errOpen' in d)return openCenter(d.errOpen)
  if('errList' in d)return openCenter(current?.id)
  if('errCopy' in d){const x=find(d.errCopy);return x&&copy(reportText(x),b)}
  if('errFeedback' in d){const x=find(d.errFeedback);return x&&openFeedback(x)}
  if('errBack' in d)return openCenter()
  if('errClear' in d){log=[];keep();return openCenter()}
  if('errX' in d)return center.close()
}

let uiApi={}
/** 由 app.js 启动时调用：建立提示框和错误中心，接管未捕获的异常。 */
export function initErrors(ui){
  uiApi=ui
  box=Object.assign(document.createElement('div'),{className:'toasts'})
  alertNode=Object.assign(document.createElement('div'),{className:'alert',hidden:true})
  alertNode.setAttribute('role','alert')
  const notice=document.getElementById('notice')
  box.append(alertNode,notice)
  document.body.append(box)
  center=Object.assign(document.createElement('dialog'),{className:'large err-center'})
  document.body.append(center)
  document.addEventListener('click',onClick)
  center.addEventListener('click',onClick)
  // 主弹窗关闭时会清空内容，提示框随之脱离页面，这里放回去。
  dialog.addEventListener('close',()=>{if(box.parentNode!==document.body)document.body.append(box)})
  center.addEventListener('close',()=>{center.replaceChildren();host()})
  addEventListener('error',ev=>{
    if(!ev.message&&!ev.error)return
    const file=String(ev.filename||'').split(/[?#]/)[0].split('/').pop()
    showAlert(Object.assign(new Error('页面脚本出错：'+scrub(ev.error?.message||ev.message,160)+'。可以刷新页面后重试，并反馈错误信息。'),{kind:'script',where:file?`${file}:${ev.lineno||0}`:''}))
  })
  addEventListener('unhandledrejection',ev=>{
    const r=ev.reason
    if(r?.reported||r?.silent)return
    if(r?.kind&&r.kind!=='script')return void showAlert(r)
    const where=String(r?.stack||'').match(/\/([\w.-]+\.js):(\d+)/)
    showAlert(Object.assign(new Error('页面操作出错：'+scrub(r?.message||r,160)+'。可以刷新页面后重试，并反馈错误信息。'),{kind:'script',where:where?where[1]+':'+where[2]:''}))
  })
}
export const recentErrors=()=>log
