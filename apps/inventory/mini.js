// 置顶小窗：一边玩游戏一边看自己的需求单，也能快速挑几样组合着做。只显示自己的，不列别人在做什么。
import {esc} from './ui.js'
import {openPinned} from './pinned.js'
import {tasks,plan,held,claimsOf,partsOf,split,refineKey,rawOf,setClaim,sources,carry,hub,byId,bulky,minutesLeft} from './board-data.js'

const num=n=>n.toLocaleString()
const icon=i=>i?.icon?`<img class="ico" src="${i.icon}" alt="">`:'<span class="ico"></span>'
const names={大工厂:'大工厂',普通工厂:'小工厂',精炼厂:'精炼',改装:'改装',其他来源:'其他',order:'发布的任务'}
let win=null, tab='sheet', kind='', changed=()=>{}, nameOf=()=>''

export const miniOpen=()=>!!win&&!win.closed
export function closeMini(){if(miniOpen())win.close();win=null}

/** 必须由点击触发。onChange 在小窗里领取、取消或完成后调用，用来更新主页面。 */
export async function openMini(claimName,onChange){
  nameOf=claimName;changed=onChange
  if(miniOpen())return win.focus()
  const opened=await openPinned({title:'需求单',className:'hub mini',width:360,height:560,onClose:()=>{if(win===opened)win=null}})
  if(!opened)return
  win=opened
  win.document.body.onclick=click
  if(!held().some(c=>c.mine&&!c.done))tab='pick'
  drawMini()
}

/** 自己的领取，同一种东西的几份合成一行。 */
function mine(){
  const rows=new Map()
  for(const c of held().filter(c=>c.mine)){
    const part=/^(kit|order)/.test(c.key)?null:partsOf(c.key)[0], id=(part?part.kind+':'+part.i.id:c.key)+(c.done?':done':'')
    const row=rows.get(id)||{keys:[],size:0,part,done:c.done,name:part?part.i.name:nameOf(c.key),left:1e9}
    row.keys.push(c.key);row.size+=part?.size||0;row.left=Math.min(row.left,minutesLeft(c))
    rows.set(id,row)
  }
  return [...rows.values()].filter(r=>r.name).sort((a,b)=>a.done-b.done)
}
const unit=p=>bulky.has(p.i.cat)&&!p.kind.endsWith('工厂')?'件':'箱'
function materials(full){
  const {mats}=plan(), load=mats.reduce((s,m)=>s+m.crates,0)
  if(!load)return ''
  return `<section class="mini-mats"><h2>带料<span>${carry(load).map(c=>`${num(c.n)} ${c.id==='TruckC'?'趟':'个'}${c.name}`).join(' 或 ')}</span></h2><ul>${mats.map(({i,n,crates})=>{
    const {from,short}=sources(i,crates)
    return `<li>${icon(i)}<span>${esc(i.name)}${full?`<small>${from.map(f=>esc(f.w.short+' '+f.w.name)).join('、')}${short?`<em>${from.length?'，还':''}差 ${num(short)} 箱</em>`:''}</small>`:''}</span><b>${num(crates)} 箱<small>${num(n)}</small></b></li>`}).join('')}</ul></section>`
}
function sheet(){
  const rows=mine()
  if(!rows.length)return '<p class="mini-none">还没有领取。到「挑选」里加几样，这里会列出要带的材料。</p>'
  const {crowded}=plan()
  return materials(true)+`<section><h2>要做<span>${hub().many?'送回就近的后勤':'送回 '+esc(hub().short)}</span></h2><ul>${rows.map(r=>{
    const p=r.part, refine=p?.kind==='精炼厂', keys=esc(JSON.stringify(r.keys))
    const note=r.done?'已完成，等库存更新':`${p?(refine?'正在生产':names[p.kind]+(p.kind==='大工厂'?` ${r.keys.length} 单`:p.kind==='普通工厂'?` ${Math.ceil(r.size/4)} 单`:'')):''}${p?'，':''}剩 ${r.left} 分钟`
    return `<li class="${r.done?'mini-done':''}">${p?icon(p.i):''}<span>${esc(r.name)}${r.size?` <b>${num(r.size)} ${unit(p)}</b>`:''}<small>${note}</small></span>${r.done||refine?'':`<button class="mini-ok" data-finish="${keys}">完成</button>`}<button class="quiet" data-drop="${keys}">${r.done?'撤销':refine?'退出':'取消'}</button></li>`}).join('')}</ul>${
    crowded.map(c=>`<p class="mini-warn">${esc(c.name)}有 ${c.n} 单，每人每类同时只能下一单。</p>`).join('')}</section>`
}

/** 可挑的东西，按产地分组。次序同任务页：急的在前。 */
function choices(){
  const groups=new Map()
  for(const b of tasks()){
    for(const o of b.orders)groups.set('order',[...(groups.get('order')||[]),{order:o,level:b.level}])
    for(const t of b.list)for(const x of t.list){
      const list=groups.get(t.kind)||[]
      groups.set(t.kind,list)
      if(x.n&&!list.some(y=>y.i===x.i))list.push({i:x.i,level:b.level})
    }
  }
  return new Map(Object.keys(names).filter(k=>groups.get(k)?.length).map(k=>[k,groups.get(k)]))
}
/** 某种东西的份：自己领的，和没有任何人领的。 */
function partsFor(k,i){
  const all=split(k,i,i.make).map((size,n)=>({size,key:`${k}:${i.id}:${n}`})).map(p=>({...p,got:claimsOf(p.key)}))
  return {own:all.filter(p=>p.got.some(c=>c.mine&&!c.done)),free:all.filter(p=>!p.got.length)}
}
function pick(){
  const groups=choices()
  if(!groups.size)return '<p class="mini-none">现在没有要做的。</p>'
  if(!groups.has(kind))kind=groups.has('大工厂')?'大工厂':[...groups.keys()][0]
  return `<div class="mini-kinds">${[...groups.keys()].map(k=>`<button data-kind="${k}" aria-pressed="${k===kind}">${names[k]}</button>`).join('')}</div><ul class="mini-pick">${groups.get(kind).map(({i,order,level})=>{
    const toggle=(key,on,off)=>{const own=claimsOf(key).some(c=>c.mine);return `<button class="mini-add ${own?'on':''}" data-toggle="${esc(key)}" aria-pressed="${own}">${own?off:on}</button>`}
    const dot=`<i class="mini-level l${level}" title="${['','一级','二级','三级和普通'][level]}"></i>`
    if(order)return `<li>${dot}<span>${esc(order.text)}</span>${toggle('order:'+order.id,'领取','取消')}</li>`
    if(kind==='精炼厂'){const raw=rawOf(i,1);return `<li>${dot}${icon(i)}<span>${esc(i.name)}${raw?`<small>${raw[0]} ${num(raw[1])} 做 1 箱</small>`:''}</span>${toggle(refineKey(i),'正在生产','退出')}</li>`}
    const {own,free}=partsFor(kind,i), sum=l=>l.reduce((s,p)=>s+p.size,0), u=unit({kind,i})
    // 大工厂末单按整单算，会多出几箱，这里显示真实缺口，和任务页一致。
    const rest=bulky.has(i.cat)?sum(free):Math.max(0,Math.min(sum(free),i.make-split(kind,i,i.make).reduce((s,n)=>s+n,0)+sum(free)))
    return `<li>${dot}${icon(i)}<span>${esc(i.name)}<small>还要 ${num(rest)} ${u}</small></span><button class="mini-step" data-less="${esc(i.id)}" aria-label="减少${esc(i.name)}" ${own.length?'':'disabled'}>−</button><b class="${own.length?'on':''}">${num(sum(own))}</b><button class="mini-step" data-more="${esc(i.id)}" aria-label="增加${esc(i.name)}" title="${free.length?`加 ${free[0].size} ${u}`:'剩下的都有人在做'}" ${free.length?'':'disabled'}>+</button></li>`}).join('')}</ul>`
}

export function drawMini(){
  if(!miniOpen())return
  const main=win.document.querySelector('main'), at=win.scrollY, from=win.document.activeElement, again=from?.dataset&&Object.entries(from.dataset)[0]
  main.innerHTML=`<div class="mini-tabs"><button data-tab="sheet" aria-pressed="${tab==='sheet'}">需求单</button><button data-tab="pick" aria-pressed="${tab==='pick'}">挑选</button></div>
    <div class="mini-body">${tab==='sheet'?sheet():pick()}</div>${tab==='pick'?`<footer>${materials(false)}</footer>`:''}`
  win.scrollTo(0,at)
  if(again)[...main.querySelectorAll('button')].find(b=>b.dataset[again[0]]===again[1])?.focus()
}

document.addEventListener('signed-out',closeMini)

// 连点时逐个提交，每次都按最新的领取情况找下一份空闲的。
let queue=Promise.resolve()
const send=job=>{queue=queue.then(job).catch(e=>{if(miniOpen())win.document.querySelector('main')?.insertAdjacentHTML('afterbegin',`<p class="mini-warn" role="alert">${esc(e.message)}</p>`);throw e}).then(()=>{changed();drawMini()},()=>{})}
function click(e){
  const d=e.target.closest('button')?.dataset
  if(!d)return
  if(d.tab){tab=d.tab;win.scrollTo(0,0);return drawMini()}
  if(d.kind){kind=d.kind;win.scrollTo(0,0);return drawMini()}
  const k=kind
  if(d.more)send(async()=>{const p=partsFor(k,byId.get(d.more)).free[0];if(p)await setClaim(p.key,true)})
  if(d.less)send(async()=>{const p=partsFor(k,byId.get(d.less)).own.at(-1);if(p)await setClaim(p.key,false)})
  if(d.toggle)send(()=>setClaim(d.toggle,!claimsOf(d.toggle).some(c=>c.mine)))
  if(d.finish)send(async()=>{for(const key of JSON.parse(d.finish))await setClaim(key,true,true)})
  if(d.drop)send(async()=>{for(const key of JSON.parse(d.drop))await setClaim(key,false)})
}
