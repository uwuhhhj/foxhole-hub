// 游戏静态数据（/game/，来自 packages/game-data）。加载失败时页面照常显示，只是没有图标。
import {createItemNormalizer} from '/game/normalize.js'

let items=null
export const ready=fetch('/game/aliases.json',{cache:'no-cache'})
  .then(r=>r.ok?r.json():Promise.reject(Error('game data')))
  .then(data=>{items=createItemNormalizer(data)})
  .catch(()=>{})

export function icon(name){
  const path=items && (items.itemIcon(name)||items.itemIcon(items.canonItemName(name)))
  return path?`<img class="glyph" src="/game/${path}" alt="" loading="lazy" decoding="async">`:'<span class="glyph"></span>'
}
