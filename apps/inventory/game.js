// 游戏静态数据（/game/，来自 packages/game-data）。加载失败时页面照常显示，只是没有图标。
import {createItemNormalizer, isCrateName, normItemName} from '/game/normalize.js'

let items=null, aliases={}
export const ready=fetch('/game/aliases.json',{cache:'no-cache'})
  .then(r=>r.ok?r.json():Promise.reject(Error('game data')))
  .then(data=>{items=createItemNormalizer(data);aliases=data.aliases||{}})
  .catch(()=>{})

const glyph=path=>path?`<img class="glyph" src="/game/${path}" alt="" loading="lazy" decoding="async">`:'<span class="glyph"></span>'

// 军团自定义：物品键（与后端 item_key 一致）→ {name, icon}。登录后由 setCustom 填入。
let custom=new Map()
const customKey=name=>normItemName(name)
export function setCustom(list){custom=new Map(list.map(c=>[c.item,c]))}
export const customList=()=>[...custom.values()]
const customOf=name=>custom.get(customKey(name))||null
/** 显示名：自定义名优先，箱装物品保留箱装后缀。 */
export function label(name){
  const c=customOf(name)
  const display=c?.name||table?.[items?.itemId(name)]?.names?.display
  return display?display+(isCrateName(name)?'（箱装）':''):String(name??'')
}

/** 物品图标路径（相对 /game/），查不到为 null。 */
function iconPath(name){
  return (items && (items.itemIcon(name)||items.itemIcon(items.canonItemName(name))))||null
}
export function icon(name){
  const c=customOf(name)
  if(c?.icon)return `<img class="glyph" src="${c.icon}" alt="" loading="lazy" decoding="async">`
  return glyph(iconPath(name))
}

const cache=new Map()
/** 读取 /game/ 下的 JSON，同一文件只请求一次；失败后下次重试。 */
export function loadJson(file){
  if(!cache.has(file))cache.set(file,fetch('/game/'+file,{cache:'no-cache'})
    .then(r=>r.ok?r.json():Promise.reject(Error('无法读取游戏数据：'+file)))
    .catch(e=>{cache.delete(file);throw e}))
  return cache.get(file)
}

let table=null
/** 载入 items.json，之后 itemInfo 才能给出分类等信息。 */
export async function loadItems(){
  await ready
  table??=await loadJson('items.json')
  return table
}

export const isCrate=name=>isCrateName(name)
/** 去掉箱装后缀后的规范显示名。 */
export function baseName(name){
  const s=String(name??'').trim()
  const canon=items?items.canonItemName(s):s
  return canon.replace(/[（(](?:箱装|crate)[）)]\s*$/i,'').trim()
}
/** 合并键：已知物品用 id，否则用归一化名称。 */
export function itemKey(name){
  const id=items?.itemId(name)
  return id?'id:'+id:'n:'+normItemName(name)
}

/** 一种物品在库存里可能出现的全部名称。 */
export const namesOf=id=>[id,...Object.keys(aliases).filter(k=>aliases[k]===id)]

/** {id, category, cratable, combat_vehicle, display}；需先 await loadItems()。未知物品字段为 null/false。 */
export function itemInfo(name){
  const id=items?.itemId(name)||null
  const rec=id&&table?table[id]:null
  return {id,category:rec?.category||null,cratable:!!rec?.cratable,combat_vehicle:!!rec?.combat_vehicle,
    display:rec?.names?.display||baseName(name)}
}
