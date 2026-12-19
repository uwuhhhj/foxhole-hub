// 导入校验，规则沿用旧站：物品须在游戏数据中；按公私仓套用单仓数量上限；不可箱装的物品以箱装出现时提醒。
import {normItemName} from '/game/normalize.js'
import {loadJson, loadItems, itemInfo, isCrate, baseName} from './game.js'

// 游戏仓库容量：公共仓每类至多 1000 箱；私人仓材料（含稀有金属、维护补给）300、其他 100；载具/建筑公共仓 1000、私人仓 10；载具箱公共仓 100、私人仓 10。
const CAP={pubItem:1000,pubMat:1000,pubVeh:1000,pubVehCrate:100,priItem:100,priMat:300,priVeh:10,priVehCrate:10}
const MATS=new Set(['基础材料','精炼材料','爆炸火药','重型爆炸火药','砂砾','basic materials','refined materials','explosive powder','heavy explosive powder','gravel'])
// 按物品 id 识别材料，名称表只兜底未收录的写法。
const MAT_IDS=new Set(['Cloth','Wood','Explosive','HeavyExplosive','GroundMaterials','RareMetal','MaintenanceSupplies'])
let valid=null

export async function prepare(){
  if(valid)return
  const [aliases,names]=await Promise.all([loadJson('aliases.json'),loadJson('valid_names.json'),loadItems()])
  valid=new Set([...Object.keys(aliases.aliases),...Object.keys(aliases.display),...names.map(normItemName)])
}

const known=name=>valid.has(normItemName(name))||valid.has(normItemName(baseName(name)))

export function capOf(name,access){
  const pub=access==='Public', crate=isCrate(name), cat=itemInfo(name).category
  if(cat==='Vehicles'||cat==='Structures')return crate?(pub?CAP.pubVehCrate:CAP.priVehCrate):(pub?CAP.pubVeh:CAP.priVeh)
  if(MAT_IDS.has(itemInfo(name).id)||MATS.has(normItemName(name))||MATS.has(normItemName(baseName(name))))return pub?CAP.pubMat:CAP.priMat
  return pub?CAP.pubItem:CAP.priItem
}

/** 返回 {problems:[{name,section,qty,reason,cap}], crates:[name]}。数据未载入时不拦截。 */
export function check(sections,access){
  if(!valid)return {problems:[],crates:[]}
  const problems=[], crates=new Set()
  for(const s of sections)for(const r of s.rows){
    if(!known(r.name)){problems.push({name:r.name,section:s.label,qty:r.qty,reason:'unknown'});continue}
    const cap=capOf(r.name,access)
    if(r.qty>cap)problems.push({name:r.name,section:s.label,qty:r.qty,reason:'limit',cap})
    const info=itemInfo(r.name)
    if(isCrate(r.name)&&info.id&&!info.cratable)crates.add(r.name)
  }
  return {problems,crates:[...crates]}
}

export function report({problems,crates},esc,admin,field='override'){
  if(!problems.length&&!crates.length)return ''
  const lines=problems.slice(0,12).map(p=>`<li>${esc(p.name)}${p.section?` <small>· ${esc(p.section)}</small>`:''}：${p.reason==='unknown'?'游戏数据中没有这个物品':`数量 ${p.qty} 超过单仓上限 ${p.cap}`}</li>`).join('')
  return `${problems.length?`<div class="info warn"><b>${problems.length} 行未通过校验</b>${problems.length>12?`（显示前 12 行）`:''}<ul class="issues">${lines}</ul>
    ${admin?`<label class="check"><input type="checkbox" name="${field}" ${field==='override'?'required':''}>已核对，仍然导入</label>`:'请修正名称或数量后重新解析。管理员可在核对后强制导入。'}</div>`:''}
    ${crates.length?`<div class="info warn">按游戏数据，${crates.slice(0,3).map(esc).join('、')}${crates.length>3?` 等 ${crates.length} 项`:''}不可箱装，请核对是否识别有误。</div>`:''}`
}
