import {$, page, state, api, admin, dialog, modal, notify, signedOut, title, foot,
  mayLeave, passwordField, esc, options, roles, time, empty} from './ui.js'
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
import {setCustom} from './game.js'
import {batchImport} from './batch.js'

let registering=false
const form=$('#login'), fields=form.elements
function toggle(register) {
  registering=register
  $('#game').hidden=!register
  fields.game_name.disabled=!register
  fields.game_name.required=register
  fields.username.placeholder=register?'3 至 20 位字母、数字或下划线':'输入用户名'
  fields.password.autocomplete=register?'new-password':'current-password'
  fields.password.placeholder=register?'至少 8 个字符，最多 72 字节':'输入密码'
  fields.password.minLength=register?8:1
  fields.password.type='password'
  $('#reveal').setAttribute('aria-pressed','false')
  $('#welcome').textContent=register?'注册账号':'登录账号'
  $('#intro').textContent=register?'注册后以普通成员身份加入':'使用原有账号和密码登录'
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
form.onsubmit=async event=>{
  event.preventDefault()
  const {username,password,game_name}=Object.fromEntries(new FormData(form))
  $('#auth-error').textContent=''
  $('.submit').disabled=$('#toggle').disabled=true
  try{
    if(registering){
      await api('/auth/register','POST',{username,password,game_name})
      toggle(false)
    }
    const result=await api('/auth/login','POST',{username,password})
    state.token=result.token
    sessionStorage.setItem('hub-session',state.token)
    form.reset()
    toggle(false)
    enter(result.profile)
  }catch(e){
    $('#auth-error').textContent=e.message
  }finally{
    $('.submit').disabled=$('#toggle').disabled=false
  }
}

function profile() {
  if(!mayLeave())return
  const me=state.user
  modal('个人账号',`<div class="info">${esc(me.username)} · ${roles[me.role]}<br>游戏名称　${esc(me.game_name)}<br>成员编号　${esc(me.member_id||'未绑定')}</div>
    <div class="menu">${[['guide','操作手册'],['feedback','反馈'],['devices','同步工具与设备'],['items','物品自定义'],
      ...(admin()?[['list','仓库管理'],['archive','操作记录'],['accounts','账号管理']]:[])].map(([key,name])=>`<button data-to="${key}">${name}</button>`).join('')}</div>
    <div class="footer"><button id="rename">修改游戏名</button><button id="password">修改密码</button><button id="logout">退出登录</button></div>`)
  dialog.querySelector('.menu').onclick=e=>{
    const to=e.target.dataset.to
    if(to){dialog.close();navigate(to)}
  }
  $('#rename').onclick=()=>modal('修改游戏名',`<form><label>游戏名称<input name="game_name" required minlength="2" maxlength="20" value="${esc(me.game_name)}"></label>
    <p class="sub">名称会显示在操作记录和在线成员中。成员绑定不变。</p>${foot('保存')}</form>`,async({game_name})=>{
      state.user=await api('/auth/me','PATCH',{game_name})
      $('#profile').textContent=state.user.game_name+' · '+roles[state.user.role]
      dialog.close()
      notify('游戏名已更新。')
    })
  $('#logout').onclick=async()=>{
    try{await api('/auth/logout','POST')}catch(e){notify(e.message)}finally{signedOut()}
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

async function accounts(show) {
  const data=await api('/auth/accounts')
  const linked=new Map(data.members.map(m=>[m.id,m.name]))
  const assigned=new Set(data.accounts.map(a=>a.member_id))
  if(!show(title('DIRECTORY','账号管理',`${data.accounts.length} 个账号 · ${data.members.length} 名游戏成员`)+
    `<div class="tools"><input type="search" id="filter" aria-label="搜索账号" placeholder="搜索用户名、游戏名称或编号"></div><div class="panel" id="people"></div>`))return
  const render=()=>{
    const term=$('#filter').value.toLowerCase()
    $('#people').innerHTML=data.accounts.map((a,i)=>{
      if(![a.username,a.game_name,a.member_id].join(' ').toLowerCase().includes(term))return ''
      return `<div class="row"><div><b>${esc(a.username)}</b>　${esc(a.game_name)}
        <p class="muted">${roles[a.role]} · ${a.member_id ? esc(linked.get(a.member_id)+' / '+a.member_id) : '未绑定成员'}
          · 最近登录 ${a.last_login?time(a.last_login):'从未'}${a.disabled?' · <b class="down">已停用</b>':''}</p></div>
        <div class="group">${a.username!==state.user.username?`<button data-status="${i}">${a.disabled?'启用':'停用'}</button>`:''}<button data-id="${i}">管理</button></div></div>`
    }).join('') || empty('未找到账号')
  }
  $('#filter').oninput=render
  render()
  $('#people').onclick=event=>{
    const s=data.accounts[event.target.dataset.status]
    if(s)return modal((s.disabled?'启用':'停用')+'账号 · '+s.username,`<form><p>${s.disabled?'启用后该账号可以重新登录。':'停用后该账号立即退出所有设备，不能登录，也不能用同步设备写入。可随时重新启用。'}</p>
      ${passwordField('你的管理员密码')}${foot('确认'+(s.disabled?'启用':'停用'))}</form>`,async({current_password})=>{
        await api('/auth/accounts/'+encodeURIComponent(s.username)+'/status','PUT',{disabled:!s.disabled,current_password})
        dialog.close()
        navigate('accounts')
        notify(s.disabled?'账号已启用。':'账号已停用。')
      })
    const a=data.accounts[event.target.dataset.id]
    if(!a)return
    const choices=data.members.filter(m=>m.id===a.member_id||!assigned.has(m.id)).map(m=>[m.id,m.name+' / '+m.id])
    modal('管理账号 · '+a.username,`<form>
      <label>角色<select name="role">${options(Object.entries(roles).filter(([r])=>a.username!==state.user.username||r==='admin'),a.role)}</select></label>
      <label>关联游戏成员<select name="member_id">${options([['','保持未绑定'],...choices],a.member_id||'')}</select></label>
      <p class="sub">请先核实身份。修改角色会让该账号的已有登录失效。</p>
      ${passwordField('你的管理员密码')}${foot('确认变更')}</form>`,async values=>{
        await api('/auth/accounts/'+encodeURIComponent(a.username),'PUT',{
          ...values,member_id:values.member_id||null, previous_role:a.role,previous_member_id:a.member_id
        })
        dialog.close()
        state.user=await api('/auth/me')
        navigate('accounts')
        notify('账号信息已更新。')
      })
  }
}

async function archive(show){
  const [{logs,series},recent]=await Promise.all([api('/inventory/archive'),api('/inventory/events?limit=500')])
  const lines=Object.values(series).sort((a,b)=>a.n.localeCompare(b.n,'zh'))
  if(!show(title('ARCHIVE','操作记录','新版的仓库与地点操作，以及旧站迁移的只读档案。','<button id="backup">导出 JSON 备份</button>')+
    `<div class="tools"><select aria-label="档案类型" id="kind"><option value="recent">新版操作（${recent.length}）</option>
      <option value="log">旧站日志（${logs.length}）</option>
      <option value="series">物品历史（${lines.length}）</option></select>
      <input type="search" id="filter" placeholder="搜索档案" aria-label="搜索档案"></div><div class="panel" id="records"></div>`))return
  const render=()=>{
    const term=$('#filter').value.toLowerCase()
    const match=text=>text.toLowerCase().includes(term)
    const kind=$('#kind').value
    $('#records').innerHTML=(kind==='recent'?
      recent.filter(e=>match([e.target,e.username,e.action,labels[e.action]].join(' '))).map(e=>`<div class="row"><div>
        <b>${e.kind==='location'?'地点':'仓库'} · ${esc(locationLabels[e.action]&&e.kind==='location'?locationLabels[e.action]:labels[e.action]||e.action)}</b>　${esc(e.target)}
        <p class="muted">${esc(e.username)} · ${time(e.at)}${e.version?' · v'+e.version:''}</p></div>
        ${e.kind==='warehouse'?`<button data-open="${esc(e.target_id)}">查看</button>`:''}</div>`):
      kind==='log' ?
      logs.filter(l=>match([l.op,l.action,l.detail].join(' '))).map(l=>`<div class="row"><div><b>${esc(l.action)}</b>　${esc(l.detail)}
        <p class="muted">${esc(l.op)} · ${time(l.t)}</p></div></div>`):
      lines.filter(l=>match(l.n)).map(l=>`<div class="row"><div><b>${esc(l.n)}</b>
        <p class="muted">${l.p.map(([t,q])=>time(t)+'　'+q.toLocaleString()).join('<br>')}</p></div></div>`)
    ).join('')||empty('没有匹配的历史记录')
  }
  $('#filter').oninput=$('#kind').onchange=render
  $('#backup').onclick=async e=>{
    e.currentTarget.disabled=true
    try{
      const data=await api('/inventory/export')
      const {stamp}=await import('./export.js')
      const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,1)],{type:'application/json'}))
      const a=Object.assign(document.createElement('a'),{href:url,download:`业务备份-${stamp()}.json`})
      document.body.append(a);a.click();a.remove()
      setTimeout(()=>URL.revokeObjectURL(url),1000)
    }catch(err){notify(err.message)}finally{e.target.disabled=false}
  }
  $('#records').onclick=e=>{
    const id=e.target.closest('[data-open]')?.dataset.open
    if(id)navigate('detail',id)
  }
  render()
}
const locationLabels={edit:'编辑地点',note:'地点备注',delete:'删除地点'}

const routes={list:warehouses,detail,feedback,archive,accounts,guide,items,devices,aim}
const adminOnly=['archive','accounts']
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
  document.querySelectorAll('nav button').forEach(btn=>{
    const on=btn.dataset.page===(name==='detail'||name==='list'?'stock':name)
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
    if(show(empty(e.message)+'<button id="retry">重新加载</button>'))$('#retry').onclick=()=>navigate(name,id)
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
window.addEventListener('popstate',()=>{if(state.user)open(false)})

function enter(user){
  state.user=user
  resetBoard(navigate)
  $('#gate').hidden=true
  $('#workspace').hidden=false
  $('#profile').textContent=user.game_name+' · '+roles[user.role]
  document.querySelectorAll('[data-admin]').forEach(el=>el.hidden=!admin())
  // 物品自定义影响所有页面的显示名和图标，先载入再进入首页；失败时照常使用默认名称。
  api('/inventory/item-custom').then(setCustom).catch(()=>{}).finally(()=>open())
  beat()
}

// 在线状态：页面可见时约每 30 秒上报一次，服务端 75 秒内有上报视为在线。
let beating=null
async function beat(){
  clearTimeout(beating)
  if(!state.user)return
  if(!document.hidden||miniOpen()){
    try{
      state.online=await api('/presence','POST')
      $('#online').hidden=false
      $('#online').textContent=state.online.length+' 人在线'
      if($('#online-list'))$('#online-list').innerHTML=onlineList()
      await refresh()
    }catch{}
  }
  beating=setTimeout(beat,30000)
}
const since=t=>{
  const m=Math.max(0,Math.round((Date.now()-new Date(t))/6e4))
  return m<60?`${m} 分钟`:`${Math.floor(m/60)} 小时 ${m%60} 分`
}
const onlineList=()=>(state.online||[]).map(o=>`<div class="row"><span class="name"><span class="dot-on"></span>${esc(o.game_name)}
  ${o.role==='admin'?'<small>管理员</small>':''}</span><small>在线 ${since(o.since)}</small></div>`).join('')
$('#online').onclick=()=>modal('在线成员',`<div class="panel" id="online-list">${onlineList()}</div>`)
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
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&state.user)beat()})
$('#profile').onclick=profile
document.querySelectorAll('nav button').forEach(btn=>btn.onclick=()=>navigate(btn.dataset.page))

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
    try{ enter(await api('/auth/me')) }catch(e){$('#auth-error').textContent=e.message}
  }
}
boot()
