import {$, state, api, admin, dialog, modal, notify, title, foot, path, warehouse, esc,
  options, types, statuses, status, place, time, empty} from './ui.js'
import {importStock, saveSnapshot, clockField} from './paste.js'

const commands={active:['pause','archive','delete'],paused:['resume','archive','delete'],
  archived:['restore','delete'],deleted:['restore']}
const labels={pause:'暂停同步',resume:'恢复同步',archive:'归档',delete:'删除',restore:'恢复',
  snapshot:'更新库存',create:'创建仓库',resync:'重新同步',note:'修改备注'}
const explains={pause:'仍参与汇总，只有管理员可手动重新同步。',resume:'允许写入新的库存快照。',
  archive:'退出汇总并停止同步，保留全部库存。',delete:'移出汇总并标记为已删除，仍可由管理员恢复。',restore:'恢复后进入暂停状态，重新计入汇总。'}

export async function warehouses(show,navigate){
  const list=await api(path+(admin()?'?include_inactive=true':''))
  const active=list.filter(w=>w.status==='active'||w.status==='paused')
  if(!show(title('WAREHOUSES','仓库',`${new Set(active.map(w=>w.location_id)).size} 个地点 · ${active.length} 个仓库参与汇总`,
    '<button id="refresh">刷新</button><button class="primary" id="create">＋ 新建仓库</button>')+
    `<div class="tools"><input type="search" id="query" placeholder="搜索地点、仓库或备注" aria-label="搜索仓库">
      <select aria-label="仓库状态" id="scope"><option value="open">正常及暂停</option>
      ${options(Object.entries(statuses).filter(([key])=>admin()||['active','paused'].includes(key)))}
      ${admin()?'<option value="all">全部状态</option>':''}</select>
      <span class="muted">点击仓库查看明细或导入库存</span></div><div id="locations"></div>`))return
  $('#refresh').onclick=()=>navigate('list')
  $('#create').onclick=()=>importStock(null,navigate)
  const render=()=>{
    const query=$('#query').value.trim().toLowerCase(), mode=$('#scope').value
    const groups=new Map()
    for(const w of list){
      if(mode==='open' ? !active.includes(w) : mode!=='all' && w.status!==mode)continue
      if(![w.name,w.region,w.town,w.structure,w.note].join(' ').toLowerCase().includes(query))continue
      if(!groups.has(w.location_id))groups.set(w.location_id,[])
      groups.get(w.location_id).push(w)
    }
    $('#locations').innerHTML=Array.from(groups.values()).map(group=>`<section class="panel">
      <div class="bar"><h2>${place(group[0])}</h2><small>${group.length} 个仓库</small></div>
      ${group.map(w=>`<button class="list-row" data-id="${esc(w.id)}">
        <strong>${esc(w.name)}</strong><small>${types[w.access]||esc(w.access)}</small><span>${status(w.status)}</span>
        <small title="${esc(w.note)}">${esc(w.note||'—')}</small><small>${time(w.observed_at)}</small><span>›</span>
      </button>`).join('')}</section>`).join('')||empty('暂无符合条件的仓库')
  }
  $('#scope').onchange=$('#query').oninput=render
  $('#locations').onclick=e=>{
    const row=e.target.closest('[data-id]')
    if(row)navigate('detail',row.dataset.id)
  }
  render()
}

export function cards(sections,filter=()=>true,editable=false) {
  return sections.map((s,i)=>{
    const rows=s.rows.map((r,j)=>{
      if(!filter(r,i,j))return ''
      const count=editable?`<input type="number" min="0" max="2147483647" step="1" required inputmode="numeric"
        aria-label="${esc(r.name)} 第 ${j+1} 行" data-row="${j}" data-section="${i}" value="${r.qty}">`:
        `<strong>${r.qty.toLocaleString()}</strong>`
      return `<div class="item ${r.qty?'':'zero'}"><span>${esc(r.name)}</span>${count}</div>`
    }).join('')
    return rows?`<section class="panel"><div class="bar"><h3>${esc(s.label||'未分组')}</h3><small>共 ${s.rows.length} 行</small></div><div class="items">${rows}</div></section>`:''
  }).join('') || empty('暂无匹配物品，请调整搜索条件或显示零库存。')
}

function controls(sections,editable=false){
  return `<div class="controls">
    <input id="query" type="search" aria-label="搜索物品" placeholder="搜索物品名称">
    <select id="section" aria-label="库存分组"><option value="">全部分组</option>
      ${options(sections.map((s,i)=>[i,s.label||'未分组']))}</select>
    <label class="check"><input type="checkbox" id="zeros" ${editable?'checked':''}>显示零库存</label>
    <span class="muted" id="numbers"></span></div><div id="items"></div>`
}

function bindItems(sections,editable=false,original=null){
  const render=()=>{
    const query=$('#query').value.trim().toLowerCase()
    const group=$('#section').value
    let hits=0
    const filter=(r,i)=>{
      const match=(group===''||Number(group)===i)&&($('#zeros').checked||r.qty>0)&&r.name.toLowerCase().includes(query)
      if(match)hits++
      return match
    }
    $('#items').innerHTML=cards(sections,filter,editable)
    $('#numbers').textContent=`显示 ${hits} 行`
    if(editable){
      document.querySelectorAll('[data-row]').forEach(input=>{
        const {section:i,row:j}=input.dataset
        input.classList.toggle('changed',original[i].rows[j].qty!==Number(input.value))
      })
    }
  }
  $('#query').oninput=$('#section').onchange=$('#zeros').onchange=render
  render()
}

export async function summary(show){
  const groups=new Map()
  for(const r of await api('/inventory/summary')){
    if(!groups.has(r.label))groups.set(r.label,{label:r.label,rows:[]})
    groups.get(r.label).rows.push(r)
  }
  const sections=Array.from(groups.values()).sort((a,b)=>a.label.localeCompare(b.label,'zh'))
  if(!show(title('INVENTORY','库存汇总','统计正常和已暂停仓库，同组同名物品合计。')+controls(sections)))return
  bindItems(sections)
}

async function log(w){
  try{
    const events=await api(warehouse(w.id)+'/history')
    modal('操作记录 · '+w.name,events.length?`<div class="panel">${events.map(e=>`<div class="row">
      <div><b>${labels[e.action]||esc(e.action)}</b> · v${e.version}<p class="muted">${esc(e.username)} · ${time(e.at)}</p></div></div>`).join('')}</div>`:empty('上线后暂无操作记录'))
  }catch(e){notify(e.message)}
}

function action(w,key,navigate){
  modal(labels[key]+' · '+w.name,`<form><p>${explains[key]}</p>${foot('确认'+labels[key])}</form>`,async()=>{
    await api(warehouse(w.id)+'/actions','POST',{action:key,version:w.version})
    dialog.close()
    navigate('detail',w.id)
    notify('仓库状态已更新。')
  })
}

function note(w,navigate){
  modal('仓库备注',`<form><label>${esc(w.name)}<textarea name="note" maxlength="2000" rows="5">${esc(w.note)}</textarea></label>${foot('保存备注')}</form>`,async({note})=>{
    await api(warehouse(w.id)+'/note','PATCH',{note,version:w.version})
    dialog.close()
    navigate('detail',w.id)
  })
}

export async function detail(show,navigate,id){
  const w=await api(warehouse(id))
  const allowed=(w.status==='active'&&(w.access!=='Public'||admin()))||(w.status==='paused'&&admin())
  const adminTools=admin()?`<button id="log">操作记录</button>${commands[w.status].map(key=>
    `<button class="${key==='delete'?'danger':''}" data-action="${key}">${labels[key]}</button>`).join('')}`:''
  const render=editable=>{
    const sections=structuredClone(w.sections)
    const tools=allowed&&!editable?`<button id="edit">编辑数量</button>
      <button class="primary" id="paste">${w.status==='paused'?'重新同步':'导入库存'}</button>`:''
    if(!show(title('STOCKPILE',w.name,`${place(w)}　${types[w.access]||esc(w.access)}　${status(w.status)}`,tools)+
      `<div class="panel"><div class="bar"><div class="group">
        <button class="link" id="back">‹ 仓库列表</button><small>采集于 ${time(w.observed_at)} · v${w.version}</small>
        </div><div class="group">${editable?'':adminTools}
        ${allowed&&!editable?'<button id="note">修改备注</button>':''}</div></div>
        ${w.note?`<div class="row">${esc(w.note)}</div>`:''}</div>
      ${w.status==='paused'?'<p class="info warn">此仓库已暂停同步，库存仍计入汇总。管理员可手动重新同步。</p>':''}
      ${controls(sections,editable)}
      ${editable?`<form class="actions" id="adjust"><span id="changes">已修改 0 行</span>${clockField()}
        <div class="group"><button type="button" id="cancel">取消</button>
        <button type="submit" class="primary">${w.status==='paused'?'重新同步':'保存库存'}</button></div>
        <p class="error" role="alert"></p></form>`:''}`))return
    $('#back').onclick=()=>navigate('list')
    bindItems(sections,editable,w.sections)
    if(!editable){
      if(allowed){
        $('#edit').onclick=()=>{
          render(true)
          $('#zeros').focus()
        }
        $('#paste').onclick=()=>importStock(w,navigate)
        $('#note').onclick=()=>note(w,navigate)
      }
      if(admin()){
        $('#log').onclick=()=>log(w)
        document.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>action(w,b.dataset.action,navigate))
      }
      return
    }
    const changes=new Set()
    $('#items').oninput=event=>{
      const input=event.target
      const {section:i,row:j}=input.dataset
      if(!input.validity.valid){
        input.reportValidity()
        return
      }
      const qty=input.valueAsNumber
      sections[i].rows[j].qty=qty
      const different=qty!==w.sections[i].rows[j].qty
      const key=i+'-'+j
      if(different)changes.add(key)
      else changes.delete(key)
      input.classList.toggle('changed',different)
      $('#changes').textContent=`已修改 ${changes.size} 行`
      state.editing=!!changes.size
    }
    $('#cancel').onclick=()=>navigate('detail',w.id)
    $('#adjust').onsubmit=async event=>{
      event.preventDefault()
      const invalid=$('#items input:invalid')
      if(invalid){invalid.reportValidity();return}
      const button=$('#adjust button[type=submit]')
      if(!changes.size)return notify('没有修改数量。')
      button.disabled=true
      try{
        const clock=$('#adjust input[name=clock]').value
        await saveSnapshot(w,sections,clock,navigate,null,changes.size)
      }catch(e){
        if($('#adjust .error'))$('#adjust .error').textContent=e.message
      }finally{button.disabled=false}
    }
  }
  render(false)
}
