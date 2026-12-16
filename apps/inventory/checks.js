import {$, api, admin, dialog, modal, notify, title, foot, esc, empty, itemKey, time, state} from './ui.js'
import {icon, label} from './game.js'

const parseItems=text=>text.split(/\r?\n/).map(l=>l.trim()).filter(Boolean).map((line,i)=>{
  const m=line.match(/^(.+?)(?:\s*[,，\t]\s*(\d+))?$/)
  if(!m||!m[1].trim())throw Error(`第 ${i+1} 行格式有误，请使用「物品名,数量」，数量可省略。`)
  return {name:m[1].trim(),qty:Number(m[2]||0)}
})

// 范围内按统一物品键合计（箱装与散装合并），need 为 0 时只显示现有量。
export function compare(tpl,stock,byId){
  const scope=tpl.all_warehouses?null:new Set(tpl.warehouse_ids)
  return tpl.items.map(it=>{
    const key=itemKey(it.name), hits=stock.filter(r=>byId.has(r.warehouse_id)&&(!scope||scope.has(r.warehouse_id))&&itemKey(r.name)===key)
    const have=hits.reduce((s,r)=>s+r.qty,0)
    return {...it,have,miss:Math.max(0,it.qty-have),hits}
  })
}

function edit(tpl,list,done){
  const chosen=new Set(tpl?.warehouse_ids||[])
  const tierSet=[...new Set(list.map(w=>w.tier))]
  modal(tpl?'编辑核对表':'新建核对表',`<form>
    <label>名称<input name="name" required maxlength="180" value="${esc(tpl?.name)}"></label>
    <label>物资清单<textarea name="items" required rows="8" placeholder="每行「物品名,需要数量」，数量留空表示只看现有量&#10;士兵补给（箱装）,50&#10;基础材料（箱装）">${esc((tpl?.items||[]).map(i=>i.name+(i.qty?','+i.qty:'')).join('\n'))}</textarea></label>
    <label>备注<input name="note" maxlength="2000" value="${esc(tpl?.note)}"></label>
    <label class="check"><input type="checkbox" name="all" ${!tpl||tpl.all_warehouses?'checked':''}>统计全部正常及暂停仓库</label>
    <div id="piles" class="pick"><div class="group">${tierSet.map(t=>`<button type="button" class="link" data-tier="${esc(t)}">选中「${esc(t)}」仓库</button>`).join('')}</div>
      ${list.map(w=>`<label class="check"><input type="checkbox" name="pile" value="${esc(w.id)}" ${chosen.has(w.id)?'checked':''}>${esc(w.region+' / '+w.town+' / '+w.name)}</label>`).join('')}</div>
    ${foot('保存核对表')}</form>`,async(values,form)=>{
      const body={name:values.name,items:parseItems(values.items),note:values.note,all_warehouses:!!values.all,
        warehouse_ids:[...form.querySelectorAll('[name=pile]:checked')].map(b=>b.value)}
      if(tpl)await api('/inventory/templates/'+tpl.id,'PUT',{...body,version:tpl.version})
      else await api('/inventory/templates','POST',body)
      dialog.close()
      done()
    },true)
  const all=dialog.querySelector('[name=all]'), sync=()=>$('#piles').hidden=all.checked
  all.onchange=sync
  sync()
  $('#piles').onclick=e=>{
    const tier=e.target.dataset?.tier
    if(tier===undefined)return
    const ids=new Set(list.filter(w=>w.tier===tier).map(w=>w.id))
    dialog.querySelectorAll('[name=pile]').forEach(b=>{if(ids.has(b.value))b.checked=true})
  }
}

export async function checks(show,navigate){
  const [templates,stock,list]=await Promise.all([api('/inventory/templates'),api('/inventory/stock'),api('/inventory/warehouses')])
  const byId=new Map(list.filter(w=>w.status==='active'||w.status==='paused').map(w=>[w.id,w]))
  if(!show(title('CHECKLIST','物资核对','按核对表统计范围内的现有数量和缺口，箱装与散装合并计算。',
    admin()?'<button class="primary" id="new">＋ 新建核对表</button>':'')+'<div id="list"></div>'))return
  const reload=()=>navigate('checks')
  if(admin())$('#new').onclick=()=>edit(null,[...byId.values()],reload)
  $('#list').innerHTML=templates.length?templates.map(t=>{
    const result=compare(t,stock,byId), short=result.filter(r=>r.miss)
    const need=result.reduce((s,r)=>s+r.qty,0), have=result.reduce((s,r)=>s+r.have,0)
    return `<section class="panel"><div class="bar"><div><h2>${esc(t.name)}</h2>
      <small>${result.length} 项 · 需要 ${need.toLocaleString()} · 现有 ${have.toLocaleString()} · ${short.length?`<b class="down">${short.length} 项不足</b>`:'全部满足'}
      · ${t.all_warehouses?'全部仓库':t.warehouse_ids.length+' 个仓库'} · ${esc(t.username||'')} ${time(t.updated_at)}</small></div>
      ${admin()?`<div class="group"><button data-edit="${esc(t.id)}">编辑</button><button class="danger" data-del="${esc(t.id)}">删除</button></div>`:''}</div>
      ${t.note?`<div class="row note">${esc(t.note)}</div>`:''}
      ${result.map((r,i)=>`<details class="row check-row ${r.miss?'short':''}"><summary><span class="name">${icon(r.name)}${esc(label(r.name))}</span>
        <span class="group"><span>现有 <b>${r.have.toLocaleString()}</b></span>${r.qty?`<span>需要 ${r.qty.toLocaleString()}</span><span class="${r.miss?'down':'up'}">${r.miss?'缺 '+r.miss.toLocaleString():'满足'}</span>`:''}</span></summary>
        ${r.hits.length?r.hits.map(h=>{const w=byId.get(h.warehouse_id);return `<button class="list-row hit" data-id="${esc(w.id)}" data-item="${esc(h.name)}">
          <strong>${esc(w.name)}</strong><small>${esc(w.region+' / '+w.town)}</small><small>${esc(h.name)}</small><b class="mono">${h.qty.toLocaleString()}</b><span>›</span></button>`}).join(''):'<p class="muted">范围内没有库存</p>'}</details>`).join('')}
    </section>`}).join(''):empty(admin()?'还没有核对表，点右上角新建。':'还没有核对表，请联系管理员创建。')
  $('#list').onclick=async e=>{
    const t=e.target.closest('[data-edit],[data-del],[data-id]')
    if(!t)return
    if(t.dataset.id){
      state.focus=t.dataset.item
      return navigate('detail',t.dataset.id)
    }
    const tpl=templates.find(x=>x.id===(t.dataset.edit||t.dataset.del))
    if(t.dataset.edit)return edit(tpl,[...byId.values()],reload)
    modal('删除核对表',`<form><p>删除「${esc(tpl.name)}」？</p>${foot('确认删除')}</form>`,async()=>{
      await api('/inventory/templates/'+tpl.id+'?version='+tpl.version,'DELETE')
      dialog.close()
      notify('核对表已删除。')
      reload()
    })
  }
}
