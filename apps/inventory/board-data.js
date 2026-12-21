// 看板数据：仓库、库存、优先级、需求、任务和领取读接口，物品分类与配方读 /game/。算法只在这里，页面在 board.js。
import {api, itemKey as nameKey} from './ui.js'
import {namesOf,loadItems, loadJson, itemInfo, baseName, isCrate, customList} from './game.js'
import {nicks} from './nicks.js'

let production={routes:{},stations:{},raw:{}}, sde={}, sdeCats={categories:{}}, craft=new Map(), recipeOf=new Map(), lines=new Map()

// 游戏数据的「可运输建筑」和「载具」太宽，这里拆出推推（推行火炮和坐地武器）、改装载具和飞机。
const special={FieldGun:{zh:'推推',color:'#c7a86a'},Modified:{zh:'改装载具',color:'#b7d060'},
  Packed:{zh:'打包载具',color:'#d08a4a'},PackedStructures:{zh:'打包建筑',color:'#4f8fa0'},
  Aircraft:{zh:'飞机与部件',color:'#8fb3c9'},Structures:{zh:'集装箱与部件',color:'#5fbfa4'},Other:{zh:'未收录物品',color:'#8a948f'}}
export const category=c=>special[c]||sdeCats.categories[c]||special.Other

// 改装载具：没有工厂或大工厂配方、与某款底车同系的变体。底车按型号代码推断。
const bases=[[/^ArmoredCar/,'ArmoredCarC'],[/^HalfTrack/,'HalfTrackC'],[/^LightTank(Flame|Mobility|Offensive)C/,'LightTankC'],[/^MediumTank2TwinC/,'MediumTank2C'],
  [/^MediumTank(Large|Offensive)C/,'MediumTankC'],[/^Motorcycle/,'MotorcycleC'],[/^ScoutVehicle/,'ScoutVehicleMobilityC'],[/^Tankette/,'TanketteC'],
  [/^Truck(Mobility|Multi|Offensive)C/,'TruckC'],[/^AmbulanceFlameC/,'AmbulanceC'],[/^LandingCraftOffensiveC/,'LandingCraftC'],[/^MortarTankC/,'']]
function baseOf(id){
  if(craft.has(id))return undefined
  const routes=production.routes[id]
  if(Array.isArray(routes))return routes.flatMap(r=>r.inputs).find(v=>v.base)?.item_id
  return bases.find(([re])=>re.test(id))?.[1]
}
// 三栏安排：高度接近，物品位置固定，便于形成记忆。
export const columns=[['Resource','SmallArms','Uniforms'],['HeavyArms','HeavyAmmo','FieldGun','Packed','PackedStructures'],['Utility','Medical','Vehicles','Modified','Structures','Aircraft','Other']]
export const cats=columns.flat()
// 横排分类栏的次序参照游戏内仓储区，图标取该类的代表物品。
export const tabs={SmallArms:'AssaultRifleC',HeavyArms:'Mortar',HeavyAmmo:'LightArtilleryAmmo',Utility:'WorkWrench',Medical:'FirstAidKit',Resource:'Cloth',Uniforms:'SoldierUniformC',
  Vehicles:'TruckC',Modified:'LightTankFlameC',FieldGun:'LargeFieldLightArtilleryC',Packed:'TruckC',Aircraft:'AircraftFighterC',Structures:'ShippingContainer',PackedStructures:'ShippingContainer',Other:''}
/** 打包状态的大件单独成类，只在库存页出现：同一物品，未打包的算件、打包的算箱。 */
export const packedOf=i=>!bulky.has(i.cat)?'':i.cat==='Structures'?'PackedStructures':'Packed'
export const isPacked=c=>c==='Packed'||c==='PackedStructures'
/** 不能装进集装箱、按件计的大件。 */
export const bulky=new Set(['FieldGun','Vehicles','Modified','Structures','Aircraft'])
function catOf(id,i){
  const c=/^(Large)?Field|^Emplaced/.test(id)?'FieldGun':/^Aircraft(?!Ammo)|^Tulka/.test(id)?'Aircraft':baseOf(id)!==undefined?'Modified':i.category
  return cats.includes(c)?c:'Other'
}
// 游戏数据没有更细的分类，这里按物品代号分出小类，顺序即显示顺序。没有列出的大类不细分。
const vehicleKinds=[['坦克',/Tank/],['装甲车',/^(ArmoredCar|HalfTrack)/],['侦察摩托',/^(ScoutVehicle|Motorcycle)/],['卡车',/Truck|^(Ambulance|Bus|Trailer)/],
  ['工程车辆',/^(Construction|Crane|Harvester)/],['船只',/boat|barge|freighter|landingcraft|trawler|submarine/i]]
const kinds={
  SmallArms:[['子弹',/^(AssaultRifle|MG|Pistol|Revolver|Rifle|SMG|Shotgun)Ammo$/],['枪械',/Rifle|MG|Pistol|Revolver|Shotgun/],['投掷物',/Grenade|GreenAsh|DepthCharge/]],
  HeavyArms:[['弹药',/Ammo|LaunchedGrenade/],['投掷物',/^HEGrenade|StickyBomb/],['武器',/^ATR|^ISG|^MG|FlameTorch|Launcher|Mortar/]],
  HeavyAmmo:[['坦克炮弹',/^(AT|ATLarge|BattleTank|LightTank)Ammo$/],['火炮炮弹',/Artillery|^MortarTank/],['火箭弹',/Rocket/],['防空航空',/^(LightAA|AA|Aircraft|Bomber|DiveBomber)Ammo$/],['水上弹药',/DepthCharge|Torpedo|^(Surface)?Water/]],
  Utility:[['爆破地雷',/^Explosive|SatchelCharge|Mine$/],['工具',/Shovel|Hammer|Wrench|WaterBucket|Binoculars|ListeningKit/],['穿戴装备',/Mask|Backpack|^Radio/],['近战武器',/Bayonet|^Sword/],['建造材料',/Materials$/],['架设物',/Tripod|TC?$/]],
  Resource:[['基础物资',/^(Cloth|Wood|Explosive|HeavyExplosive|MaintenanceSupplies|RareMetal|GroundMaterials|RelicMaterials)$/],['燃料液体',/Oil|^(Diesel|Petrol|Water)$/],['设施材料',/^(Facility|Pipe|Aluminum|Copper|Iron|FortConstructionPart|FortStructurePart)|建筑部件/]],
  FieldGun:[['推行火炮',/Field/],['坐地武器',/^Emplaced/]],
  Vehicles:vehicleKinds,Modified:vehicleKinds,Structures:[['集装箱',/Container|Platform/],['部件',/Part/]],Aircraft:[['飞机',/^(?!AircraftPart)/],['部件',/^AircraftPart/]]
}
/** 小类的 [名称, 次序]，不细分的大类返回空名称。 */
export function kindOf(i){
  const list=kinds[i.cat]
  if(!list)return ['',0]
  const k=list.findIndex(([,re])=>re.test(i.id))
  return k<0?['其他',list.length]:[list[k][0],k]
}
const refined=new Set(['Cloth','Wood','Explosive','HeavyExplosive'])
const sourceOf=id=>baseOf(id)!==undefined?'改装':refined.has(id)?'精炼厂':craft.get(id)?.includes('mpf')?'大工厂':craft.has(id)?'普通工厂':'其他来源'
const localIcon={MortarAmmo:'Mortar_Shell',MortarAmmoFL:'Mortar_Shell_Flare',MortarAmmoSH:'Mortar_Shell_Shrapnel'}
const iconOf=(id,i)=>localIcon[id]?`/game/calcicons/items/${localIcon[id]}.png`:i.icon?'/game/'+i.icon:''

export const zones={front:'前线仓库',transit:'中转仓库',rear:'后勤仓库',other:'其他仓库'}
/** 地点标签决定仓库归哪一类，原样保留中转和后勤以区分取货顺序；其他标签归「其他」。 */
export const zoneOf={前线:'front',中转:'transit',后勤:'rear'}
/** 计入总库存、生产缺口和发运的分类。「其他」只供明细查询。 */
export const stocked=new Set(['front','transit','rear'])
/** 前线缺货时的取货次序：先中转，再后勤。 */
export const supply=['transit','rear']
// 地点以 HEX 区域开头；同一 HEX 有两处同类设施时才补城镇名。ports 是已经叫惯的口头叫法。
const ports={'Terminus 海港':'T港'}
/** 口头短名：多个词的区域取各词首字母（Allod's Bight → AB，The Clahstra → TC），只有一个词的取前三个字母（Acrithia → Acr）；
 *  海港写「海港」，储备站和仓库写「陆仓」，如 AB海港、AB陆仓、Acr海港。 */
const initials=region=>{const words=region.trim().split(/\s+/);return words.length>1?words.map(w=>w[0]).join('').toUpperCase():words[0].slice(0,3)}
const kindName=s=>/海港|seaport/i.test(s)?'海港':/储备站|仓库|depot/i.test(s)?'陆仓':s
export const prios=['普通','一级','二级','三级']
export const states={make:'缺货',ship:'待运前线'}
export const CAPACITY=60, TRUCK=15
/** 一批箱子怎么运，返回可选的运法，合适的在前：卡车一趟 15 箱，集装箱 60 箱。 */
export function carry(n){
  const truck={id:'TruckC',name:'卡车',n:Math.ceil(n/TRUCK),of:TRUCK}, box={id:'ShippingContainer',name:'集装箱',n:Math.ceil(n/CAPACITY),of:CAPACITY}
  return n<=TRUCK?[truck]:n<=CAPACITY?[truck,box]:[box,truck]
}

export let warehouses=[], items=[], layers=[], orders=[], claims=[], guides={}
export let byId=new Map()
/** 取消勾选的仓库不计入汇总，只影响本人当前页面。 */
export const skipped=new Set()
let gameReady=null, signature=''

let regionOf=new Map()
/** 地区官方代号对应的显示名。 */
export const regionName=hex=>regionOf.get(hex)||hex.replace(/Hex$/,'')
const games=()=>gameReady??=Promise.all([loadItems(),loadJson('categories.json'),loadJson('recipes.json'),loadJson('production.json'),loadJson('maps/index.json').catch(()=>null)]).then(([table,categories,recipes,routes,maps])=>{
  production=routes
  regionOf=new Map(Object.entries(maps?.regions||{}).map(([name,r])=>[r.hex,name]))
  sde=table
  sdeCats=categories
  recipeOf=new Map(recipes.items.map(r=>[r.item_id,r]))
  lines=new Map(recipes.categories.map(c=>[c.tag,c]))
  craft=new Map(recipes.items.map(r=>[r.item_id,r.craftLocation]))
}).catch(e=>{gameReady=null;throw e})

// Facility routes have different units and never enter the MPF discount calculation.
export const acquisitionFor=id=>production.acquisition?.[id]?.note
function duration(seconds){
  return [Math.floor(seconds/3600)+' 小时',Math.floor(seconds%3600/60)+' 分',seconds%60+' 秒'].filter(x=>!x.startsWith('0 ')).join(' ')
}
export function productionFor(id){
  const routes=production.routes[id]
  const name=v=>sde[v.item_id]?.names.display||production.raw[v.item]||v.item
  const options=Array.isArray(routes)?routes.map(r=>{
    const site=[production.stations[r.site]||r.site,r.upgrade].filter(Boolean).join(' · ')
    const inputs=r.inputs.map(v=>name(v)+' × '+v.qty+(v.capacity?' 箱（每箱 '+v.capacity+' 件）':''))
    if(r.power)inputs.push(r.power+' MW')
    const output=r.qty+(r.crate?' 箱'+(r.capacity?'（每箱 '+r.capacity+' 件）':''):' 件')
    const meta=[r.preview?'测试服数据，待核实':'',r.seconds>0?duration(r.seconds):'',
      r.secondary?'副产 '+r.secondary.item+' × '+r.secondary.qty:''].filter(Boolean)
    return {site,inputs:inputs.join('、')||'采集',output,meta:meta.join(' · ')}
  }):[]
  const factory=recipeOf.get(id)
  if(factory&&!options.some(x=>x.site.startsWith('工厂'))){
    const inputs=Object.entries(factory.cost).map(([key,n])=>(sde[mats[key]?.[0]]?.names.display||key)+' × '+n)
    options.push({site:factory.craftLocation.includes('factory')?'工厂':'大工厂',inputs:inputs.join('、'),
      output:'1 箱（每箱 '+factory.numberProduced+' 件）',meta:'折扣前用量'})
  }
  return options
}

export function reset(){
  warehouses=[];items=[];layers=[];orders=[];claims=[];guides={};byId=new Map();signature='';taken=started
  skipped.clear()
}

const keyOf=name=>itemInfo(name).id||baseName(name)
// 普通物品按箱计。大件按件计：未装箱的件数加上箱数乘每箱件数（游戏数据里缺省每箱 3 件）。
export const perCrate=id=>recipeOf.get(id)?.numberProduced||3
const add=(map,key,n)=>map.set(key,(map.get(key)||0)+n)

/** 读取全部数据，返回内容是否有变化。 */
// 几次读取可能同时进行（后台刷新和保存后的刷新），返回顺序不定。只采用比已采用的更晚发出的那次，旧数据不覆盖新数据。
let started=0, taken=0
export async function load(){
  const seq=++started
  const [list,stock,levels,demand,posted,held,refit,source]=await Promise.all([api('/inventory/warehouses'),api('/inventory/stock'),api('/inventory/priorities'),
    api('/inventory/demand'),api('/tasks'),api('/tasks/claims'),api('/guides/frontline'),api('/guides/source'),games()])
  if(seq<taken)return false
  taken=seq
  setClaims(held)
  const next=JSON.stringify([list,stock,levels,demand,posted,refit,source,customList()])
  if(next===signature)return false
  signature=next
  guides={frontline:refit,source}
  orders=posted
  const open=list.filter(w=>w.status==='active'||w.status==='paused'), hex=w=>`${w.region} ${w.structure}`
  warehouses=open.map(w=>{
    const twin=open.some(x=>x.location_id!==w.location_id&&hex(x)===hex(w)), place=hex(w)+(twin?` ${w.town}`:'')
    return {...w,zone:zoneOf[w.tier]||'other',place,short:ports[place]||initials(w.region)+kindName(w.structure)+(twin?' '+w.town:'')}
  })
  // 不同区域缩写撞上时（如 Origin 和 Onyx 都是 O），这几处改回完整地名。
  const clash=new Map()
  for(const w of warehouses)if(!ports[w.place])clash.set(w.short,(clash.get(w.short)||new Set()).add(w.region))
  for(const w of warehouses)if(clash.get(w.short)?.size>1)w.short=w.place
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
    return {id,cat,name,nick:mine?.name?'':nicks[id]||'',raw:i.names.stock||i.names.display,keys:keys.get(id)||[],base:baseOf(id)||'',icon:mine?.icon||iconOf(id,i),
      combat:i.combat_vehicle?0:1,source:sourceOf(id),
      qty:Object.fromEntries(warehouses.map(w=>[w.id,big?get(crates,w)*perCrate(id)+get(loose,w):cat==='Other'?get(crates,w)+get(loose,w):get(crates,w)])),
      // 大件的两种状态分开保存；qty 是折算成件的合计，用来和需求比较。
      crates:big?Object.fromEntries(warehouses.map(w=>[w.id,get(crates,w)])):{},units:big?Object.fromEntries(warehouses.map(w=>[w.id,get(loose,w)])):{},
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

/** 某一范围内的数量：kind 为 qty、crates（打包箱数）或 units（未打包件数），place 为仓库、区域或空。
 *  空表示全部计入的仓库，不含「其他」；单选某个仓库时不论是否勾选都照实显示。 */
/** place：空为全部，仓库 id 为单仓，分区名为该分区，「@地点 id」为同一地点的全部仓库。 */
export const countIn=(i,kind,place='')=>warehouses.reduce((s,w)=>s+((place===w.id||!skipped.has(w.id)&&(place.startsWith('@')?w.location_id===place.slice(1):place?w.zone===place:stocked.has(w.zone)))&&i[kind][w.id]||0),0)
/** 大件怎么运：先中转后后勤，每处先整箱运打包的，再用未打包的补；还差不到一箱时多带一箱，并相应少带未打包的。
 *  每一项都不超过该处的现货，返回各处的箱数和件数，short 为仍未满足的件数。 */
export function haul(i){
  const per=perCrate(i.id), out={}
  let left=i.ship
  for(const z of supply){
    const crates=Math.min(countIn(i,'crates',z),Math.floor(left/per))
    left-=crates*per
    const units=Math.min(countIn(i,'units',z),left)
    left-=units
    out[z]={crates,units}
  }
  if(left>0){
    const z=supply.find(z=>countIn(i,'crates',z)>out[z].crates)
    if(z){
      out[z].crates++
      let extra=per-left
      left=0
      for(const y of [...supply].reverse()){const cut=Math.min(extra,out[y].units);out[y].units-=cut;extra-=cut}
    }
  }
  return {...out,short:left,crates:supply.reduce((s,z)=>s+out[z].crates,0),units:supply.reduce((s,z)=>s+out[z].units,0)}
}

/** 由计入汇总的仓库和已启用的模板算出差额和状态；任何一项变化后重新调用。
 *  群聊机器人的摘要在 services/api/hub/bot.py 里按同样规则计算，改这里时一并修改。 */
export function recalc(){
  const on=applied()
  for(const i of items){
    const t=combine(on.map(x=>x.values.get(i.id)))
    i.need=t.need;i.frontNeed=t.front;i.prio=t.prio
    for(const z in zones)i[z]=warehouses.reduce((s,w)=>s+(!skipped.has(w.id)&&w.zone===z?i.qty[w.id]:0),0)
    // 总库存 = 前线 + 中转 + 后勤；「其他」不抵扣生产缺口，也不参与发运。
    i.total=i.front+i.transit+i.rear
    i.packs=countIn(i,'crates');i.singles=countIn(i,'units')
    i.net=i.total-i.need
    i.make=Math.max(0,-i.net)
    i.frontGap=Math.max(0,i.frontNeed-i.front)
    // 前线缺口先由中转补，余量从后勤补；补不上的 frontGap - ship 留作缺货。
    i.ship=Math.min(i.frontGap,i.transit+i.rear)
    const near=Math.min(i.ship,i.transit)
    i.shipFrom={transit:near,rear:i.ship-near}
    i.state=!i.need?'none':i.make?'make':'ok'
  }
}
// 调运与制造互不排斥：同一物品可能总量不足，同时前线也缺。
export const inState=(i,k)=>k==='ship'?i.ship>0:i.state===k
// 优先级一级最先，普通排在最后。
export const byPrio=(a,b)=>(a.prio||9)-(b.prio||9)
const counted=zone=>warehouses.filter(w=>!skipped.has(w.id)&&w.zone===zone)

/** 装箱：按大区出发，都运往前线。默认中转和后勤算一条线（split 为真时各算一条线）。
 *  按优先级一级 → 二级 → 三级 → 普通依次装；同一级里先装中转的、再装后勤的。一个集装箱只在一处装满，
 *  所以只装同一级、同一地点的货，60 箱装满再开下一个，级内按分类顺序。每种物品先取中转、再取后勤（见 recalc）。
 *  at 记下到哪个地点取多少：同一大区里从存量最多的地点取起，前面的集装箱取走后不再重复计算。
 *  打包的大件一箱占一节平板；未打包的不上火车，放在 loose。装好后再由页面按每列火车或每艘货轮的节数分趟。 */
export function loading(split=false){
  const loose=[]
  const places=Object.fromEntries(supply.map(zone=>{
    const list=counted(zone)
    return [zone,[...new Set(list.map(w=>w.location_id))].map(id=>{const ws=list.filter(w=>w.location_id===id);return {short:ws[0].short,ws}})]
  }))
  const taken=new Map()
  /** 从 zone 的各地点取 n 份 kind（qty 或 crates），返回 [[地点, 数量]]。 */
  const take=(i,zone,kind,n)=>{
    const left=o=>o.ws.reduce((s,w)=>s+(i[kind][w.id]||0),0)-(taken.get(o)?.get(i.id+kind)||0)
    const out=[]
    for(const o of [...places[zone]].sort((a,b)=>left(b)-left(a))){
      const t=Math.min(n,left(o))
      if(t<=0)continue
      const m=taken.get(o)||new Map();m.set(i.id+kind,(m.get(i.id+kind)||0)+t);taken.set(o,m)
      out.push([o.short,t]);n-=t
      if(!n)break
    }
    return out
  }
  const routes=(split?supply.map(z=>[z]):[supply]).map(zones=>({id:zones.join('+'),zones,boxes:[]}))
  for(const level of [1,2,3,0])for(const r of routes)for(const zone of r.zones){
    // 每个地点各自装箱，同一地点的集装箱排在一起，取货多的地点在前。
    const spots=new Map(), spot=place=>spots.get(place)||spots.set(place,{boxes:[],open:null}).get(place)
    for(const i of items.filter(i=>i.ship&&(i.prio||0)===level).sort((a,b)=>a.index-b.index)){
      if(bulky.has(i.cat)){
        const h=haul(i)
        for(const [place,n] of take(i,zone,'crates',h[zone].crates))
          for(let k=0;k<n;k++)spot(place).boxes.push({big:i,level,from:zone,place,used:0,load:[],at:[[place,1]]})
        if(h[zone].units)loose.push({i,n:h[zone].units,zone,at:take(i,zone,'units',h[zone].units)})
        continue
      }
      for(const [place,n] of take(i,zone,'qty',i.shipFrom[zone])){
        const s=spot(place)
        let rest=n
        while(rest){
          if(!s.open||s.open.used===CAPACITY)s.boxes.push(s.open={level,from:zone,place,used:0,load:[]})
          const k=Math.min(rest,CAPACITY-s.open.used)
          s.open.load.push({i,n:k,at:[[place,k]]});s.open.used+=k;rest-=k
        }
      }
    }
    const weight=s=>s.boxes.reduce((t,b)=>t+(b.big?CAPACITY:b.used),0)
    for(const s of [...spots.values()].sort((a,b)=>weight(b)-weight(a)))r.boxes.push(...s.boxes)
  }
  return {routes:routes.filter(r=>r.boxes.length),loose}
}

/** 材料：配方字段 → 物品 id、每箱数量。 */
const mats={bmat:['Cloth',100],rmat:['Wood',20],emat:['Explosive',40],hemat:['HeavyExplosive',30]}
const factory=kind=>kind.endsWith('工厂')
/** 一份（大工厂就是一单）的材料精确数量。大工厂单内第 1 到 5 箱依次为原价的 90% 到 50%，之后都是 50%。 */
function costOf(i,crates,kind){
  const out={}
  for(const [m,cost] of Object.entries(recipeOf.get(i.id)?.cost||{})){
    if(!mats[m])continue
    out[m]=0
    for(let k=1;k<=crates;k++)out[m]+=kind==='大工厂'?Math.floor(cost*(10-Math.min(k,5))/10):cost
  }
  return out
}
const toCrates=cost=>Object.entries(cost).filter(([m])=>byId.has(mats[m][0])).map(([m,exact])=>({i:byId.get(mats[m][0]),exact,n:Math.ceil(exact/mats[m][1])}))
/** 一份的备料，n 为箱数，exact 为精确数量。 */
export const partNeed=(kind,i,size)=>factory(kind)?toCrates(costOf(i,size,kind)):[]
/** 一批物品全部做完的备料，按实际要下的单累计。 */
function workload(list,kind){
  const need={}
  for(const i of list)for(const {size} of partsLeft(kind,i))
    for(const [m,n] of Object.entries(costOf(i,size,kind)))need[m]=(need[m]||0)+n
  return toCrates(need)
}

/** 计算器的「改装/设施」：工厂和大工厂以外的生产路线（改装站、装配站、车库、造船厂等），去掉守军专属的。 */
/** 不算生产设施的地点：急救车厢 BMS Bloodtender 和医院类建筑只是把伤员换成士兵补给，不在计算器里单列。 */
const notFacility=new Set(['Factory','BMS Bloodtender','Field Hospital','Hospital','Medical Room','Home Base'])
export function facilityRoutes(id){
  const routes=production.routes[id]
  return Array.isArray(routes)?routes.filter(r=>!notFacility.has(r.site)&&r.faction!=='WARDENS'):[]
}
/** 物品表还没收录、只在设施计算器里出现的载具（战斗坦克、火车、大船）：没有库存，图标取自 wiki。 */
export const facilityProducts=()=>Object.entries(production.products||{}).map(([id,p])=>({id,cat:p.category,name:`${p.en} ${p.zh}`,label:[p.en.match(/“(.+?)”/)?.[1]||p.en.replace(/^BMS -? ?| by VAC$/g,'').replace(/^(\S+ \S+) \S*\d\S*$/,'$1'),p.zh],icon:p.icon?'/game/'+p.icon:'',source:'其他来源',total:0,make:0,qty:{},catalogless:true}))
export const stationName=site=>production.stations[site]||site
/** 路线原料的显示名：游戏物品用中文名，原料（废料、硫磺等）用对照表。 */
export const inputName=v=>sde[v.item_id]?.names.display||production.raw[v.item]||v.item
/** 材料每箱多少个，如基础材料 100。 */
export const crateSize=id=>Object.values(mats).find(([x])=>x===id)?.[1]||1
/** 计算器：工厂队列分类（次序同 recipes.json），以及某物品能否在 factory 或 mpf 制作。看板只收录殖民物品，守军专属配方不算。 */
export const factoryLines=()=>[...lines.values()]
export const lineOfItem=i=>lineOf(i)
export function canMake(i,place){
  const r=recipeOf.get(i.id)
  return !!r&&!!lines.get(r.itemCategory)?.[place]&&r.craftLocation.includes(place)&&(place!=='mpf'||r.isMpfCraftable!==false)&&r.faction.some(f=>f!=='warden')
}
/** 在 kind（大工厂或普通工厂）做 n 箱：按队列拆分（大工厂一个队列 9 箱、大件 5 箱，小工厂一个队列 1 箱），
 *  返回每单箱数、每箱产出，以及各材料的精确用量、箱数和不打折时的用量。 */
export function quote(i,n,kind){
  const r=recipeOf.get(i.id), size=kind==='大工厂'?(bulky.has(i.cat)?5:9):1, orders=[]
  for(let left=n;left>0;left-=size)orders.push(Math.min(size,left))
  const used={}
  for(const s of orders)for(const [m,v] of Object.entries(costOf(i,s,kind)))used[m]=(used[m]||0)+v
  const list=Object.entries(used).filter(([m])=>byId.has(mats[m][0])).map(([m,exact])=>({i:byId.get(mats[m][0]),exact,n:Math.ceil(exact/mats[m][1]),full:r.cost[m]*n}))
  return {orders,size,per:r?.numberProduced||1,mats:list}
}

/** 一种物品剩下的缺口全部做完要用的材料，只有工厂有配方数据。 */
export const materialsFor=(kind,i)=>factory(kind)?workload([i],kind):[]
/** 把一种物品的量拆成一个人能接的小份。
 *  大工厂按整单：物品 9 箱、大件 5 箱，末尾不足一单也按一整单。小工厂 8 箱一份，末尾按实际数量。
 *  工厂的份数都按箱，大件先折算成箱。其余大件按件，普通物资按 60、10 箱。 */
export function split(kind,i,n){
  const big=bulky.has(i.cat), out=[]
  if(factory(kind)&&big)n=Math.ceil(n/perCrate(i.id))
  if(kind==='大工厂'){const full=big?5:9;return Array(Math.ceil(n/full)).fill(full)}
  for(const size of kind==='普通工厂'?[8]:big?[1]:[CAPACITY,10])while(n>=size){out.push(size);n-=size}
  return n?[...out,n]:out
}

// 工厂按分类排队，每类的单数有上限，次序同游戏内的队列面板。
const queueCap={大工厂:[25,['small_arms','heavy_arms','heavy_ammunition','supplies','uniforms','vehicles','shipables']],
  普通工厂:[6,['small_arms','heavy_arms','heavy_ammunition','utilities','supplies','medical','uniforms']]}
/** 普通工厂一单最多 4 箱。 */
const ordersFor=(kind,i)=>kind==='大工厂'?partsLeft(kind,i).length:partsLeft(kind,i).reduce((s,p)=>s+Math.ceil(p.size/4),0)
const lineOf=i=>recipeOf.get(i.id)?.itemCategory||''
const line=tag=>({tag,name:lines.get(tag)?.name||'其他',icon:byId.get(tabs[lines.get(tag)?.cat]),color:category(lines.get(tag)?.cat).color})
/** 把一条任务的物品按工厂队列分组，次序同队列面板；不进工厂的任务只有一组，没有名称。 */
export function byLine(kind,list){
  if(!factory(kind))return [{list}]
  const groups=new Map()
  for(const x of list){const tag=lineOf(x.i);groups.set(tag,[...(groups.get(tag)||[]),x])}
  const rank=t=>{const k=queueCap[kind][1].indexOf(t);return k<0?99:k}
  return [...groups].sort((a,b)=>rank(a[0])-rank(b[0])).map(([tag,l])=>({...line(tag),list:l,orders:l.reduce((s,x)=>s+ordersFor(kind,x.i),0)}))
}
/** 一些物品要排的队列，供下单前提醒；游戏不公开队列的实时占用，只能让玩家自己看。 */
export const linesOf=(kind,list)=>({cap:queueCap[kind][0],lines:byLine(kind,list.map(i=>({i})))})

/** 领取由服务器保存，同一份可以有多人。60 分钟到时没取消就转为完成，完成标记再保留 keeps 秒，或到库存变化为止。 */
function setClaims(list){claims=list.map(c=>({...c,until:Date.now()+c.seconds*1e3}))}
/** 还有效的领取和完成标记。两次刷新之间到时的，先在本地转为完成。 */
export function held(){
  const now=Date.now()
  for(const c of claims)if(!c.done&&c.until<=now){c.done=true;c.until+=c.keeps*1e3}
  return claims.filter(c=>c.until>now)
}
export const claimsOf=key=>held().filter(c=>c.key===key)
/** 还没完成的份数，k 为序号。份数始终按库存算出的缺口编号，完成后留在原位。 */
export function partsLeft(kind,i){
  const done=new Set(held().filter(c=>c.done).map(c=>c.key))
  return split(kind,i,i.make).map((size,k)=>({size,k})).filter(p=>!done.has(`${kind}:${i.id}:${p.k}`))
}
/** 已完成、等库存更新的数量，单位同缺口：大件为件，其余为箱。 */
export function doneOf(i){
  const keys=new Set(held().filter(c=>c.done).map(c=>c.key))
  return [...keys].flatMap(partsOf).filter(p=>p.i===i).reduce((s,p)=>s+p.size*(bulky.has(i.cat)&&factory(p.kind)?perCrate(i.id):1),0)
}
export const minutesLeft=c=>Math.max(1,Math.ceil((c.until-Date.now())/6e4))
/** 领取、标记完成（done）或取消。领取时附上物品名，服务器据此判断库存有没有变。 */
export async function setClaim(key,claimed,done=false){
  const names=claimed&&!done?[...new Set(partsOf(key).flatMap(p=>namesOf(p.i.id)))]:[]
  setClaims(await api('/tasks/claims','POST',{key,claimed,done,items:names}))
}

// 精炼一箱材料要用的原料：废料 2 换 1 基础材料、5 换 1 爆炸火药，零件 20 换 1 精炼材料，硫磺 5 换 1 重型爆炸火药。
const raws={Cloth:['废料',200],Wood:['零件',400],Explosive:['废料',200],HeavyExplosive:['硫磺',150]}
/** 精炼若干箱要用的原料 [名称, 数量]；不是精炼材料时为空。 */
export const rawOf=(i,n)=>raws[i.id]&&[raws[i.id][0],raws[i.id][1]*n]
/** 任何时候都用得上的两份活，没领任务时推荐。每项是 [物品, 箱数]；领取键为 kit:名称:序号，每人各做一份。 */
export const kits={refine:{name:'精炼基础材料',kind:'精炼厂',list:[['Cloth',15]]},
  medical:{name:'医疗四件套和士兵补给',kind:'普通工厂',list:[['Bandages',1],['FirstAidKit',1],['TraumaKit',1],['BloodPlasma',1],['SoldierSupplies',4]]}}
export const refineKey=i=>`精炼厂:${i.id}:0`
/** 一份现成的活：下一个空闲的领取键，和正在做的人。 */
export function kitState(k){
  const got=held().filter(c=>c.key.startsWith(`kit:${k}:`)), used=new Set(got.map(c=>c.key))
  let n=0
  while(used.has(`kit:${k}:${n}`))n++
  return {key:`kit:${k}:${n}`,doing:got.filter(c=>!c.done)}
}
export const kitParts=k=>kits[k].list.filter(([id])=>byId.has(id)).map(([id,size])=>({i:byId.get(id),size}))
/** 一份现成的活要用的材料。 */
export function kitNeed(k){
  const need={}
  for(const {i,size} of kitParts(k))for(const [m,n] of Object.entries(costOf(i,size,kits[k].kind)))need[m]=(need[m]||0)+n
  return toCrates(need)
}
/** 领取键对应的内容。缺口变小后，序号靠后的份数可能已经不存在。 */
export function partsOf(key){
  const a=key.indexOf(':'), b=key.lastIndexOf(':'), kind=key.slice(0,a), kit=kits[key.split(':')[1]]
  if(kind==='kit')return kit?kitParts(key.split(':')[1]).map(p=>({...p,kind:kit.kind})):[]
  // 精炼不分份，领取只表示有人在做，不带数量。
  if(kind==='精炼厂')return byId.has(key.slice(a+1,b))?[{kind,i:byId.get(key.slice(a+1,b)),size:0}]:[]
  const i=byId.get(key.slice(a+1,b)), size=a!==b&&i&&kind!=='ship'&&split(kind,i,i.make)[+key.slice(b+1)]
  return size?[{kind,i,size}]:[]
}
/** 自己领取的任务要用的材料。大工厂每份领取算一单，减免只在单内累计。 */
export function plan(){
  const rows=new Map(), total=new Map(), queue=new Map()
  for(const {kind,i,size} of held().filter(c=>c.mine&&!c.done).flatMap(c=>partsOf(c.key))){
    const id=kind+':'+i.id, row=rows.get(id)||{kind,i,n:0,orders:[],cost:new Map(),saved:new Map(),raw:raws[i.id]}
    rows.set(id,row)
    const recipe=recipeOf.get(i.id)
    row.n+=size;row.orders.push(size)
    if(!factory(kind)||!recipe)continue
    if(kind==='大工厂')queue.set(recipe.itemCategory,[...(queue.get(recipe.itemCategory)||[]),i])
    for(const [m,used] of Object.entries(costOf(i,size,kind))){
      add(row.cost,m,used);add(row.saved,m,recipe.cost[m]*size-used);add(total,m,used)
    }
  }
  return {rows:[...rows.values()],
    // 每人每个分类同时只能下一单。
    crowded:[...queue.values()].filter(l=>l.length>1).map(l=>({name:line(lineOf(l[0])).name,n:l.length})),
    mats:[...total].map(([m,n])=>({i:byId.get(mats[m][0]),n,crates:Math.ceil(n/mats[m][1])}))}
}

/** 保存一套模板。version 是开始编辑时的版本，其他人先改过会返回冲突。
 *  基础模板的需求和优先级在同一个请求里保存（priority_changes），要么都成功，要么都不生效；叠加模板的优先级随 items[].prio 保存。 */
export async function saveLayer(layer,{version=layer.version,name=layer.name,enabled=layer.enabled,schedule,expires_at,drafts=new Map()}={}){
  const values=new Map([...layer.values,...drafts])
  const list=[...values].filter(([,v])=>v.need||!layer.base&&v.prio).map(([item,{need,front,prio}])=>({item,need,front,prio:layer.base?0:prio}))
  const body={name,enabled,version,schedule,expires_at,items:list}
  if(layer.base){
    // 一种物品可能有几个旧的优先级键（别名、箱装后缀），全部改成同一级；按统一键去重，未提交的键保持原值。
    const changes=new Map()
    for(const [id,v] of drafts){
      if((layer.values.get(id)?.prio||0)===(v.prio||0))continue
      const i=byId.get(id), keys=i?.keys.length?i.keys:[nameKey(i?.raw||id)]
      for(const k of keys){
        const key=nameKey(k)
        if(key&&!changes.has(key))changes.set(key,{item:k,level:v.prio||0})
      }
    }
    if(changes.size)body.priority_changes=[...changes.values()]
  }
  return api('/inventory/demand/'+layer.id,'PUT',body)
}

/** 后勤地点，做好的物资送回其中任意一处，就近即可。spots 按存货从多到少排，w、short、full 是存货最多的那处。
 *  short 是口头叫法，full 是完整地名；many 为真时有多处可选。 */
export function hub(){
  const rear=counted('rear'), size=id=>rear.filter(w=>w.location_id===id).reduce((s,w)=>s+items.reduce((t,i)=>t+i.qty[w.id],0),0)
  const spots=[...new Set(rear.map(w=>w.location_id))].sort((a,b)=>size(b)-size(a)).map(id=>{
    const w=rear.find(x=>x.location_id===id)
    return {w,short:w.short,full:`${w.region} · ${w.town} ${w.structure}`}
  })
  return {...(spots[0]||{w:null,short:'后勤仓库',full:''}),spots,many:spots.length>1}
}
/** 送回哪里的说法：只有一处就点名，有几处就说就近，并列出全部。 */
export function homeText(){
  const {short,spots,many}=hub(), all=spots.map(s=>s.short).join('、')
  return many?{store:`存进就近的后勤仓库，${all} 都行`,ship:`做好运回就近的后勤地点，${all} 都行`}
    :spots.length?{store:`存进 ${short} 的后勤仓库`,ship:`做好运回 ${short}`}:{store:'存进后勤仓库',ship:'做好运回后勤仓库'}
}
/** 到哪些仓库取料：先后勤，再中转，存得多的在前；不动前线仓库、「其他」仓库和别人的私有仓库。 */
export function sources(i,n){
  const from=[], order={rear:0,transit:1}
  for(const w of warehouses.filter(w=>w.zone in order&&w.access!=='Private'&&!skipped.has(w.id)&&i.qty[w.id]>0).sort((a,b)=>order[a.zone]-order[b.zone]||i.qty[b.id]-i.qty[a.id])){
    if(n<=0)break
    from.push({w,have:i.qty[w.id]});n-=i.qty[w.id]
  }
  return {from,short:Math.max(0,n)}
}

/** 任务清单：同一优先级里，按 精炼、制造、改装 的先后排。运输另在运输页安排。 */
export function tasks(){
  const {store,ship}=homeText()
  const kinds=[
    ['精炼厂','精炼材料',`采集原料送进精炼厂，做多少都行。做好装箱，${store}。`],
    ['大工厂','到大工厂下单',`去「大规模生产工厂」，每单 9 箱，大件 5 箱。${ship}。`],
    ['普通工厂','到小工厂生产',`去「工厂」，大工厂做不了这些，每单最多 4 箱。${ship}。`],
    ['改装','到改装厂升级载具','先备好底车，开进改装厂里升级。'],
    ['其他来源','补充其他来源的物资','点开物品查看设施配方或获取方式。']]
  // 制造本身要用掉的材料，扣掉库存里超出需求的部分，剩下的单独列成一条有余力再做的精炼任务。
  const used=new Map()
  for(const s of ['大工厂','普通工厂'])for(const {i,n} of workload(items.filter(i=>i.make&&i.source===s),s))add(used,i,n)
  const fuel=[...used].map(([i,n])=>({i,n:n-Math.max(0,i.net),need:[]})).filter(x=>x.n>0&&x.i.source==='精炼厂').sort((a,b)=>b.n-a.n)
  return [1,2,3].map(level=>{
    const here=i=>(i.prio===level)||(level===3&&!i.prio), list=[]
    const lack=items.filter(i=>i.make&&here(i)).sort((a,b)=>byPrio(a,b)||a.total/a.need-b.total/b.need)
    for(const [source,title,guide] of kinds){
      const l=lack.filter(i=>i.source===source)
      if(!l.length)continue
      list.push({kind:source,title,guide,go:'make',list:l.map(i=>({i,n:Math.max(0,i.make-doneOf(i)),need:factory(source)?workload([i],source):[]}))})
    }
    if(level===3&&fuel.length)list.unshift({kind:'精炼厂',title:'给制造备材料',guide:`工厂的订单全部做完，还差这些材料。采集原料送进精炼厂，做多少都行，${store}。`,go:'make',list:fuel})
    return {level,orders:orders.filter(o=>o.level===level),list:list.map(t=>({...t,list:t.list.sort((a,b)=>!a.n-!b.n)}))}
  })
}
