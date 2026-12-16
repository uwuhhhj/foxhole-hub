// 后勤看板：任务、库存、需求、制造、运输。数据和算法在 board-data.js，本文件只负责页面和操作。
import {$, page, state, api, admin, dialog, modal, notify, foot, esc} from './ui.js'
import {load,reset as clearData,items,byId,cats,columns,category,bulky,states,inState,zones,warehouses,skipped,recalc,layers,applied,combine,prios,byPrio,
  loading,CAPACITY,notice,placesIn,tasks,split,claimsOf,minutesLeft,toggleClaim,saveLayer} from './board-data.js'
import {batchImport} from './batch.js'
import {showTrend} from './trends.js'

const num=n=>n.toLocaleString(), signed=n=>n>0?'+'+num(n):n<0?'−'+num(-n):'0'
const sum=(list,f)=>list.reduce((t,i)=>t+f(i),0)
const trains={large:['大火车',14],small:['小火车',4]}
const fresh=()=>({key:'',panel:'',gap:false,state:'',place:'',cat:'',open:'',layer:'all',writing:'',newPrio:1,train:'large',cars:14,loaded:new Set(),drafts:new Map()})
let view=fresh(), go=()=>{}, ready=false

const icon=i=>i.icon?`<img class="ico" src="${i.icon}" alt="" loading="lazy">`:'<span class="ico"></span>'
const thing=(i,note=i.nick)=>`<span class="thing" title="${esc(i.name+(i.nick?' · '+i.nick:''))}">${icon(i)}<span>${esc(i.name)}${note?`<small>${esc(note)}</small>`:''}</span></span>`
const meter=(have,need)=>`<span class="meter"><i data-w="${need?Math.min(100,have/need*100):0}"></i></span>`
const rank=p=>p?`<em class="rank p${p}">${prios[p]}</em>`:''
const facts=list=>`<p class="facts">${list.map(([n,l,c=''])=>`<span class="${c}"><b>${num(n)}</b> ${l}</span>`).join('')}</p>`
const none=t=>`<p class="none">${t}</p>`
/** 侧栏分组 [键, 标题, 当前选择, 内容]。宽屏竖排全部展开；窄屏只剩一排按钮，点开一组、选完收起。 */
const frame=(groups,bar,main)=>`<div class="frame"><aside class="side"><div class="openers">${groups.map(([id,title,now])=>
  `<button data-panel="${id}" aria-expanded="${view.panel===id}"><small>${title}</small><span>${esc(now)}</span></button>`).join('')}</div>${groups.map(([id,title,,html])=>
  `<section class="fold g-${id} ${view.panel===id?'open':''}"><h3>${title}</h3>${html}</section>`).join('')}</aside><div><div class="strip">${bar}</div>${main}</div></div>`
/** 一个大分类就是一个独立区块，标题带用分类颜色。 */
const block=(c,extra,body)=>`<section class="block" data-color="${category(c).color}"><h2><span>${category(c).zh}</span>${extra}</h2><div class="rows">${body}</div></section>`
const board=part=>view.cat?`<div class="single">${part(view.cat)}</div>`:`<div class="board">${columns.map(col=>`<div>${col.map(part).join('')}</div>`).join('')}</div>`
const catList=()=>['cat','分类',view.cat?category(view.cat).zh:'全部',`<button class="pick ${view.cat?'':'on'}" data-cat="">全部</button>${cats.filter(c=>items.some(i=>i.cat===c)).map(c=>
  `<button class="pick ${view.cat===c?'on':''}" data-cat="${c}" data-color="${category(c).color}"><span>${category(c).zh}</span><i></i></button>`).join('')}`]

/* 任务：按优先级告诉成员先做什么、去哪做。公告和手写任务由管理员在本页发布。 */
const bands={1:'先做这些',2:'然后',3:'有余力再做'}
const SHOWN=8, PARTS=24
const hue=who=>[...who].reduce((h,c)=>(h*31+c.codePointAt())%360,7)
/** 一小份任务。领取后留在原位，显示领取人和剩余分钟。 */
const claim=(key,label,about)=>{
  const got=claimsOf(key), mine=got.some(c=>c.mine)
  const tip=got.length?`${got.map(c=>`${c.game_name}，剩 ${minutesLeft(c)} 分钟`).join('；')}。${mine?'再点一次取消':'点击一起做'}`:'点击领取，60 分钟内有效'
  return `<button class="claim ${got.length?'taken':''} ${mine?'mine':''}" data-claim="${esc(key)}" aria-pressed="${mine}" aria-label="${esc(about)}，${esc(tip)}" title="${esc(tip)}"><b>${label}</b>${
    got.slice(0,3).map(c=>`<i class="who" data-hue="${hue(c.game_name)}">${esc([...c.game_name].at(-1))}</i>`).join('')}${got.length?`<small>${got.length>3?`等 ${got.length} 人 `:''}${minutesLeft(got.at(-1))}分</small>`:''}</button>`
}
const unset=what=>`<div class="none"><p>还没有设定${what}，暂时算不出缺口。${admin()?'':'请管理员到「需求」页设定。'}</p>${admin()?'<button class="solid" data-go="needs">去设定需求</button>':''}</div>`
function tasksView(){
  const posted=notice&&new Date(notice.at)
  const top=view.writing==='notice'?`<form class="bulletin" data-notice><textarea name="text" rows="4" maxlength="4000" aria-label="公告内容" placeholder="写给全体成员的话，留空即撤下公告">${esc(notice?.text)}</textarea>
      <div><button class="solid">发布公告</button><button type="button" class="quiet" data-write="">取消</button></div></form>`
    :`<div class="bulletin"><p>${notice?esc(notice.text):'暂无公告'}</p><div>${posted?`<small>${esc(notice.author||'')} ${posted.getMonth()+1}月${posted.getDate()}日发布</small>`:''}${admin()?'<button class="quiet" data-write="notice">编辑公告</button><button class="quiet" data-write="order">发布任务</button>':''}</div></div>`
  const compose=view.writing!=='order'?'':`<form class="compose" data-order><input name="text" maxlength="120" required aria-label="任务内容" placeholder="发布一条任务，例如：去前线厂填料">
    <div class="seg" role="group" aria-label="优先级">${[1,2,3].map(p=>`<button type="button" data-level="${p}" aria-pressed="${view.newPrio===p}">${prios[p]}</button>`).join('')}</div><button class="solid">发布任务</button><button type="button" class="quiet" data-write="">取消</button></form>`
  const needs=t=>t.need?.length?`<p class="stuff">备料 ${t.need.map(({i,n})=>`<span class="${i.total<n?'low':''}" title="现有 ${num(i.total)} 箱">${esc(i.name)} ${num(n)} 箱${i.total<n?`，现有 ${num(i.total)}`:''}</span>`).join('')}</p>`:''
  const spend=t=>t.extra?.length?`<p class="stuff">制造全部缺口另需 ${t.extra.map(({i,n})=>`<span>${esc(i.name)} ${num(n)} 箱</span>`).join('')}</p>`:''
  const good=(t,{i,n})=>{
    const unit=bulky.has(i.cat)?['件','件']:['c','箱'], parts=split(t.kind,i,n)
    return `<div class="good"><button data-item="${esc(i.id)}">${thing(i,i.base?`底车 ${byId.get(i.base)?.name||''}`:'')}<b>${num(n)}</b></button><div class="claims">${
      parts.slice(0,PARTS).map((size,k)=>claim(`${t.kind}:${i.id}:${k}`,size+unit[0],`${t.title}，${i.name} ${size} ${unit[1]}`)).join('')}${parts.length>PARTS?`<small>还有 ${parts.length-PARTS} 份</small>`:''}</div></div>`
  }
  const task=(t,n)=>`<li class="task"><b class="no">${n}</b><div><h3>${esc(t.title)}</h3><p>${esc(t.guide)}</p>${needs(t)}${spend(t)}</div>
    <div class="goods">${t.list.slice(0,SHOWN).map(x=>good(t,x)).join('')}${
      t.list.length>SHOWN?`<button class="quiet" data-go="${t.go}">另有 ${t.list.length-SHOWN} 种，去${pages[t.go][0]}页看</button>`:''}</div></li>`
  const order=(o,n)=>`<li class="task posted"><b class="no">${n}</b><div><h3>${esc(o.text)}</h3><p>${esc(o.author)} 发布</p></div>${claim('order:'+o.id,claimsOf('order:'+o.id).length?'已领取':'领取',o.text)}${admin()?`<button class="quiet" data-drop="${o.id}">撤下</button>`:''}</li>`
  let n=0
  const list=tasks().filter(b=>b.orders.length||b.list.length).map(b=>`<section class="band b${b.level}"><h2>${bands[b.level]}<small>${b.level===3?'三级和普通':prios[b.level]+'优先'}</small></h2>
    <ol>${b.orders.map(o=>order(o,++n)).join('')}${b.list.map(t=>task(t,++n)).join('')}</ol></section>`).join('')
  const planned=items.some(i=>i.need)
  return `<div class="tasks">${top}${compose}${list}${planned?list?'':none('需求都已满足，暂时没有任务'):unset('需求')}</div>`
}

/* 库存：默认是真实数量，「对比需求」才显示差额、目标和缺货状态。选分类时列出该类全部物品。 */
function stockView(){
  const p=view.place, w=warehouses.find(x=>x.id===p), front=p==='front'||w?.zone==='front'
  const have=i=>!p?i.total:w?i.qty[p]:i[p], need=i=>!view.gap?0:!p?i.need:front?i.frontNeed:w?i.need:0
  const row=i=>{
    const h=have(i), n=need(i), tone=!n?(h?'plain':'empty'):p?(front&&h<n?'make':'plain'):i.state
    const value=p&&view.gap?`<strong>${num(h)}</strong><span class="of">${n?'/ '+num(n):''}</span>`:`<strong>${n?signed(h-n):num(h)}</strong>`
    return `<button class="cell ${p&&view.gap?'at':''} t-${tone} ${view.state&&!inState(i,view.state)?'dim':''}" data-item="${esc(i.id)}" title="现有 ${num(i.total)}${view.gap&&i.need?`，需求 ${num(i.need)}`:''}">${thing(i)}${value}</button>`
  }
  const part=c=>{
    const list=items.filter(i=>i.cat===c&&(view.cat||have(i)||need(i)))
    if(!view.gap)list.sort((a,b)=>have(b)-have(a)||a.index-b.index)
    return list.length||!p&&['Vehicles','Modified'].includes(c)?block(c,'',list.map(row).join('')||none('没有库存')):''
  }
  const line=x=>{
    const seen=x.observed_at&&new Date(x.observed_at), old=!seen||(Date.now()-seen)/864e5>3, on=!skipped.has(x.id)
    return `<div class="wh ${on?'':'off'}"><input type="checkbox" data-count="${x.id}" ${on?'checked':''} aria-label="${esc(x.name)} 计入汇总" title="计入汇总，只影响你自己的页面">
    <button class="pick sub ${p===x.id?'on':''}" data-place="${x.id}" title="${seen?'采集于 '+seen.toLocaleString('zh-CN'):'没有采集时间'}${x.status==='paused'?'，已暂停同步':''}"><span>${esc(x.name)}</span><small class="${old?'old':''}">${seen?`${seen.getMonth()+1}月${seen.getDate()}日`:'未采集'}</small></button></div>`
  }
  const places=`<button class="pick ${p?'':'on'}" data-place="">全部仓库</button>${Object.entries(zones).map(([z,l])=>{
    const ws=warehouses.filter(x=>x.zone===z), spots=[...new Set(ws.map(x=>x.place))]
    return ws.length?`<button class="pick zone ${p===z?'on':''}" data-place="${z}">${l}</button>${spots.map(s=>`<p class="spot" title="${esc(ws.find(x=>x.place===s).town)}">${esc(s)}${ws.find(x=>x.place===s).short!==s?`（${esc(ws.find(x=>x.place===s).short)}）`:''}</p>${ws.filter(x=>x.place===s).map(line).join('')}`).join('')}`:''}).join('')}`
  const held=items.filter(have), small=held.filter(i=>!bulky.has(i.cat)), big=held.filter(i=>bulky.has(i.cat))
  const left=view.gap?`<div class="filters" role="group" aria-label="按状态筛选">${Object.entries(states).map(([k,l])=>
    `<button class="filter f-${k}" data-state="${k}" aria-pressed="${view.state===k}"><b>${items.filter(i=>inState(i,k)).length}</b> ${l}</button>`).join('')}</div>`
    :facts([[held.length,'种物品'],[sum(small,have),'箱物资'],[sum(big,have),'件大件']])
  const filters=`${left}<div class="seg mode push" role="group" aria-label="显示方式"><button data-gap="" aria-pressed="${!view.gap}">库存数量</button><button data-gap="1" aria-pressed="${view.gap}">对比需求</button></div>
    ${w?`<button class="quiet" data-detail="${esc(w.id)}">仓库详情</button>`:''}<button class="quiet" data-go="list">仓库管理</button><button class="solid" data-import>导入库存</button>`
  if(!warehouses.length)return `<div class="tasks">${none('还没有仓库。在游戏里打开仓库复制库存，回到这里按 Ctrl+V，或点下面的按钮粘贴。')}<button class="solid" data-import>导入库存</button></div>`
  return frame([['place','仓库',w?w.name:p?zones[p]:'全部仓库',places],catList()],filters,board(part))
}

/* 需求：基础加上勾选的叠加模板。「合计」看结果和构成，点进某一套才编辑它自己的量。 */
const zero={need:0,front:0,prio:0}
const tpl=()=>layers.find(t=>t.id===view.layer)
const draft=t=>view.drafts.get(t.id)?.map||new Map()
const valueIn=(t,i)=>draft(t).get(i.id)||t.values.get(i.id)||zero
const target=i=>tpl()?valueIn(tpl(),i):combine(applied().map(t=>t.values.get(i.id)))
const names=()=>applied().map(t=>t.name).join(' + ')
const limit=i=>bulky.has(i.cat)?Math.max(20,target(i).need*2):Math.max(200,Math.ceil(target(i).need*2/100)*100)
const gapText=i=>{
  const t=tpl(), n=combine(layers.filter(x=>x.enabled||x===t).map(x=>valueIn(x,i))).need
  return `${t?`${t.enabled?'合计':'叠加后合计'} ${num(n)}，`:''}现有 ${num(i.total)}${n?`，${i.total<n?`还缺 ${num(n-i.total)}`:`多出 ${num(i.total-n)}`}`:''}`
}
const amount=(v,unset='设定')=>v.need?(tpl()&&!tpl().base?'+':'')+num(v.need):unset
function needsView(){
  const t=tpl(), base=t?.base, edit=admin()
  const slide=(i,key,label,max)=>{
    const v=target(i)[key]
    return `<label><span>${label}</span><input type="range" min="0" max="${max}" step="${bulky.has(i.cat)?1:5}" value="${v}" data-edit="${esc(i.id)}" data-key="${key}">
      <input type="number" min="0" value="${v}" data-edit="${esc(i.id)}" data-key="${key}" aria-label="${esc(i.name)} ${label}"></label>`
  }
  const editor=(i,v)=>`<div class="edit">${slide(i,'need',base?'总需求':'增加',limit(i))}${slide(i,'front','其中前线',Math.max(1,v.need))}
    <div class="level"><span>优先级</span><div class="seg">${[1,2,3,0].map(p=>`<button data-prio="${p}" data-id="${esc(i.id)}" aria-pressed="${v.prio===p}">${prios[p]}</button>`).join('')}</div></div>
    <p data-show="gap">${gapText(i)}</p></div>`
  const makeup=i=>`<div class="edit">${applied().filter(x=>x.base||x.values.get(i.id)?.need).map(x=>{
    const v=x.values.get(i.id)||zero
    return `<button class="part" data-tpl="${x.id}" data-keep="${esc(i.id)}"><span>${esc(x.name)}</span><span>前线 ${num(v.front)}</span><b>${x.base?'':'+'}${num(v.need)}</b><em>${edit?'修改':'查看'}</em></button>`}).join('')}<p>${gapText(i)}</p></div>`
  const row=i=>{
    const v=target(i), open=view.open===i.id
    return `<div class="need ${open?'open':''} ${t&&draft(t).has(i.id)?'edited':''} ${v.need?'':'unset'}"><button class="line" data-open="${esc(i.id)}" aria-expanded="${open}">${thing(i)}<span>${rank(v.prio)}</span>
      <span data-show="front">${v.front?num(v.front):''}</span><strong data-show="need">${amount(v,t&&edit?'设定':'0')}</strong></button>${open?(!t?makeup(i):edit?editor(i,v):`<div class="edit"><p>${gapText(i)}</p></div>`):''}</div>`
  }
  const part=c=>{
    const list=items.filter(i=>i.cat===c&&(target(i).need||view.open===i.id||t&&edit&&view.cat))
    return list.length?block(c,`<span class="cols"><span>前线</span><span>${!t||base?'总需求':'增加'}</span></span>`,list.map(row).join('')):''
  }
  const pick=x=>{
    const must=x.base
    return `<div class="wh layer ${x.enabled?'':'idle'}"><input type="checkbox" data-layer="${x.id}" ${x.enabled?'checked':''} ${must||!edit?'disabled':''} aria-label="启用 ${esc(x.name)}" title="${must?'必选':edit?'勾选后累加到合计，对所有人生效':'由管理员启用'}">
      <button class="pick sub ${x===t?'on':''}" data-tpl="${x.id}"><span>${esc(x.name)}</span><small>${must?'必选':x.enabled?'已启用':''}</small></button></div>`
  }
  const left=`${layers.map(pick).join('')}
    <button class="pick sum ${t?'':'on'}" data-tpl="all"><span>合计</span><small>${items.filter(i=>i.need).length} 种</small></button>
    ${edit?'<button class="pick add" data-new>新建叠加模板</button>':''}`
  const changed=t?draft(t).size:0, hint=t?.enabled?'已启用，累加到合计':'未启用，勾选后才计入合计'
  const bar=t?`${base||!edit?`<h1 class="heading">${esc(t.name)}</h1><span class="using">${base?'必选，始终计入合计':hint}</span>`:`<input class="heading" data-name value="${esc(t.name)}" maxlength="20" aria-label="模板名称"><span class="using">${hint}</span>`}
    ${edit?`<div class="push"><span class="save" id="save" ${changed?'':'hidden'}><span id="changed">改了 ${changed} 种</span><button class="quiet" data-undo>撤销</button><button class="solid" data-save>保存</button></span>
    ${base?'':'<button class="quiet" data-remove>删除模板</button>'}</div>`:''}`:`<h1 class="heading">合计</h1><span class="using">${esc(names())}</span>`
  const empty=!view.cat&&!items.some(i=>target(i).need)
  return frame([['tpl','模板，可多选',t?t.name:'合计',left],catList()],bar,empty?none(!edit?'还没有设定需求':t?'这套模板还没有物品，先选一个分类再添加':'还没有设定需求，先选「基础」，再选一个分类添加'):board(part))
}

/* 制造：按产地分栏，优先级在前，缺口已扣除在产订单。 */
function makeView(){
  if(!items.some(i=>i.need))return `<div class="tasks">${unset('需求')}</div>`
  const make=items.filter(i=>i.make).sort((a,b)=>byPrio(a,b)||a.total/a.need-b.total/b.need)
  const note=i=>{const b=byId.get(i.base);return b?`底车 ${b.name}，有 ${b.total}`:i.nick}
  const row=i=>`<button class="job ${i.base?'mod':''}" data-item="${esc(i.id)}">${thing(i,note(i))}${rank(i.prio)||'<em></em>'}${i.base?'':meter(i.total,i.need)}<strong>${num(i.make)}</strong></button>`
  const lane=(source,hint,empty='没有缺口')=>{
    const list=make.filter(i=>i.source===source)
    return `<section class="lane"><header><h2>${source}</h2><span>${hint}</span></header>${cats.map(c=>{
      const l=list.filter(i=>i.cat===c)
      return l.length?block(c,`<small>缺 ${num(sum(l,i=>i.make))}</small>`,l.map(row).join('')):''}).join('')||none(empty)}</section>`
  }
  return `<div class="strip">${facts([[make.length,'种要造','low'],[sum(make.filter(i=>!bulky.has(i.cat)),i=>i.make),'箱物资'],[sum(make.filter(i=>bulky.has(i.cat)),i=>i.make),'件大件']])}
    <span class="push using">按 ${esc(names())} 计算</span></div><div class="board lanes">
    <div>${lane('大工厂','每类一队，每队最多 9 单')}</div>
    <div>${lane('普通工厂','工具、医疗')}${lane('精炼厂','材料')}</div>
    <div>${lane('改装','玩家设施，需要先有底车','当前需求里没有改装载具')}${make.some(i=>i.source==='其他来源')?lane('其他来源','游戏数据里没有配方'):''}</div></div>`
}

/* 运输：60 箱一个集装箱，一节平板一个集装箱，按火车分组。 */
function shipView(){
  if(!items.some(i=>i.frontNeed))return `<div class="tasks">${unset('前线需求')}</div>`
  const {routes,loose}=loading(), boxes=sum(routes,r=>r.boxes.length), lack=items.filter(i=>i.frontGap>i.ship).sort(byPrio)
  const to=placesIn('front')||'前线'
  const car=(r,b,n)=>{
    const id=`${r.id}-${n}`, done=view.loaded.has(id)
    return `<button class="car ${done?'done':''}" data-car="${id}" aria-pressed="${done}" title="点击标记已装车，只在你自己的页面有效"><span class="car-head"><b>${n} 号箱</b><span>${done?'已装车':`${b.used} / ${CAPACITY}`}</span></span>
      <span class="fill">${b.load.map(l=>`<i data-w="${l.n/CAPACITY*100}" data-color="${category(l.i.cat).color}"></i>`).join('')}</span>
      ${b.load.map(l=>`<span class="load">${icon(l.i)}<span>${esc(l.i.name)}</span>${rank(l.i.prio)}<b>${l.n}</b></span>`).join('')}</button>`
  }
  let total=0
  const runs=routes.map(r=>{
    const out=[]
    for(let a=0;a<r.boxes.length;a+=view.cars){
      const part=r.boxes.slice(a,a+view.cars)
      out.push(`<section class="train"><header><h2>第 ${++total} 列</h2><span>${esc(r.short)} 到 ${esc(to)}</span><span class="end">${part.length} 个集装箱，${num(sum(part,b=>b.used))} 箱</span></header>
        <div class="cars">${part.map((b,k)=>car(r,b,a+k+1)).join('')}</div></section>`)
    }
    return out.join('')
  }).join('')
  const left=`${Object.entries(trains).map(([k,[l,n]])=>`<button class="pick ${view.train===k?'on':''}" data-train="${k}"><span>${l}</span><small>最多 ${n} 节货</small></button>`).join('')}
    <label class="cars-input">每列挂 <input type="number" min="1" max="${trains[view.train][1]}" value="${view.cars}" data-cars> 节平板</label>`
  const short=lack.map(i=>`<button class="pick" data-item="${esc(i.id)}"><span>${esc(i.name)}</span><small class="low">差 ${num(i.frontGap-i.ship)}</small></button>`).join('')
  const big=loose.length?`<section class="train"><header><h2>大件</h2><span>不进集装箱，单独运</span></header><div class="loose">${loose.map(i=>`<button data-item="${esc(i.id)}">${thing(i)}<b>${num(i.ship)}</b></button>`).join('')}</div></section>`:''
  return frame([['train','火车',`${trains[view.train][0]}，挂 ${view.cars} 节`,left],...(short?[['lack','后勤不够，要先造',`${lack.length} 种`,short]]:[])],facts([[total,'列火车','ship'],[boxes,'个集装箱'],[sum(routes,r=>sum(r.boxes,b=>b.used)),'箱'],[view.loaded.size,'个已装车','ok']]),(runs+big)||none('前线不缺货'))
}

function openItem(i){
  const todo=[i.make&&`${i.source}再造 ${num(i.make)}`,i.ship&&`后勤运 ${num(i.ship)} 到前线`].filter(Boolean)
  const zone=([z,l])=>{
    const ws=warehouses.filter(w=>w.zone===z)
    return ws.length?`<section><h3>${l}<b>${num(i[z])}</b></h3>${ws.map(w=>`<button class="hold" data-detail="${esc(w.id)}" data-focus="${esc(i.raw)}"><span>${esc(w.name)}<small>${esc(w.place)}${skipped.has(w.id)?'，未计入汇总':''}</small></span>${meter(i.qty[w.id],i.total)}<b>${num(i.qty[w.id])}</b></button>`).join('')}</section>`:''
  }
  $('#drawer').innerHTML=`<header><h2>${thing(i,'')}</h2><button class="quiet" data-close>关闭</button></header>
    ${i.nick?`<p class="nick">常用叫法：${esc(i.nick)}</p>`:''}
    <p class="figure t-${i.state}"><strong>${i.need?signed(i.net):num(i.total)}</strong><span>${i.need?`现有 ${num(i.total)}，需求 ${num(i.need)}`:'现有，未设需求'}${i.loose?`，另有散装 ${num(i.loose)} 件`:''}</span></p>
    ${todo.length?`<ul>${todo.map(t=>`<li>${t}</li>`).join('')}</ul>`:''}<button class="quiet" data-trend="${esc(i.raw)}">库存趋势</button>${Object.entries(zones).map(zone).join('')}`
  $('#drawer').hidden=false
  paint()
}

const pages={tasks:['任务',tasksView],stock:['库存',stockView],needs:['需求',needsView],make:['制造',makeView],ship:['运输',shipView]}
function paint(){
  document.querySelectorAll('[data-w]').forEach(e=>{e.style.width=e.dataset.w+'%'})
  document.querySelectorAll('[data-hue]').forEach(e=>e.style.setProperty('--h',e.dataset.hue))
  document.querySelectorAll('[data-color]').forEach(e=>e.style.setProperty('--c',e.dataset.color))
}
function render(){
  if(!pages[state.page]||!ready)return
  const at=scrollY
  page.innerHTML=pages[state.page][1]()
  paint()
  scrollTo(0,at)
}
const writing=()=>view.writing||document.activeElement?.closest?.('#page input:not([type=checkbox]),#page textarea')
/** 打开一个看板页。有缓存时先显示，再读取最新数据。 */
export async function openBoard(show){
  if(view.key!==state.page)Object.assign(view,{key:state.page,panel:'',state:'',cat:'',open:'',writing:''})
  const cached=ready
  if(cached)render()
  const changed=await load()
  ready=true
  if(!cached&&!show(''))return
  if(!cached||changed)view.loaded.clear()
  if(!cached||!writing())render()
}
/** 心跳后的静默刷新。正在输入时不重绘；任务页每次都重绘以更新剩余分钟。 */
export async function refreshBoard(){
  if(!ready||!pages[state.page]||dialog.open||writing())return
  const changed=await load()
  if(changed)view.loaded.clear()
  if((changed||state.page==='tasks')&&!dialog.open&&!writing())render()
}
export function resetBoard(navigate){
  go=navigate
  ready=false
  view=fresh()
  clearData()
  closeItem()
}
export function closeItem(){
  $('#drawer').hidden=true
  $('#drawer').replaceChildren()
}
export const isBoard=name=>Object.hasOwn(pages,name)

function change(i,key,value){
  const t=tpl(), saved=t.values.get(i.id)||zero, next={...target(i),[key]:value}
  next.front=Math.min(next.front,next.need)
  if(!view.drafts.has(t.id))view.drafts.set(t.id,{version:t.version,map:new Map()})
  const {map}=view.drafts.get(t.id)
  if(Object.keys(saved).every(k=>saved[k]===next[k]))map.delete(i.id)
  else map.set(i.id,next)
  if(!map.size)view.drafts.delete(t.id)
  return next
}
/** 写入服务器后重新读取。失败时提示原因，草稿保留。 */
let busy=false
async function commit(write,done){
  if(busy)return
  busy=true
  try{
    await write()
    await load()
    if(done)notify(done)
  }catch(e){
    notify(e.message)
    await load().catch(()=>{})
    // 模板被他人改过：草稿转到最新版本上，由管理员核对后再次保存。
    for(const [id,d] of view.drafts){
      const l=layers.find(l=>l.id===id)
      if(l)d.version=l.version
      else view.drafts.delete(id)
    }
  }finally{busy=false}
  if(view.layer!=='all'&&!tpl())view.layer='all'
  render()
}
// 自己改名或启用会让版本加一，未保存的草稿跟着走，不算冲突。
async function amend(l,fields){
  const saved=await saveLayer(l,fields), d=view.drafts.get(l.id)
  if(d?.version===l.version)d.version=saved.version
}
const removeLayer=t=>modal('删除模板 · '+t.name,`<form><p>删除后不再计入需求，其他模板不受影响。</p>${foot('确认删除')}</form>`,async()=>{
  await api(`/inventory/demand/${t.id}?version=${t.version}`,'DELETE')
  dialog.close()
  view.drafts.delete(t.id)
  Object.assign(view,{layer:'all',open:''})
  await load()
  render()
})

function click(e){
  const b=e.target.closest('button'), d=b?.dataset
  if(!d||!pages[state.page])return
  if(d.item)return openItem(byId.get(d.item))
  if('close' in d)return closeItem()
  if(d.trend)return showTrend(d.trend)
  if(d.detail){state.focus=d.focus||'';return go('detail',d.detail)}
  if(d.go)return go(d.go)
  if('import' in d)return batchImport(go)
  if(d.panel){view.panel=view.panel===d.panel?'':d.panel;return render()}
  if('place' in d||'cat' in d||d.tpl||d.train)view.panel=''
  if(d.claim)return commit(()=>toggleClaim(d.claim))
  if(d.drop)return commit(()=>api('/tasks/'+d.drop,'DELETE'),'任务已撤下。')
  if('new' in d)return commit(async()=>{
    const t=await api('/inventory/demand','POST',{name:'新模板'})
    Object.assign(view,{layer:t.id,cat:'',open:''})
  })
  if('remove' in d)return removeLayer(tpl())
  if('save' in d){
    const t=tpl(), {version,map}=view.drafts.get(t.id)
    return commit(async()=>{await saveLayer(t,{version,drafts:map});view.drafts.delete(t.id)},'需求已保存。')
  }
  if(d.state){view.state=view.state===d.state?'':d.state;view.place=''}
  else if('gap' in d){view.gap=!!d.gap;view.state=''}
  else if('place' in d){view.place=d.place;view.state=''}
  else if('cat' in d){view.cat=d.cat;view.open=''}
  else if(d.open)view.open=view.open===d.open?'':d.open
  else if(d.prio)change(byId.get(d.id),'prio',+d.prio)
  else if(d.tpl){view.layer=d.tpl;view.open=d.keep||''}
  else if('write' in d)view.writing=d.write
  else if(d.level){
    const text=$('[data-order] input').value
    view.newPrio=+d.level;render();$('[data-order] input').value=text
    return
  }
  else if('undo' in d)view.drafts.delete(view.layer)
  else if(d.train){view.train=d.train;view.cars=trains[d.train][1]}
  else if(d.car)view.loaded.has(d.car)?view.loaded.delete(d.car):view.loaded.add(d.car)
  else return
  render()
  if(d.write)$('.tasks [name=text]').focus()
}
page.addEventListener('click',click)
$('#drawer').addEventListener('click',click)
page.addEventListener('input',e=>{
  const t=e.target, d=t.dataset
  if(!d.edit||!pages[state.page])return
  // 拖动时只改这一行，避免重绘打断滑条。
  const i=byId.get(d.edit), v=change(i,d.key,Math.min(1e6,Math.max(0,Math.floor(+t.value||0)))), row=t.closest('.need'), show=k=>row.querySelector(`[data-show=${k}]`)
  row.querySelectorAll('[data-key]').forEach(x=>{
    if(x.type==='range'&&x.dataset.key==='front')x.max=Math.max(1,v.need)
    if(x.type==='range'&&x.dataset.key==='need'&&v.need>+x.max)x.max=v.need
    if(x!==t||+x.value!==v[x.dataset.key])x.value=v[x.dataset.key]
  })
  const size=draft(tpl()).size
  show('need').textContent=amount(v)
  show('front').textContent=v.front?num(v.front):''
  show('gap').textContent=gapText(i)
  row.classList.toggle('edited',draft(tpl()).has(i.id))
  row.classList.toggle('unset',!v.need)
  $('#save').hidden=!size
  $('#changed').textContent=`改了 ${size} 种`
})
page.addEventListener('change',e=>{
  const t=e.target, d=t.dataset
  if(!pages[state.page])return
  if(d.count){
    if(t.checked)skipped.delete(d.count)
    else skipped.add(d.count)
    view.loaded.clear();recalc()
  }
  else if(d.layer){
    const l=layers.find(x=>x.id===d.layer)
    return commit(()=>amend(l,{enabled:t.checked}))
  }
  else if('cars' in d)view.cars=Math.min(trains[view.train][1],Math.max(1,Math.floor(+t.value||1)))
  else if('name' in d){
    const name=t.value.trim(), l=tpl()
    if(!name||name===l.name){t.value=l.name;return}
    return commit(()=>amend(l,{name}))
  }
  else return
  render()
})
page.addEventListener('submit',e=>{
  const d=e.target.dataset
  if(!('notice' in d)&&!('order' in d))return
  e.preventDefault()
  const text=new FormData(e.target).get('text').trim()
  if('order' in d&&!text)return
  const button=e.target.querySelector('.solid')
  button.disabled=true
  const send='notice' in d?api('/notice','PUT',{text,version:notice?.version||0}):api('/tasks','POST',{text,level:view.newPrio})
  send.then(async()=>{view.writing='';await load();render()}).catch(err=>{button.disabled=false;notify(err.message)})
})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!dialog.open)closeItem()})
window.addEventListener('beforeunload',e=>{if(view.drafts.size){e.preventDefault();e.returnValue=true}})
