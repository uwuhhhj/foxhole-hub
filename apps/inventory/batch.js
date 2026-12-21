import {$, api, admin, modal, dialog, notify, showError, esc, path, warehouse, types, foot} from './ui.js'
import {clockField,gameClock,importClock} from './paste.js'
import {tierField} from './locations.js'
import {prepare, check, report} from './validate.js'

const errorText={admin_required:'新建仓库、更新公仓或暂停仓库仅限管理员',warehouse_inactive:'仓库已归档，需管理员先恢复',
  access_mismatch:'表头为公仓，目标仓库不是公仓',missing_header:'缺少游戏表头',outdated_sync_template:'请更新同步工具后重新读取存档。',ambiguous_location:'地区别名匹配多个地点，请管理员核对。',ambiguous_fort_parts:'旧“建筑部件”对应两种物品，请核对并清零旧行后用新版工具导入。',ambiguous_rows:'同名行无法唯一匹配，请单仓导入核对',
  invalid_header:'表头无法识别',invalid_header_time:'表头时间有误',no_rows:'没有物品行',inventory_too_large:'超出行数限制'}
const reason=code=>code?.startsWith?.('invalid_row:')?`第 ${code.split(':')[1]} 行格式有误`:errorText[code]||code

function card(item,i){
  const h=item.header, p=item.preview
  const name=h?`${esc([h.region,h.town,h.structure].join(' / '))} / <b>${esc(h.name)}</b>`:'未识别的段落'
  if(item.error)return `<section class="panel batch failed"><div class="bar"><div>${name}</div><span class="badge deleted">跳过</span></div>
    <div class="row error">${esc(reason(item.error))}</div></section>`
  const zero=!p.sections.some(s=>s.rows.some(r=>r.qty>0))
  item.issues=check(p.sections,item.access)
  const blocked=item.issues.problems.length&&!admin()
  const kind=!item.warehouse_id?'新建仓库':item.status==='paused'?'重新同步':'更新 v'+item.version
  return `<section class="panel batch" data-index="${i}"><div class="bar"><label class="check"><input type="checkbox" name="pick" value="${i}" ${blocked?'disabled':'checked'}>
    <span>${name}</span></label><div class="group"><small>${types[item.access]||esc(item.access)}</small><span class="badge ${item.warehouse_id?'active':'paused'}">${kind}</span></div></div>
    <div class="row"><small>读入 ${p.supplied} 行 · 变更 ${p.changed} · 新增 ${p.added} · 保留 ${p.retained}</small></div>
    <div class="row grid">${clockField(gameClock(h)).replace('name="clock"',`name="clock-${i}"`)}
    ${!item.warehouse_id&&admin()?tierField().replace('name="tier"',`name="tier-${i}"`):''}</div>
    ${report(item.issues,esc,admin(),'override-'+i)?`<div class="row">${report(item.issues,esc,admin(),'override-'+i)}</div>`:''}
    ${zero?`<div class="row"><label class="check warn"><input type="checkbox" name="zero-${i}">确认整仓库存为零</label></div>`:''}
    <p class="row error" role="alert" id="result-${i}"></p></section>`
}

export function batchImport(navigate,text=''){
  modal('批量导入',`<form>
    <label>库存文本
      <textarea name="text" spellcheck="false" required rows="7" maxlength="1000000" placeholder="粘贴多个仓库的游戏文本，每个仓库以带坐标的表头开始"></textarea></label>
    <p class="muted">按表头分仓，自动匹配已有仓库，找不到时新建。未提供的行保留原值。逐仓核对采集时间后提交，每个仓库单独保存。</p>
    <div class="group"><button type="button" id="parse" class="dark">解析并核对</button>
      <button type="button" id="open-file">读取文件</button><input type="file" hidden accept=".txt,.csv,.tsv" id="file"></div>
    <div id="review" hidden></div>
    ${foot('提交所选仓库')}</form>`,async(values,form)=>{
      if(!items)throw Error('请先解析库存。')
      const picks=[...form.querySelectorAll('[name=pick]:checked')].map(b=>Number(b.value))
      if(!picks.length)throw Error('没有选择要提交的仓库。')
      if(!confirm(`确认逐个提交 ${picks.length} 个仓库？`))return
      let ok=0
      for(const i of picks){
        const item=items[i], h=item.header, out=$('#result-'+i), box=form.querySelector(`[name=pick][value="${i}"]`)
        out.textContent=''
        try{
          const clock=values['clock-'+i]
          if(!clock)throw Error('请填写采集时间。')
          const zero=!item.preview.sections.some(s=>s.rows.some(r=>r.qty>0))
          if(zero&&!values['zero-'+i])throw Error('整仓为零，请先勾选确认。')
          if(item.issues?.problems.length&&!values['override-'+i])throw Error('有未通过校验的行，请核对后勾选「仍然导入」。')
          const body={observed_at:new Date(importClock(clock,h)).toISOString(),sections:item.preview.sections,complete:true,
            confirm_empty:zero,...(h.position?{position:h.position}:{})}
          const saved=item.warehouse_id
            ?await api(warehouse(item.warehouse_id)+(item.status==='paused'?'/resync':'/snapshot'),item.status==='paused'?'POST':'PUT',{...body,version:item.version})
            :await api(path,'POST',{...body,region:h.region,town:h.town,structure:h.structure,name:h.name,
              access:item.access,tier:values['tier-'+i]||'其他'})
          ok++
          box.checked=false
          box.disabled=true
          box.closest('.batch').classList.add('done')
          out.textContent=''
          out.insertAdjacentHTML('beforeend',`<span class="badge active">已保存 v${saved.version}</span>`)
        }catch(e){
          if(e.status===409||/修改仓库|状态/.test(e.message))e.message+=' 这个仓库没有保存，输入已保留。请重新解析后再提交。'
          showError(out,e)
        }
      }
      const failed=picks.length-ok
      notify(failed?`已保存 ${ok} 个仓库，${failed} 个未保存，已保留输入。`:`已保存 ${ok} 个仓库。`)
      if(!failed){
        dialog.close()
        navigate('stock')
      }
    },true)
  const form=dialog.querySelector('form'), fields=form.elements, review=$('#review')
  const err=form.querySelector('.error'), save=form.querySelector('[type=submit]')
  let items=null
  const reset=()=>{
    items=null
    save.disabled=true
    review.hidden=true
    review.replaceChildren()
    err.textContent=''
  }
  reset()
  fields.text.oninput=reset
  if(text){
    fields.text.value=text
    setTimeout(()=>$('#parse')?.click())
  }
  $('#open-file').onclick=()=>$('#file').click()
  $('#file').onchange=async e=>{
    const file=e.target.files[0]
    if(!file)return
    reset()
    if(file.size>1800000){err.textContent='文件过大，请分批导入。';return}
    try{fields.text.value=await file.text()}catch{err.textContent='文件无法读取。'}
  }
  $('#parse').onclick=async e=>{
    const button=e.currentTarget
    reset()
    if(!fields.text.reportValidity())return
    const text=fields.text.value
    button.disabled=true
    try{
      const [data]=await Promise.all([api('/inventory/parse/batch','POST',{text}),prepare().catch(()=>{})])
      if(!form.isConnected||fields.text.value!==text)return
      const usable=data.filter(x=>!x.error).length
      review.innerHTML=`<div class="bar plain"><strong>识别 ${data.length} 个仓库</strong><small>可提交 ${usable} · 跳过 ${data.length-usable}</small></div>
        <p class="muted">采集时间取自表头，按本机时区换算，请逐仓核对。</p>${data.map(card).join('')}`
      review.hidden=false
      items=data
      save.disabled=!usable
      review.scrollIntoView({block:'nearest'})
    }catch(e){showError(err,e)}
    finally{button.disabled=false}
  }
}
