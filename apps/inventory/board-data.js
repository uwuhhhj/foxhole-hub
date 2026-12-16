// 看板数据：仓库、库存、优先级、需求、任务和领取读接口，物品分类与配方读 /game/。算法只在这里，页面在 board.js。
import {api, itemKey as nameKey} from './ui.js'
import {loadItems, loadJson, itemInfo, baseName, isCrate, customList} from './game.js'
import {nicks} from './nicks.js'

let sde={}, sdeCats={categories:{}}, craft=new Map(), recipeOf=new Map()

// 游戏数据的「可运输建筑」和「载具」太宽，这里拆出坐地武器、推行火炮、改装载具和飞机。
const special={Emplaced:{zh:'坐地武器',color:'#a9b665'},FieldGun:{zh:'推行火炮',color:'#c7a86a'},Modified:{zh:'改装载具',color:'#b7d060'},
  Aircraft:{zh:'飞机与部件',color:'#8fb3c9'},Structures:{zh:'集装箱与部件',color:'#5fbfa4'},Other:{zh:'未收录物品',color:'#8a948f'}}
export const category=c=>special[c]||sdeCats.categories[c]||special.Other

// 改装载具：没有工厂或大工厂配方、与某款底车同系的变体。底车按型号代码推断。
const bases=[[/^ArmoredCar/,'ArmoredCarC'],[/^HalfTrack/,'HalfTrackC'],[/^LightTank(Flame|Mobility|Offensive)C/,'LightTankC'],[/^MediumTank2TwinC/,'MediumTank2C'],
  [/^MediumTank(Large|Offensive)C/,'MediumTankC'],[/^Motorcycle/,'MotorcycleC'],[/^ScoutVehicle/,'ScoutVehicleMobilityC'],[/^Tankette/,'TanketteC'],
  [/^Truck(Mobility|Multi|Offensive)C/,'TruckC'],[/^AmbulanceFlameC/,'AmbulanceC'],[/^LandingCraftOffensiveC/,'LandingCraftC'],[/^MortarTankC/,'']]
const baseOf=id=>craft.has(id)?undefined:bases.find(([re])=>re.test(id))?.[1]
// 三栏安排：高度接近，物品位置固定，便于形成记忆。
export const columns=[['Resource','SmallArms','Uniforms'],['HeavyArms','HeavyAmmo','Emplaced','FieldGun'],['Utility','Medical','Vehicles','Modified','Structures','Aircraft','Other']]
export const cats=columns.flat()
/** 不能装进集装箱、按件计的大件。 */
export const bulky=new Set(['Emplaced','FieldGun','Vehicles','Modified','Structures','Aircraft'])
function catOf(id,i){
  const c=id.startsWith('Emplaced')?'Emplaced':/^(Large)?Field/.test(id)?'FieldGun':/^Aircraft|^Tulka/.test(id)?'Aircraft':baseOf(id)!==undefined?'Modified':i.category
  return cats.includes(c)?c:'Other'
}
const refined=new Set(['Cloth','Wood','Explosive','HeavyExplosive'])
const sourceOf=id=>baseOf(id)!==undefined?'改装':refined.has(id)?'精炼厂':craft.get(id)?.includes('mpf')?'大工厂':craft.has(id)?'普通工厂':'其他来源'
const localIcon={MortarAmmo:'Mortar_Shell',MortarAmmoFL:'Mortar_Shell_Flare',MortarAmmoSH:'Mortar_Shell_Shrapnel'}
const iconOf=(id,i)=>localIcon[id]?`/game/calcicons/items/${localIcon[id]}.png`:i.icon?'/game/'+i.icon:''

export const zones={front:'前线仓库',rear:'后勤仓库',other:'其他仓库'}
const zoneOf={前线:'front',后勤:'rear',中转:'rear'}
// 地点以 HEX 区域开头；同一 HEX 有两处同类设施时才补城镇名。ports 是口头叫法。
const ports={'Terminus 海港':'T港'}
export const prios=['普通','一级','二级','三级']
export const states={make:'缺货',ship:'待运前线'}
export const CAPACITY=60

export let warehouses=[], items=[], layers=[], orders=[], claims=[], notice=null
export let byId=new Map()
/** 取消勾选的仓库不计入汇总，只影响本人当前页面。 */
export const skipped=new Set()
let gameReady=null, signature=''

const games=()=>gameReady??=Promise.all([loadItems(),loadJson('categories.json'),loadJson('recipes.json')]).then(([table,categories,recipes])=>{
  sde=table
  sdeCats=categories
  recipeOf=new Map(recipes.items.map(r=>[r.item_id,r]))
  craft=new Map(recipes.items.map(r=>[r.item_id,r.craftLocation]))
}).catch(e=>{gameReady=null;throw e})

export function reset(){
  warehouses=[];items=[];layers=[];orders=[];claims=[];notice=null;byId=new Map();signature=''
  skipped.clear()
}

const keyOf=name=>itemInfo(name).id||baseName(name)
// 普通物品按箱计。大件按件计：未装箱的件数加上箱数乘每箱件数（游戏数据里缺省每箱 3 件）。
const perCrate=id=>recipeOf.get(id)?.numberProduced||3
const add=(map,key,n)=>map.set(key,(map.get(key)||0)+n)

/** 读取全部数据，返回内容是否有变化。 */
export async function load(){
  const [list,stock,levels,demand,posted,note,held]=await Promise.all([api('/inventory/warehouses'),api('/inventory/stock'),api('/inventory/priorities'),
    api('/inventory/demand'),api('/tasks'),api('/notice'),api('/tasks/claims'),games()])
  setClaims(held)
  const next=JSON.stringify([list,stock,levels,demand,posted,note,customList()])
  if(next===signature)return false
  signature=next
  notice=note
  orders=posted
  const open=list.filter(w=>w.status==='active'||w.status==='paused'), hex=w=>`${w.region} ${w.structure}`
  warehouses=open.map(w=>{
    const twin=open.some(x=>x.location_id!==w.location_id&&hex(x)===hex(w)), place=hex(w)+(twin?` ${w.town}`:'')
    return {...w,zone:zoneOf[w.tier]||'other',place,short:ports[place]||place}
  })
  const crates=new Map(), loose=new Map(), extra={}, known=new Set()
  for(const r of stock){
    const id=keyOf(r.name)
    if(!sde[id])extra[id]={names:{display:id},category:/uniform/i.test(id)?'Uniforms':/boat|submarine|tank|truck|car\b|vehicle/i.test(id)?'Vehicles':'Other'}
    known.add(id)
    add(isCrate(r.name)?crates:loose,r.warehouse_id+'\n'+id,r.qty)
  }
  const priority=new Map(), keys=new Map()
  for(const p of levels){
    const id=keyOf(p.item)
    priority.set(id,Math.min(priority.get(id)||9,p.level))
    keys.set(id,[...(keys.get(id)||[]),p.item])
  }
  // 基础模板的优先级就是全站物资优先级，只保存在一处；叠加模板的优先级随模板保存。
  layers=demand.map(l=>{
    const values=new Map(l.items.map(({item,need,front,prio})=>[item,{need,front,prio:l.base?priority.get(item)||0:prio}]))
    if(l.base)for(const [id,prio] of priority)if(!values.has(id))values.set(id,{need:0,front:0,prio})
    for(const id of values.keys()){
      known.add(id)
      if(!sde[id])extra[id]??={names:{display:id},category:'Other'}
    }
    return {...l,values}
  })
  const base=layers.find(l=>l.base)?.values||new Map()
  const custom=new Map(customList().map(c=>[keyOf(c.original||c.item),c]))
  const total=i=>Object.values(i.qty).reduce((x,y)=>x+y,0)
  items=Object.entries({...sde,...extra}).filter(([id,i])=>i.faction!=='W'||known.has(id)).map(([id,i])=>{
    const cat=catOf(id,i), big=bulky.has(cat), mine=custom.get(id), name=mine?.name||i.names.display
    const get=(map,w)=>map.get(w.id+'\n'+id)||0
    return {id,cat,name,nick:mine?.name?'':nicks[id]||'',raw:i.names.display,keys:keys.get(id)||[],base:baseOf(id)||'',icon:mine?.icon||iconOf(id,i),
      combat:i.combat_vehicle?0:1,source:sourceOf(id),
      qty:Object.fromEntries(warehouses.map(w=>[w.id,big?get(crates,w)*perCrate(id)+get(loose,w):cat==='Other'?get(crates,w)+get(loose,w):get(crates,w)])),
      // 普通物品的散装不并入箱数，只在详情里列出。
      loose:big||cat==='Other'?0:warehouses.reduce((s,w)=>s+get(loose,w),0)}
  }).sort((a,b)=>cats.indexOf(a.cat)-cats.indexOf(b.cat)||!base.get(a.id)?.need-!base.get(b.id)?.need||a.combat-b.combat||total(b)-total(a)||a.name.localeCompare(b.name,'zh'))
    .map((i,index)=>({...i,index}))
  byId=new Map(items.map(i=>[i.id,i]))
  recalc()
  return true
}

export const applied=()=>layers.filter(l=>l.enabled)
/** 把几套需求累加：数量相加，优先级取最高的一级。 */
export const combine=list=>list.reduce((s,v)=>v?{need:s.need+v.need,front:s.front+v.front,prio:Math.min(s.prio||9,v.prio||9)%9}:s,{need:0,front:0,prio:0})

/** 由计入汇总的仓库和已启用的模板算出差额和状态；任何一项变化后重新调用。 */
export function recalc(){
  const on=applied()
  for(const i of items){
    const t=combine(on.map(x=>x.values.get(i.id)))
    i.need=t.need;i.frontNeed=t.front;i.prio=t.prio
    for(const z in zones)i[z]=warehouses.reduce((s,w)=>s+(!skipped.has(w.id)&&w.zone===z?i.qty[w.id]:0),0)
    i.total=i.front+i.rear+i.other
    i.net=i.total-i.need
    i.make=Math.max(0,-i.net)
    i.frontGap=Math.max(0,i.frontNeed-i.front)
    i.ship=Math.min(i.frontGap,i.rear)
    i.state=!i.need?'none':i.make?'make':'ok'
  }
}
// 调运与制造互不排斥：同一物品可能总量不足，同时前线也缺。
export const inState=(i,k)=>k==='ship'?i.ship>0:i.state===k
// 优先级一级最先，普通排在最后。
export const byPrio=(a,b)=>(a.prio||9)-(b.prio||9)
const counted=zone=>warehouses.filter(w=>!skipped.has(w.id)&&w.zone===zone)
export const placesIn=zone=>[...new Set(counted(zone).map(w=>w.short))].join('、')

/** 装箱：先按优先级再按分类，同一地点的仓库合并装车，从存量最多的地点取货，每个集装箱装满 60 箱再开下一个。 */
export function loading(){
  const rear=counted('rear'), loose=[]
  const origins=[...new Set(rear.map(w=>w.location_id))].map(id=>{const ws=rear.filter(w=>w.location_id===id);return {id,short:ws[0].short,ws,boxes:[]}})
  const at=(o,i)=>o.ws.reduce((s,w)=>s+i.qty[w.id],0)
  for(const i of items.filter(i=>i.ship).sort((a,b)=>byPrio(a,b)||a.index-b.index)){
    if(bulky.has(i.cat)){loose.push(i);continue}
    let left=i.ship
    for(const o of [...origins].sort((a,b)=>at(b,i)-at(a,i))){
      let rest=Math.min(left,at(o,i))
      left-=rest
      while(rest){
        if(!o.boxes.length||o.boxes.at(-1).used===CAPACITY)o.boxes.push({used:0,load:[]})
        const box=o.boxes.at(-1), n=Math.min(rest,CAPACITY-box.used)
        box.load.push({i,n});box.used+=n;rest-=n
      }
    }
  }
  return {routes:origins.filter(o=>o.boxes.length),loose}
}

/** 材料：配方字段 → 物品 id、每箱数量。 */
const mats={bmat:['Cloth',100],rmat:['Wood',20],emat:['Explosive',40],hemat:['HeavyExplosive',30]}
const crateCount=i=>bulky.has(i.cat)?Math.ceil(i.make/perCrate(i.id)):i.make
/** 大工厂第 1 到 5 单依次为原价的 90% 到 50%，之后都是 50%；每次排满一队再开下一队。 */
function workload(list,mpf){
  const need={}
  for(const i of list){
    const n=crateCount(i), max=bulky.has(i.cat)?5:9
    for(const [m,cost] of Object.entries(recipeOf.get(i.id)?.cost||{}))
      for(let k=0;k<n;k++)need[m]=(need[m]||0)+(mpf?Math.floor(cost*(10-Math.min(k%max+1,5))/10):cost)
  }
  return Object.entries(need).filter(([m])=>mats[m]&&byId.has(mats[m][0])).map(([m,v])=>({i:byId.get(mats[m][0]),n:Math.ceil(v/mats[m][1])}))
}

/** 把一种物品的量拆成一个人能接的小份：先按整集装箱 60 箱，余下按 10 箱。大工厂按一次能排满的队列（9 箱）拆，大件按件拆。 */
export function split(kind,i,n){
  const big=bulky.has(i.cat), sizes=kind==='大工厂'?[big?5*perCrate(i.id):9]:big?[kind==='ship'?5:1]:[CAPACITY,10], out=[]
  for(const size of sizes)while(n>=size){out.push(size);n-=size}
  return n?[...out,n]:out
}

/** 领取由服务器保存，同一份可以有多人，60 分钟后失效。剩余时间以服务器为准。 */
function setClaims(list){claims=list.map(c=>({...c,until:Date.now()+c.seconds*1e3}))}
export const claimsOf=key=>claims.filter(c=>c.key===key&&c.until>Date.now())
export const minutesLeft=c=>Math.max(1,Math.ceil((c.until-Date.now())/6e4))
export async function toggleClaim(key){
  setClaims(await api('/tasks/claims','POST',{key,claimed:!claimsOf(key).some(c=>c.mine)}))
}

/** 保存一套模板。version 是开始编辑时的版本，其他人先改过会返回冲突。 */
export async function saveLayer(layer,{version=layer.version,name=layer.name,enabled=layer.enabled,drafts=new Map()}={}){
  const values=new Map([...layer.values,...drafts])
  const list=[...values].filter(([,v])=>v.need||!layer.base&&v.prio).map(([item,{need,front,prio}])=>({item,need,front,prio:layer.base?0:prio}))
  const saved=await api('/inventory/demand/'+layer.id,'PUT',{name,enabled,version,items:list})
  if(layer.base)for(const [id,v] of drafts){
    if((layer.values.get(id)?.prio||0)===v.prio)continue
    const i=byId.get(id), keys=i.keys.length?i.keys:[nameKey(i.raw)]
    for(const k of keys)await api('/inventory/priorities/'+encodeURIComponent(k),'PUT',{level:v.prio})
  }
  return saved
}

/** 任务清单：同一优先级里，按 精炼、制造、改装、运输 的先后排。 */
export function tasks(){
  const size=id=>counted('rear').filter(w=>w.location_id===id).reduce((s,w)=>s+items.reduce((t,i)=>t+i.qty[w.id],0),0)
  const hub=[...counted('rear')].sort((a,b)=>size(b.location_id)-size(a.location_id))[0]?.short||'后勤仓库'
  const to=placesIn('front')||'前线', from=placesIn('rear')||'后勤'
  const kinds=[
    ['精炼厂',`到 ${hub} 精炼材料`,`采集原料送进精炼厂，成品装箱后存入 ${hub} 的后勤仓库。`],
    ['大工厂','到大工厂下单',`每类一队，每队最多 9 单，大件 5 单，越靠后的单越省料。做好后运回 ${hub}。`],
    ['普通工厂','用普通工厂生产',`大工厂做不了这些，每类一次最多排 4 单。做好后存入 ${hub}。`],
    ['改装','到改装设施升级载具','先备好底车，开进玩家设施里改装。'],
    ['其他来源','补充其他来源的物资','游戏数据里没有这些物品的配方，来源需要自行确认。']]
  // 制造本身消耗的材料，不含在库存缺口里，提示给最先出现的精炼任务。
  const used=new Map()
  for(const s of ['大工厂','普通工厂'])for(const {i,n} of workload(items.filter(i=>i.make&&i.source===s),s==='大工厂'))add(used,i,n)
  let told=false
  return [1,2,3].map(level=>{
    const here=i=>(i.prio===level)||(level===3&&!i.prio), list=[]
    const lack=items.filter(i=>i.make&&here(i)).sort((a,b)=>byPrio(a,b)||a.total/a.need-b.total/b.need)
    for(const [source,title,guide] of kinds){
      const l=lack.filter(i=>i.source===source)
      if(!l.length)continue
      const extra=source==='精炼厂'&&!told?[...used].map(([i,n])=>({i,n})):[]
      told||=extra.length>0
      list.push({kind:source,extra,title,guide,go:'make',list:l.map(i=>({i,n:i.make})),need:source.endsWith('工厂')?workload(l,source==='大工厂'):[]})
    }
    const move=items.filter(i=>i.ship&&here(i)).sort((a,b)=>byPrio(a,b)||a.index-b.index)
    const boxed=move.filter(i=>!bulky.has(i.cat)).reduce((s,i)=>s+i.ship,0)
    if(move.length)list.push({kind:'ship',title:`从 ${from} 运到 ${to}`,go:'ship',list:move.map(i=>({i,n:i.ship})),
      guide:boxed?`装箱 ${boxed.toLocaleString()} 箱，约 ${Math.ceil(boxed/CAPACITY)} 个集装箱。${boxed%CAPACITY?'没装满的集装箱可以并入后面的物资。':''}`:'大件不进集装箱，单独运送。'})
    return {level,orders:orders.filter(o=>o.level===level),list}
  })
}
