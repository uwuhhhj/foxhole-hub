export const $ = selector => document.querySelector(selector)
export const page = $('#page')
export const dialog = $('#dialog')
export const state = {user:null, page:'', editing:false, token:sessionStorage.getItem('hub-session')}
// 角色只在这里判断：两级管理员共用 admin()，账号和角色管理另看 superAdmin()。未识别的角色一律按无管理权限处理。
export const roles = {guest:'访客', member:'普通成员', admin:'管理员', super_admin:'超级管理员'}
/** 访客等待审核，看不到站内数据；管理员改为成员时关联成员编号。 */
export const guest = () => state.user?.role === 'guest'
/** 成员显示为「名称 / 编号」，名称由本人修改，编号由本站递增分配。 */
export const memberLabel = u => u.member_id ? `${u.member_name||'未知成员'} / ${u.member_id}` : '未关联成员'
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
export const tiers = ['后勤','中转','前线','临时','其他']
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
  username_taken:'用户名已被使用。', try_later:'操作过于频繁，请稍后重试。',
  session_invalid:'登录已失效，请重新登录。', admin_required:'权限不足，此操作仅限管理员。', super_admin_required:'权限不足，此操作仅限超级管理员。', account_missing:'没有找到该账号，请刷新。',
  incorrect_password:'密码不正确，请核对你本人的登录密码。', account_disabled:'账号已停用，请联系管理员。', too_many_devices:'设备数量已达上限（20 个），请先撤销不用的设备。', device_missing:'设备不存在或已撤销。', guest_pending:'账号等待管理员审核，审核通过后才能查看站内数据。', member_unlinked:'还没有关联成员编号，管理员审核后才能修改成员名称。', member_required:'普通成员必须关联成员编号，请选择已有编号或新建编号。', invalid_member_name:'成员名称不能为空，最多 30 个字。', too_many_bot_tokens:'机器人令牌已达上限（10 个），请先撤销不用的令牌。', bot_token_missing:'机器人令牌不存在或已撤销。', invalid_icon:'图标须为 64KB 以内的图片。', device_not_allowed:'设备令牌不能用于此操作。', password_too_long:'新密码不能超过 72 字节。',
  account_conflict:'账号已被他人修改，已重新读取，请核对后再操作。', member_taken:'该游戏成员已关联其他账号。',
  own_role:'不能对自己执行该操作。', member_missing:'没有找到该成员。',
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
  feedback_missing:'反馈已被删除，请刷新。',invalid_item:'请检查物品名称。'
}

let timer
export function notify(message) {
  const node = $('#notice')
  node.textContent = message
  node.hidden = false
  clearTimeout(timer)
  timer = setTimeout(()=>node.hidden=true,4500)
}

export function signedOut(reason='') {
  state.user = null
  state.token = null
  state.editing = false
  sessionStorage.removeItem('hub-session')
  dialog.close()
  page.replaceChildren()
  $('#drawer').replaceChildren()
  $('#drawer').hidden=true
  $('#online').hidden=true
  $('#profile').textContent=''
  $('#workspace').hidden = true
  $('#gate').hidden = false
  document.dispatchEvent(new Event('signed-out'))
  $('#login').reset()
  $('#auth-error').textContent = reason
}

export async function api(url, method='GET', body) {
  const headers = {}
  if (state.token) headers.Authorization = 'Bearer ' + state.token
  if (body) headers['Content-Type'] = 'application/json'
  let response
  try {
    response = await fetch('/api/v1' + url, {
      method,headers,body:body ? JSON.stringify(body) : undefined,cache:'no-store'
    })
  } catch {
    throw Error('无法连接服务，请检查网络后重试。')
  }
  if (response.status === 204) return
  const data = await response.json().catch(()=>null)
  if (response.ok) return data
  if (response.status===401 && state.token) {
    signedOut(errors.session_invalid)
    throw Error(errors.session_invalid)
  }
  const code = data?.detail
  if (typeof code==='string' && code.startsWith('invalid_row:'))
    throw Error(`第 ${code.split(':')[1]} 行有误，请使用「物品名,非负整数」。`)
  // 附上错误码和状态，调用方据此决定是否重新读取；不自动重放写操作。
  throw Object.assign(Error(errors[code] || ({403:'权限不足。',413:'内容过大，请分仓导入。',422:'请检查名称、数量和必填字段。',429:errors.try_later})[response.status]
    || `请求失败（${response.status}），请稍后重试。`), {code: typeof code==='string' ? code : '', status: response.status})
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
    err.textContent=''
    button.disabled=true
    try {
      await submit(Object.fromEntries(new FormData(form)),form)
    } catch (e) {
      err.textContent=e.message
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
