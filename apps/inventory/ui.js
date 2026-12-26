import {showAlert, formError} from './errors.js'
export const $ = selector => document.querySelector(selector)
export const page = $('#page')
export const dialog = $('#dialog')
export const state = {user:null, page:'', editing:false, token:sessionStorage.getItem('hub-session')}
// 角色只在这里判断：两级管理员共用 admin()，账号和角色管理另看 superAdmin()。未识别的角色一律按无管理权限处理。
export const roles = {guest:'访客', member:'普通成员', admin:'管理员', super_admin:'超级管理员'}
/** 访客等待审核，看不到站内数据；管理员改为成员时自动分配成员编号。 */
export const guest = () => state.user?.role === 'guest'
/** 成员显示为「名称 / 编号」，名称由本人修改，编号由本站递增分配。 */
export const memberLabel = u => u.member_id || '待分配'
export const QQ_PATTERN = '[1-9][0-9]{4,11}'
export const isAdminRole = role => role === 'admin' || role === 'super_admin'
export const roleName = role => roles[role] || '未知角色'
export const admin = () => isAdminRole(state.user?.role)
export const superAdmin = () => state.user?.role === 'super_admin'
export const path = '/inventory/warehouses'
export const warehouse = id => path + '/' + encodeURIComponent(id)
export const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c])
export const time = v => v ? new Date(v).toLocaleString('zh-CN',{
  year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false
}) : '未记录'
/** 采集时间距现在多久，以及新旧程度：6 小时内、1 天内、3 天内、更久。 */
export function age(at){
  if(!at)return ['未采集','old']
  const m=Math.floor((Date.now()-at)/6e4), h=Math.floor(m/60)
  return [m<1?'刚刚':m<60?m+'m':h<24?h+'h':Math.floor(h/24)+'d',h<6?'recent':h<24?'':h<72?'aging':'old']
}
export const types = {Public:'公仓',Reserve:'储备',Private:'私有'}
export const tiers = ['后勤','中转','前线','其他']
// 与后端 item_key、game-data normItemName 一致：去掉一个箱装后缀、修剪、小写、折叠弯引号。
export const itemKey = name => String(name||'').replace(/[（(](?:箱装|crate)[）)]\s*$/i,'').trim()
  .toLowerCase().replace(/[“”]/g,'"').replace(/[‘’]/g,"'")
export const isCrate = name => /[（(](?:箱装|crate)[）)]\s*$/i.test(String(name||'').trim())
export const tierBadge = t => `<span class="badge tier">${esc(t)}</span>`
export const statuses = {active:'正常',paused:'已暂停',archived:'已归档',deleted:'已删除'}
export const status = s => `<span class="badge ${s}">${statuses[s]}</span>`
export const place = w => [w.region, w.town, w.structure].map(esc).join(' / ')
export const options = (entries,selected) => entries.map(([id,name]) =>
  `<option value="${esc(id)}" ${id===selected?'selected':''}>${esc(name)}</option>`).join('')
export const title = (tag,h,sub,tools='') => `<div class="title"><div><div class="eyebrow">${tag}</div>
  <h1>${esc(h)}</h1><p class="sub">${sub}</p></div><div class="group">${tools}</div></div>`
export const empty = message => `<div class="panel empty">${esc(message)}</div>`
export const foot = label => `<p role="alert" class="error"></p><div class="footer">
  <button type="button" data-close>取消</button><button class="primary" type="submit">${label}</button></div>`
export const passwordField = (label,name='current_password',isNew=false) => `<label>${label}
  <input name="${name}" type="password" required maxlength="72" ${isNew?'minlength="8"':''}
  autocomplete="${isNew?'new':'current'}-password"></label>`

const errors = {
  invalid_login:'用户名或密码错误。连续输错 5 次后需等待 15 分钟。',
  invalid_registration:'请检查游戏名称和密码长度。密码上限为 72 字节。',
  username_taken:'用户名已被使用。',game_name_taken:'这个游戏名已被其他账号使用，请换一个。如果那是你的旧账号，请联系管理员。', try_later:'操作过于频繁，请稍后重试。',
  session_invalid:'登录已失效，请重新登录。', admin_required:'权限不足，此操作仅限管理员。', super_admin_required:'权限不足，此操作仅限超级管理员。', account_missing:'没有找到该账号，请刷新。',
  incorrect_password:'密码不正确，请核对你本人的登录密码。', account_disabled:'账号已停用，请联系管理员。', too_many_devices:'设备数量已达上限（20 个），请先撤销不用的设备。', device_missing:'设备不存在或已撤销。', guest_pending:'账号等待管理员审核，审核通过后才能查看站内数据。', too_many_bot_tokens:'机器人令牌已达上限（10 个），请先撤销不用的令牌。', bot_token_missing:'机器人令牌不存在或已撤销。', invalid_icon:'图标须为 64KB 以内的图片。', device_not_allowed:'设备令牌不能用于此操作。', password_too_long:'新密码不能超过 72 字节。',
  account_conflict:'账号已被他人修改，已重新读取，请核对后再操作。',
  own_role:'不能对自己执行该操作。', account_active:'只能删除已停用的账号，请先停用。',
  warehouse_identity_reserved:'此地点已有同名仓库，请检查现有仓库及归档记录。',
  warehouse_inactive:'当前仓库状态不允许写入，请重新读取。', warehouse_missing:'没有找到仓库。',
  version_conflict:'其他人已先修改。已保留本次输入，请先核对最新版本。',
  layer_missing:'需求模板已被删除，请刷新。',base_required:'基础模板必选，不能停用或删除。',task_missing:'任务已被撤下。',claim_missing:'领取已经失效，请重新领取。',too_many_claims:'同时领取的任务太多，请先取消一些。',
  snapshot_time_conflict:'采集时间相同，但库存内容不同。请核对原始记录。',
  stale_snapshot:'采集时间必须晚于上次库存记录。',future_observation:'采集时间不能晚于当前时间两分钟以上。',
  confirm_zero_inventory:'清空整仓需要确认。',invalid_transition:'仓库状态已改变，请重新读取。',
  invalid_header:'无法识别表头，请检查地区、城镇和设施。',invalid_header_time:'请检查表头中的采集时间。',
  one_warehouse_at_a_time:'请每次粘贴一个仓库。',no_rows:'未识别到物品行。',
  outdated_sync_template:'请更新同步工具后重新读取存档。',ambiguous_location:'地区别名匹配多个地点，请管理员核对。',ambiguous_fort_parts:'旧“建筑部件”对应两种物品，请核对并清零旧行后用新版工具导入。',ambiguous_rows:'同名行无法唯一匹配，请粘贴完整分组，或直接编辑库存数量。',
  access_mismatch:'公仓数据不能写入此仓库。',inventory_too_large:'库存超出分组或行数限制。',
  location_missing:'没有找到地点，请刷新后重试。',location_in_use:'地点下仍有仓库记录，请先把仓库移到其他地点。',
  location_identity_reserved:'已有相同地区、城镇和设施的地点。',invalid_region:'请检查地图名称。',
  missing_header:'缺少游戏表头，批量导入需要每段都带表头。',too_many_warehouses:'一次最多导入 40 个仓库。',
  feedback_missing:'反馈已被删除，请刷新。',invalid_item:'请检查物品名称。',
  template_missing:'核对表已被删除，请刷新。',map_missing:'没有找到这张地图。',icon_missing:'图标不存在。',done_needs_claim:'请先领取再标记完成。',blank_task:'请填写任务标题。',
  device_invalid:'设备令牌无效。',bot_token_invalid:'机器人令牌无效。',
  case_unconfigured:'CASE 还没有配置，请联系管理员。',case_read_only:'CASE 写入未开启，目前只能核对差异。',case_not_ready:'CASE 名单还没有完成首次导入，请联系管理员。',
  case_unknown_code:'没有找到这个验证码，请在 CASE 网站重新获取。',case_code_used:'验证码已使用，请查看原来的浏览器，或重新获取。',case_code_expired:'验证码已过期，请在 CASE 网站重新获取。',
  case_too_many_codes:'填错次数过多，请 10 分钟后再试。',case_busy:'正在同步，请稍后再试。',case_changed:'核对期间名单有变化，请重试。',case_guard:'同步已拦下，名单没有写入，请按原因核查。',case_mismatch:'上传后 CASE 名单与本站不一致，请重新核对。',
  case_bad_roster:'名单数据异常，已停止。',case_bad_key:'CASE 不接受当前密钥，请管理员检查。',case_group_not_approved:'CASE 还没有批准这个合作组。',case_group_mismatch:'密钥对应的合作组与配置不符，已停止。',case_error:'CASE 没有返回可确认的结果。登录时请先查看原浏览器，同步时请重新核对差异。',
  base_only:'只有基础模板可以修改物资优先级。',internal_error:'服务器内部错误（500）。服务器已记录错误编号，请稍后重试或反馈。'
}

let timer
/** 普通提示几秒后消失；传入异常时改为常驻的错误提示，带时间、状态码、错误编号，可复制和反馈。 */
export function notify(message) {
  if (message instanceof Error) {
    if (message.silent) return
    showAlert(message)
    return
  }
  const node = $('#notice')
  node.textContent = message
  node.hidden = false
  clearTimeout(timer)
  timer = setTimeout(()=>node.hidden=true,4500)
}
// 用户自己就能处理的正常拒绝：只显示原因，不附错误编号，也不记入最近错误。
const ordinary = new Set(['invalid_login','incorrect_password','account_disabled','username_taken','game_name_taken','try_later'])
/** 表单里的错误：原因下面附一行时间、状态码和编号，可打开详情与反馈。 */
export function showError(node, e) {
  if (!node) return
  if (e instanceof Error && !e.silent && !ordinary.has(e.code)) formError(node, e)
  else node.textContent = e?.message || String(e || '')
}

export function signedOut(reason='') {
  state.user = null
  state.token = null
  state.editing = false
  sessionStorage.removeItem('hub-session')
  dialog.close()
  page.replaceChildren()
  $('#online').hidden=true
  $('#profile').textContent=''
  $('#workspace').hidden = true
  $('#gate').hidden = false
  document.dispatchEvent(new Event('signed-out'))
  $('#login').reset()
  $('#auth-error').textContent = reason
}

// 接口地址只按模板记录：已知的路径词原样保留，编号、用户名、物品名等一律换成 :id，不带查询参数。
const routeWords = new Set(['account-events','accounts','actions','admin','aims','archive','auth','batch','bot','case','changes','claims','demand','devices',
  'errors','events','export','feedback','guides','history','inventory','item-custom','init','item-icons','locations','login','logistics','logout','map-notes',
  'maps','me','note','notice','order','parse','password','presence','preview','priorities','profile','register','resync','site','snapshot','status','stock',
  'structures','summary','sync','tasks','templates','tokens','trends','warehouses'])
export const routeOf = url => '/' + url.split(/[?#]/)[0].split('/').filter(Boolean).map(s=>routeWords.has(s)?s:':id').join('/')
const READ_LIMIT = 20000, WRITE_LIMIT = 30000
const statusText = {
  400:'请求格式有误，请刷新页面后重试。', 403:'权限不足。', 404:'没有找到要访问的内容或接口（404）。网页可能不是最新版本，请刷新页面；仍然出现请反馈。',
  405:'接口不支持这个操作（405），请刷新页面后重试。', 409:'内容已被其他人修改，请刷新后核对。', 413:'内容过大，请分仓导入。',
  422:'请检查名称、数量和必填字段。', 429:errors.try_later, 500:'服务器内部错误（500）。服务器已记录错误编号，请稍后重试或反馈。',
  502:'服务暂时不可用（网关 502），可能正在更新，请稍后重试。', 503:'服务暂时不可用（503），可能正在更新，请稍后重试。',
  504:'服务器响应超时（网关 504）。如果刚才在保存，请刷新核对是否已保存后再决定是否重试。'
}
/** 统一的接口错误：message 为中文原因，另带 status、code、requestId、method、route、kind、at。 */
export function apiError(message, fields) {
  return Object.assign(Error(message), {code:'', status:0, requestId:'', at:Date.now(), ...fields})
}

export async function api(url, method='GET', body, {timeout}={}) {
  const headers = {}
  if (state.token) headers.Authorization = 'Bearer ' + state.token
  if (body) headers['Content-Type'] = 'application/json'
  const route = routeOf(url), write = method !== 'GET'
  const ctrl = new AbortController(), limit = timeout ?? (write ? WRITE_LIMIT : READ_LIMIT)
  const clock = setTimeout(()=>ctrl.abort(), limit)
  let response, data
  try {
    try {
      response = await fetch('/api/v1' + url, {
        method,headers,body:body ? JSON.stringify(body) : undefined,cache:'no-store',signal:ctrl.signal
      })
    } catch {
      // 请求没有到达服务器或没有返回：没有状态码和错误编号。写操作可能已经生效，提示先核对，不自动重试。
      const timedOut = ctrl.signal.aborted
      throw apiError(timedOut
        ? (write ? '服务器响应超时，本次修改可能已保存也可能没有。请刷新核对后再决定是否重试。' : '服务器响应超时，请稍后重试。')
        : (navigator.onLine === false ? '网络已断开，请检查网络后重试。' : '无法连接服务，请检查网络或代理后重试。') + (write ? '本次修改没有确认保存。' : ''),
        {kind: timedOut ? 'timeout' : 'network', code: timedOut ? 'timeout' : 'network', method, route})
    }
    if (response.status === 204) return
    data = await response.json().catch(()=>null)
  } finally {
    clearTimeout(clock)
  }
  if (response.ok) return data
  const requestId = response.headers.get('X-Request-ID') || ''
  const meta = {status: response.status, requestId, method, route, kind:'api'}
  if (response.status===401 && state.token) {
    signedOut(errors.session_invalid)
    throw apiError(errors.session_invalid, {...meta, code:'session_invalid', silent:true})
  }
  const code = data?.detail
  if (typeof code==='string' && code.startsWith('invalid_row:'))
    throw apiError(`第 ${code.split(':')[1]} 行有误，请使用「物品名,非负整数」。`, {...meta, code:'invalid_row'})
  // 422 的字段数组只取字段路径，不带提交的值。
  const fields = Array.isArray(code) ? [...new Set(code.map(d=>(d?.loc||[]).filter(x=>x!=='body').join('.')).filter(Boolean))].slice(0,4) : []
  // 附上错误码和状态，调用方据此决定是否重新读取；不自动重放写操作。
  const known = typeof code==='string' && errors[code]
  const message = known || (fields.length ? `请检查这些字段：${fields.join('、')}。` : '') || statusText[response.status]
    || (response.status >= 500 ? `服务器出错（${response.status}），请稍后重试或反馈。` : `请求失败（${response.status}），请稍后重试或反馈。`)
  throw apiError(message, {...meta, code: typeof code==='string' && /^[a-z_]{2,60}$/.test(code) ? code : ''})
}

export function modal(heading, body, submit, large=false) {
  dialog.classList.toggle('large',large)
  dialog.innerHTML = `<div class="modal-head"><h2 id="modal-title">${esc(heading)}</h2>
    <button class="icon" data-close aria-label="关闭">×</button></div>${body}`
  dialog.setAttribute('aria-labelledby','modal-title')
  dialog.querySelectorAll('[data-close]').forEach(el=>el.onclick=()=>dialog.close())
  const form=dialog.querySelector('form')
  if (submit) form.onsubmit=async event=>{
    event.preventDefault()
    const button = form.querySelector('[type=submit]')
    const err = form.querySelector('.error')
    // 上一次提交还没返回时不再发送，避免重复写入。
    if (button.disabled) return
    err.textContent=''
    button.disabled=true
    try {
      await submit(Object.fromEntries(new FormData(form)),form)
    } catch (e) {
      if (e.code==='version_conflict' && e.message===errors.version_conflict)
        e.message += ' 你填写的内容仍在这里，可先复制，关闭后重新打开查看最新内容。'
      showError(err,e)
      err.scrollIntoView({block:'nearest'})
    } finally {
      button.disabled=false
    }
  }
  if (!dialog.open) dialog.showModal()
  dialog.scrollTop=0
}

dialog.addEventListener('close',()=>{if (!dialog.open) dialog.replaceChildren()})
export function mayLeave(){
  return !state.editing || confirm('放弃尚未保存的库存修改？')
}
window.addEventListener('beforeunload',event=>{
  if(state.editing){event.preventDefault();event.returnValue=true}
})
