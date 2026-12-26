import {$, page, state, api, admin, superAdmin, dialog, modal, notify, signedOut, title, foot, showError,
  mayLeave, passwordField, esc, options, roles, roleName, isAdminRole, time, empty, guest, memberLabel, QQ_PATTERN} from './ui.js'
import {warehouses,detail,labels} from './inventory.js'
import {ready} from './game.js'
import {miniOpen} from './mini.js'
import {openBoard,refreshBoard,resetBoard,closeItem,isBoard} from './board.js'
import {feedback} from './feedback.js'
import {importStock} from './paste.js'
import {guide} from './guide.js'
import {items} from './items.js'
import {devices} from './devices.js'
import {aim} from './aim.js'
import {casePage} from './case.js'
import {setCustom} from './game.js'
import {batchImport} from './batch.js'
import {initErrors,logError} from './errors.js'
import {errorLog} from './errorlog.js'

initErrors({api,notify})

let registering=false
const form=$('#login'), fields=form.elements
function toggle(register) {
  registering=register
  $('#game').hidden=$('#qq-field').hidden=!register
  fields.game_name.disabled=fields.qq.disabled=!register
  fields.game_name.required=register
  fields.username.placeholder=register?'3 至 20 位字母、数字或下划线':'输入用户名'
  fields.password.autocomplete=register?'new-password':'current-password'
  fields.password.placeholder=register?'至少 8 个字符，最多 72 字节':'输入密码'
  fields.password.minLength=register?8:1
  fields.password.type='password'
  $('#reveal').setAttribute('aria-pressed','false')
  $('#welcome').textContent=register?'注册账号':'登录账号'
  $('#intro').textContent=register?'注册后为访客，管理员核实身份后改为成员':'使用原有账号和密码登录'
  $('#submit-label').textContent=register?'注册并登录':'登录'
  $('#toggle').textContent=register?'返回登录':'注册账号'
  $('#hint').textContent=register?'已有账号？':'还没有账号？'
  $('#auth-error').textContent=''
}
$('#toggle').onclick=()=>toggle(!registering)
$('#reveal').onclick=event=>{
  const visible=fields.password.type==='password'
  fields.password.type=visible?'text':'password'
  event.currentTarget.setAttribute('aria-pressed',String(visible))
  event.currentTarget.setAttribute('aria-label',visible?'隐藏密码':'显示密码')
}
// 服务端锁定账号时也返回「用户名或密码错误」，这里按用户名数连续失败次数，提醒可能已锁定。
const LOCK_AFTER=5
let failed={name:'',count:0}
form.onsubmit=async event=>{
  event.preventDefault()
  const {username,password,game_name,qq}=Object.fromEntries(new FormData(form))
  $('#auth-error').textContent=''
  $('.submit').disabled=$('#toggle').disabled=true
  try{
    if(registering){
      await api('/auth/register','POST',{username,password,game_name,qq:qq||null})
      toggle(false)
    }
    const result=await api('/auth/login','POST',{username,password})
    failed={name:'',count:0}
    state.token=result.token
    sessionStorage.setItem('hub-session',state.token)
    form.reset()
    toggle(false)
    enter(result.profile)
  }catch(e){
    if(e.code==='invalid_login'){
      const name=username.toLowerCase()
      failed={name,count:failed.name===name?failed.count+1:1}
      if(failed.count>=LOCK_AFTER)
        e.message=`已连续 ${failed.count} 次登录失败，账号可能已锁定。锁定期间输入正确密码也无法登录，请等 15 分钟后再试。忘记密码请联系管理员。`
    }
    showError($('#auth-error'),e)
  }finally{
    $('.submit').disabled=$('#toggle').disabled=false
  }
}

/** 资料表单：游戏名称和 QQ。只提交改过的字段。 */
function profileFields(u,{gameName=true}={}){
  return `${gameName?`<label>游戏名称<input name="game_name" required minlength="2" maxlength="20" value="${esc(u.game_name)}"></label>`:''}
    <label>QQ 号<input name="qq" inputmode="numeric" pattern="${QQ_PATTERN}" title="5 至 12 位数字" placeholder="选填" value="${esc(u.qq||'')}"></label>`
}
function profileChanges(u,values){
  const body={}
  if('game_name' in values&&values.game_name.trim()!==u.game_name)body.game_name=values.game_name.trim()
  if((values.qq||null)!==(u.qq||null))body.qq=values.qq||null
  return body
}
// 角色单独包一层，手机顶栏只显示名字。
const showProfile=user=>$('#profile').replaceChildren(user.game_name,Object.assign(document.createElement('span'),{className:'profile-role',textContent:' · '+roleName(user.role)}))

function profile() {
  if(!mayLeave())return
  const me=state.user
  modal('个人账号',`<div class="info">${esc(me.username)} · ${roleName(me.role)}<br>游戏名称　${esc(me.game_name)}<br>成员编号　${esc(memberLabel(me))}<br>QQ 号　　${esc(me.qq||'未填写')}</div>
    ${guest()?'<p class="sub">账号等待管理员审核。审核通过后可以使用站内功能。</p>':`<div class="menu">${[['guide','操作手册'],['feedback','反馈'],['case','CASE 登录'],['devices','同步工具与设备'],['items','物品自定义']].map(([key,name])=>`<button data-to="${key}">${name}</button>`).join('')}</div>`}
    <div class="footer"><button id="rename">修改资料</button><button id="password">修改密码</button><button id="logout">退出登录</button></div>`)
  dialog.querySelector('.menu')?.addEventListener('click',e=>{
    const to=e.target.dataset.to
    if(to){dialog.close();navigate(to)}
  })
  $('#rename').onclick=()=>modal('修改资料',`<form>${profileFields(me)}
    <p class="sub">游戏名称显示在操作记录、在线成员和账号管理中，成员编号不变。</p>${foot('保存')}</form>`,async values=>{
      const body=profileChanges(me,values)
      if(Object.keys(body).length)state.user=await api('/auth/me','PATCH',body)
      showProfile(state.user)
      if(guest())renderWaiting()
      dialog.close()
      notify(Object.keys(body).length?'资料已更新。':'没有改动。')
    })
  $('#logout').onclick=async()=>{
    try{await api('/auth/logout','POST')}catch(e){notify(e)}finally{signedOut()}
  }
  $('#password').onclick=()=>modal('修改密码',`<form>${passwordField('当前密码')}
    ${passwordField('新密码（8 至 72 字节）','new_password',true)}
    ${passwordField('再次输入新密码','repeat',true)}
    <p class="sub">保存后，所有设备都需要重新登录。</p>${foot('修改密码')}</form>`,
    async({current_password,new_password,repeat})=>{
      if(repeat!==new_password)throw Error('两次输入的新密码不一致。')
      await api('/auth/password','POST',{current_password,new_password})
      signedOut()
      notify('密码已更新，请重新登录。')
    })
}

/** 账号写入遇到并发修改时只重新读取，不重放；密码只留在本次表单里。 */
const reread=fn=>async values=>{
  try{await fn(values)}catch(e){
    if(!['account_conflict','version_conflict','account_missing'].includes(e.code))throw e
    dialog.close()
    navigate('accounts')
    notify(e)
  }
}
async function accounts(show) {
  const data=await api('/auth/accounts')
  const me=state.user.username, sup=superAdmin()
  // 分组：待审核的访客、成员、管理员、已停用。停用的账号只出现在「已停用」里。
  const kinds=[['guest','待审核',a=>!a.disabled&&a.role==='guest'],['member','普通成员',a=>!a.disabled&&a.role==='member'],
    ['admin','管理员',a=>!a.disabled&&isAdminRole(a.role)],['off','已停用',a=>a.disabled]]
  const count=Object.fromEntries(kinds.map(([k,,f])=>[k,data.accounts.filter(f).length]))
  if(!show(title('DIRECTORY','账号管理',`${sup?'全部账号':'本人、访客及普通成员'} · ${data.accounts.length} 个账号`)+
    `<p class="info">新注册的账号是访客，看不到站内数据。核实身份后点「审核」改为成员，系统自动分配成员编号。${sup?'':'改为管理员请联系超级管理员。'}</p>
    <div class="tools"><input type="search" id="filter" aria-label="搜索账号" placeholder="搜索用户名、游戏名称、编号${sup?'或 QQ':''}">
    <div class="segmented acct-kinds" role="group" aria-label="按类别筛选">${[['','全部',data.accounts.length],...kinds.map(([k,n])=>[k,n,count[k]])].map(([k,n,c])=>
      `<button data-kind="${k}" aria-pressed="${!k}"${k==='guest'&&c?' class="acct-due"':''}>${n}<b>${c}</b></button>`).join('')}</div></div><div id="people"></div>`))return
  // 本人：管理员只读，超级管理员可改自己的资料。他人：超级管理员全部可管，管理员只管访客和普通成员。
  const managed=a=>a.role==='guest'||a.role==='member'
  const can=a=>a.username===me?{status:false,role:false,profile:sup}:sup?{status:true,role:true,profile:true}
    :managed(a)?{status:true,role:true,profile:false}:{status:false,role:false,profile:false}
  let kind=''
  const row=a=>{
    const i=data.accounts.indexOf(a), c=can(a), mine=a.username===me
    const side=[c.status?`<button class="acct-act" data-status="${i}">${a.disabled?'恢复':'停用'}</button>`:'',
      c.status&&a.disabled?`<button class="acct-act danger" data-remove="${i}">删除</button>`:'',
      c.profile?`<button class="acct-act" data-profile="${i}">资料</button>`:''].join('')
    const main=c.role&&!a.disabled?`<button data-id="${i}" class="acct-main${a.role==='guest'?' primary':''}">${a.role==='guest'?'审核':'管理'}</button>`:''
    return `<div class="acct${a.disabled?' acct-off':''}">
      <div class="acct-who"><strong>${esc(a.game_name)}</strong>${mine?'<span class="acct-me">本人</span>':''}<small>${esc(a.username)}</small></div>
      <span class="acct-no${a.member_id?'':' acct-none'}">${esc(memberLabel(a))}</span>
      <span class="badge acct-role acct-${a.role}">${a.role==='guest'?'待审核':roleName(a.role)}</span>
      <small class="acct-meta">${a.last_login?'最近登录 '+time(a.last_login):'从未登录'}${a.qq?`<br>QQ ${esc(a.qq)}`:''}</small>
      <div class="acct-acts">${side}${main}${!side&&!main?'<small class="muted">只读</small>':''}</div></div>`
  }
  const render=()=>{
    const term=$('#filter').value.trim().toLowerCase()
    const hit=a=>[a.username,a.game_name,a.member_id,a.qq].join(' ').toLowerCase().includes(term)
    const html=kinds.filter(([k])=>!kind||k===kind).map(([k,name,f])=>{
      // 待审核的访客里，填了 QQ 的排在前面，方便先核实；其余保持原顺序。
      const list=data.accounts.filter(a=>f(a)&&hit(a)).sort((x,y)=>k==='guest'?!x.qq-!y.qq:0)
      return list.length?`<section class="panel acct-group"><h2 class="acct-head">${name}<small>${list.length}</small></h2>${list.map(row).join('')}</section>`:''
    }).join('')
    $('#people').innerHTML=html||empty('未找到账号')
  }
  $('#filter').oninput=render
  $('.acct-kinds').onclick=e=>{
    const b=e.target.closest('[data-kind]')
    if(!b)return
    kind=b.dataset.kind
    document.querySelectorAll('.acct-kinds button').forEach(x=>x.setAttribute('aria-pressed',x===b))
    render()
  }
  render()
  $('#people').onclick=event=>{
    const s=data.accounts[event.target.dataset.status]
    if(s&&can(s).status)return modal((s.disabled?'恢复':'停用')+'账号 · '+s.username,`<form><p>${s.disabled?'恢复后该账号可以重新登录。':'停用后该账号立即退出所有设备，同步设备授权也会失效。可随时恢复。'}</p>
      ${passwordField('你本人的登录密码')}${foot('确认'+(s.disabled?'恢复':'停用'))}</form>`,reread(async({current_password})=>{
        await api('/auth/accounts/'+encodeURIComponent(s.username)+'/status','PUT',{disabled:!s.disabled,current_password})
        dialog.close()
        navigate('accounts')
        notify(s.disabled?'账号已恢复。':'账号已停用。')
      }))
    const r=data.accounts[event.target.dataset.remove]
    if(r&&can(r).status&&r.disabled)return modal('删除账号 · '+r.username,`<form><p>删除后「${esc(r.username)}」从账号管理中移除，不能再恢复或登录。操作记录、任务和反馈里仍显示原游戏名称；用户名和成员编号不会再分配给别人。</p>
      ${passwordField('你本人的登录密码')}${foot('确认删除')}</form>`,reread(async({current_password})=>{
        await api('/auth/accounts/'+encodeURIComponent(r.username),'DELETE',{current_password})
        dialog.close()
        navigate('accounts')
        notify('账号已删除。')
      }))
    const p=data.accounts[event.target.dataset.profile]
    if(p&&can(p).profile)return modal('修改资料 · '+p.username,`<form>${profileFields(p,{gameName:false})}
      <p class="sub">游戏名称由本人修改。</p>${foot('保存')}</form>`,reread(async values=>{
        const body=profileChanges(p,values)
        if(Object.keys(body).length)await api('/auth/accounts/'+encodeURIComponent(p.username)+'/profile','PUT',body)
        dialog.close()
        if(p.username===me)state.user=await api('/auth/me')
        navigate('accounts')
        notify(Object.keys(body).length?'资料已更新。':'没有改动。')
      }))
    const a=data.accounts[event.target.dataset.id]
    if(!a||!can(a).role)return
    // 管理员只能在访客和普通成员之间调整；超级管理员可设任意角色，但不能改自己的角色。
    const choices=Object.entries(roles).filter(([key])=>sup||key==='guest'||key==='member')
    const start=a.role==='guest'?'member':a.role
    modal((a.role==='guest'?'审核访客 · ':'管理账号 · ')+a.username,`<form>
      <label>角色<select name="role">${options(choices,start)}</select></label>
      <p class="sub">${a.member_id?`成员编号 ${esc(a.member_id)}，改角色不变。`:'改为成员或管理员时自动分配下一个成员编号。'}</p>
      <p class="sub">请先核实身份。降级或改为管理员会让该账号的登录和同步设备授权立即失效；访客改为成员不用重新登录。</p>
      ${passwordField('你本人的登录密码')}${foot('确认变更')}</form>`,reread(async values=>{
        if(values.role===a.role){dialog.close();return notify('没有改动。')}
        const saved=await api('/auth/accounts/'+encodeURIComponent(a.username),'PUT',{
          role:values.role,current_password:values.current_password,previous_role:a.role
        })
        dialog.close()
        state.user=await api('/auth/me')
        navigate('accounts')
        notify(`已改为${roleName(values.role)}${saved.member_id&&!a.member_id?`，编号 ${saved.member_id}`:''}。`)
      }))
  }
}

const accountLabels={profile:'修改资料',enable:'恢复账号',disable:'停用账号',delete:'删除账号',rename:'修改游戏名',password:'修改密码','device:create':'新建同步设备','device:revoke':'撤销同步设备','bot:create':'新建机器人令牌','bot:revoke':'撤销机器人令牌'}
/** 账号事件的说明。access 前后角色相同是保存关联，不同是改权；旧记录没有角色时不按当前角色倒推。 */
function accountLabel(e){
  if(!e.action.startsWith('access:'))return accountLabels[e.action]||e.action
  const to=e.target_role||e.action.slice(7)
  if(!e.previous_role)return `设为${roleName(to)}（原角色未记录）`
  return e.previous_role===to?'保存成员关联':`改权 ${roleName(e.previous_role)} → ${roleName(to)}`
}
const PAGE=100
async function archive(show,navigate,id){
  const [{logs,series},recent]=await Promise.all([api('/inventory/archive'),api('/inventory/events?limit=500')])
  const lines=Object.values(series).sort((a,b)=>a.n.localeCompare(b.n,'zh'))
  // 账号记录独立分页：以最后一条的 id 作为 before_id 继续读取。
  const people={list:[],more:true,busy:false}
  const views=[['recent','库存操作'],['accounts','账号记录'],['log','旧站日志'],['series','物品历史']]
  let kind=views.some(([k])=>k===id)?id:'recent'
  if(!show(title('ARCHIVE','操作记录',superAdmin()?'全部仓库、地点和账号操作，以及旧站迁移的只读档案。':'仓库、地点和普通成员账号的操作，以及旧站迁移的只读档案。',
    '<button id="backup" title="账号只含你可管理的范围，不含密码和会话。不是可恢复的完整数据库备份。">导出业务数据</button>')+
    `<div class="tools"><div class="segmented" role="group" aria-label="记录类型" id="kind">${views.map(([k,l])=>`<button data-kind="${k}" aria-pressed="${k===kind}">${l}</button>`).join('')}</div>
      <input type="search" id="filter" placeholder="搜索记录" aria-label="搜索记录"></div><div class="panel" id="records"></div><div class="more" id="more"></div>`))return
  const loadPeople=async()=>{
    if(people.busy||!people.more)return
    people.busy=true
    $('#more').innerHTML='<p class="muted">读取中…</p>'
    try{
      const last=people.list.at(-1)
      const next=await api(`/auth/account-events?limit=${PAGE}`+(last?'&before_id='+last.id:''))
      people.list.push(...next)
      people.more=next.length===PAGE
    }catch(e){notify(e)}finally{people.busy=false}
    render()
  }
  const render=()=>{
    const term=$('#filter').value.toLowerCase()
    const match=text=>text.toLowerCase().includes(term)
    $('#kind').querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.kind===kind))
    $('#records').innerHTML=(kind==='recent'?
      recent.filter(e=>match([e.target,e.username,e.action,labels[e.action]].join(' '))).map(e=>`<div class="row"><div>
        <b>${e.kind==='location'?'地点':'仓库'} · ${esc(locationLabels[e.action]&&e.kind==='location'?locationLabels[e.action]:labels[e.action]||e.action)}</b>　${esc(e.target)}
        <p class="muted">${esc(e.username)} · ${time(e.at)}${e.version?' · v'+e.version:''}</p></div>
        ${e.kind==='warehouse'?`<button data-open="${esc(e.target_id)}">查看</button>`:''}</div>`):
      kind==='accounts'?
      people.list.filter(e=>match([e.actor,e.target,e.action,accountLabel(e)].join(' '))).map(e=>`<div class="row"><div>
        <b>账号 · ${esc(accountLabel(e))}</b>　${esc(e.target)}${e.target_role&&!e.action.startsWith('access:')?` <small class="muted">${roleName(e.target_role)}</small>`:''}
        <p class="muted">${esc(e.actor)} · ${time(e.at)}</p></div></div>`):
      kind==='log' ?
      logs.filter(l=>match([l.op,l.action,l.detail].join(' '))).map(l=>`<div class="row"><div><b>${esc(l.action)}</b>　${esc(l.detail)}
        <p class="muted">${esc(l.op)} · ${time(l.t)}</p></div></div>`):
      lines.filter(l=>match(l.n)).map(l=>`<div class="row"><div><b>${esc(l.n)}</b>
        <p class="muted">${l.p.map(([t,q])=>time(t)+'　'+q.toLocaleString()).join('<br>')}</p></div></div>`)
    ).join('')||empty(kind==='accounts'&&people.busy?'读取中…':'没有匹配的记录')
    $('#more').innerHTML=kind==='accounts'&&people.more&&people.list.length?`<button id="next">加载更早的 ${PAGE} 条</button>`:''
  }
  const pick=k=>{
    kind=k
    // 子视图记在地址里，刷新后停在同一页。
    history.replaceState(null,'','#archive/'+k)
    if(k==='accounts'&&!people.list.length)loadPeople()
    else render()
  }
  $('#filter').oninput=render
  $('#kind').onclick=e=>{const k=e.target.closest('[data-kind]')?.dataset.kind;if(k)pick(k)}
  $('#more').onclick=e=>{if(e.target.id==='next')loadPeople()}
  $('#backup').onclick=async e=>{
    const b=e.currentTarget
    b.disabled=true
    try{
      const data=await api('/inventory/export')
      const {stamp}=await import('./export.js')
      const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,1)],{type:'application/json'}))
      const a=Object.assign(document.createElement('a'),{href:url,download:`业务数据-${stamp()}.json`})
      document.body.append(a);a.click();a.remove()
      setTimeout(()=>URL.revokeObjectURL(url),1000)
      notify('已导出业务数据。它不是可恢复的完整数据库备份。')
    }catch(err){notify(err)}finally{b.disabled=false}
  }
  $('#records').onclick=e=>{
    const id=e.target.closest('[data-open]')?.dataset.open
    if(id)navigate('detail',id)
  }
  if(kind==='accounts')loadPeople()
  else render()
}
const locationLabels={edit:'编辑地点',note:'地点备注',delete:'删除地点'}

const routes={list:warehouses,detail,feedback,archive,accounts,guide,items,devices,aim,case:casePage,errors:errorLog}
const adminOnly=['archive','accounts','errors']
let request=0, shown=''
function navigate(name,id,{quiet=false,record=true}={}){
  if(!mayLeave()){
    // 浏览器后退被取消时，把地址恢复成当前页面。
    if(!record)history.pushState(null,'',shown)
    return
  }
  state.editing=false
  state.page=name
  const current=++request
  const show=html=>{
    if(!state.user || request!==current)return false
    page.innerHTML=html
    return true
  }
  shown='#'+name+(id?'/'+encodeURIComponent(id):'')
  if(record&&location.hash!==shown)history.pushState(null,'',shown)
  const board=isBoard(name)
  page.className=board?'hub':'wrap'
  // 管理员的仓库管理、操作记录和账号管理归在「管理」下；普通成员的仓库列表归在「库存」下。
  const managing=adminOnly.includes(name)||name==='list'&&admin()
  $('#manage').classList.toggle('active',managing)
  closeManage()
  document.querySelectorAll('nav button[data-page]').forEach(btn=>{
    const on=!managing&&btn.dataset.page===(name==='detail'||name==='list'?'stock':name)
    btn.classList.toggle('active',on)
    if(on)btn.setAttribute('aria-current','page')
    else btn.removeAttribute('aria-current')
  })
  closeItem()
  if(!quiet){
    window.scrollTo(0,0)
    show(empty('读取中…'))
  }
  const render=board?openBoard:routes[name]
  ready.then(()=>render(show,navigate,id)).catch(e=>{
    if(e?.silent)return
    // 后台静默刷新失败时保留当前页面，只标记数据未更新。
    if(quiet&&request===current)return stale(e)
    if(show(empty(e.message)+'<p class="error" id="load-error"></p><button id="retry">重新加载</button>')){showError($('#load-error'),e);$('#retry').onclick=()=>navigate(name,id)}
  })
}
/** 按地址栏的 #页面/编号 打开，认不出或无权限时回到任务页。 */
function open(record=true){
  const [name,id]=location.hash.slice(1).split('/')
  const known=isBoard(name)||Object.hasOwn(routes,name)&&(name!=='detail'||id)&&(admin()||!adminOnly.includes(name))
  let target=id
  try{target=id&&decodeURIComponent(id)}catch{}
  if(known)navigate(name,target,{record})
  else navigate('tasks')
}
window.addEventListener('popstate',()=>{if(state.user&&!guest())open(false)})

/** 访客只看到等待页和个人账号；约每 30 秒确认一次，审核通过后直接进入。 */
let waiting=null
function renderWaiting(){
  const me=state.user
  page.className='wrap'
  page.innerHTML=title('WAITING','等待审核','账号已注册，管理员核实身份后会改为成员。')+
    `<section class="panel guide"><div class="row"><p>你现在是<b>访客</b>，还看不到任务、库存和需求。请在军团群里联系管理员，告诉他你的用户名 <b>${esc(me.username)}</b>。审核通过后这个页面会自动进入，不用重新登录。</p>
      <p class="muted">游戏名称 ${esc(me.game_name)} · QQ 号 ${esc(me.qq||'未填写')}。可以在右上角「个人账号」里补充 QQ 号，方便管理员联系你。</p></div></section>`
}
async function wait(){
  clearTimeout(waiting)
  if(!guest())return
  if(!document.hidden){
    try{
      const user=await api('/auth/me')
      if(user.role!=='guest')return enter(user)
      state.user=user
    }catch{}
  }
  waiting=setTimeout(wait,30000)
}

function enter(user){
  state.user=user
  $('#gate').hidden=true
  $('#workspace').hidden=false
  showProfile(user)
  const visitor=guest()
  $('nav').hidden=visitor
  document.querySelectorAll('[data-admin]').forEach(el=>el.hidden=!admin())
  if(visitor){
    $('#online').hidden=true
    renderWaiting()
    waiting=setTimeout(wait,30000)
    return
  }
  resetBoard(navigate)
  // 物品自定义影响所有页面的显示名和图标，先载入再进入首页；失败时照常使用默认名称。
  api('/inventory/item-custom').then(setCustom).catch(()=>{}).finally(()=>open())
  beat()
}

// 在线状态：页面可见时约每 30 秒上报一次，服务端 75 秒内有上报视为在线。
let beating=null
async function beat(){
  clearTimeout(beating)
  // 访客只能调用账号接口，心跳会被拒绝（403 guest_pending）；等待页由 wait() 自己轮询。
  if(!state.user||guest())return
  if(!document.hidden||miniOpen()){
    try{
      state.online=await api('/presence','POST')
      $('#online').hidden=false
      $('#online').textContent=state.online.length+' 人在线'
      if($('#online-list'))$('#online-list').innerHTML=onlineList()
      await refresh()
      synced()
    }catch(e){stale(e)}
  }
  beating=setTimeout(beat,30000)
}
// 后台刷新失败不弹窗打扰，只在「在线」处标出数据可能不是最新，并记入最近错误；下一次成功后恢复。
let lastSync=0
function synced(){lastSync=Date.now();$('#online').classList.remove('stale');$('#online').title=''}
function stale(e){
  if(e?.silent||!state.user)return
  logError(e,'refresh')
  const node=$('#online')
  node.hidden=false
  node.classList.add('stale')
  node.textContent='数据未更新'
  node.title=`后台刷新失败：${e?.message||''}${lastSync?' 最近一次成功：'+new Date(lastSync).toLocaleTimeString('zh-CN',{hour12:false}):''}。页面上未保存的内容不受影响。`
}
const since=t=>{
  const m=Math.max(0,Math.round((Date.now()-new Date(t))/6e4))
  return m<60?`${m} 分钟`:`${Math.floor(m/60)} 小时 ${m%60} 分`
}
const onlineList=()=>(state.online||[]).map(o=>`<div class="row"><span class="name"><span class="dot-on"></span>${esc(o.game_name)}
  ${isAdminRole(o.role)?`<small>${roleName(o.role)}</small>`:''}</span><small>在线 ${since(o.since)}</small></div>`).join('')
$('#online').onclick=()=>modal('在线成员',`${$('#online').classList.contains('stale')?`<p class="info warn">${esc($('#online').title)}</p>`:''}<div class="panel" id="online-list">${onlineList()}</div>`)
// 静默刷新：看板页自行判断是否正在编辑；仓库管理页只在无弹窗、无筛选且停在顶部时刷新。
async function refresh(){
  if(miniOpen()||isBoard(state.page))await refreshBoard()
  if(isBoard(state.page))return
  if(state.page!=='list'||dialog.open||state.editing||window.scrollY>80)return
  if(document.activeElement?.closest?.('#page input,#page select,#page textarea'))return
  if([...page.querySelectorAll('input[type=search]')].some(i=>i.value)||[...page.querySelectorAll('select')].some(s=>s.selectedIndex>0))return
  navigate('list',undefined,{quiet:true,record:false})
}

// 在页面任意空白处粘贴游戏库存文本即可导入：多个表头走批量导入，单个表头自动匹配已有仓库。
const HEADER=/X:\s*-?[\d.]+\s+Y:\s*-?[\d.]+/gi
document.addEventListener('paste',e=>{
  if(!state.user||dialog.open||e.target.closest?.('input,textarea,select,[contenteditable]'))return
  const text=e.clipboardData?.getData('text')||''
  const count=(text.match(HEADER)||[]).length
  if(!count)return
  e.preventDefault()
  if(!mayLeave())return
  if(count>1)batchImport(navigate,text)
  else importStock(null,navigate,text)
})
document.addEventListener('visibilitychange',()=>{if(document.hidden||!state.user)return;guest()?wait():beat()})
$('#profile').onclick=profile
document.querySelectorAll('nav button[data-page]').forEach(btn=>btn.onclick=()=>navigate(btn.dataset.page))
// 顶部「管理」：仓库管理、操作记录、账号管理，只对两级管理员显示；直链由 open() 再按权限拦截。
function closeManage(){
  $('#manage-menu').hidden=true
  $('#manage').setAttribute('aria-expanded','false')
}
$('#manage').onclick=e=>{
  e.stopPropagation()
  const open=$('#manage-menu').hidden
  $('#manage-menu').hidden=!open
  $('#manage').setAttribute('aria-expanded',String(open))
  if(open)$('#manage-menu button').focus()
}
$('#manage-menu').onclick=e=>{
  const to=e.target.closest('[data-to]')?.dataset.to
  if(to){closeManage();navigate(to)}
}
document.addEventListener('click',e=>{if(!e.target.closest?.('.manage'))closeManage()})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('#manage-menu').hidden){closeManage();$('#manage').focus()}})

async function boot(){
  $('.submit').disabled=false
  try{
    const site=await api('/site')
    document.title=site.regiment+' · '+site.brand
    document.querySelectorAll('[data-brand]').forEach(el=>el.textContent=site.brand)
    document.querySelectorAll('[data-unit]').forEach(el=>el.textContent=site.regiment)
    const health=await fetch('/api/health',{cache:'no-store'})
    if(!(await health.json()).ok)throw Error('数据库未就绪')
    $('#connection').textContent='服务在线'
    $('#connection').classList.add('ready')
  }catch{
    $('#connection').textContent='连接异常'
  }
  if(state.token){
    try{ enter(await api('/auth/me')) }catch(e){showError($('#auth-error'),e)}
  }
}
boot()
