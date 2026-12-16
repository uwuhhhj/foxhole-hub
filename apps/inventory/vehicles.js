// 载具总览：按物品合并全部正常及暂停仓库中的载具库存，区分箱装与散装。
import {$, api, esc, title, empty, notify, modal, place, state, dialog} from './ui.js'
import {icon, loadItems, itemInfo, isCrate, itemKey} from './game.js'

/**
 * 纯计算：把库存行合并成载具统计。
 * stock: [{warehouse_id, name, qty}]；info(name) → {category, combat_vehicle, display}；
 * crate(name) → 是否箱装；key(name) → 合并键（去掉箱装后缀）。
 * 返回 {combat, other}，每组按合计降序：{key, name, crate, loose, total, warehouses: Map(wid → {crate, loose, focus})}。
 */
export function vehicleRows(stock, info=itemInfo, crate=isCrate, key=itemKey){
  const merged=new Map()
  for(const r of stock){
    if(!(r.qty>0))continue
    const meta=info(r.name)
    if(meta.category!=='Vehicles')continue
    const k=key(r.name)
    if(!merged.has(k))merged.set(k,{key:k,name:meta.display,combat:meta.combat_vehicle,crate:0,loose:0,total:0,warehouses:new Map()})
    const v=merged.get(k), boxed=crate(r.name)
    // focus：仓库内原始行名去掉箱装后缀，用于在仓库明细里预填搜索。
    if(!v.warehouses.has(r.warehouse_id))v.warehouses.set(r.warehouse_id,{crate:0,loose:0,focus:String(r.name).replace(/[（(](?:箱装|crate)[）)]\s*$/i,'').trim()})
    const w=v.warehouses.get(r.warehouse_id)
    if(boxed){v.crate+=r.qty;w.crate+=r.qty}else{v.loose+=r.qty;w.loose+=r.qty}
    v.total+=r.qty
  }
  const rows=[...merged.values()].sort((a,b)=>b.total-a.total||a.name.localeCompare(b.name,'zh'))
  return {combat:rows.filter(v=>v.combat),other:rows.filter(v=>!v.combat)}
}

/** 一组的 箱装/散装/合计。 */
export const groupTotals=rows=>rows.reduce((t,v)=>({crate:t.crate+v.crate,loose:t.loose+v.loose,total:t.total+v.total}),{crate:0,loose:0,total:0})

const n=v=>v.toLocaleString()

export async function vehicles(show,navigate){
  const [stock,list]=await Promise.all([api('/inventory/stock'),api('/inventory/warehouses'),loadItems()])
  const byId=new Map(list.map(w=>[w.id,w]))
  const {combat,other}=vehicleRows(stock)
  const groups=[['战斗载具',combat],['非战斗载具',other]]
  const stat=(label,rows)=>{
    const t=groupTotals(rows)
    return `<section class="panel stat"><div class="bar"><h3>${label}</h3><small>${rows.length} 种</small></div>
      <div class="stat-row"><div><small>箱装</small><b class="mono">${n(t.crate)}</b></div>
      <div><small>散装</small><b class="mono">${n(t.loose)}</b></div>
      <div><small>合计</small><b class="mono">${n(t.total)}</b></div></div></section>`
  }
  if(!show(title('VEHICLES','载具总览','统计正常和已暂停仓库中的载具，箱装与散装分开计数。','<button id="refresh">刷新</button>')+
    `<div class="grid stats">${groups.map(([label,rows])=>stat(label,rows)).join('')}</div>
    <div class="tools"><input type="search" id="query" placeholder="搜索载具名称" aria-label="搜索载具">
    <span class="muted" id="hint">点击载具查看所在仓库</span></div><div id="vehicles"></div>`))return
  $('#refresh').onclick=()=>navigate('vehicles')
  const all=new Map([...combat,...other].map(v=>[v.key,v]))
  const table=(label,rows)=>`<section class="panel"><div class="bar"><h3>${label}</h3><small>${rows.length} 种</small></div>
    <div class="vt head"><span>物品</span><span>箱装</span><span>散装</span><span>合计</span><span>仓库数</span></div>
    ${rows.map(v=>`<button class="vt" data-key="${esc(v.key)}"><span class="name">${icon(v.name)}${esc(v.name)}</span>
      <b class="mono">${n(v.crate)}</b><b class="mono">${n(v.loose)}</b><b class="mono">${n(v.total)}</b>
      <span class="mono">${v.warehouses.size}</span></button>`).join('')||'<div class="row muted">没有匹配的载具</div>'}</section>`
  const render=()=>{
    const q=$('#query').value.trim().toLowerCase()
    const hit=v=>v.name.toLowerCase().includes(q)
    $('#vehicles').innerHTML=all.size?groups.map(([label,rows])=>table(label,rows.filter(hit))).join(''):empty('仓库中暂无载具库存')
  }
  $('#query').oninput=render
  $('#vehicles').onclick=e=>{
    const v=all.get(e.target.closest('[data-key]')?.dataset.key)
    if(v)where(v,byId,navigate)
  }
  render()
}

function where(v,byId,navigate){
  const rows=[...v.warehouses].map(([id,c])=>({id,w:byId.get(id),...c,total:c.crate+c.loose}))
    .sort((a,b)=>b.total-a.total)
  modal(v.name,`<div class="panel"><div class="vt head where"><span>仓库</span><span>箱装</span><span>散装</span><span>小计</span><span></span></div>
    ${rows.map(r=>`<div class="vt where"><span><strong>${esc(r.w?.name||'未知仓库')}</strong><small>${r.w?place(r.w):''}</small></span>
      <b class="mono">${n(r.crate)}</b><b class="mono">${n(r.loose)}</b><b class="mono">${n(r.total)}</b>
      <span>${r.w?`<button class="link" data-open="${esc(r.id)}">查看</button>`:''}</span></div>`).join('')}</div>
    <p class="sub">合计 箱装 ${n(v.crate)} · 散装 ${n(v.loose)} · 共 ${n(v.total)}</p>`,null,true)
  dialog.querySelector('.panel').onclick=e=>{
    const id=e.target.closest('[data-open]')?.dataset.open
    if(!id)return
    state.focus=v.warehouses.get(id)?.focus||v.name
    dialog.close()
    try{navigate('detail',id)}catch(err){notify(err.message)}
  }
}
