// 生产计算器：按阵营和工厂类型选择配方，计算材料、箱数和仓库现有材料缺口。
import {$, api, esc, title, empty, notify, options} from './ui.js'
import {loadJson, loadItems, itemInfo, itemById, isCrate, iconPath, iconAt} from './game.js'

export const MATS=['bmat','rmat','emat','hemat']
export const MAT_NAMES={bmat:'基础材料',rmat:'精炼材料',emat:'爆炸材料',hemat:'重型爆炸材料'}
// 每箱数量，与 sync/catalog.json 的 QuantityPerCrate 一致（Cloth 100、Wood 20、Explosive 40、HeavyExplosive 30）。
export const CRATE_SIZE={bmat:100,rmat:20,emat:40,hemat:30}
export const MAT_IDS={Cloth:'bmat',Wood:'rmat',Explosive:'emat',HeavyExplosive:'hemat'}
const FACTIONS={colonial:'殖民',warden:'守军'}
const PLACES={factory:'普通工厂',mpf:'MPF'}
const BIG=new Set(['vehicles','shipables'])
const KEY='hub-calc'

/** 配方能否在该阵营、该工厂制作。cats 为 recipes.json 的 categories（tag → factory/mpf）。 */
export function available(recipe,faction,loc,cats){
  const cat=cats.find(c=>c.tag===recipe.itemCategory)
  if(!cat||!cat[loc])return false
  if(!(recipe.faction||[]).includes(faction))return false
  if(!(recipe.craftLocation||[]).includes(loc))return false
  return loc!=='mpf'||recipe.isMpfCraftable!==false
}
/** 每个分类队列的订单上限：工厂 4；MPF 载具和可运输建筑 5，其余 9。 */
export const maxOrders=(category,loc)=>loc==='factory'?4:BIG.has(category)?5:9
/** MPF 第 r 个订单（从 1 计）的单项材料成本，第 5 单以后按第 5 单计。整数运算避免浮点误差。 */
export const mpfCost=(cost,r)=>Math.floor(cost*(10-Math.min(r,5))/10)

/** queue: [{recipe, count}] → 各材料总需求。MPF 折扣按分类队列中的顺位计算（每类只有一种物品）。 */
export function totalCost(queue,loc){
  const out={bmat:0,rmat:0,emat:0,hemat:0}
  const placed=new Map()
  for(const {recipe,count} of queue){
    const start=placed.get(recipe.itemCategory)||0
    placed.set(recipe.itemCategory,start+count)
    for(const [mat,cost] of Object.entries(recipe.cost||{})){
      if(!(mat in out))continue
      if(loc==='mpf')for(let r=start+1;r<=start+count;r++)out[mat]+=mpfCost(cost,r)
      else out[mat]+=cost*count
    }
  }
  return out
}
/** 需求换算成箱数（向上取整）。 */
export const crates=totals=>Object.fromEntries(MATS.map(m=>[m,Math.ceil((totals[m]||0)/CRATE_SIZE[m])]))

/** 队列告警：超出分类上限，或 MPF 同分类排了多种物品。 */
export function warnings(queue,loc,catName=t=>t){
  const byCat=new Map()
  for(const q of queue){
    if(!byCat.has(q.recipe.itemCategory))byCat.set(q.recipe.itemCategory,[])
    byCat.get(q.recipe.itemCategory).push(q)
  }
  const out=[]
  for(const [cat,list] of byCat){
    const sum=list.reduce((s,q)=>s+q.count,0), max=maxOrders(cat,loc)
    if(sum>max)out.push(`${catName(cat)}：共 ${sum} 单，超过${PLACES[loc]}单次队列上限 ${max} 单。`)
    if(loc==='mpf'&&list.length>1)out.push(`${catName(cat)}：MPF 每个分类只能排一种物品。`)
  }
  return out
}

/** 仓库现有材料：stock 行按物品 id 归入四种材料。箱装行按每箱数量折算，total = 散装 + 箱数 × 每箱数量。 */
export function materialStock(stock,idOf=name=>itemInfo(name).id,crate=isCrate){
  const out=Object.fromEntries(MATS.map(m=>[m,{loose:0,crates:0,total:0}]))
  for(const r of stock){
    const mat=MAT_IDS[idOf(r.name)]
    if(!mat||!(r.qty>0))continue
    if(crate(r.name))out[mat].crates+=r.qty
    else out[mat].loose+=r.qty
  }
  for(const m of MATS)out[m].total=out[m].loose+out[m].crates*CRATE_SIZE[m]
  return out
}

function saved(){
  try{
    const s=JSON.parse(localStorage.getItem(KEY)||'{}')
    return {faction:FACTIONS[s.faction]?s.faction:'colonial',loc:PLACES[s.loc]?s.loc:'factory'}
  }catch{return {faction:'colonial',loc:'factory'}}
}

const n=v=>v.toLocaleString()
const nameOf=r=>itemById(r.item_id)?.names?.display||r.itemName
const iconOf=r=>iconAt(iconPath(r.itemName)||itemById(r.item_id)?.icon||r.icon)

export async function calculator(show){
  const [data,stock,list]=await Promise.all([loadJson('recipes.json'),api('/inventory/stock'),api('/inventory/warehouses'),loadItems()])
  const cats=data.categories, recipes=data.items, mats=data.resource_icons||{}
  const catName=tag=>cats.find(c=>c.tag===tag)?.name||tag
  const conf=saved()
  let tab='', queue=[]
  const byId=new Map(list.map(w=>[w.id,w]))
  const regions=[...new Set(list.map(w=>w.region))].sort((a,b)=>a.localeCompare(b,'zh'))
  const tiers=[...new Set(list.map(w=>w.tier).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'zh'))
  if(!show(title('PRODUCTION','生产计算器','选择阵营和工厂类型，点击物品加入订单。Shift+点击直接填满该分类队列。',
    `<select id="faction" aria-label="阵营">${options(Object.entries(FACTIONS),conf.faction)}</select>
    <select id="loc" aria-label="工厂类型">${options(Object.entries(PLACES),conf.loc)}</select>`)+
    `<div class="calc"><div class="calc-main">
      <section class="panel"><div class="bar"><div class="group tabs" id="tabs"></div>
        <input type="search" id="query" placeholder="搜索物品" aria-label="搜索物品"></div>
        <div class="recipes" id="recipes"></div></section>
      <section class="panel"><div class="bar"><h3>订单</h3><div class="group"><small id="count"></small>
        <button class="link danger" id="clear">清空</button></div></div>
        <div id="warn"></div><div id="orders"></div></section>
      <section class="panel"><div class="bar"><h3>材料需求</h3><small id="made"></small></div><div id="totals"></div></section>
    </div><aside class="calc-side"><section class="panel"><div class="bar"><h3>仓库现有材料</h3></div>
      <div class="row side-filter"><select id="region" aria-label="地区"><option value="">全部地区</option>${options(regions.map(r=>[r,r]))}</select>
      <select id="tier" aria-label="地点标签"><option value="">全部标签</option>${options(tiers.map(t=>[t,t]))}</select></div>
      <div id="have"></div><p class="row muted">统计正常和已暂停仓库。总量 = 散装 + 箱数 × 每箱数量（基础 100、精炼 20、爆炸 40、重型爆炸 30）。缺口 = 需求 − 现有。</p>
    </section></aside></div>`))return

  const ok=r=>available(r,conf.faction,conf.loc,cats)
  const filtered=()=>{
    const want=$('#region').value, tier=$('#tier').value
    return stock.filter(r=>{const w=byId.get(r.warehouse_id);return w&&(!want||w.region===want)&&(!tier||w.tier===tier)})
  }
  const inCat=cat=>queue.filter(q=>q.recipe.itemCategory===cat)
  const tabs=()=>{
    const shown=cats.filter(c=>c[conf.loc]&&recipes.some(r=>r.itemCategory===c.tag&&ok(r)))
    if(tab&&!shown.some(c=>c.tag===tab))tab=''
    $('#tabs').innerHTML=[['','全部'],...shown.map(c=>[c.tag,c.name])].map(([t,label])=>
      `<button class="tab${t===tab?' active':''}" data-tab="${esc(t)}">${esc(label)}</button>`).join('')
  }
  const grid=()=>{
    const q=$('#query').value.trim().toLowerCase()
    const hits=recipes.map((r,i)=>[r,i]).filter(([r])=>ok(r)&&(!tab||r.itemCategory===tab)&&
      (nameOf(r).toLowerCase().includes(q)||r.itemName.toLowerCase().includes(q)))
    $('#recipes').innerHTML=hits.map(([r,i])=>{
      const c=queue.find(o=>o.recipe===r)?.count
      return `<button class="recipe${c?' picked':''}" data-i="${i}" title="${esc(r.itemName)}">${iconOf(r)}
        <span><b>${esc(nameOf(r))}</b><small>${MATS.filter(m=>r.cost?.[m]).map(m=>`${MAT_NAMES[m]} ${r.cost[m]}`).join(' · ')} → ${r.numberProduced}</small></span>
        ${c?`<em class="mono">×${c}</em>`:''}</button>`}).join('')||empty('没有可制作的物品')
  }
  const material=(m,v)=>`<span class="name">${mats[m]?iconAt(mats[m]):''}${MAT_NAMES[m]}</span><b class="mono">${n(v)}</b>`
  const summary=()=>{
    const total=totalCost(queue,conf.loc), box=crates(total), have=materialStock(filtered())
    const sum=queue.reduce((s,q)=>s+q.count,0)
    $('#count').textContent=`${queue.length} 种 · ${sum} 单`
    const warn=warnings(queue,conf.loc,catName)
    $('#warn').innerHTML=warn.map(w=>`<p class="info warn">${esc(w)}</p>`).join('')
    $('#orders').innerHTML=queue.map((q,i)=>`<div class="order" data-o="${i}"><span class="name">${iconOf(q.recipe)}${esc(nameOf(q.recipe))}</span>
      <small>${esc(catName(q.recipe.itemCategory))} · 产出 ${n(q.recipe.numberProduced*q.count)}</small>
      <div class="group"><button data-act="dec" aria-label="减少">−</button><b class="mono">${q.count}</b>
      <button data-act="inc" aria-label="增加">＋</button><button class="link danger" data-act="del">移除</button></div></div>`).join('')
      ||'<div class="row muted">点击上方物品加入订单</div>'
    $('#made').textContent=queue.length?'产出 '+queue.map(q=>`${nameOf(q.recipe)} ×${n(q.recipe.numberProduced*q.count)}`).join('，'):''
    $('#totals').innerHTML=`<div class="mats head"><span>材料</span><span>需求</span><span>箱数</span><span>现有</span><span>缺口</span></div>`+
      MATS.map(m=>{const gap=Math.max(0,total[m]-have[m].total)
        return `<div class="mats">${material(m,total[m])}<b class="mono">${n(box[m])}</b><b class="mono">${n(have[m].total)}</b>
        <b class="mono${gap?' short':''}">${n(gap)}</b></div>`}).join('')
    $('#have').innerHTML=`<div class="mats have head"><span>材料</span><span>箱装</span><span>散装</span><span>总量</span></div>`+
      MATS.map(m=>`<div class="mats have"><span class="name">${mats[m]?iconAt(mats[m]):''}${MAT_NAMES[m]}</span>
        <b class="mono">${n(have[m].crates)}</b><b class="mono">${n(have[m].loose)}</b><b class="mono">${n(have[m].total)}</b></div>`).join('')
  }
  const all=()=>{tabs();grid();summary()}
  const add=(recipe,fill)=>{
    const cat=recipe.itemCategory, max=maxOrders(cat,conf.loc), same=inCat(cat)
    if(conf.loc==='mpf'&&same.some(q=>q.recipe!==recipe))
      return notify(`MPF 每个分类只能排一种物品，请先移除${catName(cat)}中的其他订单。`)
    const used=same.reduce((s,q)=>s+q.count,0)
    let entry=queue.find(q=>q.recipe===recipe)
    const more=fill?max-used:1
    if(more<=0)return notify(`${catName(cat)}队列已满（${max} 单）。`)
    if(!entry)queue.push(entry={recipe,count:0})
    entry.count+=more
    grid();summary()
  }
  const remember=()=>{
    conf.faction=$('#faction').value
    conf.loc=$('#loc').value
    localStorage.setItem(KEY,JSON.stringify(conf))
    queue=queue.filter(q=>ok(q.recipe))
    all()
  }
  $('#faction').onchange=$('#loc').onchange=remember
  $('#query').oninput=grid
  $('#region').onchange=$('#tier').onchange=summary
  $('#tabs').onclick=e=>{
    const t=e.target.closest('[data-tab]')
    if(!t)return
    tab=t.dataset.tab
    tabs();grid()
  }
  $('#recipes').onclick=e=>{
    const t=e.target.closest('[data-i]')
    if(t)add(recipes[Number(t.dataset.i)],e.shiftKey)
  }
  $('#orders').onclick=e=>{
    const act=e.target.closest('[data-act]')?.dataset.act, row=e.target.closest('[data-o]')
    if(!act||!row)return
    const q=queue[Number(row.dataset.o)]
    if(act==='inc')return add(q.recipe,false)
    if(act==='dec')q.count--
    if(act==='del'||q.count<=0)queue.splice(queue.indexOf(q),1)
    grid();summary()
  }
  $('#clear').onclick=()=>{queue=[];grid();summary()}
  all()
}
