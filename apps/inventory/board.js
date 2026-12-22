// 后勤看板：任务、库存、需求、制造、运输。数据和算法在 board-data.js，本文件只负责页面和操作。
import {$, page, state, api, admin, dialog, modal, notify, foot, esc, age} from './ui.js'
import {acquisitionFor,productionFor,load,reset as clearData,items,byId,cats,tabs,columns,category,bulky,states,inState,zones,warehouses,skipped,recalc,layers,applied,combine,prios,byPrio,
  loading,CAPACITY,TRUCK,orders,guides,plan,partNeed,byLine,linesOf,hub,sources,rawOf,kits,kitParts,kitNeed,kitState,refineKey,partsOf,held,doneOf,carry,tasks,split,claimsOf,minutesLeft,setClaim,regionName,saveLayer,perCrate,kindOf,packedOf,isPacked,countIn,haul,supply,materialsFor,factoryLines,lineOfItem,canMake,quote,crateSize,facilityRoutes,stationName,inputName,facilityProducts} from './board-data.js'
import {openMap,showMark,pickMark} from './map.js'
import {batchImport} from './batch.js'
import {openMini,drawMini,miniOpen,closeMini} from './mini.js'
import {showTrend} from './trends.js'
import {capOf} from './validate.js'

const num=n=>n.toLocaleString(), signed=n=>n>0?'+'+num(n):n<0?'−'+num(-n):'0'
const sum=(list,f)=>list.reduce((t,i)=>t+f(i),0)
// [名称, 最多几节, 默认挂几节, 一趟的量词, 一节的叫法, 装上去的说法]。货轮一个货位放一个集装箱，和平板一样算。
const trains={large:['大火车',14,11,'列','节平板','装车'],ship:['货轮',5,5,'艘','个货位','装船']}
const T=()=>trains[view.train]||trains.large
const slotName=()=>T()[4].replace(/^[节个]/,'')
const fresh=()=>({key:'',panel:'',gap:false,state:'',place:'',cat:'',open:'',item:'',spot:'',layer:'',writing:'',draft:null,train:'large',cars:trains.large[2],split:false,loaded:new Set(),drafts:new Map()})
// 后勤储备列默认收起，是否展开记在本机。
let showRear=localStorage.getItem('needs-rear')==='1'
// 下单表的排序：[列, 方向]，方向 1 为从大到小。
let sortBy=(localStorage.getItem('needs-sort')||'kind:1').split(':')
let view=fresh(), go=()=>{}, ready=false

const icon=i=>i.icon?`<img class="ico" src="${i.icon}" alt="" loading="lazy">`:'<span class="ico"></span>'
const thing=(i,note=i.nick)=>`<span class="thing" title="${esc(i.name+(i.nick?' · '+i.nick:''))}">${icon(i)}<span>${esc(i.name)}${note?`<small>${esc(note)}</small>`:''}</span></span>`
/** 触屏没有悬停、Shift 和右键，说明换成能做到的操作。 */
const byTouch=()=>matchMedia('(hover:none)').matches
const meter=(have,need)=>`<span class="meter"><i data-w="${need?Math.min(100,have/need*100):0}"></i></span>`
/** 单仓占用：数量占该仓库这类物品上限的比例，超过上限标红。 */
const usage=(i,w)=>{
  const cap=capOf(i.raw,w.access), qty=i.qty[w.id]
  return `<span class="meter${qty>cap?' overcap':''}" title="单仓上限 ${cap}"><i data-w="${Math.min(100,qty/cap*100)}"></i></span>`
}
const rank=p=>p?`<em class="rank p${p}">${prios[p]}</em>`:''
const facts=list=>`<p class="facts">${list.filter(([n],k)=>n||!k).map(([n,l,c=''])=>`<span class="${c}"><b>${num(n)}</b> ${l}</span>`).join('')}</p>`
const none=t=>`<p class="none">${t}</p>`
/** 侧栏分组 [键, 标题, 当前选择, 内容]。宽屏竖排全部展开；窄屏只剩一排按钮，点开一组、选完收起。 */
const frame=(groups,bar,main,top='')=>`<div class="frame"><aside class="side"><div class="openers">${groups.map(([id,title,now])=>
  `<button data-panel="${id}" aria-expanded="${view.panel===id}"><small>${title}</small><span>${esc(now)}</span></button>`).join('')}</div>${groups.map(([id,title,,html])=>
  `<section class="fold g-${id} ${view.panel===id?'open':''}"><h3>${title}</h3>${html}</section>`).join('')}</aside><div>${top}${bar&&`<div class="strip">${bar}</div>`}${main}</div></div>`
/** 一个大分类就是一个独立区块，标题带用分类颜色。 */
const block=(c,extra,body)=>`<section class="block" data-color="${category(c).color}"><h2><span>${category(c).zh}</span>${extra}</h2><div class="rows">${body}</div></section>`
const board=part=>view.cat?`<div class="single">${part(view.cat)}</div>`:`<div class="board">${columns.map(col=>`<div>${col.map(part).join('')}</div>`).join('')}</div>`
/** 横排分类栏，放在内容上方。 */
const catBar=packs=>`<div class="cats" role="group" aria-label="分类"><button data-cat="" aria-pressed="${!view.cat}"><span class="all" aria-hidden="true"></span>全部</button>${Object.keys(tabs).filter(c=>isPacked(c)?packs:items.some(i=>i.cat===c)).map(c=>
  `<button ${isPacked(c)?'class="packed"':''} data-cat="${c}" aria-pressed="${view.cat===c}"><span class="mark">${icon(byId.get(tabs[c])||{}).replace(' loading="lazy"','')}</span>${category(c).zh}</button>`).join('')}</div>`
/** 大件库存的构成，两种状态都有才需要说明。 */
const makeupOf=(crates,units)=>[units&&`未打包 ${num(units)} 件`,crates&&`打包 ${num(crates)} 箱`].filter(Boolean).join('，')
const tierName={transit:'中转',rear:'后勤'}
/** 发往前线的来源：先中转后后勤，大件分开写打包箱数和未打包件数。 */
const shipText=i=>{
  const h=bulky.has(i.cat)&&haul(i)
  return supply.map(z=>{
    const t=h?[h[z].crates&&`打包 ${num(h[z].crates)} 箱`,h[z].units&&`未打包 ${num(h[z].units)} 件`].filter(Boolean).join(' + '):i.shipFrom[z]&&num(i.shipFrom[z])
    return t&&`${tierName[z]}运 ${t}`
  }).filter(Boolean).join('，')+' 到前线'
}

/* 任务：按优先级告诉成员先做什么、去哪做。手写任务由管理员在本页发布。 */
const verbs={改装:'要改',其他来源:'还缺'}
const bands={1:'先做这些',2:'然后',3:'有余力再做'}
const SHOWN=5, PARTS=24
const hue=who=>[...who].reduce((h,c)=>(h*31+c.codePointAt())%360,7)
/** 头像里的名字：从开头取，中文等宽字算 2，英文算 1，最多占 room 格，如 dan、Alex、张三。 */
const nick=(who,room=4)=>{
  let out='', used=0
  for(const c of who.trim()){const w=c.codePointAt()>0x2e7f?2:1;if(used+w>room)break;out+=c;used+=w}
  return out||[...who][0]||'?'
}
const face=(who,room)=>`<i class="who" data-hue="${hue(who)}">${esc(nick(who,room))}</i>`
const left=c=>minutesLeft(c)<100?minutesLeft(c)+' 分钟':Math.ceil(minutesLeft(c)/60)+' 小时'
/** 一小份任务。领取后留在原位，显示领取人和剩余分钟；完成后变绿，等库存更新。 */
const claim=(key,label,about,extra='')=>{
  const all=claimsOf(key), over=all.filter(c=>c.done), done=over.length>0, got=done?over:all, mine=got.some(c=>c.mine)
  const tip=done?`${got[0].game_name} 已完成，等库存更新。${left(got[0])}后或库存变化时消失${mine||admin()?'，点击可以撤销':''}`:got.length?`${got.map(c=>`${c.game_name}，剩 ${minutesLeft(c)} 分钟`).join('；')}。${mine?'再点一次取消，右键标记完成':'点击一起做'}`:'点击领取，60 分钟内有效'
  return `<button ${extra} class="claim ${got.length?'taken':''} ${mine?'mine':''} ${done?'finished':''}" data-claim="${esc(key)}" aria-pressed="${mine}" aria-label="${esc(about)}，${esc(tip)}" title="${esc(tip)}"><b>${label}</b>${
    got.slice(0,3).map(c=>face(c.game_name,got.length>1?2:4)).join('')}${got.length?`<small>${got.length>3?`等 ${got.length} 人 `:''}${done?'完成':minutesLeft(got.at(-1))+'分'}</small>`:''}</button>`
}
const refining=key=>key.startsWith('精炼厂:')
/** 精炼不分份：每个在做的人占一块，后面总有一个「正在生产」，来的人越多越好。 */
const join=i=>`<button class="claim" data-claim="${esc(refineKey(i))}" aria-label="正在生产${esc(i.name)}" title="点击告诉大家你正在生产，60 分钟后自动结束"><b>正在生产</b></button>`
function crew(i){
  const got=claimsOf(refineKey(i))
  return got.map(c=>{
    const shown=`${face(c.game_name)}<b>${c.mine?'我在做':'在做'}</b><small>${minutesLeft(c)}分</small>`
    return c.mine?`<button class="claim taken mine" data-claim="${esc(c.key)}" title="再点一次退出" aria-label="我在精炼${esc(i.name)}，点击退出">${shown}</button>`:`<span class="claim taken" title="${esc(c.game_name)} 在精炼">${shown}</span>`
  }).join('')+(got.some(c=>c.mine)?'':join(i))
}
const matName={bmat:'Cloth',rmat:'Wood',emat:'Explosive',hemat:'HeavyExplosive'}
/** 可以点开地图的名词。focus 为空看仓库所在地点，否则看离它最近的那类建筑。 */
const term=(text,w,focus='')=>w?`<button type="button" class="term" data-spot="${esc(w.id)}" data-focus="${focus}">${esc(text)}</button>`:esc(text)
/** 给任务说明里的地点和工厂加上地图链接。 */
function linked(text){
  const {w,spots}=hub(), marks=[...spots.map(s=>[s.short,'',s.w]),['「大规模生产工厂」','mpf',w],['「工厂」','factory',w],['精炼厂','refinery',w]]
  return !w?esc(text):marks.reduce((html,[word,focus,at])=>html.replace(esc(word),()=>term(word,at,focus)),esc(text))
}
/** 领取键的显示名，如「水桶 4 箱」。内容已经不在清单上的返回空。 */
function claimName(key){
  const [kind,id]=key.split(':')
  if(kind==='order')return orders.find(o=>o.id===+id)?.text||''
  if(kind==='kit')return kits[id]?.name||''
  if(refining(key))return byId.has(id)?'精炼'+byId.get(id).name:''
  const p=partsOf(key)[0]
  return p?`${p.i.name} ${num(p.size)} ${bulky.has(p.i.cat)&&!kind.endsWith('工厂')?'件':'箱'}`:byId.get(key.slice(kind.length+1,key.lastIndexOf(':')))?.name||''
}
/** 确认后直接标记完成，不用等 60 分钟。 */
function finish(key){
  const c=claimsOf(key).find(c=>c.mine&&!c.done)
  if(!c)return
  modal('标记完成 · '+claimName(key),`<form><p>${key.startsWith('order:')?'会显示为已完成':'需求会先减去这一份'}，${c.keeps>3600?c.keeps/3600+' 小时':'60 分钟'}后消失。${key.startsWith('order:')?'':'这期间库存一变就以库存为准。'}</p>${foot('确认完成')}</form>`,async()=>{
    await settled()
    dialog.close()
    await commit(()=>setClaim(key,true,true))
  })
}
/** 点一份任务：领取、取消，或撤销已经标记的完成。 */
function press(key){
  const got=claimsOf(key), over=got.find(c=>c.done)
  if(!over){
    const mine=got.some(c=>c.mine)
    if(!mine)localStorage.setItem('claims-made',+localStorage.getItem('claims-made')+1)
    return commit(()=>setClaim(key,!mine))
  }
  if(!admin()&&!got.some(c=>c.done&&c.mine))return notify(`${over.game_name} 已经做完这一份，等库存更新。`)
  modal('撤销完成 · '+claimName(key),`<form><p>${esc(over.game_name)} 标记了完成。撤销后这一份重新变成待领取。</p>${foot('确认撤销')}</form>`,async()=>{
    await settled()
    dialog.close()
    await commit(()=>setClaim(key,false))
  })
}
const folded=()=>localStorage.getItem('guide-folded')==='1'
/** 地图标记的链接，像超链接一样放在文字里；target 说明点开的是哪条任务或说明，@ 后是第几个标记。 */
const markLink=(mark,target,n)=>`<button type="button" class="term" data-mark="${esc(target)}@${n}">${mark.label?esc(mark.label)+'：':''}${esc(regionName(mark.hex))}，${mark.points.length} 处标记</button>`
/** 一条任务或说明可以有几个并列的地图标记，用顿号隔开。 */
const markLinks=(marks,target)=>marks.map((m,n)=>markLink(m,target,n)).join('、')
const MAX_MARKS=10
/** 我的任务：把自己领取的任务排成照着做的步骤，领取或取消后马上更新。 */
function myCard(){
  const {rows,mats,crowded}=plan(), of=k=>rows.filter(r=>r.kind===k), home=hub()
  const line=(r,amount,detail)=>`<li><button data-item="${esc(r.i.id)}">${thing(r.i,'')}<b>${amount}</b></button>${detail?`<p>${detail}</p>`:''}</li>`
  const size=r=>bulky.has(r.i.cat)?`${num(r.n)} 箱（${num(r.n*perCrate(r.i.id))} 件）`:`${num(r.n)} 箱`
  const step=(name,body,side='')=>`<li><h4>${name}${side&&`<b>${side}</b>`}</h4>${body}</li>`
  const trip=(name,steps)=>`<section><h3>${name}</h3><ol class="steps">${steps.join('')}</ol></section>`
  // 后勤地点有几处就都列出来，就近送哪处都行。
  const spot=s=>`${term(s.short,s.w)}${s.full?`（${esc(s.full)}）`:''}`
  const homeName=home.many?'就近后勤':' '+esc(home.short)
  const homeAt=verb=>home.many?`${verb}就近的后勤仓库，${home.spots.map(spot).join('、')}都行。</p>`
    :`${verb} ${spot(home)}的后勤仓库。</p>`
  const back=what=>step('送回'+homeName,`<p>${what}${homeAt('存进')}`)

  // 制造：先看队列再取料，免得拆了包、运到了才发现排不进去。
  const plants=['大工厂','普通工厂'].filter(k=>of(k).length), load=sum(mats,m=>m.crates)
  const queue=plants.map(kind=>{
    const {cap,lines}=linesOf(kind,of(kind).map(r=>r.i))
    return `<p>在游戏地图上打开${term(`「${onMap[kind]}」`,home.w,kind==='大工厂'?'mpf':'factory')}，看${lines.length>1?'这几类':'这一类'}有没有空位：</p><ul class="lines">${lines.map(g=>`<li>${icon(g.icon||{})}${esc(g.name)}</li>`).join('')}</ul><p>显示 ${cap}/${cap} 就是满了，换一座或等一会。</p>`
  }).join('')
  const taking=mats.map(({i,n,crates})=>{
    const {from,short}=sources(i,crates)
    return `<li><button data-item="${esc(i.id)}">${thing(i,'')}<b>${num(crates)} 箱</b></button><p class="exact"><span>${from.map(({w,have})=>`${term(`${w.short} ${w.name}`,w)}，有 ${num(have)} 箱`).join('<br>')}${short?`<span class="warn">${from.length?'还':''}差 ${num(short)} 箱，要先精炼</span>`:''}</span><span>${num(n)}</span></p></li>`
  }).join('')
  const carried=()=>`<p class="carry">${carry(load).map(c=>`<span title="每${c.id==='TruckC'?'趟':'个'} ${c.of} 箱"><b>${num(c.n)}×</b>${icon(byId.get(c.id)||{})}${c.name}</span>`).join('<i>或</i>')}</p>`
  const supplies=`<section class="supplies">${load?`<h3>备料<b>总计 ${num(load)} 箱</b></h3>${carried()}<ul>${taking}</ul>`
    :`<h3>备料</h3><p class="idle">${rows.length?'领取的任务不用从仓库取料。':`点一份任务就是领取，这里会列出要带的材料。${byTouch()?'':'鼠标指着一份可以先看。'}`}</p>`}</section>`
  const locked=mats.some(({i,crates})=>sources(i,crates).from.some(({w})=>w.access==='Reserve'))
  const bulkHint=load>0?'<p>用集装箱可以整箱运。用卡车的话，取出的原料要先拆包，拆开后不能再存回私人仓库。</p>':''
  const cost=r=>[...r.cost].map(([m,n])=>`${esc(byId.get(matName[m])?.name||m)} ${num(n)}${r.saved.get(m)?`<em>减免 ${num(r.saved.get(m))}</em>`:''}`).join('，')||'没有配方数据'
  const ordering=plants.map(kind=>`<p>在${kind}下单${kind==='大工厂'?'，每单内逐箱减免 10% 到 50%':`，每单最多 4 箱，一共分 ${Math.ceil(sum(of(kind),r=>r.n)/4)} 单`}：</p><ul>${of(kind).map(r=>line(r,size(r),`${cost(r)}${kind==='大工厂'&&r.orders.length>1?`<br>分 ${r.orders.length} 单：${r.orders.join('、')} 箱`:''}`)).join('')}</ul>`).join('')
    +crowded.map(c=>`<p class="warn">${c.name}有 ${c.n} 单，每人每类同时只能下一单，需要分次下或请人帮忙。</p>`).join('')
  const making=plants.length?trip('制造',[step('先看队列',queue),
    step('取料',`<p>按「备料」里的仓库和箱数取，大字是箱数，小字是精确数量。</p>${bulkHint}${locked?'<p>储备仓要密码，不知道就问管理员。</p>':''}`),
    step('下单',ordering),back('做好后取出来，')]):''

  const refined=of('精炼厂')
  const smelting=refined.length?trip('精炼',[step('采集原料',`<ul>${refined.map(r=>line(r,r.raw?esc(r.raw[0]):'没有原料数据',`${r.raw?`每 ${num(r.raw[1])} ${r.raw[0]}做 1 箱，`:''}${r.i.make?`还缺 ${num(r.i.make)} 箱，`:''}做多少都行`)).join('')}</ul>`),
    step('送进精炼厂',home.many?`<p>找离要送去的后勤地点最近的精炼厂（${home.spots.map(s=>term(s.short+'附近',s.w,'refinery')).join('、')}），把原料放进去，等它炼完。</p>`
      :`<p>找离 ${esc(home.short)} ${term('最近的精炼厂',home.w,'refinery')}，把原料放进去，等它炼完。</p>`),back('炼好后装箱，')]):''

  const base=r=>{
    const b=byId.get(r.i.base)
    return b?`底车 ${esc(b.name)} ${num(r.n)} 件，现有未打包 ${num(b.singles)} 件${b.packs?`、打包 ${num(b.packs)} 箱`:''}${b.singles<r.n?`<br><span class="warn">${b.packs?'未打包的不够，先拆箱':'底车不够，先去制造'}</span>`:''}`:'底车没有记录，请按游戏内提示准备'
  }
  const upgrade=of('改装')
  const upgrading=upgrade.length?trip('改装',[step('开上底车',`<ul>${upgrade.map(r=>line(r,`${num(r.n)} 件`,base(r))).join('')}</ul>`),step('到改装厂升级',guideText('frontline')),
    step('停回'+homeName,`<p>改好后${homeAt('停到')}`)]):''

  const other=of('其他来源')
  const finding=other.length?`<section><h3>其他来源</h3><ul>${other.map(r=>line(r,`${num(r.n)} ${bulky.has(r.i.cat)?'件':'箱'}`,'')).join('')}</ul>${guideText('source')}</section>`:''
  const idle=rows.length?'':starterCard()||'<p class="idle">领取任意一份任务，这里会列出照着做的步骤。</p>'
  const own=held().filter(c=>c.mine).map(c=>({c,name:claimName(c.key)})).filter(x=>x.name).sort((a,b)=>a.c.done-b.c.done)
  const tally=own.length?`<section class="tally"><h3>我领取的</h3><ul>${own.map(({c,name})=>`<li class="${c.done?'over':''}"><span>${esc(name)}<small>${c.done?`完成，${left(c)}后消失`:refining(c.key)?`${left(c)}后自动结束`:`${left(c)}后自动完成`}</small></span>${
    c.done||refining(c.key)?'':`<button class="solid" data-finish="${esc(c.key)}" aria-label="完成 ${esc(name)}">完成</button>`}<button class="quiet" data-claim="${esc(c.key)}" aria-label="${c.done?'撤销完成':'取消领取'} ${esc(name)}">${c.done?'撤销':refining(c.key)?'退出':'取消'}</button></li>`).join('')}</ul>
    ${own.some(x=>!refining(x.c.key))?'<p class="idle">没做成要记得取消，否则到时会自动算完成。完成只是临时减去需求，库存一变就以库存为准。</p>':''}</section>`:''
  // 老玩家只看备料；新人看右边完整的步骤，默认打开，收起后记住。窄屏上下叠放，有任务在身就不显示推荐。
  const guide=folded()?'':`<section class="calc also ${rows.length?'busy':''}" aria-label="怎么做"><h2>怎么做<span><button class="quiet" data-tour>新手教程</button><button class="quiet" data-fold>收起</button></span></h2>
    ${idle}${making}${smelting}${upgrading}${finding}${kitCard()}</section>`
  return `<div class="rail"><aside class="calc" aria-label="我的任务"><h2>我的任务<span><button class="quiet mini-open" data-mini title="打开置顶小窗，边玩边看。游戏要用无边框窗口模式">置顶小窗</button>${folded()?'<button class="quiet" data-fold>展开步骤</button>':''}</span></h2>${supplies}${tally}</aside>${guide}</div>`
}
const onMap={大工厂:'大规模生产工厂',普通工厂:'工厂'}
/** 给新人推荐一小份：先找精炼，不用先取料；没有再找普通工厂。领过三次就不再推荐。 */
function starter(){
  if(+localStorage.getItem('claims-made')>=3)return
  const all=tasks().flatMap(b=>b.list)
  const smelt=all.find(t=>t.kind==='精炼厂'&&t.list.some(x=>rawOf(x.i,1)))?.list.find(x=>rawOf(x.i,1))
  if(smelt)return {i:smelt.i,key:refineKey(smelt.i)}
  const kind='普通工厂'
  return all.filter(t=>t.kind===kind).flatMap(t=>byLine(kind,t.list).flatMap(g=>g.list.slice(0,SHOWN)))
    .flatMap(({i})=>split(kind,i,i.make).slice(0,PARTS).map((size,k)=>({kind,i,size,key:`${kind}:${i.id}:${k}`})))
    .filter(p=>p.size<=10&&!bulky.has(p.i.cat)&&!claimsOf(p.key).length).sort((a,b)=>a.size-b.size)[0]
}
function starterCard(){
  const p=starter()
  if(!p)return ''
  const raw=!p.size&&rawOf(p.i,1)
  return `<div class="starter"><b>第一次来？先做这个</b><div>${thing(p.i,'')}<strong>${raw?'做多少都行':p.size+' 箱'}</strong></div>
    <p>${raw?`采集${raw[0]}送进精炼厂就行，每 ${num(raw[1])} 个做 1 箱，不用先去仓库取料。`:'量小，用普通工厂就能做。'}领取后这里会告诉你每一步怎么做。</p><button class="solid" data-claim="${esc(p.key)}">${raw?'正在生产':'领取这一份'}</button></div>`
}
/** 没领任务时总有活可做：两份常用的，不看缺口。 */
const kitCard=()=>`<section class="kits"><h3>没想好做什么？<small>这些随时都用得上</small></h3>${Object.entries(kits).map(([k,{name,kind}])=>{
  const {key,doing}=kitState(k), parts=kitParts(k), raw=kind==='精炼厂'&&rawOf(parts[0].i,parts[0].size)
  return `<div class="kit"><div><b>${name}</b><p>${parts.map(({i,size})=>`<span title="${esc(i.name)}，现有 ${num(i.total)} 箱">${icon(i)}${size} 箱</span>`).join('')}</p>
    <small>${raw?`采集${raw[0]} ×${num(raw[1])} 正好一卡车，多做少做都行`:`要带${kitNeed(k).map(({i,n})=>`${esc(i.name)} ${num(n)} 箱`).join('、')}，在小工厂下单`}${doing.length?`。${esc([...new Set(doing.map(c=>c.game_name))].join('、'))} 在做`:''}</small></div>${raw?claimsOf(refineKey(parts[0].i)).some(c=>c.mine)?'<small>你正在做</small>':join(parts[0].i):`<button class="claim" data-claim="${key}" aria-label="领取 ${name}"><b>领取</b></button>`}</div>`}).join('')}</section>`
/** 新手教程：第一次打开任务页时出现一次，之后从「怎么做」重新打开。 */
const lessons=[
  ['挑一份',()=>`<div class="demo"><span class="claim"><b>9<small>箱</small></b></span><i>→</i><span class="claim taken mine"><b>9<small>箱</small></b><i class="who" data-hue="${hue('我')}">我</i><small>60分</small></span></div>
    <p>每个小方块是一个人能做的一份。点一下就是领取，别人会看到你在做；再点一次取消。精炼不分份，点「正在生产」就行，做多少都算帮忙。</p><p>做完了${byTouch()?'':'右键点它，或'}在「我的任务」里点「完成」，需求会先减掉这一份。没做成要取消，60 分钟后会自动算完成。</p><p>从上往下做，「先做这些」最急。</p>`],
  ['照着做',()=>`<ol class="steps"><li><h4>先看队列</h4></li><li><h4>取料</h4></li><li><h4>下单</h4></li><li><h4>送回 ${hub().many?'就近的后勤':esc(hub().short)}</h4></li></ol>
    <p>领取后，「我的任务」列出要带的材料，「怎么做」列出步骤：去哪个仓库取什么、带几箱、在哪做、送回哪里。</p>`],
  ['更新库存',()=>`<p>东西送到后，网站不会自己知道。在游戏里打开仓库，复制库存，回到网站按 <b>Ctrl+V</b>，核对后确认。</p><p>库存更新后，做完的任务会自动变少。不会导入也没关系，告诉管理员一声就行。</p>`]]
function tour(at=0){
  localStorage.setItem('tour-seen','1')
  const [name,body]=lessons[at], last=at===lessons.length-1
  modal(`${at+1}/${lessons.length} ${name}`,`<div class="tour hub">${body()}<div class="turn">${last?'':'<button class="quiet" data-close>跳过</button>'}${at?'<button class="quiet" data-to="-1">上一步</button>':''}<button class="solid" data-to="1">${last?'开始':'下一步'}</button></div></div>`)
  dialog.querySelectorAll('[data-to]').forEach(b=>b.onclick=()=>b.dataset.to==='1'&&last?dialog.close():tour(at+ +b.dataset.to))
  paint()
  dialog.querySelector('.solid').focus()
}
/** 管理员填写的固定说明：改装厂在哪、没有配方的物资从哪里来。显示在对应任务上，领取后也出现在「怎么做」。 */
const guideOf={改装:['frontline','改装厂','改装厂在哪、怎么进、要带什么'],其他来源:['source','来源','从哪里拿、找谁、怎么运回来']}
const guideBody=g=>(g.text?esc(g.text):'')+(g.marks.length?`${g.text?'\n':''}${markLinks(g.marks,'guide:'+Object.keys(guides).find(k=>guides[k]===g))}`:'')
const guideText=key=>`<p class="briefing">${guides[key]?guideBody(guides[key]):'管理员还没有填写说明，请先问一下。'}</p>`
const markRow=marks=>`<div class="mark-list">${marks.map((m,n)=>`<span>${markLink(m,'draft',n)}<button type="button" class="quiet" data-pin="${n}">修改</button><button type="button" class="quiet" data-unpin="${n}">去掉</button></span>`).join('')}${
  marks.length<MAX_MARKS?`<button type="button" class="add-mark" data-pin="">${marks.length?'再加一个地图标记':'加地图标记'}</button>`:''}</div>`
const guideForm=([key,name,hint])=>`<form class="compose" data-guide="${key}">${clashBox(view.draft)}<textarea name="text" rows="3" maxlength="4000" aria-label="${name}说明" placeholder="${hint}。可以只加地图标记，全部留空就是撤下。">${esc(view.draft.text)}</textarea>
    <div class="compose-row">${markRow(view.draft.marks)}<span><button type="button" class="quiet" data-write="">取消</button><button class="solid">保存</button></span></div></form>`
/** 草稿与最新内容不一致时的提示：显示对方的版本，确认后才改用最新版本号覆盖。 */
const clashBox=dr=>{
  const x=dr?.latest
  if(!x)return ''
  if(x.gone)return `<div class="clash" role="alert"><b>这条任务已被撤下，修改没有保存。</b><p>你写的内容仍在下面，可以复制，或作为新任务重新发布。</p><div class="clash-acts"><button type="button" class="solid" data-renew>作为新任务发布</button></div></div>`
  return `<div class="clash" role="alert"><b>保存没有生效：内容已被其他管理员修改（v${x.version}）。</b><p>对方的最新内容：</p><blockquote>${x.text?esc(x.text):'（空）'}${x.body?'\n'+esc(x.body):''}</blockquote>
    <p>你写的内容仍在下面。核对后可以用你的内容覆盖，或取消后重新打开。</p><div class="clash-acts"><button type="button" class="solid" data-overwrite>已核对，用我的内容覆盖</button></div></div>`
}
const unset=what=>`<div class="none"><p>还没有设定${what}，暂时算不出缺口。${admin()?'':'请管理员到「需求」页设定。'}</p>${admin()?'<button class="solid" data-go="needs">去设定需求</button>':''}</div>`
function tasksView(){
  const top=admin()&&view.writing!=='order'?'<div class="post-bar"><button class="add-mark" data-write="order">发布任务</button></div>':''
  const dr=view.draft
  const compose=view.writing!=='order'?'':`<form class="compose" data-order>${clashBox(dr)}<input name="text" maxlength="120" required aria-label="任务标题" placeholder="标题，例如：去前线厂填料" value="${esc(dr.text)}">
    <textarea name="body" rows="3" maxlength="2000" aria-label="任务内容" placeholder="内容，可以不填：要带什么、送到哪里。加了地图标记，可以写“送到 1 号圈”。">${esc(dr.body)}</textarea>
    <div class="compose-row"><div class="seg" role="group" aria-label="优先级">${[1,2,3].map(p=>`<button type="button" data-level="${p}" aria-pressed="${dr.level===p}">${prios[p]}</button>`).join('')}</div>
    ${markRow(dr.marks)}
    <span><button type="button" class="quiet" data-write="">取消</button><button class="solid">${dr.id?'保存修改':'发布任务'}</button></span></div></form>`
  const needAttr=(name,need)=>need?.length?`data-for="${esc(name)}" data-need="${esc(JSON.stringify(need.map(x=>[x.i.id,x.n,x.exact])))}"`:''
  const good=(t,{i,n,need})=>{
    const crated=t.kind.endsWith('工厂'), unit=bulky.has(i.cat)&&!crated?'件':'箱', parts=split(t.kind,i,i.make), done=doneOf(i)
    return `<div class="good" ${needAttr(i.name,need)}><button data-item="${esc(i.id)}">${thing(i,i.base?`底车 ${byId.get(i.base)?.name||''}`:'')}<b class="${done?'cut':''}" title="${done?`缺 ${num(i.make)}，已完成 ${num(done)}，等库存更新`:''}">${n?`<small>${verbs[t.kind]||'要做'}</small>${num(n)}<small>${bulky.has(i.cat)?'件':'箱'}</small>`:'已完成'}</b></button><div class="claims">${t.kind==='精炼厂'?crew(i)+(rawOf(i,1)?`<small>${rawOf(i,1)[0]} ${num(rawOf(i,1)[1])} 做 1 箱</small>`:''):
      parts.slice(0,PARTS).map((size,k)=>claim(`${t.kind}:${i.id}:${k}`,`${size}<small>${unit}</small>`,`${t.title}，${i.name} ${size} ${unit}`,needAttr(`${i.name} ${size} 箱`,partNeed(t.kind,i,size)))).join('')}${t.kind!=='精炼厂'&&parts.length>PARTS?`<small>还有 ${parts.length-PARTS} 份</small>`:''}</div></div>`
  }
  const lot=(t,g)=>`<div class="${g.name?'lot':''}" data-color="${g.color||category(g.list[0].i.cat).color}">${g.name?`<div class="lot-name" title="补齐缺口要下 ${g.orders} 单">${icon(g.icon||{})}<span>${esc(g.name)}</span><small>${num(g.orders)} 单</small></div>`:''}<div>${g.list.slice(0,SHOWN).map(x=>good(t,x)).join('')}${
    g.list.length>SHOWN?`<button class="quiet" data-go="${t.go}">另有 ${g.list.length-SHOWN} 种，去${pages[t.go][0]}页看</button>`:''}</div></div>`
  let opened=false
  const task=(t,n)=>{
    // 同一种任务可能在几个优先级里都有，编辑框只放在第一处。
    const lots=byLine(t.kind,t.list), g=guideOf[t.kind], own=g&&guides[g[0]], edit=g&&view.writing===g[0]&&!opened
    if(edit)opened=true
    return `<li class="task"><b class="no">${n}</b><div class="brief"><h3>${esc(t.title)}</h3><p>${linked(t.guide)}</p>${g&&admin()&&!edit?`<button class="quiet" data-write="${g[0]}">${own?'编辑'+g[1]:'填写'+g[1]}</button>`:''}</div>
    ${edit?guideForm(g):own?`<p class="words">${guideBody(own)}</p>`:''}<div class="goods ${lots.length>1?'many':''}">${lots.map(g=>lot(t,g)).join('')}</div></li>`
  }
  const order=(o,n)=>`<li class="task posted"><b class="no">${n}</b><div><h3>${esc(o.text)}</h3>${o.body?`<p class="words">${esc(o.body)}</p>`:''}<p>${o.marks.length?`${markLinks(o.marks,o.id)} · `:''}${esc(o.author)} 发布</p></div>${claim('order:'+o.id,claimsOf('order:'+o.id).length?'':'领取',o.text)}${admin()?`<span class="acts"><button class="quiet" data-redo="${o.id}">编辑</button><button class="quiet" data-drop="${o.id}">撤下</button></span>`:''}</li>`
  let n=0
  const list=tasks().filter(b=>b.orders.length||b.list.length).map(b=>`<section class="band b${b.level}"><h2>${bands[b.level]}<small>${b.level===3?'三级和普通':prios[b.level]+'优先'}</small></h2>
    <ol>${b.orders.map(o=>order(o,++n)).join('')}${b.list.map(t=>task(t,++n)).join('')}</ol></section>`).join('')
  const planned=items.some(i=>i.need)
  return `<div class="tasks with-calc ${folded()?'folded':''}"><div>${top}${compose}</div>${myCard()}<div>${list}${planned?list?'':none(items.some(i=>i.ship)?'没有要制造的，待运物资见运输页':'需求都已满足，暂时没有任务'):unset('需求')}</div></div>`
}

/* 库存：默认是真实数量，「对比需求」才显示差额、目标和缺货状态。选分类时列出该类全部物品。 */
function stockView(){
  const p=view.place, w=warehouses.find(x=>x.id===p), at=p.startsWith('@')&&warehouses.find(x=>x.location_id===p.slice(1))
  const front=p==='front'||(w||at)?.zone==='front'
  // 库存数量模式下，大件只数未打包的，打包的在「打包载具」「打包建筑」里按箱数；对比需求时合并折算成件。
  const have=i=>countIn(i,!view.gap&&bulky.has(i.cat)?'units':'qty',p), need=i=>!view.gap?0:!p?i.need:front?i.frontNeed:w||at?i.need:0
  const packRow=i=>opened(i,'pack',`<button class="cell t-plain" data-item="${esc(i.id)}" data-spot="pack" ${expanded(i,'pack')} title="每箱 ${perCrate(i.id)} 件，拆箱后成为${category(i.cat).zh}">${thing(i)}<strong>${num(countIn(i,'crates',p))} 箱</strong></button>`)
  const row=i=>{
    const packs=bulky.has(i.cat)?countIn(i,'crates',p):0
    const h=have(i), n=need(i), tone=!n?(h?'plain':'empty'):p?(front&&h<n?'make':'plain'):i.state
    const value=p&&view.gap?`<strong>${num(h)}</strong><span class="of">${n?'/ '+num(n):''}</span>`:`<strong>${n?signed(h-n):num(h)}</strong>`
    return opened(i,'',`<button class="cell ${p&&view.gap?'at':''} t-${tone} ${view.state&&!inState(i,view.state)?'dim':''}" data-item="${esc(i.id)}" ${expanded(i)} title="现有 ${num(i.total)}${view.gap&&i.need?`，需求 ${num(i.need)}`:''}${packs?`，${view.gap?'含':'另有'}打包 ${num(packs)} 箱`:''}">${thing(i,view.gap&&packs?`含打包 ${num(packs)} 箱`:i.nick)}${value}</button>`)
  }
  const part=c=>{
    if(isPacked(c)){
      if(view.gap)return ''
      const list=items.filter(i=>packedOf(i)===c&&countIn(i,'crates',p)).sort((a,b)=>countIn(b,'crates',p)-countIn(a,'crates',p)||a.index-b.index)
      return list.length||!p||view.cat?block(c,'',list.map(packRow).join('')||none('没有库存')):''
    }
    const list=items.filter(i=>i.cat===c&&(view.cat||have(i)||need(i)))
    if(!view.gap)list.sort((a,b)=>have(b)-have(a)||a.index-b.index)
    return list.length||!p&&['Vehicles','Modified','FieldGun'].includes(c)?block(c,'',list.map(row).join('')||none('没有库存')):''
  }
  const line=x=>{
    const seen=x.observed_at&&new Date(x.observed_at), [ago,tone]=age(seen), on=!skipped.has(x.id)
    return `<div class="wh ${on?'':'off'}"><input type="checkbox" data-count="${x.id}" ${on?'checked':''} aria-label="${esc(x.name)} 计入汇总" title="计入汇总，只影响你自己的页面">
    <button class="pick sub ${p===x.id?'on':''}" data-place="${x.id}" title="${seen?'采集于 '+seen.toLocaleString('zh-CN'):'没有采集时间'}${x.status==='paused'?'，已暂停同步':''}"><span>${esc(x.name)}</span><small class="${tone}">${ago}</small></button></div>`
  }
  const places=`<button class="pick ${p?'':'on'}" data-place="">全部仓库</button>${Object.entries(zones).map(([z,l])=>{
    const ws=warehouses.filter(x=>x.zone===z), spots=[...new Set(ws.map(x=>x.location_id))]
    // 地点也能点：合计这里计入汇总的全部仓库，右边是箱数。
    const spot=id=>{
      const here=ws.filter(x=>x.location_id===id), a=here[0], key='@'+id, crates=items.reduce((s,i)=>s+countIn(i,bulky.has(i.cat)?'crates':'qty',key),0)
      return `<button class="pick spot ${p===key?'on':''}" data-place="${esc(key)}" title="${esc(a.town)}，合计这里的 ${here.length} 个仓库"><span>${esc(a.place)}${a.short!==a.place?`（${esc(a.short)}）`:''}</span><small>${num(crates)} 箱</small></button>${here.map(line).join('')}`
    }
    return ws.length?`<button class="pick zone ${p===z?'on':''}" data-place="${z}">${l}</button>${spots.map(spot).join('')}`:''}).join('')}`
  const left=view.gap?`<div class="filters" role="group" aria-label="按状态筛选">${Object.entries(states).map(([k,l])=>
    `<button class="filter f-${k}" data-state="${k}" aria-pressed="${view.state===k}"><b>${items.filter(i=>inState(i,k)).length}</b> ${l}</button>`).join('')}</div>`:''
  // 选中单个仓库时「仓库管理」换成该仓库的详情，按钮总宽不变。
  const tools=`<div class="tools"><div class="seg mode" role="group" aria-label="显示方式"><button data-gap="" aria-pressed="${!view.gap}">库存数量</button><button data-gap="1" aria-pressed="${view.gap}">对比需求</button></div>
    ${w?`<button class="quiet" data-detail="${esc(w.id)}">仓库详情</button>`:`<button class="quiet" data-go="list">${admin()?'仓库管理':'仓库列表'}</button>`}<button class="solid" data-import>导入库存</button></div>`
  if(!warehouses.length)return `<div class="tasks">${none('还没有仓库。在游戏里打开仓库复制库存，回到这里按 Ctrl+V，或点下面的按钮粘贴。')}<button class="solid" data-import>导入库存</button></div>`
  return frame([['place','仓库',w?w.name:at?at.place:p?zones[p]:'全部仓库',places]],left,board(part),`<div class="topbar">${catBar(true)}${tools}</div>`)
}

/* 后勤计算器：制造页右侧三分之二。全部工厂队列分类一次铺开成卡片，卡里要造的在前；点一下就是这个物品排满一个队列。
 * 点击加一个队列，Shift+点击补齐缺口，右键减一个队列。顶部一行总计，下方是计划和材料明细。缺口列表默认收起。工厂、计划和收起状态记在本机。 */
const clean=list=>Array.isArray(list)?list.filter(p=>p&&typeof p.id==='string'&&p.n>0):[]
const forge=(()=>{
  const blank={place:'mpf',plan:[],fplan:[],fold:'left'}
  try{const s={...blank,...JSON.parse(localStorage.getItem('make-plan')||'{}')};return {...s,fold:['left','right',''].includes(s.fold)?s.fold:'left',plan:clean(s.plan),fplan:clean(s.fplan)}}catch{return blank}
})()
const forgePlaces={mpf:['大工厂','大规模生产工厂，每单 9 箱（大件 5 箱），单内第 2 箱起减免材料'],factory:['普通工厂','小工厂一个队列 1 箱，不打折'],facility:['改装/设施','改装站、装配站、车库、造船厂等设施，点一下加一次生产']}
/** 改装/设施另记一份计划，和工厂的计划互不影响。 */
const facility=()=>forge.place==='facility'
const planOf=()=>facility()?forge.fplan:forge.plan
const setPlanList=list=>{if(facility())forge.fplan=list;else forge.plan=list}
/** 改装/设施里列出的产品：有设施路线的都列，包括工厂也能做的（如步兵装备工厂的铁拳、粘弹）；资源物资（建筑材料、装配材料、燃料等）是原料，不列。 */
const atFacility=i=>i.cat!=='Resource'&&facilityRoutes(i.id).length>0
const forgeCan=i=>facility()?atFacility(i):canMake(i,forge.place)
/** 计算器里的物品：库存物品，或只在设施里出现的载具。 */
const forgeItem=id=>byId.get(id)||facilityProducts().find(x=>x.id===id)
const keepForge=()=>localStorage.setItem('make-plan',JSON.stringify(forge))
const forgeRank=(a,b)=>!a.make-!b.make||(a.make&&(byPrio(a,b)||a.total/a.need-b.total/b.need))||a.index-b.index
const forgeKind=()=>forgePlaces[forge.place][0]
/** 点一下就是排满一个队列：大工厂 9 箱（大件 5 箱），小工厂 1 箱。 */
const forgeStep=i=>forge.place==='mpf'?(bulky.has(i.cat)?5:9):1
const queues=(i,n)=>Math.ceil(n/forgeStep(i))
/** 计数的说法：工厂按队列，设施按次。 */
const runWord=()=>facility()?'次':'个队列'
/** 缺口折算成箱：大件的缺口按件，工厂按箱出。 */
const forgeGap=i=>facility()?Math.ceil(i.make/(facilityRoutes(i.id)[0]?.qty||1)):Math.ceil(i.make/(bulky.has(i.cat)?perCrate(i.id):1))
const inPlan=id=>planOf().find(p=>p.id===id)
const short=n=>n>=1000?Math.floor(n/1000)+'k':String(n)
function setPlan(id,n){
  const p=inPlan(id)
  n=Math.min(999,Math.max(0,Math.floor(n)||0))
  if(!n)setPlanList(planOf().filter(x=>x.id!==id))
  else if(p)p.n=n
  else planOf().push({id,n})
  keepForge()
}
/** 整个计划的队列数、各材料用量（按箱向上取整）和原价，供顶部总计和下方明细共用。 */
function forgeCalc(){
  if(facility())return facilityCalc()
  const kind=forgeKind(), use=new Map()
  let orders=0, full=0, paid=0
  const rows=forge.plan.map(p=>{
    const i=byId.get(p.id)
    if(!i||!canMake(i,forge.place))return {p,i,off:true}
    const q=quote(i,p.n,kind)
    orders+=q.orders.length
    for(const m of q.mats){const u=use.get(m.i)||{i:m.i,exact:0};u.exact+=m.exact;use.set(m.i,u);full+=m.full;paid+=m.exact}
    return {p,i,q}
  })
  const order=['Cloth','Wood','Explosive','HeavyExplosive'], rank=id=>(order.indexOf(id)+5)%5
  const mats=[...use.values()].map(u=>({...u,n:Math.ceil(u.exact/crateSize(u.i.id))})).sort((a,b)=>rank(a.i.id)-rank(b.i.id))
  return {rows,mats,orders,save:full>paid?Math.round((1-paid/full)*100):0}
}
/** 设施计划：每次按第一条设施路线算，原料按物品合计；底车（base）排在最前。 */
function facilityCalc(){
  const use=new Map()
  let runs=0, secs=0, power=0
  const rows=forge.fplan.map(p=>{
    const i=forgeItem(p.id), r=i&&facilityRoutes(i.id)[0]
    if(!r)return {p,i,off:true}
    runs+=p.n;secs+=(r.seconds||0)*p.n;power=Math.max(power,r.power||0)
    for(const v of r.inputs){
      const key=v.item_id||v.item, u=use.get(key)||{key,name:inputName(v),i:byId.get(v.item_id),n:0,base:!!v.base}
      u.n+=v.qty*p.n;use.set(key,u)
    }
    return {p,i,r}
  })
  return {rows,mats:[...use.values()].sort((a,b)=>b.base-a.base||b.n-a.n),runs,secs,power}
}
const clock=s=>[Math.floor(s/3600)&&Math.floor(s/3600)+' 小时',Math.floor(s%3600/60)&&Math.floor(s%3600/60)+' 分',s%60&&s%60+' 秒'].filter(Boolean).join(' ')||'—'
const made=r=>r.crate?'箱':'件'
/** 设施升级的中文名，没收录的保留英文。 */
const upgrades={'Large Shell Factory':'大型炮弹厂','Rocket Battery Workshop':'火箭炮车间','Tripod Factory':'三脚架工厂','Heavy Munitions Foundry':'重型弹药铸造厂','Small Arms Workshop':'轻武器车间','Special-Issue Firearms Assembly':'特种枪械装配线','Aircraft Assembly':'飞机装配','Assembly Bay':'装配间','Forge':'锻造炉','Metal Press':'金属压机','Smelter':'熔炉','Blast Furnace':'高炉','Engineering Station':'工程站','Recycler':'回收机','Cracking Unit':'裂解装置','Petrochemical Plant':'石化厂','Reformer':'重整装置','Electric Oil Well':'电动油井','Fracker':'压裂机','Advanced Structure Manufactory':'高级结构制造厂','Battery Line':'炮组生产线','Field Station':'野战站','Motor Pool':'车辆调配场','Naval Works':'海军工坊','Tank Factory':'坦克工厂','Weapons Platform':'武器平台'}
const routeText=r=>[stationName(r.site)+(r.upgrade?`（${upgrades[r.upgrade]||r.upgrade}）`:''),r.power&&`${r.power} MW`,r.seconds&&`${clock(r.seconds)}/次`].filter(Boolean).join(' · ')
/** 原料一项：游戏物品给出现有库存；底车按件比较，不够标红。 */
function facilityMat(m){
  const short=m.base&&m.i&&m.i.total<m.n
  const have=m.i?`现有 ${num(m.i.total)} ${unitOf(m.i)}`:'原料'
  return `<span class="mat ${short?'low':''}">${m.i?icon(m.i):'<span class="ico"></span>'}<b>${num(m.n)}</b><span>${esc(m.name)}<small>${m.base?'底车 · ':''}${short?`缺 ${num(m.n-m.i.total)}`:have}</small></span></span>`
}
/** 手机上计划明细在所有卡片下面，总计里给一个直达按钮。 */
const loadTools='<button class="quiet forge-jump" data-forge-jump>明细 ↓</button><button class="quiet" data-forge-clear>清空</button>'
/** 顶部只列改装和建造要用的材料，底车放在下方原料合计里。 */
function facilityTotal(c){
  if(!forge.fplan.length)return `<p class="forge-hint">${byTouch()?'点图标加一次生产，减少在页面底部的计划里调。改装车要先备好底车':'点图标加一次生产 · Shift+点击按缺口补齐 · 右键减一次。改装车要先备好底车'}</p>`
  return `<div class="load-head">${loadStats(c.runs,'次生产',[['种类',forge.fplan.length],['单台合计耗时',clock(c.secs)],c.power&&['最高电力',c.power+' MW']])}${loadTools}</div>
    <div class="load-legend facility">${c.mats.filter(m=>!m.base).map(facilityMat).join('')||'<small class="load-key">不需要额外材料</small>'}</div>`
}
function facilitySum(c){
  if(!c.rows.length)return ''
  const row=({p,i,r,off})=>off?`<li class="off">${i?icon(i):'<span class="ico"></span>'}<span>${esc(i?.name||p.id)}<small>没有设施路线</small></span><button class="quiet" data-forge-del="${esc(p.id)}">移出</button></li>`
    :`<li>${icon(i)}<span>${esc(i.name)}<small>${p.n} 次 · 产出 ${num(p.n*r.qty)} ${made(r)} · ${esc(routeText(r))}${i.make?` · <span class="${p.n<forgeGap(i)?'low':'ok'}">缺 ${num(i.make)}</span>`:''}</small></span>
      <span class="forge-n"><button data-forge-step="-1" data-id="${esc(i.id)}" aria-label="少一次">−</button><input type="number" min="0" max="999" value="${p.n}" data-forge-n="${esc(i.id)}" aria-label="${esc(i.name)} 次数"><button data-forge-step="1" data-id="${esc(i.id)}" aria-label="多一次">＋</button></span></li>`
  const mat=m=>`<li>${m.i?icon(m.i):'<span class="ico"></span>'}<span>${esc(m.name)}<small>${m.base?'底车 · ':''}${m.i?`现有 ${num(m.i.total)} ${unitOf(m.i)}`:'原料'}</small></span><b>${num(m.n)}</b></li>`
  return `<div class="forge-split facility"><section><h4>设施计划</h4><ul class="forge-rows">${c.rows.map(row).join('')}</ul></section>
    <section><h4>原料合计</h4>${c.mats.length?`<ul class="forge-rows forge-mats">${c.mats.map(mat).join('')}</ul>`:none('没有原料数据')}</section></div>`
}
/** 顶部一行总计，滚到哪里都看得见。 */
/** 总计头部：左边一个大数，右边几组「标签 / 数值」，用竖线隔开。数值里可以有已转义的标记。 */
const loadStats=(n,unit,pairs)=>`<p class="load-big"><b>${num(n)}</b><span>${unit}</span></p><dl class="load-stats">${pairs.filter(Boolean).map(([k,v])=>`<div><dt>${k}</dt><dd>${typeof v==='number'?num(v):v}</dd></div>`).join('')}</dl>`
/** 箱数换成运量：集装箱 60 箱、卡车 15 箱，如 137 箱 = 2 集装箱 + 1 车 + 2 箱。 */
function loadText(n){
  const box=Math.floor(n/CAPACITY), car=Math.floor(n%CAPACITY/TRUCK), rest=n%TRUCK
  return [box&&`${box} 集装箱`,car&&`${car} 车`,rest&&`${rest} 箱`].filter(Boolean).join(' + ')||'0 箱'
}
/** 材料在运量条和图例里的颜色。 */
const matColor={Cloth:'#cfd5d1',Wood:'#86aecb',Explosive:'#d9a35a',HeavyExplosive:'#c7735e'}
/** 合并运量条：按基础、精炼、爆炸、重型爆炸的次序依次装，一格一卡车 15 箱，四格一集装箱 60 箱，格里按材料分色。
 *  格数太多时不再分格，只按比例画一条。 */
function loadBar(mats){
  const total=sum(mats,m=>m.n)
  if(!total)return ''
  const seg=(m,n,of)=>`<i data-w="${n/of*100}" data-color="${matColor[m.i.id]||'#9aa6a1'}" title="${esc(m.i.name)} ${n} 箱"></i>`
  if(total>TRUCK*48)return `<span class="loadbar flat">${mats.map(m=>seg(m,m.n,total)).join('')}</span>`
  const cells=[]
  let cell=[], room=TRUCK
  for(const m of mats){let left=m.n
    while(left>0){const put=Math.min(left,room);cell.push([m,put]);left-=put;room-=put
      if(!room){cells.push(cell);cell=[];room=TRUCK}}}
  if(cell.length)cells.push(cell)
  return `<span class="loadbar">${cells.map((c,k)=>`<span class="${k%4===3?'box-end':''}">${c.map(([m,n])=>seg(m,n,TRUCK)).join('')}</span>`).join('')}</span>`
}
function forgeTotal(c=forgeCalc()){
  if(facility())return facilityTotal(c)
  if(!forge.plan.length)return `<p class="forge-hint">点图标排满一个队列（大工厂 9 箱，大件 5 箱；小工厂 1 箱）${byTouch()?'，减少在页面底部的计划里调':'· Shift+点击补齐缺口 · 右键减一个队列'}</p>`
  const total=sum(c.mats,m=>m.n)
  const mat=m=>{const gap=Math.max(0,m.n-m.i.total)
    return `<span class="mat ${gap?'low':''}" title="${esc(m.i.name)} ${num(m.exact)} 个"><i class="swatch" data-color="${matColor[m.i.id]||'#9aa6a1'}"></i>${icon(m.i)}<b>${num(m.n)}</b><span>${esc(m.i.name)}<small>${loadText(m.n)} · ${gap?`缺 ${num(gap)}`:`现有 ${num(m.i.total)}`}</small></span></span>`}
  return `<div class="load-head">${loadStats(total,'箱材料',[['运量',loadText(total)],['种类',forge.plan.length],['队列',c.orders],c.save&&['比原价省',`<span class="ok">${c.save}%</span>`]])}${loadTools}</div>
    ${loadBar(c.mats)}<div class="load-legend">${c.mats.map(mat).join('')}<small class="load-key">一格 = 1 车 15 箱 · 四格 = 1 集装箱 60 箱</small></div>`
}
function forgeSum(c=forgeCalc()){
  if(facility())return facilitySum(c)
  if(!c.rows.length)return ''
  const row=({p,i,q,off})=>off?`<li class="off">${i?icon(i):'<span class="ico"></span>'}<span>${esc(i?.name||p.id)}<small>${forgeKind()}做不了</small></span><button class="quiet" data-forge-del="${esc(p.id)}" aria-label="移出计划">移出</button></li>`
    :`<li>${icon(i)}<span>${esc(i.name)}<small>${q.orders.length} 个队列 · 产出 ${num(p.n*q.per)}${i.make?` · <span class="${p.n<forgeGap(i)?'low':'ok'}">缺 ${num(forgeGap(i))} 箱</span>`:''}</small></span>
      <span class="forge-n"><button data-forge-step="-1" data-id="${esc(i.id)}" aria-label="少一箱">−</button><input type="number" min="0" max="999" value="${p.n}" data-forge-n="${esc(i.id)}" aria-label="${esc(i.name)} 箱数"><button data-forge-step="1" data-id="${esc(i.id)}" aria-label="多一箱">＋</button></span></li>`
  const mat=m=>{const gap=Math.max(0,m.n-m.i.total);return `<li>${icon(m.i)}<span>${esc(m.i.name)}<small>${num(m.exact)} 个 · <span class="${gap?'low':''}">现有 ${num(m.i.total)} 箱${gap?`，缺 ${num(gap)}`:''}</span></small></span><b>${num(m.n)} 箱</b></li>`}
  return `<div class="forge-split"><section><h4>工厂计划</h4><ul class="forge-rows">${c.rows.map(row).join('')}</ul></section>
    <section><h4>材料合计${c.save?`<small>比原价省 ${c.save}%</small>`:''}</h4>${c.mats.length?`<ul class="forge-rows forge-mats">${c.mats.map(mat).join('')}</ul>`:none('没有材料数据')}</section></div>`
}
/** 全部分类一次铺开成卡片，三列排；每张卡里要造的在前。 */
/** 卡片分几列：按计算器的宽度，每列至少 300 像素，最多四列。 */
const forgeCols=()=>{const w=(page.clientWidth||innerWidth)*(forge.fold==='left'?1:2/3)-40;return Math.max(1,Math.min(4,Math.floor(w/300)))}
/** 设施卡里的小类，按代号判断，次序即显示顺序；没对上的归「其他」。 */
const facilityKinds=[['坦克',/Tank/],['火炮',/^(Large)?Field|^Emplaced/],['装甲车',/^(ArmoredCar|HalfTrack|ScoutVehicle|Motorcycle|LandingCraft)|Oracle/],['卡车',/Truck|^Ambulance/],
  ['工程车辆',/^(Construction|Harvester)|Stone Camel/],['飞机',/^Aircraft|Siren|Tulka/],['火车',/Train/],['船只',/^LargeShip|Boat/],['部件',/Part/]]
const kindOfFacility=i=>facilityKinds.find(([,re])=>re.test(i.id))?.[0]||'其他'
/** 改装/设施里的装配站（载具多）按小类插一行小标题；弹药、装备这类设施照原样铺。 */
const assembly=new Set(['Small Assembly Station','Large Assembly Station','Garage'])
const subgroups=l=>facility()&&assembly.has(l.tag)?new Set(l.list.map(kindOfFacility)).size:0
function grouped(l,tile){
  const list=l.list
  if(subgroups(l)<2)return list.map(tile).join('')
  const order=[...facilityKinds.map(([k])=>k),'其他']
  const by=list.reduce((m,i)=>{const k=kindOfFacility(i);return m.set(k,[...(m.get(k)||[]),i])},new Map())
  return [...by].sort(([a],[b])=>order.indexOf(a)-order.indexOf(b)).map(([k,xs])=>`<p class="forge-sub">${k}<small>${xs.length}</small></p>${xs.map(tile).join('')}`).join('')
}
/** 工厂：军械（轻武器、重武器、重弹药）先从左边放，最大的一张卡单独放最右列。
 *  改装/设施：最大的一张（小型装配站）放最左列，其余小卡靠右。都是从大到小放进最矮的列。 */
const armory=['small_arms','heavy_arms','heavy_ammunition']
function stack(lines,n){
  const cols=Array.from({length:n},()=>[]), h=Array(n).fill(0), rows=l=>1+Math.ceil((l.list.length+(subgroups(l)>1?subgroups(l):0))/6)
  const put=(l,k)=>{cols[k].push(l);h[k]+=rows(l)}
  const rest=[...lines].sort((a,b)=>(armory.indexOf(a.tag)+1||9)-(armory.indexOf(b.tag)+1||9)||b.list.length-a.list.length)
  if(n===1){rest.forEach(l=>put(l,0));return cols}
  const big=rest.reduce((a,b)=>b.list.length>a.list.length?b:a), side=facility()?0:n-1
  rest.splice(rest.indexOf(big),1);put(big,side)
  // 工厂从左往右挑最矮的列；设施从右往左挑，小卡靠右。最大卡那一列只在它更矮时才用。
  const others=[...Array(n).keys()].filter(j=>j!==side), scan=facility()?others.reverse():others
  for(const l of rest){let k=scan[0];for(const j of scan)if(h[j]<h[k])k=j;if(h[side]<h[k]&&!armory.includes(l.tag))k=side;put(l,k)}
  return cols
}
function forgePane(){
  const can=facility()?[...items.filter(forgeCan),...facilityProducts().filter(i=>facilityRoutes(i.id).length)]:items.filter(forgeCan)
  // 工厂按队列分类分卡；设施按第一条路线所在的设施分卡，次序按物品多少。
  const lines=facility()?[...can.reduce((m,i)=>{const k=facilityRoutes(i.id)[0].site;return m.set(k,[...(m.get(k)||[]),i])},new Map())].map(([site,list])=>({tag:site,name:stationName(site),cat:list[0].cat,list:list.sort(forgeRank)}))
    :factoryLines().map(l=>({...l,list:can.filter(i=>lineOfItem(i)===l.tag).sort(forgeRank)})).filter(l=>l.list.length)
  const c=forgeCalc()
  const head=`<div class="forge-head"><h2 class="forge-bar"><b class="forge-title">后勤计算器</b><div class="seg forge-where" role="group" aria-label="工厂">${Object.entries(forgePlaces).map(([k,[name,hint]])=>`<button data-forge-place="${k}" aria-pressed="${forge.place===k}" title="${hint}">${name}</button>`).join('')}</div><span><button class="quiet" data-forge-fold="${forge.fold==='left'?'':'left'}">${forge.fold==='left'?'还原':'铺满'}</button><button class="quiet" data-forge-fold="right">收起 ›</button></span></h2>
    <div class="forge-total">${forgeTotal(c)}</div></div>`
  if(!lines.length)return `<aside class="forge" aria-label="后勤计算器">${head}${none('没有可制作的物品')}</aside>`
  const tile=x=>{const n=inPlan(x.id)?.n, k=n&&queues(x,n)
    return `<button class="forge-tile ${x.make?'short':''} ${n?'in':''}" data-forge-pick="${esc(x.id)}" aria-label="${esc(x.name)}">${x.icon?icon(x):`<span class="tile-name">${x.label?`${esc(x.label[0])}<small>${esc(x.label[1])}</small>`:esc(x.name.split(' ').pop())}</span>`}${x.make?`<b>${short(facility()?x.make:forgeGap(x))}</b>`:''}${k?`<em>×${facility()?n:k}</em>`:''}</button>`}
  const card=l=>{const k=l.list.filter(x=>x.make).length
    return `<section class="forge-card" data-color="${category(l.cat).color}" data-forge-card="${l.tag}"><h3><span>${esc(l.name)}${k?`<small>缺 ${k} 种</small>`:''}</span>${k?`<button class="quiet" data-forge-fill="${l.tag}" title="把这一类缺的全部按缺口加入计划">全部加入</button>`:''}</h3><div class="forge-grid">${grouped(l,tile)}</div></section>`}
  return `<aside class="forge" aria-label="后勤计算器">${head}<div class="forge-cards" data-cols="${forgeCols()}">${stack(lines,forgeCols()).map(col=>`<div class="forge-col">${col.map(card).join('')}</div>`).join('')}</div><div class="forge-sum">${forgeSum(c)}</div></aside>`
}
/** 输入箱数时只换汇总、总计和图标角标，不动正在输入的框。 */
function forgeRedraw(id){
  const box=$('.forge-sum'), input=box?.querySelector(`[data-forge-n="${CSS.escape(id)}"]`)
  if(!box)return
  const at=input?.selectionStart, c=forgeCalc()
  box.innerHTML=forgeSum(c)
  $('.forge-total').innerHTML=forgeTotal(c)
  paint()
  const again=box.querySelector(`[data-forge-n="${CSS.escape(id)}"]`)
  if(again&&input){again.focus();try{again.setSelectionRange(at,at)}catch{}}
  const tile=page.querySelector(`[data-forge-pick="${CSS.escape(id)}"]`), n=inPlan(id)?.n
  if(tile){tile.classList.toggle('in',!!n);tile.querySelector('em')?.remove();if(n)tile.insertAdjacentHTML('beforeend',`<em>×${queues(forgeItem(id),n)}</em>`)}
}
/** 左右各半；收起的一边变成窄条，点它展开。手机上两边放不下，改用顶部两个标签切换。 */
const forged=main=>{
  const f=forge.fold
  const gaps=items.filter(i=>i.make).length
  const tabs=`<div class="forge-switch" role="group" aria-label="显示内容"><button data-forge-fold="left" aria-pressed="${f!=='right'}">后勤计算器</button><button data-forge-fold="right" aria-pressed="${f==='right'}">制造缺口${gaps?`<small>${gaps} 种</small>`:''}</button></div>`
  return `<div class="forged ${f?'fold-'+f:''}">${tabs}${f==='left'?'<button class="forge-rail" data-forge-fold="" title="展开制造缺口">制造缺口 ›</button>':`<div class="forge-left"><h2 class="forge-bar">制造缺口<span><button class="quiet" data-forge-fold="${f==='right'?'':'right'}">${f==='right'?'还原':'铺满'}</button><button class="quiet" data-forge-fold="left">‹ 收起</button></span></h2>${main}</div>`}${f==='right'?'<button class="forge-rail" data-forge-fold="" title="展开后勤计算器">‹ 后勤计算器</button>':forgePane()}</div>`
}

/* 需求：基础加上勾选的叠加模板。「总览」固定在第一项，只读，看结果和构成；点进某一套才按权限编辑它自己的量。 */
const zero={need:0,front:0,prio:0}
const tpl=()=>layers.find(t=>t.id===view.layer)
const draft=t=>view.drafts.get(t.id)?.map||new Map()
const valueIn=(t,i)=>draft(t).get(i.id)||t.values.get(i.id)||zero
const target=i=>tpl()?valueIn(tpl(),i):combine(applied().map(t=>t.values.get(i.id)))
const names=()=>applied().map(t=>t.name).join(' + ')
// 快捷加量。普通物资按箱：一箱、十箱、一百箱；大件按件：一件、一箱、大工厂一单。
const steps=i=>bulky.has(i.cat)?[[1,'一件'],[perCrate(i.id),'一箱'],[5*perCrate(i.id),'大工厂一单']]:[[1,'一箱'],[10,'十箱'],[100,'一百箱']]
const against=(need,have)=>`${num(need)}，现有 ${num(have)}，${have<need?`<b class="low">还缺 ${num(need-have)}</b>`:`多出 ${num(have-need)}`}`
/** 编辑区底部的结果：总需求由前线和后勤相加，叠加模板另外给出合计。 */
const gapText=i=>{
  const t=tpl(), v=combine(layers.filter(x=>x.enabled||x===t).map(x=>valueIn(x,i)))
  const own=t&&!t.base?`<span>本模板 +${num(valueIn(t,i).need)}${t.enabled?'':'，尚未启用'}</span>`:''
  return `${own}<span>${t&&!t.base?'叠加后总需求':'总需求'} ${against(v.need,i.total)}</span>${v.front?`<span>其中前线 ${against(v.front,i.front)}</span>`:''}`
}
const sumText=v=>`前线 ${num(v.front)} + 后勤储备 ${num(v.need-v.front)}`
/** 按所有启用的模板加上正在编辑的这套，和现有库存比。 */
const wanted=i=>combine(layers.filter(x=>x.enabled||x===tpl()).map(x=>valueIn(x,i))).need
const lackText=i=>{
  const n=wanted(i)
  return !n?'':i.total<n?`<b class="low">缺 ${num(n-i.total)}</b>`:`<span>够</span>`
}
const sorts={kind:'类型',name:'名称',prio:'优先级',front:'前线需求',rear:'后勤储备',need:'总需求',stock:'现有',gap:'差额'}
// 每列的排序值；undefined 表示没有需求，始终排在最后。
const sortValue={prio:i=>{const p=target(i).prio;return p?4-p:0},front:i=>target(i).front||undefined,rear:i=>target(i).need-target(i).front||undefined,
  need:i=>target(i).need||undefined,stock:i=>i.total,gap:i=>{const n=wanted(i);return n?n-i.total:undefined}}
/** 排好后记住次序，改数量时行不会跳走；换模板、换分类、点表头或保存后才重排。 */
function ordered(){
  const [key,dir]=sortBy, stamp=[view.layer,view.cat,key,dir].join()
  if(view.order?.stamp!==stamp){
    const f=sortValue[key], value=new Map(items.map(i=>[i.id,f?.(i)]))
    const list=[...items].sort(key==='name'?(a,b)=>a.name.localeCompare(b.name,'zh',{numeric:true})
      :key==='kind'?(a,b)=>kindOf(a)[1]-kindOf(b)[1]||a.index-b.index
      :(a,b)=>{const x=value.get(a.id), y=value.get(b.id);return (x===undefined)-(y===undefined)||(x===undefined?0:(y-x)*dir)||a.index-b.index})
    view.order={stamp,at:new Map(list.map((i,n)=>[i.id,n]))}
  }
  const {at}=view.order
  return [...items].sort((a,b)=>(at.get(a.id)??1e9)-(at.get(b.id)??1e9))
}
function setSort(key){
  const [now,dir]=sortBy
  // 数值列：从大到小、从小到大、回到按类型。
  sortBy=key===now&&sortValue[key]?(+dir===1?[key,-1]:['kind',1]):[key,1]
  localStorage.setItem('needs-sort',sortBy.join(':'))
}
const amount=(v,unset='设定')=>v.need?(tpl()&&!tpl().base?'+':'')+num(v.need):unset
function needsView(){
  const t=tpl(), base=t?.base, edit=admin()
  const field=(i,key,label,v)=>`<div class="order" role="group" aria-label="${esc(i.name)} ${label}"><span class="cap">${label}</span><input type="number" min="0" inputmode="numeric" value="${v}" data-edit="${esc(i.id)}" data-key="${key}" aria-label="${esc(i.name)} ${label}">${
    [[0,'清零'],...steps(i)].map(([n,tip])=>`<button data-step="${n}" data-id="${esc(i.id)}" data-key="${key}" title="${tip}">${n?'+'+n:'=0'}</button>`).join('')}</div>`
  /** 下单行：数量、优先级都在行内直接改，不用展开。 */
  const deal=(i,kind='',cut=false)=>{
    const v=target(i), changed=draft(t).has(i.id)
    return `<div class="need deal ${changed?'edited':''} ${v.need?'':'unset'} ${cut?'cut':''}"><button class="goods-name" data-item="${esc(i.id)}" ${expanded(i)} title="查看库存分布">${thing(i)}${kind?`<em class="kind">${kind}</em>`:''}</button>
      <select class="p${v.prio}" data-rank="${esc(i.id)}" aria-label="${esc(i.name)} 优先级">${[1,2,3,0].map(p=>`<option value="${p}" ${v.prio===p?'selected':''}>${prios[p]}</option>`).join('')}</select>
      ${field(i,'front','前线',v.front)}${field(i,'rear','后勤',v.need-v.front)}
      <strong data-show="need" title="${sumText(v)}">${amount(v,'0')}</strong><span class="stock-now" title="其中前线 ${num(i.front)}${i.packs?`；${makeupOf(i.packs,i.singles)}，每箱 ${perCrate(i.id)} 件`:''}">${num(i.total)}</span><span class="gap" data-show="gap">${lackText(i)}</span>
      <button class="quiet" data-revert="${esc(i.id)}" ${changed?'':'hidden'}>还原</button></div>${shown(i)?detail(i):''}`
  }
  const [by,dir]=sortBy, list0=edit&&t?ordered():items
  const head=(key,label=sorts[key])=>`<small><button data-sort="${key}" aria-pressed="${by===key}" title="按${label}排序">${label}<i>${by===key?(+dir===1?'↓':'↑'):''}</i></button></small>`
  const rows=list=>{
    const split=by==='kind'&&new Set(list.map(i=>kindOf(i)[0])).size>1
    // 小类名写在每组第一行里，不另占一行，换排序时总行数不变。
    return list.map((i,n)=>{
      const kind=kindOf(i)[0], first=split&&(!n||kind!==kindOf(list[n-1])[0])
      return deal(i,first?kind:'',first&&n>0)
    }).join('')
  }
  const sheet=c=>{
    const list=list0.filter(i=>i.cat===c&&(view.cat||target(i).need||draft(t).has(i.id)))
    return list.length?`<section class="block" data-color="${category(c).color}"><h2 class="deal"><span><button class="by" data-sort="${by==='kind'?'name':'kind'}" title="${by==='kind'?'当前按类型，点击改为按名称排序':'点击改为按类型排序'}">${category(c).zh}<i>${by==='name'?'↓':''}</i></button></span>${head('prio')}${head('front')}${head('rear')}${head('need',base?'总需求':'增加')}${head('stock')}${head('gap')}</h2><div class="rows">${rows(list)}</div></section>`:''
  }
  const makeup=i=>`<div class="edit">${applied().filter(x=>x.base||x.values.get(i.id)?.need).map(x=>{
    const v=x.values.get(i.id)||zero
    return `<button class="part" data-tpl="${x.id}" data-keep="${esc(i.id)}"><span>${esc(x.name)}</span><span>前线 ${num(v.front)}</span><b>${x.base?'':'+'}${num(v.need)}</b><em>${edit?'修改':'查看'}</em></button>`}).join('')}<div class="result"><p>${gapText(i)}</p></div></div>`
  const row=i=>{
    const v=target(i), open=view.open===i.id
    return `<div class="need ${open?'open':''} ${t&&draft(t).has(i.id)?'edited':''} ${v.need?'':'unset'}"><button class="line" data-open="${esc(i.id)}" aria-expanded="${open}">${thing(i)}<span>${rank(v.prio)}</span>
      <span data-show="front">${v.front?num(v.front):''}</span><strong data-show="need">${amount(v,t&&edit?'设定':'0')}</strong></button>${open?(!t?makeup(i):`<div class="edit"><p>${gapText(i)}</p></div>`):''}</div>`
  }
  const part=c=>{
    const list=items.filter(i=>i.cat===c&&(target(i).need||view.open===i.id||t&&edit&&view.cat))
    return list.length?block(c,`<span class="cols"><span>前线</span><span>${!t||base?'总需求':'增加'}</span></span>`,list.map(row).join('')):''
  }
  const pick=x=>{
    const must=x.base, auto=x.schedule?.kind==='war'
    const grip=edit&&!must?`<button class="layer-grip" draggable="true" data-grip="${x.id}" aria-label="排序 ${esc(x.name)}" title="拖动排序，或按上下键移动"></button>`:''
    return `<div class="wh layer ${x.enabled?'':'idle'}" data-row-id="${x.id}">${grip}<input type="checkbox" data-layer="${x.id}" ${x.enabled?'checked':''} ${must||auto||x.expired||!edit?'disabled':''} aria-label="启用 ${esc(x.name)}" title="${must?'必选':auto?'随战局自动启用':x.expired?'已过期':edit?'勾选后累加到总览，对所有人生效':'由管理员启用'}">
      <button class="pick sub ${x===t?'on':''}" data-tpl="${x.id}"><span>${esc(x.name)}</span><small>${must?'必选':auto?'战局':x.expired?'已过期':x.schedule?.kind==='temporary'?'临时':'长期'}</small></button></div>`
  }
  const left=`<button class="pick sum ${t?'':'on'}" data-tpl="all" title="基础加上已启用的模板，只读"><span>总览</span><small>${items.filter(i=>i.need).length} 种</small></button>
    ${layers.map(pick).join('')}${edit?'<button class="pick sub add" data-new title="新建一套只写增加量的模板，勾选后累加到总览"><span>新建模板</span></button>':''}`
  const changed=t?draft(t).size:0, hint=t?.schedule?.kind==='war'?warHint(t):t?.expired?'已过期，不计入总览':t?.enabled?'已启用，累加到总览':'未启用，勾选后才计入总览'
  const bar=t?`${base||!edit?`<h1 class="heading">${esc(t.name)}</h1><span class="using">${base?'必选，始终计入总览':hint}</span>`:`<input class="heading" data-name value="${esc(t.name)}" maxlength="20" aria-label="模板名称"><button class="quiet" data-rule>${t.schedule?.kind==='war'?'战局条件':t.expires_at?'临时 · '+new Date(t.expires_at).toLocaleDateString()+' 到期':'长期 · 不限时'}</button><span class="using">${hint}</span>`}
    ${edit?`<div class="push"><select class="sortby ${showRear?'wide':''}" data-sorter aria-label="排序方式">${Object.entries(sorts).map(([k,l])=>`<option value="${k}" ${by===k?'selected':''}>按${l}</option>`).join('')}</select><button class="quiet" data-rear aria-pressed="${showRear}">${showRear?'隐藏':'显示'}后勤储备</button><span class="save" id="save" ${changed?'':'hidden'}><span id="changed">改了 ${changed} 种</span><button class="quiet" data-undo>撤销</button><button class="solid" data-save>保存</button></span>
    ${base?'':'<button class="quiet" data-remove>删除模板</button>'}</div>`:''}`:`<h1 class="heading">总览</h1><span class="using">由「${esc(names())}」组成，只读，点物品看构成</span>`
  const empty=!view.cat&&!items.some(i=>target(i).need)
  const c=t&&conflicts.get(t.id), dr=t&&view.drafts.get(t.id), when=at=>at?new Date(at).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):''
  const nameOf=k=>esc(byId.get(k)?.name||k)
  const clash=c&&dr?`<div class="clash" role="alert"><b>保存没有生效：「${esc(t.name)}」已被${c.by?' '+esc(c.by)+' ':'其他管理员'}${c.at?'于 '+when(c.at)+' ':''}修改（v${c.version}）。</b>
    <p>你的 ${dr.map.size} 种修改仍保留在下面，标为已改；其余物品已显示最新数据。你没改的数量和优先级已换成对方的最新值。${c.items.length?`以下 ${c.items.length} 种双方改了同一项且数值不同：${c.items.slice(0,12).map(nameOf).join('、')}${c.items.length>12?' 等':''}。点该行的「还原」可以看到对方的数值。`:'双方没有改同一项。'}${c.agreed?` 另有 ${c.agreed} 种已与最新数据一致，已从草稿去掉。`:''}</p>
    <p>核对后再保存，只写入你改过的项；你没修改的物品和字段保持对方的数值。</p>
    <div class="clash-acts"><button class="solid" data-accept>已核对，按我的修改保存</button><button class="quiet" data-undo>放弃我的修改</button></div></div>`
    :dr&&t.version!==dr.version?`<div class="clash calm" role="status"><b>你编辑期间，「${esc(t.name)}」已被${t.username?' '+esc(t.username)+' ':'其他管理员'}修改（v${t.version}）。</b><p>保存时会先提示核对，不会直接覆盖。</p></div>`:''
  return frame([['tpl','模板，可多选',t?t.name:'总览',left]],bar,clash+(empty?none(!edit?'还没有设定需求':t?'这套模板还没有物品，先选一个分类再添加':'还没有设定需求，先选「基础」，再选一个分类添加'):edit&&t?`<div class="sheet ${showRear?'':'slim'}">${(view.cat?[view.cat]:cats).map(sheet).join('')}</div>`:board(part)),catBar())
}

/* 制造：按产地分栏，优先级在前，缺口已扣除在产订单。 */
function makeView(){
  if(!items.some(i=>i.need))return forged(`<div class="tasks">${unset('需求')}</div>`)
  const make=items.filter(i=>i.make).sort((a,b)=>byPrio(a,b)||a.total/a.need-b.total/b.need)
  const note=i=>{const b=byId.get(i.base);return b?`底车 ${b.name}，有 ${b.total}`:i.nick}
  const row=i=>opened(i,'',`<button class="job ${i.base?'mod':''}" data-item="${esc(i.id)}" ${expanded(i)}>${thing(i,note(i))}${rank(i.prio)||'<em></em>'}${i.base?'':meter(i.total,i.need)}<strong>${num(i.make)}</strong></button>`)
  const lane=(source,hint)=>{
    const list=make.filter(i=>i.source===source)
    return !list.length?'':`<section class="lane"><header><h2>${source}</h2><span>${hint}</span></header>${cats.map(c=>{
      const l=list.filter(i=>i.cat===c)
      return l.length?block(c,`<small>缺 ${num(sum(l,i=>i.make))}</small>`,l.map(row).join('')):''}).join('')}</section>`
  }
  const big=lane('大工厂','每单 9 箱，大件 5 箱'), rest=lane('精炼厂','材料')+lane('普通工厂','大工厂做不了的')+lane('改装','玩家设施，需要先有底车')+lane('其他来源','设施生产或其他获取方式')
  return forged(`<div class="strip">${facts([[make.length,'种要造','low'],[sum(make.filter(i=>!bulky.has(i.cat)),i=>i.make),'箱物资'],[sum(make.filter(i=>bulky.has(i.cat)),i=>i.make),'件大件']])}
    <span class="push using">需求按「${esc(names())}」计算</span></div>${make.length?`<div class="lanes ${big&&rest?'':'one'}">${big}${rest&&`<div>${rest}</div>`}</div>`:none('需求都已满足，没有要造的')}`)
}

/** 各地点的平板怎样分到每列火车，内容是箱子的原始序号。默认按顺序排，拖动后用自己排的；物资或节数变了就恢复默认。 */
function lineup(routes){
  const sig=JSON.stringify([view.cars,routes.map(r=>[r.id,r.boxes.map(b=>b.big?b.big.id:b.load.map(l=>[l.i.id,l.n]))])])
  if(view.plan?.sig!==sig)view.plan={sig,moved:false,routes:Object.fromEntries(routes.map(r=>{
    const all=r.boxes.map((_,k)=>k), out=[]
    while(all.length)out.push(all.splice(0,view.cars))
    return [r.id,out]
  }))}
  return view.plan.routes
}
/** 把一节平板移到第 t 列的第 at 位。别的列已经挂满时，和目标位置的那一节对调。 */
function moveCar(rid,box,t,at){
  const list=view.plan.routes[rid], from=list.findIndex(l=>l.includes(box)), k=list[from].indexOf(box)
  if(t===list.length)list.push([])
  const to=list[t]
  if(from!==t&&to.length>=view.cars){
    const spot=Math.min(at,to.length-1);
    [list[from][k],to[spot]]=[to[spot],box]
  }else{
    list[from].splice(k,1)
    to.splice(from===t&&at>k?at-1:at,0,box)
  }
  view.plan.routes[rid]=list.filter(l=>l.length)
  view.plan.moved=true
}
/* 运输：先一句话说清要运多少，再按车次列出（一级在最前，只跑一趟就看第一列），每列先写到哪个地点装什么，
 * 在同一地点装的集装箱归成一组。一个集装箱只在一个地点装满，所以只装同一级、同一地点的货。最后是中转和后勤也不够、要先造的物资。 */
function shipView(){
  if(!items.some(i=>i.frontNeed))return `<div class="tasks">${unset('前线需求')}</div>`
  const {routes,loose}=loading(view.split), boxes=sum(routes,r=>r.boxes.length), bigs=sum(routes,r=>r.boxes.filter(b=>b.big).length), lack=items.filter(i=>i.frontGap>i.ship).sort(byPrio)
  const plan=lineup(routes)
  const car=(r,box,n)=>{
    const b=r.boxes[box], id=`${r.id}-${box}`, done=view.loaded.has(id), big=b.big
    const fill=big?[[100,big]]:b.load.map(l=>[l.n/CAPACITY*100,l.i]), rows=big?[[big,perCrate(big.id)+' 件',b.at]]:b.load.map(l=>[l.i,l.n,l.at])
    const tip=rows.map(([i,k,from])=>`${i.name} ${k}（${from.map(([p,m])=>p+' '+m).join('、')}）`).join('\n')
    return `<div class="car from-${b.from} ${done?'done':''}" role="button" tabindex="0" draggable="true" data-car="${id}" aria-pressed="${done}" title="${esc(tip)}\n点击标记已${T()[5]}，拖动可换位置"><span class="car-head"><b>${n} 号${slotName()}</b>${rank(b.level)}<span>${done?'已'+T()[5]:big?'打包 1 箱':`${b.used} / ${CAPACITY}`}</span></span>
      <span class="fill">${fill.map(([w,i])=>`<i data-w="${w}" data-color="${category(i.cat).color}"></i>`).join('')}</span>
      ${rows.map(([i,amount])=>`<span class="load">${icon(i)}<span>${esc(i.name)}</span><b>${amount}</b></span>`).join('')}</div>`
  }
  const cargo=list=>{const big=list.filter(b=>b.big).length, n=list.length-big;return [n&&`${n} 个集装箱，${num(sum(list,b=>b.used))} 箱`,big&&`${big} 箱大件`].filter(Boolean).join('，')}
  const full=short=>{const w=warehouses.find(w=>w.short===short);return w?`${w.region} · ${w.town} ${w.structure}`:short}
  /** 相邻、在同一地点装的集装箱归成一组，组标题写大区和地点；不改顺序，拖动仍按整列的位置算。 */
  const stops=(r,part)=>part.reduce((out,k)=>{const b=r.boxes[k], last=out.at(-1);last&&last[0].from===b.from&&last[0].place===b.place?last[1].push(k):out.push([b,[k]]);return out},[])
  let total=0
  const runs=routes.map(r=>{
    let n=0
    return plan[r.id].map((part,t)=>{
      const list=part.map(k=>r.boxes[k])
      return `<section class="train" data-run="${r.id}:${t}"><header><h2>第 ${++total} ${T()[3]}</h2><span>${r.zones.map(z=>tierName[z]).join('、')} → 前线</span><span class="end">${part.length} ${T()[4].slice(0,1)}：${cargo(list)}</span></header>
        <div class="stops">${stops(r,part).map(([b,ks])=>`<div class="stop from-${b.from}" data-n="${ks.length}"><h3 title="${esc(full(b.place))}，点地名看地图">${tierName[b.from]}<b>${term(b.place,warehouses.find(w=>w.short===b.place&&w.zone===b.from))}</b></h3><div class="cars">${ks.map(box=>car(r,box,++n)).join('')}</div></div>`).join('')}</div></section>${!t&&plan[r.id].length>1?`<p class="cutoff">只跑一趟到此</p>`:''}`
    }).join('')+`<section class="train new-run" data-run="${r.id}:${plan[r.id].length}"><p>拖到这里，另开一${T()[3]}</p></section>`
  }).join('')
  const left=`${Object.entries(trains).map(([k,[l,n]])=>`<button class="pick ${view.train===k?'on':''}" data-train="${k}"><span>${l}</span><small>最多 ${n} ${trains[k][4]}</small></button>`).join('')}
    ${[[false,'中转后勤合并','一起出发'],[true,'中转后勤分开','各算一条线']].map(([v,l,n])=>`<button class="pick ${view.split===v?'on':''}" data-split="${v}"><span>${l}</span><small>${n}</small></button>`).join('')}
    <label class="cars-input">每${T()[3]}${view.train==='ship'?'装':'挂'} <input type="number" min="1" max="${T()[1]}" value="${view.cars}" data-cars> ${T()[4]}</label>${view.plan.moved?'<button class="pick" data-auto><span>恢复自动排列</span></button>':''}`
  const big=loose.length?`<section class="train"><header><h2>未打包的大件</h2><span>没算进${T()[0]}，要单独运</span></header><div class="loose">${loose.map(({i,n,zone,at:list})=>`<button data-item="${esc(i.id)}" title="${list.map(([p,k])=>p+' '+k).join('、')}">${thing(i,tierName[zone]+' '+list.map(([p])=>p).join('、'))}<b>${num(n)} 件</b></button>`).join('')}</div></section>`:''
  const short=lack.length?`<section class="train"><header><h2>要先造</h2><span>后方也不够</span><button class="quiet end" data-go="make">去制造页</button></header><div class="wares lack">${lack.map(i=>`<button class="ware" data-item="${esc(i.id)}" title="${esc(i.name)} 差 ${num(i.frontGap-i.ship)}">${icon(i)}<b>-${num(i.frontGap-i.ship)}</b></button>`).join('')}</div></section>`:''
  return frame([['train','运输工具',`${T()[0]}，${view.train==='ship'?'装':'挂'} ${view.cars} ${T()[4].slice(0,1)}`,left]],facts([[total,T()[3]+T()[0].replace('大',''),'ship'],[boxes-bigs,'个集装箱'],[bigs,'箱大件'],[lack.length,'种要先造','low'],[view.loaded.size,T()[4].slice(0,1)+'已'+T()[5],'ok']]),((runs+big)||none('前线不缺货'))+short)
}

/** 点开的物品在它那一行下面展开详情，像需求页一样；同一物品在打包分类里另算一处。 */
const shown=(i,spot='')=>view.item===i.id&&view.spot===spot
const expanded=(i,spot='')=>`aria-expanded="${shown(i,spot)}"`
const opened=(i,spot,row)=>shown(i,spot)?`<div class="opened">${row}${detail(i)}</div>`:row
const tools=i=>`<span class="peek-tools"><button class="quiet" data-trend="${esc(i.raw)}">趋势</button><button class="quiet" data-close>收起</button></span>`
const head=(i,figure,note,tone)=>`<div class="peek-top"><p class="figure t-${tone}"><strong>${figure}</strong><span>${note}</span></p>${tools(i)}</div>`
/** 制造页看缺口、去哪造、要备什么料；库存和需求页看放在哪些仓库、单仓占用。 */
const detail=i=>`<div class="peek ${state.page==='make'?'peek-make':'peek-stock'}" role="region" aria-label="${esc(i.name)} 详情">${state.page==='make'?makePeek(i):stockPeek(i)}</div>`
const zoneTone={front:'low',transit:'wip',rear:'ship',other:'faint'}
function stockPeek(i){
  const list=warehouses.filter(w=>i.qty[w.id]).sort((a,b)=>Object.keys(zones).indexOf(a.zone)-Object.keys(zones).indexOf(b.zone)||i.qty[b.id]-i.qty[a.id])
  const all=i.total+i.other, over=list.filter(w=>i.qty[w.id]>capOf(i.raw,w.access)).length
  const bar=all?`<div class="spread-bar">${Object.keys(zones).filter(z=>i[z]).map(z=>`<i class="z-${zoneTone[z]}" data-w="${i[z]/all*100}" title="${zones[z]} ${num(i[z])}"></i>`).join('')}</div>
    <p class="legend">${Object.entries(zones).map(([z,l])=>`<span class="${i[z]?'':'none-here'}"><i class="z-${zoneTone[z]}"></i>${l.replace('仓库','')} <b>${num(i[z])}</b>${z==='other'?'<small>不计入</small>':''}</span>`).join('')}</p>`:''
  const row=w=>{
    const cap=capOf(i.raw,w.access), qty=i.qty[w.id], [ago,tone]=age(w.observed_at&&new Date(w.observed_at))
    return `<button class="hold ${qty>cap?'over':''}" data-detail="${esc(w.id)}" data-focus="${esc(i.raw)}" title="打开仓库详情"><i class="z-${zoneTone[w.zone]}"></i><span>${esc(w.name)}<small>${esc(w.place)}${skipped.has(w.id)?' · 未计入汇总':''}${i.crates[w.id]?' · '+makeupOf(i.crates[w.id],i.units[w.id]):''}</small></span><small class="${tone}">${ago}</small>${usage(i,w)}<b>${num(qty)}<small>/ ${num(cap)}</small></b></button>`
  }
  const note=[i.need?`需求 ${num(i.need)}，${i.net<0?`还缺 ${num(-i.net)}`:`多出 ${num(i.net)}`}`:'未设需求',i.packs&&`${makeupOf(i.packs,i.singles)}，每箱 ${perCrate(i.id)} 件`,i.loose&&`另有散装 ${num(i.loose)} 件`].filter(Boolean).join('；')
  return `${head(i,num(i.total),`${note}${i.nick?`<br>常用叫法：${esc(i.nick)}`:''}`,i.need?i.state:'none')}${bar}
    ${list.length?`<div class="holds"><p class="holds-head"><span>${list.length} 个仓库有货</span><span>${over?`<b class="low">${over} 个超出单仓上限</b>`:'单仓占用'}</span></p>${list.map(row).join('')}</div>`:'<p class="nil">所有仓库都没有库存</p>'}`
}
const unitOf=i=>bulky.has(i.cat)?'件':'箱'
function makePeek(i){
  const kind=i.source, parts=split(kind,i,i.make), done=doneOf(i), base=byId.get(i.base)
  const plan={大工厂:`分 ${parts.length} 单下，每单最多 ${bulky.has(i.cat)?'5':'9'} 箱，第 2 箱起逐箱减免材料`,普通工厂:`分 ${parts.length} 份，每份 ${parts[0]||0} 箱，工厂每单最多 4 箱`,
    精炼厂:rawOf(i,i.make)?`要 ${rawOf(i,i.make)[0]} ${num(rawOf(i,i.make)[1])}，每箱 ${num(rawOf(i,1)[1])}`:'在精炼厂加工',
    改装:base?`底车「${esc(base.name)}」现有 ${num(base.total)}${base.total<i.make?`，<b class="low">还差 ${num(i.make-base.total)} 辆</b>`:'，够改'}`:'需要先有底车',
    其他来源:esc(acquisitionFor(i.id)||'设施生产或其他获取方式')}[kind]
  const mats=materialsFor(kind,i)
  const mat=m=>`<li>${icon(m.i)}<span>${esc(m.i.name)}<small>${num(m.exact)} 个 · <span class="${m.i.total<m.n?'low':''}">库存 ${num(m.i.total)} 箱${m.i.total<m.n?`，缺 ${num(m.n-m.i.total)}`:''}</span></small></span><b>${num(m.n)} 箱</b></li>`
  const routes=productionFor(i.id)
  const steps=[i.ship&&shipText(i),i.frontGap>i.ship&&`前线还缺 ${num(i.frontGap-i.ship)}，中转和后勤都没有`].filter(Boolean)
  return `${head(i,`${num(i.make)}<small>${unitOf(i)}</small>`,`要造。现有 ${num(i.total)} / 需求 ${num(i.need)}${done?`，已完成 ${num(done)} 等库存更新`:''}`,'make')}
    <p class="gauge">${meter(i.total,i.need)}<span>${i.need?Math.floor(Math.min(1,i.total/i.need)*100):0}%</span></p>
    <section class="go"><h3>去哪造</h3><p><b>${kind}</b>${plan}</p>${steps.map(t=>`<p class="also">${t}</p>`).join('')}</section>
    ${mats.length?`<section class="go"><h3>备料<small>做完全部缺口</small></h3><ul class="mats">${mats.map(mat).join('')}</ul></section>`:''}
    ${routes.length?`<section class="go"><h3>配方</h3>${routes.map(r=>`<p class="route"><b>${esc(r.site)}</b><span>${esc(r.inputs)} → ${esc(r.output)}</span>${r.meta?`<small>${esc(r.meta)}</small>`:''}</p>`).join('')}<small class="credit">资料来源 · <a href="https://foxhole.wiki.gg/wiki/Production" target="_blank" rel="noopener">Foxhole Wiki</a> · CC BY-NC-SA 4.0</small></section>`:''}`
}
// 库存、制造、需求页就地展开；任务和运输页跳到库存页对应分类再展开。
const inline=['stock','make','needs']
let jump=null
function openItem(i,spot=''){
  if(!i)return
  if(!inline.includes(state.page)){jump={id:i.id,cat:i.cat};return go('stock')}
  const same=shown(i,spot)
  Object.assign(view,{item:same?'':i.id,spot:same?'':spot})
  render()
  rowOf(i.id,spot)?.focus({preventScroll:true})
  if(!same)reveal()
}
const rowOf=(id,spot)=>page.querySelector(`[data-item="${CSS.escape(id)}"]${spot?'[data-spot=pack]':':not([data-spot])'}`)
/** 展开后让整块详情尽量出现在屏幕里，不超过原来那一行的位置。 */
function reveal(){
  const box=page.querySelector('.peek'), row=box?.previousElementSibling||box
  if(!box)return
  const r=box.getBoundingClientRect(), top=row.getBoundingClientRect().top, room=innerHeight-r.bottom
  if(room<0)scrollBy({top:Math.min(-room+16,top-72),behavior:'smooth'})
}

const pages={tasks:['任务',tasksView],stock:['库存',stockView],needs:['需求',needsView],make:['制造',makeView],ship:['运输',shipView]}
function paint(){
  page.querySelectorAll('[data-item]').forEach(e=>e.classList.toggle('sel',e.dataset.item===view.item&&(e.dataset.spot||'')===view.spot&&inline.includes(state.page)))
  document.querySelectorAll('[data-w]').forEach(e=>{e.style.width=e.dataset.w+'%'})
  // 运输页按地点分组：每组按集装箱数分宽度，组小时几组并排。
  document.querySelectorAll('.stop[data-n]').forEach(e=>{e.style.flex=`${e.dataset.n} 1 ${e.dataset.n*248-12}px`})
  document.querySelectorAll('[data-hue]').forEach(e=>e.style.setProperty('--h',e.dataset.hue))
  document.querySelectorAll('[data-color]').forEach(e=>e.style.setProperty('--c',e.dataset.color))
}
// 窗口宽度变了、卡片该分的列数不同时才重画。
addEventListener('resize',()=>{const cards=page.querySelector('.forge-cards');if(cards&&+cards.dataset.cols!==forgeCols())render()})
function render(){
  if(!pages[state.page]||!ready)return
  const at=scrollY, side=$('.cats')?.scrollLeft||0, pane=$('.forge')?.scrollTop||0
  page.innerHTML=pages[state.page][1]()
  paint()
  if($('.cats'))$('.cats').scrollLeft=side
  if($('.forge'))$('.forge').scrollTop=pane
  scrollTo(0,at)
}
const writing=()=>view.writing||document.activeElement?.closest?.('#page input:not([type=checkbox]),#page select,#page textarea')
/** 打开一个看板页。有缓存时先显示，再读取最新数据。 */
export async function openBoard(show){
  // 每次进入需求页都先打开只读的「总览」，未保存的模板草稿仍保留在各自模板上。
  if(view.key!==state.page)Object.assign(view,{key:state.page,panel:'',state:'',cat:'',open:'',item:'',spot:'',writing:''},state.page==='needs'?{layer:'all'}:{})
  if(jump&&state.page==='stock'){Object.assign(view,{cat:jump.cat,place:'',item:jump.id,spot:''});jump=null}
  const cached=ready
  if(cached)render()
  const changed=await load()
  ready=true
  view.layer||='all'
  if(!cached&&!show(''))return
  if(!cached||changed)view.loaded.clear()
  if(!cached||!writing())render()
  if(view.item&&!cached)reveal()
  if(state.page==='tasks'&&!dialog.open&&!localStorage.getItem('tour-seen'))tour()
}
/** 心跳后的静默刷新。正在输入时不重绘；任务页每次都重绘以更新剩余分钟。 */
export async function refreshBoard(){
  if(movingLayer)return
  if(ready&&miniOpen()&&(!pages[state.page]||dialog.open||writing())){await load();return drawMini()}
  if(!ready||!pages[state.page]||dialog.open||writing())return
  const changed=await load()
  if(changed)view.loaded.clear()
  drawMini()
  if(!dragged&&(changed||['tasks','stock'].includes(state.page))&&!dialog.open&&!writing())render()
}
export function resetBoard(navigate){
  go=navigate
  ready=false
  view=fresh()
  clearData()
  closeMini()
  closeItem()
}
/** 换页时收起；在当前页点「收起」或按 Esc 时重绘。 */
export function closeItem(redraw=false){
  const had=view.item
  view.item=view.spot=''
  if(redraw&&had)render()
}
export const isBoard=name=>Object.hasOwn(pages,name)

function change(i,key,value){
  const t=tpl(), saved=t.values.get(i.id)||zero, next={...target(i)}
  if(key==='prio')next.prio=value
  else{
    // 前线和后勤各自独立，总需求是两者之和，改一边不动另一边。
    const part={front:next.front,rear:next.need-next.front}, other=key==='front'?part.rear:part.front
    part[key]=Math.min(1e6-other,Math.max(0,Math.floor(value)||0))
    next.front=part.front;next.need=part.front+part.rear
  }
  // base 记下开始修改每种物品时看到的数值，版本冲突时据此判断对方是否也改了同一种物品。
  if(!view.drafts.has(t.id))view.drafts.set(t.id,{version:t.version,map:new Map(),base:new Map()})
  const {map,base}=view.drafts.get(t.id)
  if(!base.has(i.id))base.set(i.id,saved)
  if(Object.keys(saved).every(k=>saved[k]===next[k]))map.delete(i.id)
  else map.set(i.id,next)
  if(!map.size)view.drafts.delete(t.id)
  return next
}
/** 写入服务器后重新读取。失败时提示原因，草稿保留；写入成功但刷新失败时单独说明，不当作保存失败。 */
let busy=false
/** 等上一次写入结束。commit 会拒绝重叠的操作，已经确认过的不能丢。 */
const settled=async()=>{while(busy)await new Promise(r=>setTimeout(r,50))}
/** 版本冲突：模板 id → {version, by, at, items 对方也改过的物品, same 已与草稿一致的物品数}。确认前不能保存。 */
const conflicts=new Map()
const lockSave=on=>page.querySelectorAll('[data-save],[data-accept]').forEach(b=>b.disabled=on)
const same=(a,b)=>['need','front','prio'].every(k=>(a?.[k]||0)===(b?.[k]||0))
async function commit(write,done){
  if(busy){notify('上一项保存还没完成，请稍候再操作。');render();return}
  busy=true
  lockSave(true)
  let wrote=false
  try{
    await write()
    wrote=true
    await load()
    if(done)notify(done)
  }catch(e){
    if(wrote){
      // 写入已经成功，只是重新读取失败：不保留已保存的草稿，提示稍后刷新。
      e.message=(done||'已保存。').replace(/。$/,'')+'，但读取最新数据失败：'+e.message+' 页面可能不是最新，稍后会自动刷新。'
      notify(e)
    }else{
      notify(e)
      const clash=e.status===409&&e.code==='version_conflict'
      // 重新读取最新数据；读取失败时草稿和版本都不动。
      const fresh=await load().then(()=>true,()=>false)
      if(fresh)for(const [id,d] of [...view.drafts]){
        const l=layers.find(x=>x.id===id)
        if(!l){
          view.drafts.delete(id);conflicts.delete(id)
          notify('有模板已被其他管理员删除，其中未保存的修改无法保存。')
          continue
        }
        if(l.version===d.version)continue
        // 按字段三方合并：自己没改的字段（前线、后勤、优先级）换成对方的最新值，自己改过的保留草稿；
        // 双方都改了同一字段且数值不同的物品逐一列出，由管理员核对。已与最新数据一致的物品从草稿里去掉。
        const items=[]
        let agreed=0
        for(const [k,v] of [...d.map]){
          const now=l.values.get(k)||zero, was=d.base.get(k)||zero, part=x=>({front:x.front||0,rear:(x.need||0)-(x.front||0),prio:x.prio||0})
          const [m,b,n]=[v,was,now].map(part), out={}
          let both=false
          for(const f of ['front','rear','prio']){
            out[f]=m[f]!==b[f]?m[f]:n[f]
            if(m[f]!==b[f]&&n[f]!==b[f]&&m[f]!==n[f])both=true
          }
          const merged={need:out.front+out.rear,front:out.front,prio:out.prio}
          d.base.set(k,now)
          if(same(now,merged)){d.map.delete(k);agreed++;continue}
          d.map.set(k,merged)
          if(both)items.push(k)
        }
        if(!d.map.size){view.drafts.delete(id);conflicts.delete(id);continue}
        if(clash||conflicts.has(id))conflicts.set(id,{version:l.version,by:l.username,at:l.updated_at,items,agreed})
      }
    }
  }finally{busy=false}
  if(view.layer!=='all'&&!tpl())view.layer='all'
  render()
  drawMini()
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

function warHint(t){
  const {after_day:a,before_day:b}=t.schedule
  const range=[a!=null&&'大于 '+a+' 天',b!=null&&'小于 '+b+' 天'].filter(Boolean).join(' 且 ')
  return range+' · '+(t.war_day==null?'暂无战局数据':`第 ${t.war_day} 天`)+(t.enabled?'，已启用':'，未启用')
}
function editRule(t){
  const rule=t.schedule||{kind:'permanent'}
  // 临时模板用滑条选从现在起的天数，默认 3 天。没拖动滑条时不改原到期时间。
  const DAY=86400000, MAX=42, DEFAULT=3
  const left=t.expires_at&&!t.expired?Math.min(MAX,Math.max(1,Math.ceil((new Date(t.expires_at)-Date.now())/DAY))):DEFAULT
  const until=days=>new Date(Date.now()+days*DAY)
  const when=date=>date.toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})
  modal('模板类型 · '+t.name,`<form>
    <label>类型<select name="kind"><option value="temporary">临时需求</option><option value="permanent" ${rule.kind==='permanent'?'selected':''}>长期需求 · 不限时</option><option value="war" ${rule.kind==='war'?'selected':''}>按战争天数启用</option></select></label>
    <div data-expiry><label>持续时间 <b data-days></b><input class="slider" type="range" name="days" min="1" max="${MAX}" step="1" value="${left}" aria-describedby="expiry-at"></label>
    <p class="slider-scale"><span>1 天</span><span>${MAX} 天</span></p>
    <p id="expiry-at" data-at></p>
    <p>默认 3 天，从保存时起算。到期后保留模板，停止计入总览。</p></div>
    <p data-permanent>不设到期时间，手动勾选后持续计入总览。</p>
    <div data-range><p>开战当天为第 1 天，每 24 小时增加一天。至少填写一项，边界当天不启用。</p>
    <label>大于（天）<input type="number" min="0" max="100000" name="after" value="${rule.after_day??''}" placeholder="例如 2"></label>
    <label>小于（天）<input type="number" min="2" max="100001" name="before" value="${rule.before_day??''}" placeholder="例如 5"></label>
    <p>满足条件时自动勾选，无需手动启用。</p></div>${foot('保存类型')}</form>`,async({kind,after,before,days})=>{
    const schedule={kind}
    if(kind==='war'){
      if(!after&&!before)throw Error('请填写至少一个天数条件。')
      if(before&&+before<=+after+1)throw Error('两个条件之间至少要有一个完整的战争日。')
      if(after)schedule.after_day=+after
      if(before)schedule.before_day=+before
    }
    const fields={schedule}
    // 新设为临时、已过期或拖动过滑条时按天数重算；否则保留原到期时间。
    if(kind==='temporary'&&(moved||t.expired||!t.expires_at))fields.expires_at=until(+days).toISOString()
    await amend(t,fields)
    dialog.close()
    await load()
    render()
  })
  const select=dialog.querySelector('select')
  const expiry=dialog.querySelector('[name=days]')
  let moved=false
  const show=()=>{
    dialog.querySelector('[data-days]').textContent=expiry.value+' 天'
    const at=!moved&&t.expires_at&&!t.expired?new Date(t.expires_at):until(+expiry.value)
    dialog.querySelector('[data-at]').textContent=(!moved&&t.expires_at&&!t.expired?'当前到期：':'将于 ')+when(at)+(!moved&&t.expires_at&&!t.expired?'':' 到期')
  }
  expiry.oninput=()=>{moved=true;show()}
  show()
  select.onchange=()=>{
    const war=select.value==='war'
    dialog.querySelector('[data-permanent]').hidden=select.value!=='permanent'
    expiry.disabled=select.value!=='temporary'
    dialog.querySelector('[data-expiry]').hidden=expiry.disabled
    dialog.querySelector('[data-range]').hidden=!war
    dialog.querySelectorAll('[data-range] input').forEach(el=>el.disabled=!war)
  }
  select.onchange()
}

function click(e){
  const b=e.target.closest('button,.car'), d=b?.dataset
  if(!d||!pages[state.page])return
  if(d.item)return openItem(byId.get(d.item),d.spot||'')
  if('close' in d){const {item,spot}=view;closeItem(true);return rowOf(item,spot)?.focus({preventScroll:true})}
  if(d.trend)return showTrend(d.trend)
  if(d.step){
    const i=byId.get(d.id), v=target(i), now=d.key==='front'?v.front:v.need-v.front
    return adjust(i,d.key,+d.step?now+ +d.step:0,b.closest('.need'))
  }
  if(d.detail){state.focus=d.focus||'';return go('detail',d.detail)}
  if(d.go)return go(d.go)
  if('import' in d)return batchImport(go)
  if(d.panel){view.panel=view.panel===d.panel?'':d.panel;return render()}
  if('place' in d||'cat' in d||d.tpl||d.train)view.panel=''
  if('tour' in d)return tour()
  if('mini' in d)return openMini(claimName,()=>{if(state.page==='tasks'&&!dialog.open&&!writing())render()})
  if(d.mark){
    const [target,n]=d.mark.split('@'), key=target.split(':')[1], name=key&&Object.values(guideOf).find(g=>g[0]===key)[1]
    const o=target==='draft'?view.draft:key?guides[key]:orders.find(o=>o.id===+target), mark=o?.marks[+n]
    if(!mark)return
    const title=name||(view.writing&&target==='draft'&&view.writing!=='order'?'地图标记':o.text)
    return showMark(mark,mark.label?`${title} · ${mark.label}`:title).catch(e=>notify(e))
  }
  if('pin' in d){
    const marks=view.draft.marks, at=d.pin===''?-1:+d.pin, old=marks[at]
    return pickMark(old,hub().w?.region).then(mark=>{
      if(mark===undefined||view.draft?.marks!==marks)return
      if(at<0){if(mark)marks.push(mark)}
      else if(mark)marks[at]=mark
      else marks.splice(at,1)
      render()
    }).catch(e=>notify(e))
  }
  if('fold' in d){localStorage.setItem('guide-folded',folded()?'0':'1');return render()}
  if(d.spot){
    const w=warehouses.find(x=>x.id===d.spot)
    return openMap(w,d.focus,warehouses.filter(x=>x.location_id===w.location_id&&x.access!=='Private').map(x=>x.name)).catch(e=>notify(e))
  }
  if(d.claim)return press(d.claim)
  if(d.finish)return finish(d.finish)
  if(d.drop)return commit(()=>api('/tasks/'+d.drop,'DELETE'),'任务已撤下。')
  if('new' in d)return commit(async()=>{
    const t=await api('/inventory/demand','POST',{name:'新模板'})
    Object.assign(view,{layer:t.id,cat:'',open:''})
  },'已新建，先起个名字，再选分类加物品。').then(()=>$('[data-name]')?.select())
  if('rule' in d)return editRule(tpl())
  if('remove' in d)return removeLayer(tpl())
  if('accept' in d){
    // 管理员核对过冲突后，才把草稿转到最新版本上保存；对方改过、草稿没动的物品保持对方的数值。
    const t=tpl(), c=conflicts.get(t?.id), dr=t&&view.drafts.get(t.id)
    if(!c||!dr)return
    if(t.version!==c.version)return notify('模板又有新的修改，请重新核对。')
    dr.version=c.version;conflicts.delete(t.id)
  }
  if('save' in d||'accept' in d){
    const t=tpl(), dr=view.drafts.get(t?.id)
    if(!dr)return
    if(conflicts.has(t.id)){$('.clash')?.scrollIntoView({block:'center'});return notify('其他人已修改这个模板，请先核对上方提示。')}
    const {version,map}=dr
    return commit(async()=>{await saveLayer(t,{version,drafts:map});view.drafts.delete(t.id);conflicts.delete(t.id);view.order=null},'需求已保存。')
  }
  if('forgeJump' in d)return $('.forge-sum').scrollIntoView({behavior:'smooth'})
  if('forgeFold' in d){
    forge.fold=d.forgeFold;keepForge();render()
    // 手机上从很靠下的地方切换时，回到新内容的开头。
    const box=$('.forged')
    if(box?.getBoundingClientRect().top<0)box.scrollIntoView()
    return
  }
  if(d.forgePlace){forge.place=d.forgePlace;keepForge()}
  else if(d.forgePick){const i=forgeItem(d.forgePick);setPlan(i.id,e.shiftKey&&i.make?Math.max(inPlan(i.id)?.n||0,forgeGap(i)):(queues(i,inPlan(i.id)?.n||0)+1)*forgeStep(i))}
  else if(d.forgeStep)setPlan(d.id,(inPlan(d.id)?.n||0)+ +d.forgeStep)
  else if(d.forgeDel)setPlan(d.forgeDel,0)
  else if('forgeClear' in d){setPlanList([]);keepForge()}
  else if(d.forgeFill){for(const b of page.querySelectorAll(`[data-forge-card="${CSS.escape(d.forgeFill)}"] .forge-tile.short`)){const i=forgeItem(b.dataset.forgePick);setPlan(i.id,Math.max(inPlan(i.id)?.n||0,forgeGap(i)))}}
  else if(d.state){view.state=view.state===d.state?'':d.state;view.place=''}
  else if('gap' in d){view.gap=!!d.gap;view.state='';if(view.gap&&isPacked(view.cat))view.cat=''}
  else if('place' in d){view.place=d.place;view.state=''}
  else if('cat' in d){view.cat=d.cat;view.open='';if(isPacked(d.cat)){view.gap=false;view.state=''}}
  else if(d.open)view.open=view.open===d.open?'':d.open
  else if(d.tpl){view.layer=d.tpl;view.open=d.keep||''}
  else if('write' in d){view.writing=d.write;if(d.write)view.draft=d.write==='order'?{text:'',body:'',level:1,marks:[]}:{text:'',version:0,...guides[d.write],marks:[...guides[d.write]?.marks||[]]}}
  else if(d.redo){view.writing='order';const o=orders.find(o=>o.id===+d.redo);view.draft={...o,marks:[...o.marks]};scrollTo(0,0)}
  else if('overwrite' in d){view.draft.version=view.draft.latest.version;delete view.draft.latest}
  else if('renew' in d){delete view.draft.id;delete view.draft.version;delete view.draft.latest}
  else if(d.unpin)view.draft.marks.splice(+d.unpin,1)
  else if(d.level)view.draft.level=+d.level
  else if(d.revert){
    const {map}=view.drafts.get(view.layer)
    map.delete(d.revert)
    if(!map.size){view.drafts.delete(view.layer);conflicts.delete(view.layer)}
  }
  else if(d.sort){view.order=null;setSort(d.sort)}
  else if('rear' in d){
    showRear=!showRear
    localStorage.setItem('needs-rear',showRear?'1':'0')
  }
  else if('undo' in d){view.drafts.delete(view.layer);conflicts.delete(view.layer)}
  else if(d.train){view.train=d.train;view.cars=trains[d.train][2]}
  else if(d.split){view.split=d.split==='true';view.loaded.clear()}
  else if('auto' in d)view.plan=null
  else if(d.car)view.loaded.has(d.car)?view.loaded.delete(d.car):view.loaded.add(d.car)
  else return
  render()
  if(d.write||d.redo)$('.compose [name=text]').focus()
}
page.addEventListener('click',click)
const sortable=()=>layers.filter(x=>!x.base)
function moveLayer(id,index){
  const list=sortable(), from=list.findIndex(x=>x.id===id)
  if(from<0||index<0||index>=list.length||from===index)return
  list.splice(index,0,list.splice(from,1)[0])
  return commit(()=>api('/inventory/demand/order','PUT',list.map(({id,version})=>({id,version})))).then(()=>{
    for(const l of layers){
      const draft=view.drafts.get(l.id), old=list.find(x=>x.id===l.id)
      if(old&&draft?.version===old.version&&l.version===old.version+1)draft.version=l.version
    }
    page.querySelector(`[data-grip="${id}"]`)?.focus()
  })
}
let movingLayer=''
function clearLayerDrop(){
  page.querySelectorAll('.drop-top,.drop-bottom').forEach(el=>el.classList.remove('drop-top','drop-bottom'))
}
page.addEventListener('keydown',e=>{
  const id=e.target.dataset.grip
  if(!id||!['ArrowUp','ArrowDown'].includes(e.key))return
  e.preventDefault()
  moveLayer(id,sortable().findIndex(x=>x.id===id)+(e.key==='ArrowUp'?-1:1))
})
page.addEventListener('dragstart',e=>{
  movingLayer=e.target.dataset.grip||''
  if(!movingLayer)return
  e.dataTransfer.effectAllowed='move'
  e.dataTransfer.setData('text/plain',movingLayer)
})
function layerDrop(e){
  if(!movingLayer)return
  clearLayerDrop()
  const row=e.target.closest('[data-row-id]')
  if(!row?.querySelector('[data-grip]'))return
  e.preventDefault()
  const box=row.getBoundingClientRect(), after=e.clientY>box.top+box.height/2
  if(e.type==='dragover')return row.classList.add(after?'drop-bottom':'drop-top')
  const list=sortable().map(x=>x.id), at=list.indexOf(row.dataset.rowId)+Number(after)
  moveLayer(movingLayer,at-Number(list.indexOf(movingLayer)<at))
  movingLayer=''
}
page.addEventListener('dragover',layerDrop)
page.addEventListener('drop',layerDrop)
page.addEventListener('dragend',()=>{movingLayer='';clearLayerDrop()})

// 拖动平板：放在卡片左半边插到它前面，右半边插到后面，放在空白处接到这一列末尾。只能在同一个出发地之间移动。
let dragged=null
const spotAt=e=>{
  const run=e.target.closest?.('[data-run]')
  if(!dragged||run?.dataset.run.split(':')[0]!==dragged.rid)return null
  const cards=[...run.querySelectorAll('.car')], over=e.target.closest('.car'), k=cards.indexOf(over)
  const full=!cards.includes(dragged.el)&&cards.length>=view.cars
  if(full&&!over)return null
  const box=over?.getBoundingClientRect(), after=over&&e.clientX>box.left+box.width/2
  return {run,over,full,after,t:+run.dataset.run.split(':')[1],at:over?(full?k:k+after):cards.length}
}
const unmark=()=>page.querySelectorAll('.before,.after,.swap,.into').forEach(x=>x.classList.remove('before','after','swap','into'))
page.addEventListener('dragstart',e=>{
  const el=e.target.closest?.('.car')
  if(!el)return
  const [rid,box]=el.dataset.car.split(/-(?=\d+$)/)
  dragged={el,rid,box:+box}
  e.dataTransfer.effectAllowed='move'
  e.dataTransfer.setData('text/plain',el.querySelector('.car-head b').textContent)
  setTimeout(()=>{el.classList.add('lifted');page.classList.add('moving')})
})
page.addEventListener('dragover',e=>{
  const s=spotAt(e)
  unmark()
  if(!s)return
  e.preventDefault()
  if(s.over!==dragged.el)(s.over||s.run).classList.add(!s.over?'into':s.full?'swap':s.after?'after':'before')
})
page.addEventListener('drop',e=>{
  const s=spotAt(e)
  if(!s)return
  e.preventDefault()
  if(s.over!==dragged.el){moveCar(dragged.rid,dragged.box,s.t,s.at);render()}
})
page.addEventListener('dragend',()=>{dragged?.el.classList.remove('lifted');dragged=null;page.classList.remove('moving');unmark()})
page.addEventListener('keydown',e=>{
  if((e.key==='Enter'||e.key===' ')&&e.target.matches('.car')){e.preventDefault();e.target.click()}
})
page.addEventListener('contextmenu',e=>{
  const tile=e.target.closest('[data-forge-pick]')
  if(tile){e.preventDefault();const i=forgeItem(tile.dataset.forgePick);setPlan(i.id,(queues(i,inPlan(i.id)?.n||0)-1)*forgeStep(i));return render()}
  const key=e.target.closest('.claim')?.dataset.claim
  if(!key||refining(key)||!claimsOf(key).some(c=>c.mine&&!c.done))return
  e.preventDefault()
  finish(key)
})
/** 改一种物品，只更新这一行，连续点击时按钮不会跳动。 */
function adjust(i,key,value,row,source){
  const v=change(i,key,value), map=draft(tpl()), show=k=>row.querySelector(`[data-show=${k}]`)
  const parts={front:v.front,rear:v.need-v.front}
  row.querySelectorAll('input[data-key]').forEach(x=>{if(x!==source||+x.value!==parts[x.dataset.key])x.value=parts[x.dataset.key]})
  row.querySelector('select').className='p'+v.prio
  show('need').textContent=amount(v,'0')
  show('need').title=sumText(v)
  show('gap').innerHTML=lackText(i)
  row.querySelector('[data-revert]').hidden=!map.has(i.id)
  row.classList.toggle('edited',map.has(i.id))
  row.classList.toggle('unset',!v.need)
  $('#save').hidden=!map.size
  $('#changed').textContent=`改了 ${map.size} 种`
}
/** 指着左侧某个产品或其中一份时，备料卡改为只做它要用的量，移开后恢复。自己领取的不用预览；窄屏卡片不在旁边，不预览。 */
let stuffOf=null, kept=null
function showStuff(good){
  stuffOf=good
  if(kept){kept.el.innerHTML=kept.html;kept.el.style.minHeight='';kept=null}
  const el=good&&$('.supplies')
  if(!el||!matchMedia('(min-width:1181px)').matches)return
  kept={el,html:el.innerHTML}
  el.style.minHeight=el.offsetHeight+'px'
  const list=JSON.parse(good.dataset.need).map(([id,n,exact])=>({i:byId.get(id),n,exact}))
  el.innerHTML=`<h3>只做 ${esc(good.dataset.for)}<b>${num(sum(list,x=>x.n))} 箱</b></h3><ul>${list.map(({i,n,exact})=>`<li><div class="preview">${thing(i,'')}<b>${num(n)} 箱</b></div><p class="exact"><span class="${i.total<n?'warn':''}">现有 ${num(i.total)} 箱</span><span>${num(exact)}</span></p></li>`).join('')}</ul>`
}
/** 计算器图标的悬浮说明：比浏览器自带的提示出得快，名字单独一行放大。内容在显示时按当前计划现算。 */
const tip=Object.assign(document.createElement('div'),{className:'forge-tip',hidden:true})
document.body.append(tip)
let tipId=null, tipTimer=0
function tipHtml(id){
  const x=forgeItem(id)
  if(!x)return ''
  const n=inPlan(id)?.n, k=n&&queues(x,n), gap=facility()?x.make:forgeGap(x)
  const state=x.make?`<span class="low">缺 ${num(gap)}${facility()?'':' 箱'}</span>`:`现有 ${num(x.total)}`
  const plan=n?(facility()?`已排 ${n} 次`:`已排 ${k} 个队列（${n} 箱）`):''
  const route=facility()?esc(routeText(facilityRoutes(id)[0])):''
  const how=facility()?'点击加一次 · Shift+点击按缺口补齐 · 右键减一次':'点击排满一个队列 · Shift+点击补齐缺口 · 右键减一个队列'
  return `<b>${esc(x.name)}</b><p>${[state,plan].filter(Boolean).join(' · ')}</p>${route?`<p>${route}</p>`:''}${touched?'':`<small>${how}</small>`}`
}
function placeTip(el){
  tip.innerHTML=tipHtml(el.dataset.forgePick);tip.hidden=false
  const r=el.getBoundingClientRect(), w=tip.offsetWidth, h=tip.offsetHeight
  const below=r.bottom+6+h<=innerHeight
  tip.style.left=Math.max(6,Math.min(r.left,innerWidth-w-6))+'px'
  tip.style.top=(below?r.bottom+6:Math.max(6,r.top-6-h))+'px'
}
function hideTip(){clearTimeout(tipTimer);tipId=null;tip.hidden=true}
page.addEventListener('pointerover',e=>{
  if(e.pointerType==='touch')return
  const el=e.target.closest?.('[data-forge-pick]')
  if(!el){if(tipId)hideTip();return}
  if(el.dataset.forgePick===tipId&&!tip.hidden)return
  clearTimeout(tipTimer);tipId=el.dataset.forgePick
  // 已经在显示就立刻换；第一次停留稍等一下，免得划过时闪烁。
  if(!tip.hidden)placeTip(el);else tipTimer=setTimeout(()=>placeTip(el),90)
})
page.addEventListener('pointerleave',e=>{if(e.pointerType!=='touch')hideTip()})
addEventListener('scroll',hideTip,true)
// 点击或右键后图标会重画，提示跟着刷新数字。
const retip=()=>setTimeout(()=>{if(!tipId)return;const el=page.querySelector(`[data-forge-pick="${CSS.escape(tipId)}"]`);el&&el.matches(':hover')?placeTip(el):hideTip()})
page.addEventListener('click',retip)
page.addEventListener('contextmenu',retip)
// 触屏没有悬停：点图标后亮出名字和缺口，两秒后自己收起，免得一直盖着下面的图标。
let touched=false
page.addEventListener('pointerdown',e=>{touched=e.pointerType==='touch';if(touched)hideTip()})
page.addEventListener('click',e=>{
  const id=e.target.closest?.('[data-forge-pick]')?.dataset.forgePick
  if(touched&&id)setTimeout(()=>{
    const el=page.querySelector(`[data-forge-pick="${CSS.escape(id)}"]`)
    if(el){tipId=id;placeTip(el);tipTimer=setTimeout(hideTip,2000)}
  })
})
const point=e=>{
  const el=e.target.closest?.('[data-need]'), good=el&&!el.matches('.mine')?el:null
  if(good!==stuffOf)showStuff(good)
}
page.addEventListener('pointerover',point)
page.addEventListener('focusin',point)
page.addEventListener('pointerleave',()=>{if(stuffOf)showStuff(null)})
page.addEventListener('input',e=>{
  const t=e.target, d=t.dataset
  // 表单内容随时记下，换优先级或选地图后重绘不会丢。
  if(view.draft&&t.closest('.compose'))view.draft[t.name]=t.value
  if(d.forgeN){setPlan(d.forgeN,+t.value);return forgeRedraw(d.forgeN)}
  if(d.edit&&pages[state.page])adjust(byId.get(d.edit),d.key,+t.value,t.closest('.need'),t)
})
page.addEventListener('focusin',e=>{if(e.target.dataset.edit)e.target.select()})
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
  else if(d.rank)return adjust(byId.get(d.rank),'prio',+t.value,t.closest('.need'))
  else if('sorter' in d){view.order=null;sortBy=['kind',1];setSort(t.value)}
  else if('cars' in d)view.cars=Math.min(trains[view.train][1],Math.max(1,Math.floor(+t.value||1)))
  else if('name' in d){
    const name=t.value.trim(), l=tpl()
    if(!name||name===l.name){t.value=l.name;return}
    return commit(()=>amend(l,{name}))
  }
  else return
  render()
})
function sendOrder(){
  const {id,version,text,body,level,marks}=view.draft
  return id?api('/tasks/'+id,'PUT',{text,body,level,marks,version}):api('/tasks','POST',{text,body,level,marks})
}
// 发布或修改任务、填写说明：按钮在返回前保持禁用，防止重复发布。写入成功后才关闭编辑框；
// 版本冲突或已被撤下时保留草稿，显示对方的最新内容，由管理员决定是否覆盖。
let sending=false
page.addEventListener('submit',e=>{
  const d=e.target.dataset
  if(!('order' in d)&&!('guide' in d))return
  e.preventDefault()
  const text=new FormData(e.target).get('text').trim()
  if('order' in d&&!text)return
  if(sending)return
  if(view.draft?.latest)return notify('内容已被其他管理员修改，请先核对上方提示。')
  const button=e.target.querySelector('button.solid:not([type=button])'), key=d.guide, draftNow=view.draft
  sending=button.disabled=true
  const send='guide' in d?api('/guides/'+key,'PUT',{text,marks:draftNow.marks,version:draftNow.version}):sendOrder()
  send.then(async()=>{
    if(view.draft===draftNow){view.writing='';view.draft=null}
    try{await load()}catch(err){
      err.message=('guide' in d?'说明':'任务')+'已保存，但读取最新数据失败：'+err.message+' 稍后会自动刷新。'
      notify(err)
    }
    render()
  },async err=>{
    notify(err)
    const lost=err.status===404, clash=err.status===409&&err.code==='version_conflict'
    if((clash||lost)&&view.draft===draftNow){
      await load().catch(()=>{})
      const now='guide' in d?guides[key]:orders.find(o=>o.id===draftNow.id)
      if(lost&&!('guide' in d))draftNow.latest={gone:true}
      else if(clash)draftNow.latest={text:now?.text||'',body:now?.body||'',version:now?.version??0,by:now?.author||''}
      render()
    }
  }).finally(()=>{sending=false;if(button.isConnected)button.disabled=false})
})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!dialog.open&&view.item&&pages[state.page])closeItem(true)})
window.addEventListener('beforeunload',e=>{if(view.drafts.size){e.preventDefault();e.returnValue=true}})
