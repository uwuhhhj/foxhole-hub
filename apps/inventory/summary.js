import {$, api, admin, title, esc, empty, notify, options, itemKey, prioLabels} from './ui.js'
import {icon} from './game.js'
import {showTrend} from './trends.js'
import {downloadCsv, stamp} from './export.js'

const cycle={0:3,3:2,2:1,1:0}

// 管理员点击优先级循环 无→三级→二级→一级→无，与旧站一致。排序：一级、二级、三级、其余，同级按数量降序。
export async function summary(show){
  const [stock,list,prios]=await Promise.all([api('/inventory/stock'),api('/inventory/warehouses'),api('/inventory/priorities')])
  const byId=new Map(list.map(w=>[w.id,w]))
  const prio=new Map(prios.map(p=>[p.item,p.level]))
  const regions=[...new Set(list.map(w=>w.region))].sort((a,b)=>a.localeCompare(b,'zh'))
  const tierSet=[...new Set(list.map(w=>w.tier))].sort((a,b)=>a.localeCompare(b,'zh'))
  if(!show(title('INVENTORY','库存汇总','统计正常和已暂停仓库。点物品名查看趋势'+(admin()?'，点优先级标记循环切换。':'。'),
    '<button id="csv">导出 CSV</button>')+
    `<div class="tools"><input type="search" id="query" placeholder="搜索物品" aria-label="搜索物品">
      <select id="region" aria-label="地图"><option value="">全部地图</option>${options(regions.map(r=>[r,r]))}</select>
      <select id="tier" aria-label="地点标签"><option value="">全部标签</option>${options(tierSet.map(t=>[t,t]))}</select>
      <select id="pile" aria-label="仓库"></select>
      <label class="check"><input type="checkbox" id="only-prio">只看优先物资</label>
      <span class="muted" id="scope"></span></div><div id="totals"></div>`))return
  const inScope=w=>w&&(!$('#region').value||w.region===$('#region').value)&&(!$('#tier').value||w.tier===$('#tier').value)
  const piles=()=>{
    const current=$('#pile').value
    const choices=list.filter(inScope).map(w=>[w.id,`${w.town} / ${w.name}`])
    $('#pile').innerHTML=`<option value="">范围内全部仓库</option>${options(choices,current)}`
    if(!choices.some(([id])=>id===current))$('#pile').value=''
  }
  let rows=[]
  const render=()=>{
    const query=$('#query').value.trim().toLowerCase(), pile=$('#pile').value, onlyPrio=$('#only-prio').checked
    const totals=new Map(), places=new Map()
    for(const r of stock){
      const w=byId.get(r.warehouse_id)
      if(!inScope(w)||(pile&&r.warehouse_id!==pile))continue
      // 箱装与散装分开统计，与旧站一致。
      const key=r.name
      totals.set(key,(totals.get(key)||0)+r.qty)
      if(!places.has(key))places.set(key,new Set())
      places.get(key).add(r.warehouse_id)
    }
    rows=[...totals].map(([name,qty])=>({name,qty,level:prio.get(itemKey(name))||0,places:places.get(name).size}))
      .filter(r=>r.name.toLowerCase().includes(query)&&(!onlyPrio||r.level))
      .sort((a,b)=>(a.level||9)-(b.level||9)||b.qty-a.qty||a.name.localeCompare(b.name,'zh'))
    const scoped=list.filter(w=>inScope(w)&&(!pile||w.id===pile)).length
    $('#scope').textContent=`${scoped} 个仓库 · ${rows.length} 种物品`
    $('#totals').innerHTML=rows.length?`<section class="panel"><div class="items">${rows.map(r=>`<div class="item">
      <span class="name">${icon(r.name)}<button class="link plain" data-trend="${esc(r.name)}">${esc(r.name)}</button>
      ${r.level||admin()?`<button class="prio p${r.level}" data-prio="${esc(r.name)}" ${admin()?'':'disabled'} aria-label="优先级">${r.level?prioLabels[r.level]:'＋'}</button>`:''}</span>
      <span class="group"><small>${r.places} 仓</small><strong>${r.qty.toLocaleString()}</strong></span></div>`).join('')}</div></section>`:empty('没有符合条件的库存')
  }
  $('#region').onchange=$('#tier').onchange=()=>{piles();render()}
  $('#pile').onchange=$('#query').oninput=$('#only-prio').onchange=render
  $('#totals').onclick=async e=>{
    const t=e.target.closest('[data-trend],[data-prio]')
    if(!t)return
    if(t.dataset.trend)return showTrend(t.dataset.trend)
    if(!admin())return
    const name=t.dataset.prio, level=cycle[prio.get(itemKey(name))||0]
    t.disabled=true
    try{
      await api('/inventory/priorities/'+encodeURIComponent(name),'PUT',{level})
      if(level)prio.set(itemKey(name),level)
      else prio.delete(itemKey(name))
      render()
    }catch(err){notify(err.message);t.disabled=false}
  }
  $('#csv').onclick=()=>downloadCsv(`库存汇总-${stamp()}.csv`,[['物品','数量','仓库数','优先级'],
    ...rows.map(r=>[r.name,r.qty,r.places,r.level?prioLabels[r.level]:''])])
  piles()
  render()
}

