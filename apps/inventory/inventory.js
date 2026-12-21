import {$, state, api, admin, dialog, modal, notify, showError, title, foot, path, warehouse, esc,
  options, types, statuses, status, place, time, empty, tierBadge, age} from './ui.js'
import {zoneOf} from './board-data.js'
import {importStock, saveSnapshot, clockField} from './paste.js'
import {batchImport} from './batch.js'
import {icon, label, loadItems, loadJson, itemInfo, isCrate} from './game.js'

let catData=null
loadJson('categories.json').then(d=>{catData=d}).catch(()=>{})
import {downloadCsv, downloadXlsx, stamp} from './export.js'
import {editLocation, removeLocation, locationNote, mapNote, editWarehouse} from './locations.js'

const commands={active:['pause','archive','delete'],paused:['resume','archive','delete'],
  archived:['restore','delete'],deleted:[]}
export const labels={pause:'暂停同步',resume:'恢复同步',archive:'归档',delete:'删除',restore:'恢复',
  snapshot:'更新库存',create:'创建仓库',resync:'重新同步',note:'修改备注',edit:'编辑仓库'}
const explains={pause:'仍计入库存，只有管理员可手动重新同步。',resume:'允许写入新的库存快照。',
  archive:'退出库存统计并停止同步，保留全部库存。',delete:'永久删除仓库，保留操作记录，无法恢复。如需恢复请改用归档。',restore:'恢复后进入暂停状态，重新计入库存。'}

const placeOf=w=>[w.region,w.town,w.structure].join(' / ')

async function exportAll(list,locs,maps,excel){
  const stock=await api('/inventory/stock?include_zero=true')
  const byId=new Map(list.map(w=>[w.id,w])), locById=new Map(locs.map(l=>[l.id,l]))
  const mapNotes=new Map(maps.map(m=>[m.region,m.note]))
  if(!excel){
    const rows=[['地区','城镇','设施','地点标签','地点备注','地图备注','仓库','仓库类型','仓库状态','仓库备注','分组','物品','数量','采集时间']]
    for(const r of stock){
      const w=byId.get(r.warehouse_id)
      if(!w)continue
      const l=locById.get(w.location_id)
      rows.push([w.region,w.town,w.structure,w.tier,l?.note||'',mapNotes.get(w.region)||'',w.name,types[w.access]||w.access,
        statuses[w.status],w.note,r.label,r.name,r.qty,w.observed_at?new Date(w.observed_at).toLocaleString('zh-CN',{hour12:false}):''])
    }
    return downloadCsv(`库存明细-${stamp()}.csv`,rows)
  }
  const head=[['导出时间',new Date().toLocaleString('zh-CN',{hour12:false}),'导出人',state.user.game_name]]
  const totals=await api('/inventory/summary')
  const sheets=[{name:'全团汇总',rows:[...head,[],['分组','物品','数量'],...totals.filter(t=>t.qty>0)
    .sort((a,b)=>a.label.localeCompare(b.label,'zh')||b.qty-a.qty).map(t=>[t.label,t.name,t.qty])],bold:[2]}]
  const per=new Map()
  for(const r of stock)if(r.qty>0){
    if(!per.has(r.warehouse_id))per.set(r.warehouse_id,[])
    per.get(r.warehouse_id).push(r)
  }
  for(const [id,rows] of per){
    const w=byId.get(id)
    if(!w)continue
    sheets.push({name:w.town+' - '+w.name,rows:[[placeOf(w)+' / '+w.name],
      ['采集时间',time(w.observed_at),'状态',statuses[w.status]],[],['分组','物品','数量'],
      ...rows.map(r=>[r.label,r.name,r.qty])],bold:[0,3]})
  }
  downloadXlsx(`库存汇总-${stamp()}.xlsx`,sheets)
}

const SAMPLE='示例平原 - 北港 - 海港 - 一号仓 - Reserve - X: 0.45 Y: 0.66,2026.01.01-08.00.00\n基础材料 (箱装),40\n士兵补给 (箱装),12\n柴油,0'
const guide=`<section class="panel hero"><h2>还没有仓库</h2><ol>
  <li>在游戏里打开仓库，复制库存（带坐标的表头会一起复制）。</li>
  <li>回到这里，在页面空白处按 Ctrl+V，或点「批量导入」粘贴。多个仓库可以一次粘贴。</li>
  <li>核对仓库和采集时间后确认，之后可在「库存」页查看。</li></ol>
  <button id="sample">载入示例文本</button></section>`

/** 三类仓库：[地点标签, 这一类用来做什么]。 */
const homes={front:['前线','算作前线库存，决定还要运多少'],transit:['中转','计入总库存，前线缺货时先从这里发运'],
  rear:['后勤','计入总库存，中转不够时从这里补，生产取料和回库也在这里'],other:['其他','只供查询，不计入总库存、生产缺口和发运']}
export async function warehouses(show,navigate){
  const [list,locs,maps,stockRows]=await Promise.all([api(path+(admin()?'?include_inactive=true':'')),
    api('/inventory/locations'),api('/inventory/map-notes'),api('/inventory/stock')])
  const sizes=new Map()
  for(const r of stockRows){
    const v=sizes.get(r.warehouse_id)||{kinds:0,crates:0}
    v.kinds++
    if(isCrate(r.name))v.crates+=r.qty
    sizes.set(r.warehouse_id,v)
  }
  const size=w=>{const v=sizes.get(w.id);return v?` · ${v.kinds} 种 · ${v.crates.toLocaleString()} 箱`:''}
  const active=list.filter(w=>w.status==='active'||w.status==='paused')
  const noteOf=new Map(maps.map(m=>[m.region,m]))
  if(!show(title('WAREHOUSES',admin()?'仓库管理':'仓库列表',`${new Set(active.map(w=>w.location_id)).size} 个地点 · ${active.length} 个仓库计入库存`,
    `<button id="refresh">刷新</button><button id="csv">导出 CSV</button>${admin()?'<button id="xlsx">导出 Excel</button>':''}
    <button id="batch">批量导入</button>${admin()?'<button class="primary" id="create">＋ 新建仓库</button>':''}`)+
    `<div class="tools"><input type="search" id="query" placeholder="搜索地点、仓库或备注" aria-label="搜索">
      <select aria-label="仓库状态" id="scope"><option value="open">正常及暂停</option>
      ${options(Object.entries(statuses).filter(([key])=>key!=='deleted'&&(admin()||['active','paused'].includes(key))))}
      ${admin()?'<option value="all">全部状态</option>':''}</select>
      </div><div id="locations"></div>`))return
  const reload=()=>navigate('list')
  $('#refresh').onclick=reload
  if(admin())$('#create').onclick=()=>importStock(null,navigate)
  $('#batch').onclick=()=>batchImport(navigate)
  $('#locations').addEventListener('click',e=>{if(e.target.id==='sample')batchImport(navigate,SAMPLE)})
  const exporting=excel=>async e=>{
    const b=e.currentTarget
    b.disabled=true
    try{await exportAll(list,locs,maps,excel)}catch(err){notify(err)}finally{b.disabled=false}
  }
  $('#csv').onclick=exporting(false)
  if(admin())$('#xlsx').onclick=exporting(true)
  const places=()=>{
    const query=$('#query').value.trim().toLowerCase(), mode=$('#scope').value
    const byLoc=new Map(locs.map(l=>[l.id,{loc:l,rows:[]}]))
    for(const w of list){
      if(mode==='open' ? !active.includes(w) : mode!=='all' && w.status!==mode)continue
      byLoc.get(w.location_id)?.rows.push(w)
    }
    const groups={front:[],transit:[],rear:[],other:[]}
    for(const {loc,rows} of byLoc.values()){
      // 空地点只在默认视图向管理员显示，方便清理。
      if(!rows.length&&!(admin()&&mode==='open'&&!loc.warehouses))continue
      const text=[loc.region,loc.town,loc.structure,loc.tier,loc.note,noteOf.get(loc.region)?.note,...rows.flatMap(w=>[w.name,w.note])].join(' ').toLowerCase()
      if(text.includes(query))groups[zoneOf[loc.tier]||'other'].push({loc,rows})
    }
    const line=w=>{
      const seen=w.observed_at&&new Date(w.observed_at), [ago,tone]=age(seen), v=sizes.get(w.id)
      return `<button class="store" data-id="${esc(w.id)}"><strong>${esc(w.name)}${w.status==='active'?'':status(w.status)}</strong><small>${types[w.access]||esc(w.access)}</small>
        <small class="store-size">${v?`${v.kinds} 种，${v.crates.toLocaleString()} 箱`:'空'}</small><small class="seen ${tone}" title="${seen?'采集于 '+time(w.observed_at):'没有采集时间'}">${ago}</small>${w.note?`<small class="store-note">${esc(w.note)}</small>`:''}</button>`
    }
    const card=zone=>({loc,rows})=>{
      const m=noteOf.get(loc.region), odd=admin()&&zone!=='front'&&rows.some(w=>w.name.includes('前线'))
      return `<article class="site"><header><h3>${esc(loc.region)}<small>${esc(loc.town)} ${esc(loc.structure)}</small></h3>${admin()?
        `<div class="sort-to" role="group" aria-label="归到哪一类">${Object.entries(homes).map(([z,[name]])=>`<button data-zone="${z}" data-loc="${esc(loc.id)}" aria-pressed="${z===zone}">${name}</button>`).join('')}</div>`:''}</header>
        ${odd?'<p class="site-hint">仓库名里有「前线」，但没有算作前线库存。如果它在前线，点上面的「前线」。</p>':''}
        ${m?`<p class="site-note">${esc(loc.region)}：${esc(m.note)}</p>`:''}${loc.note?`<p class="site-note">${esc(loc.note)}</p>`:''}
        <div>${rows.map(line).join('')||'<p class="site-note">没有仓库</p>'}</div>
        <footer>${homes[zone][0]===loc.tier?'':`<span>标签：${esc(loc.tier)}</span>`}<button data-loc-note="${esc(loc.id)}">地点备注</button><button data-map="${esc(loc.region)}">地图备注</button>${admin()?`<button data-loc-edit="${esc(loc.id)}">编辑地点</button>${loc.warehouses?'':`<button class="danger" data-loc-del="${esc(loc.id)}">删除</button>`}`:''}</footer></article>`
    }
    const shown=Object.entries(groups).filter(([,g])=>g.length||!query&&mode==='open'&&list.length)
    $('#locations').innerHTML=shown.map(([z,g])=>{
      const total=g.flatMap(x=>x.rows).reduce((s,w)=>s+(sizes.get(w.id)?.crates||0),0)
      return `<section class="home-${z}"><h2>${homes[z][0]}仓库<small>${homes[z][1]}</small><span>${g.reduce((s,x)=>s+x.rows.length,0)} 个仓库，${total.toLocaleString()} 箱</span></h2>
        <div class="sites">${g.map(card(z)).join('')||'<p class="site-note">还没有。</p>'}</div></section>`}).join('')||(list.length?empty('暂无符合条件的仓库'):guide)
  }
  // 改归类就是改地点标签，其余信息原样带回。
  const sortTo=async(loc,zone)=>{
    if((zoneOf[loc.tier]||'other')===zone)return
    const {region,town,structure,version}=loc
    try{
      Object.assign(loc,await api('/inventory/locations/'+encodeURIComponent(loc.id),'PUT',{region,town,structure,tier:homes[zone][0],version}))
      notify(`「${region} ${town}」已归到${homes[zone][0]}仓库。`)
      places()
    }catch(e){notify(e);reload()}
  }
  $('#scope').onchange=$('#query').oninput=places
  const locOf=id=>locs.find(l=>l.id===id)
  $('#locations').onclick=e=>{
    const t=e.target.closest('[data-id],[data-zone],[data-map],[data-loc-note],[data-loc-edit],[data-loc-del]')
    if(!t)return
    const d=t.dataset
    if(d.id)navigate('detail',d.id)
    else if(d.zone)sortTo(locOf(d.loc),d.zone)
    else if(d.map!==undefined)mapNote(d.map,noteOf.get(d.map),reload)
    else if(d.locNote)locationNote(locOf(d.locNote),reload)
    else if(d.locEdit)editLocation(locOf(d.locEdit),reload)
    else if(d.locDel)removeLocation(locOf(d.locDel),reload)
  }
  places()
}

export function cards(sections,filter=()=>true,editable=false) {
  return sections.map((s,i)=>{
    const rows=s.rows.map((r,j)=>{
      if(!filter(r,i,j))return ''
      const count=editable?`<input type="number" min="0" max="2147483647" step="1" required inputmode="numeric"
        aria-label="${esc(r.name)} 第 ${j+1} 行" data-row="${j}" data-section="${i}" value="${r.qty}">`:
        `<strong>${r.qty.toLocaleString()}</strong>`
      return `<div class="item ${r.qty?'':'zero'}"><span class="name" title="${esc(r.name)}">${icon(r.name)}${esc(label(r.name))}</span>${count}</div>`
    }).join('')
    return rows?`<section class="panel"><div class="bar"><h3>${esc(s.label||'未分组')}</h3><small>共 ${s.rows.length} 行</small></div><div class="items">${rows}</div></section>`:''
  }).join('') || empty('暂无匹配物品，请调整搜索条件或显示零库存。')
}

function controls(sections,editable=false,query=''){
  return `<div class="controls">
    <input id="query" type="search" aria-label="搜索物品" placeholder="搜索物品名称" value="${esc(query)}">
    <select id="section" aria-label="库存分组"><option value="">全部分组</option>
      ${options(sections.map((s,i)=>[i,s.label||'未分组']))}</select>
    ${editable?'':'<select id="groupby" aria-label="分组方式"><option value="">按游戏分组</option><option value="cat">按物品分类</option></select>'}
    <label class="check"><input type="checkbox" id="zeros" ${editable?'checked':''}>显示零库存</label>
    <span class="muted" id="numbers"></span></div><div id="items"></div>`
}

// 按游戏分类重新分组（只读视图），组内按数量降序，与旧站明细一致。
function byCategory(sections){
  const groups=new Map()
  for(const s of sections)for(const r of s.rows){
    const c=itemInfo(r.name).category||'?'
    if(!groups.has(c))groups.set(c,[])
    groups.get(c).push(r)
  }
  const order=[...(catData?.order||[]),'?']
  return [...groups].sort((a,b)=>order.indexOf(a[0])-order.indexOf(b[0]))
    .map(([c,rows])=>({label:catData?.categories?.[c]?.zh||'未分类',rows:rows.sort((a,b)=>b.qty-a.qty)}))
}

function bindItems(sections,editable=false,original=null){
  const render=()=>{
    const query=$('#query').value.trim().toLowerCase()
    const cat=$('#groupby')?.value==='cat'
    $('#section').hidden=cat
    const group=cat?'':$('#section').value
    let hits=0, empties=0
    const filter=(r,i)=>{
      const inScope=(group===''||Number(group)===i)&&(r.name.toLowerCase().includes(query)||itemInfo(r.name).display.toLowerCase().includes(query))
      if(inScope&&!r.qty&&!$('#zeros').checked)empties++
      const match=inScope&&($('#zeros').checked||r.qty>0)
      if(match)hits++
      return match
    }
    $('#items').innerHTML=cards(cat?byCategory(sections):sections,filter,editable)
    $('#numbers').textContent=`显示 ${hits} 行`+(empties?` · 另有 ${empties} 项空缺`:'')
    if(editable){
      document.querySelectorAll('[data-row]').forEach(input=>{
        const {section:i,row:j}=input.dataset
        input.classList.toggle('changed',original[i].rows[j].qty!==Number(input.value))
      })
    }
  }
  $('#query').oninput=$('#section').onchange=$('#zeros').onchange=render
  if($('#groupby'))$('#groupby').onchange=render
  render()
}

async function log(w){
  try{
    const events=await api(warehouse(w.id)+'/history')
    modal('操作记录 · '+w.name,events.length?`<div class="panel">${events.map(e=>`<div class="row">
      <div><b>${labels[e.action]||esc(e.action)}</b> · v${e.version}<p class="muted">${esc(e.username)} · ${time(e.at)}</p></div></div>`).join('')}</div>`:empty('上线后暂无操作记录'))
  }catch(e){notify(e)}
}

function action(w,key,navigate){
  modal(labels[key]+' · '+w.name,`<form><p>${explains[key]}</p>${foot('确认'+labels[key])}</form>`,async()=>{
    await api(warehouse(w.id)+'/actions','POST',{action:key,version:w.version})
    dialog.close()
    if(key==='delete')navigate('stock')
    else navigate('detail',w.id)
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
  // 变动记录只对两级管理员开放，普通成员不请求 changes，照常读取库存。
  const [w,delta,all]=await Promise.all([api(warehouse(id)),admin()?api(warehouse(id)+'/changes').catch(()=>null):null,api(path).catch(()=>[]),loadItems().catch(()=>{})])
  const siblings=all.filter(x=>x.location_id===w.location_id&&x.id!==w.id&&(x.status==='active'||x.status==='paused'))
  let focus=state.focus||''
  state.focus=''
  const allowed=(w.status==='active'&&(w.access!=='Public'||admin()))||(w.status==='paused'&&admin())
  const adminTools=admin()?`<button id="log">操作记录</button><button id="attrs">编辑仓库</button>${commands[w.status].map(key=>
    `<button class="${key==='delete'?'danger':''}" data-action="${key}">${labels[key]}</button>`).join('')}`:''
  const render=editable=>{
    const sections=structuredClone(w.sections)
    const tools=allowed&&!editable?`<button id="edit">编辑数量</button>
      <button class="primary" id="paste">${w.status==='paused'?'重新同步':'导入库存'}</button>`:''
    if(!show(title('STOCKPILE',w.name,`${place(w)}　${types[w.access]||esc(w.access)}　${status(w.status)}`,tools)+
      `<div class="panel"><div class="bar"><div class="group">
        <button class="link" id="back">‹ 返回库存</button><small>采集于 ${time(w.observed_at)} · v${w.version}</small>
        </div><div class="group">${editable?'':adminTools}
        ${editable?'':'<button id="export">导出 CSV</button>'}
        ${allowed&&!editable?'<button id="note">修改备注</button>':''}</div></div>
        ${w.note?`<div class="row">${esc(w.note)}</div>`:''}
        ${siblings.length&&!editable?`<div class="row group"><small>同地点仓库</small>${siblings.map(x=>`<button class="link" data-sibling="${esc(x.id)}">${esc(x.name)}</button>`).join('')}</div>`:''}
        ${delta?.at&&!editable?`<div class="row"><small>${esc(labels[delta.action]||delta.action)} · 登记人 ${esc(delta.username)} · ${time(delta.at)}</small>
          ${delta.deltas.length?`<details class="deltas"><summary>本次变化 ${delta.deltas.length} 项</summary><div class="group">${delta.deltas.slice(0,60).map(d=>
            `<span class="badge ${d.delta>0?'active':'deleted'}">${esc(d.name)} ${d.delta>0?'+':''}${d.delta.toLocaleString()}</span>`).join('')}</div></details>`:'<small> · 数量无变化</small>'}</div>`:''}</div>
      ${w.status==='paused'?'<p class="info warn">此仓库已暂停同步，仍计入库存。管理员可手动重新同步。</p>':''}
      ${controls(sections,editable,focus)}
      ${editable?`<form class="actions" id="adjust"><span id="changes">已修改 0 行</span>${clockField()}
        <div class="group"><button type="button" id="cancel">取消</button>
        <button type="submit" class="primary">${w.status==='paused'?'重新同步':'保存库存'}</button></div>
        <p class="error" role="alert"></p></form>`:''}`))return
    $('#back').onclick=()=>navigate('stock')
    document.querySelectorAll('[data-sibling]').forEach(b=>b.onclick=()=>navigate('detail',b.dataset.sibling))
    bindItems(sections,editable,w.sections)
    focus=''
    if(!editable){
      $('#export').onclick=()=>downloadCsv(`${w.town}-${w.name}-${stamp()}.csv`,[['地点',placeOf(w),'仓库',w.name],
        ['采集时间',time(w.observed_at),'版本',w.version],[],['分组','行','物品','数量'],
        ...w.sections.flatMap(s=>s.rows.map((r,j)=>[s.label,j+1,r.name,r.qty]))])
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
        $('#attrs').onclick=()=>editWarehouse(w,saved=>navigate('detail',saved.id)).catch(e=>notify(e))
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
        showError($('#adjust .error'),e)
        if(e.code==='version_conflict')await clash(sections,changes)
      }finally{button.disabled=false}
    }
  }
  /** 保存时版本冲突：不覆盖、不重放。读取最新库存，列出对方也改过的行；结构没变时可由用户确认后载入最新版本并保留自己改的行。 */
  async function clash(mine,changes){
    const box=$('#adjust .error')
    const latest=await api(warehouse(w.id)).catch(()=>null)
    if(!box?.isConnected)return
    const edits=[...changes].map(k=>{const [i,j]=k.split('-').map(Number);return {i,j,row:w.sections[i].rows[j],qty:mine[i].rows[j].qty}})
    const list=edits.map(e=>`${e.row.name} → ${e.qty.toLocaleString()}`).join('、')
    const fits=latest&&latest.sections.length===w.sections.length&&latest.sections.every((s,i)=>s.rows.length===w.sections[i].rows.length&&s.rows.every((r,j)=>r.name===w.sections[i].rows[j].name))
    const theirs=fits?edits.filter(e=>latest.sections[e.i].rows[e.j].qty!==e.row.qty):[]
    box.insertAdjacentHTML('beforeend',`<span class="clash-note">${latest?`最新为 v${latest.version}，采集于 ${time(latest.observed_at)}。`:'读取最新库存失败，请稍后点「取消」重新打开。'}
      你改的 ${edits.length} 行：${esc(list)}。${theirs.length?`其中 ${theirs.length} 行对方也改过：${theirs.map(e=>`${esc(e.row.name)}（原 ${e.row.qty.toLocaleString()}，现 ${latest.sections[e.i].rows[e.j].qty.toLocaleString()}）`).join('、')}。`:''}
      ${fits?'<button type="button" class="link" id="rebase">载入最新库存，保留我改的行</button>':latest?'仓库的行已变化，请记下修改后点「取消」重新编辑。':''}</span>`)
    $('#rebase')?.addEventListener('click',()=>{
      // 用户确认后才换成最新版本；随后仍需再次点击保存并确认。
      const clock=$('#adjust input[name=clock]')?.value
      Object.assign(w,latest)
      render(true)
      if(clock)$('#adjust input[name=clock]').value=clock
      for(const e of edits){
        const input=document.querySelector(`#items [data-section="${e.i}"][data-row="${e.j}"]`)
        if(input){input.value=e.qty;input.dispatchEvent(new Event('input',{bubbles:true}))}
      }
      notify('已载入最新库存并保留你改的行，请核对后再保存。')
    })
  }
  render(false)
}
