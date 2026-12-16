import {$, api, admin, dialog, modal, notify, title, foot, esc, empty, time, state, itemKey, isCrate, tierBadge} from './ui.js'
import {loadItems, itemInfo} from './game.js'
import {labels} from './inventory.js'

const since=t=>{
  const m=Math.max(0,Math.round((Date.now()-new Date(t))/6e4))
  return m<60?`${m} 分钟`:`${Math.floor(m/60)} 小时 ${m%60} 分`
}
export const onlineList=()=>state.online?.length?state.online.map(o=>`<div class="row"><span class="name"><span class="dot-on"></span>${esc(o.game_name)}
  ${o.role==='admin'?'<small>管理员</small>':''}</span><small>在线 ${since(o.since)}</small></div>`).join(''):'<p class="row muted">暂无在线成员</p>'

export async function overview(show,navigate){
  const [notice,list,stock,recent]=await Promise.all([api('/notice'),api('/inventory/warehouses'),api('/inventory/stock'),
    api('/inventory/events?limit=6').catch(()=>[]),loadItems().catch(()=>{})])
  const open=list.filter(w=>w.status==='active'||w.status==='paused')
  const sum=pred=>stock.filter(pred).reduce((s,r)=>s+r.qty,0)
  const kpis=[
    ['地图',new Set(open.map(w=>w.region)).size],['仓库',open.length],['箱装总数',sum(r=>isCrate(r.name))],
    ['基础材料',sum(r=>itemKey(r.name)==='基础材料')],['士兵补给',sum(r=>itemKey(r.name)==='士兵补给')],
    ['战斗载具',sum(r=>itemInfo(r.name).combat_vehicle)]]
  const fresh=[...open].sort((a,b)=>new Date(b.observed_at||0)-new Date(a.observed_at||0)).slice(0,6)
  if(!show(title('OVERVIEW','总览',`${state.user.game_name}，欢迎回来。`,'<button id="guide">操作手册</button>')+
    `<section class="panel"><div class="bar"><h2>公告</h2>${admin()?'<button class="link" id="edit-notice">编辑公告</button>':''}</div>
      ${notice?`<div class="row note-text">${esc(notice.text)}</div><p class="row muted">${esc(notice.author||'')} · ${time(notice.at)}</p>`:'<p class="row muted">暂无公告</p>'}</section>
    <div class="kpis">${kpis.map(([k,v])=>`<div class="panel kpi"><small>${k}</small><strong>${v.toLocaleString()}</strong></div>`).join('')}</div>
    <div class="columns"><section class="panel"><div class="bar"><h2>最近更新的仓库</h2><button class="link" id="all">全部仓库 ›</button></div>
      ${fresh.map(w=>`<button class="list-row hit" data-id="${esc(w.id)}"><strong>${esc(w.name)}</strong><small>${esc(w.region+' / '+w.town)}</small>
        ${tierBadge(w.tier)}<small>${time(w.observed_at)}</small><span>›</span></button>`).join('')||empty('暂无仓库')}</section>
      <section class="panel"><div class="bar"><h2>在线成员</h2><small id="online-count">${state.online?.length||0} 人</small></div><div id="online">${onlineList()}</div></section></div>
    ${recent.length||admin()?`<section class="panel"><div class="bar"><h2>最近操作</h2>${admin()?'<button class="link" id="log">全部记录 ›</button>':''}</div>
      ${recent.map(e=>`<div class="row"><span>${e.kind==='location'?'地点':'仓库'} · ${esc(labels[e.action]||e.action)}　${esc(e.target)}</span><small>${esc(e.username)} · ${time(e.at)}</small></div>`).join('')||'<p class="row muted">暂无操作</p>'}</section>`:''}`))return
  $('#all').onclick=()=>navigate('list')
  $('#guide').onclick=()=>navigate('guide')
  bindRows(navigate)
  if(admin()){
    $('#log').onclick=()=>navigate('archive')
    $('#edit-notice').onclick=()=>modal('编辑公告',`<form><label>公告内容<textarea name="text" maxlength="4000" rows="7">${esc(notice?.text)}</textarea></label>
      <p class="sub">所有成员在总览页可见。留空即撤下公告。</p>${foot('发布')}</form>`,async({text})=>{
        await api('/notice','PUT',{text,version:notice?.version||0})
        dialog.close()
        notify(text.trim()?'公告已发布。':'公告已撤下。')
        navigate('overview')
      })
  }
}

function bindRows(navigate){
  document.querySelector('.columns').onclick=e=>{
    const id=e.target.closest('[data-id]')?.dataset.id
    if(id)navigate('detail',id)
  }
}
