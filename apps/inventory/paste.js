import {$, api, admin, modal, dialog, notify, showError, esc, path, warehouse, options, state, types, place, foot} from './ui.js'
import {createRegionNormalizer} from '/game/normalize.js'
import {loadJson} from './game.js'
import {tierField} from './locations.js'
import {prepare, check, report} from './validate.js'

export function gameClock(header){
  if(!header?.observed_at)return header?.local_time||''
  const date=new Date(header.observed_at)
  return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,19)
}
// 夏令时回拨可能出现两个相同的本地时间。未编辑时保留原始时间点。
export function importClock(clock,header){
  const value=clock.length===16?clock+':00':clock
  return header?.observed_at&&value===gameClock(header)?header.observed_at:clock
}
export const clockField=(value='')=>`<label>采集时间（本地）
  <input name="clock" type="datetime-local" required step="1" value="${esc(value)}"></label>`

export async function saveSnapshot(w,sections,clock,navigate,identity,changes,position){
  const allZero=!sections.some(s=>s.rows.some(r=>r.qty>0))
  const name=w?.name||identity.name
  const prompt=allZero?`确认「${name}」整仓库存为零？此操作会保存全零快照。`:
    (identity?`确认新建「${name}」并写入库存？`:`确认提交「${name}」的 ${changes} 行改动？`)
  if(!confirm(prompt))return
  const body={observed_at:new Date(clock).toISOString(),sections,complete:true,confirm_empty:allZero,...(position?{position}:{})}
  const resync=w?.status==='paused'
  let saved
  try{
    saved=w?await api(warehouse(w.id)+(resync?'/resync':'/snapshot'),resync?'POST':'PUT',{...body,version:w.version}):
      await api(path,'POST',{...identity,...body})
  }catch(e){
    // 不自动用新版本号重放：保留输入，由用户重新读取后核对。
    if(e.code==='version_conflict')e.message='这个仓库已被其他人更新，本次没有保存，输入已保留。请重新读取最新库存后核对再提交。'
    throw e
  }
  state.editing=false
  dialog.close()
  navigate('detail',saved.id)
  notify('库存已保存 · v'+saved.version)
}

function previewRows(data,w){
  return data.sections.map((s,i)=>`<section class="panel">
    <div class="bar"><h3>${esc(s.label||'未分组')}</h3><small>${s.rows.length} 行</small></div>
    ${s.rows.map((row,j)=>{
      const old=w?.sections[i]?.rows[j]
      if(w&&old&&old.qty===row.qty)return ''
      return `<div class="item"><span>${esc(row.name)} <small>· ${j+1}</small></span>
        <b>${old ? old.qty+' → ' : '新增　'}${row.qty}</b></div>`
    }).join('')}</section>`).join('')
}

const checkRows=(data,w,h,fields)=>check(data.sections,w?w.access:(h?.access||fields.access.value))

export function importStock(w,navigate,text=''){
  const choices=Object.entries(types).filter(([k])=>admin()||k!=='Public')
  const identity=w?`<div class="info">目标仓库　${place(w)} / ${esc(w.name)} · ${types[w.access]}</div>`:
    `<div class="grid">
      <label>地区<input name="region" required maxlength="180"></label>
      <label>城镇<input name="town" required maxlength="180"></label>
      <label>设施<input name="structure" required maxlength="180" placeholder="例如海港"></label>
      <label>仓库名<input name="name" required maxlength="180"></label>
      <label>仓库类型<select name="access">${options(choices,'Reserve')}</select></label>
      <label>备注（选填）<input name="note" maxlength="2000"></label>
      ${admin()?tierField():''}</div><p class="sub">${admin()?'地点标签只在新建地点时生效。':'仅管理员可以新建仓库。'}</p>`
  modal(w?'导入库存 · '+w.name:'新建仓库',`<form>
    ${identity}
    <label>库存文本
      <textarea name="text" spellcheck="false" required rows="6" maxlength="1000000" placeholder="粘贴单仓游戏文本，或逐行输入物品名和数量&#10;基础材料 (箱装),12&#10;柴油,0"></textarea></label>
    <p class="muted">空行分组，数量为非负整数。未提供的行会保留原值，清零请明确填 0。${w?'':'游戏表头可自动填入仓库信息。'}</p>
    <div class="group"><button type="button" id="parse" class="dark">解析并核对</button>
      <button type="button" id="open-file">读取文件</button>
      <input type="file" hidden accept=".txt,.csv,.tsv" id="file"></div>
    <div id="review" hidden></div>
    <div id="when" hidden>${clockField()}</div>
    ${foot(w?.status==='paused'?'确认重新同步':w?'确认导入':'创建并导入')}</form>`,async values=>{
      if(!result)throw Error('请先解析库存。')
      const {region,town,structure,name,access,note,clock,tier}=values
      const info=w?null:{region,town,structure,name,access,note,...(tier?{tier}:{})}
      await saveSnapshot(w,result.sections,importClock(clock,result.header),navigate,info,result.changed+result.added,
        // 表头和目标是同一地点时，才用表头坐标更新地点位置。
        ['region','town','structure'].every(k=>String(result.header?.[k]).toLowerCase()===String((w||info)[k]).toLowerCase())?result.header.position:null)
    },true)
  const form=dialog.querySelector('form'),fields=form.elements, review=$('#review')
  const err=form.querySelector('.error'), save=form.querySelector('[type=submit]')
  let result=null
  function reset(){
    result=null
    save.disabled=true
    fields.clock.disabled=true
    $('#when').hidden=review.hidden=true
    review.replaceChildren()
    err.textContent=''
  }
  reset()
  fields.text.oninput=reset
  if(text){
    fields.text.value=text
    setTimeout(()=>$('#parse')?.click())
  }
  if(!w)fields.access.onchange=reset
  $('#open-file').onclick=()=>$('#file').click()
  $('#file').onchange=async e=>{
    const file=e.target.files[0]
    if(!file)return
    reset()
    if(file.size>1800000){err.textContent='文件过大，请选择单仓文本。';return}
    try{fields.text.value=await file.text()}catch{err.textContent='文件无法读取。'}
  }
  $('#parse').onclick=async e=>{
    const button=e.currentTarget
    reset()
    if(!fields.text.reportValidity())return
    const text=fields.text.value
    const access=w?w.access:fields.access.value
    button.disabled=true
    try{
      const [data]=await Promise.all([api('/inventory/parse','POST',{text,access,...(w?{warehouse_id:w.id,version:w.version}:{})}),prepare().catch(()=>{})])
      if(!form.isConnected||fields.text.value!==text||(!w&&fields.access.value!==access))return
      const h=data.header
      let check=''
      if(h){
        if(!w){
          // 表头对应已有仓库时改为向该仓库导入，避免重复新建。
          const same=(a,b)=>String(a).toLowerCase()===String(b).toLowerCase()
          const {canonRegion}=createRegionNormalizer(await loadJson('regions.json'))
          const matches=(await api(path)).filter(x=>(x.status==='active'||x.status==='paused')&&
            same(canonRegion(x.region),canonRegion(h.region))&&['town','structure','name'].every(k=>same(x[k],h[k])))
          if(matches.length>1)throw Error('存在多个匹配的仓库，请管理员核对地点。')
          const [existing]=matches
          if(existing){
            dialog.close()
            notify('表头对应已有仓库「'+existing.name+'」，已切换为向该仓库导入。')
            return importStock(await api(warehouse(existing.id)),navigate,text)
          }
          for(const key of ['region','town','structure','name','access']){
            if(h[key])fields[key].value=h[key]
          }
        }else if(['region','town','structure','name','access'].some(k=>h[k]&&h[k]!==w[k])){
          check=`<div class="info warn">表头为 ${place(h)} / ${esc(h.name)} · ${types[h.access]||'未标注类型'}，与目标仓库不同。
            <label class="check"><input type="checkbox" required>已核实是同一仓库，保留原仓库信息</label></div>`
        }
      }
      if(!w&&!admin())throw Error('未匹配已有仓库，请核对地点和仓名，或联系管理员建仓。')
      const issues=checkRows(data,w,h,fields)
      review.innerHTML=`${check}${report(issues,esc,admin())}<div class="bar"><strong>读入 ${data.supplied} 行</strong>
        <small>变更 ${data.changed} · 新增 ${data.added} · 未提供保留 ${data.retained}</small></div>
        <div class="preview">${previewRows(data,w)}</div>`
      fields.clock.disabled=false
      fields.clock.value=gameClock(h)
      $('#when').hidden=review.hidden=false
      result=data
      save.disabled=!!issues.problems.length&&!admin()
      review.scrollIntoView({block:'nearest'})
    }catch(e){showError(err,e)}
    finally{button.disabled=false}
  }
}
