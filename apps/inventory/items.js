import {$, api, admin, title, esc, empty, notify, time} from './ui.js'
import {icon, label, setCustom, loadJson} from './game.js'

// 上传图片裁成 72×72 PNG，与旧站一致。
async function toPng(file){
  if(file.size>4*1024*1024)throw Error('图片不能超过 4MB。')
  const bitmap=await createImageBitmap(file)
  const canvas=document.createElement('canvas')
  canvas.width=canvas.height=72
  const ctx=canvas.getContext('2d'), s=Math.min(bitmap.width,bitmap.height)
  ctx.drawImage(bitmap,(bitmap.width-s)/2,(bitmap.height-s)/2,s,s,0,0,72,72)
  const blob=await new Promise(r=>canvas.toBlob(r,'image/png'))
  const bytes=new Uint8Array(await blob.arrayBuffer())
  let bin=''
  for(const b of bytes)bin+=String.fromCharCode(b)
  return btoa(bin)
}

export async function items(show,navigate){
  const [list,names]=await Promise.all([api('/inventory/item-custom'),loadJson('aliases.json').then(a=>Object.values(a.display)).catch(()=>[])])
  setCustom(list)
  const universe=[...new Set(names)].sort((a,b)=>a.localeCompare(b,'zh'))
  if(!show(title('ITEMS','物品自定义','给物品起军团内好记的名字或换成自己的图标。库存、汇总、搜索、核对都会跟着变。')+
    (admin()?`<section class="panel"><form class="row grid" id="custom">
      <label>物品原名（游戏里的名称）<input name="original" list="item-names" required maxlength="180" placeholder="例如：120mm"><datalist id="item-names">${universe.slice(0,1200).map(n=>`<option value="${esc(n)}">`).join('')}</datalist></label>
      <label>自定义显示名（留空沿用原名）<input name="name" maxlength="60"></label>
      <label>自定义图标（上传图片，留空沿用默认）<input name="file" type="file" accept="image/*"></label>
      <label class="check"><input type="checkbox" name="clear">清除已上传的图标</label>
      <div class="group"><button class="primary" type="submit">保存自定义</button><span class="muted" id="preview"></span></div>
      <p class="error" role="alert"></p></form></section>`:'<p class="info">只有管理员可以修改物品名称和图标。</p>')+
    `<section class="panel" id="customs"><div class="bar"><h2>已自定义</h2><small>${list.length} 项</small></div>
      ${list.map(c=>`<div class="row"><span class="name">${icon(c.original)}<b>${esc(label(c.original))}</b><small>原名 ${esc(c.original)}</small></span>
        <span class="group"><small>${esc(c.username||'')} · ${time(c.at)}</small>${admin()?`<button data-edit="${esc(c.original)}">修改</button><button class="danger" data-reset="${esc(c.original)}">恢复默认</button>`:''}</span></div>`).join('')||empty('还没有自定义物品')}</section>`))return
  if(!admin())return
  const form=$('#custom'), f=form.elements, err=form.querySelector('.error')
  const showPreview=()=>{$('#preview').innerHTML=f.original.value?`预览：<span class="name">${icon(f.original.value)}${esc(f.name.value||label(f.original.value))}</span>`:''}
  f.original.oninput=f.name.oninput=showPreview
  form.onsubmit=async e=>{
    e.preventDefault()
    err.textContent=''
    const button=form.querySelector('[type=submit]')
    button.disabled=true
    try{
      const icon_png=f.file.files[0]?await toPng(f.file.files[0]):null
      await api('/inventory/item-custom','PUT',{original:f.original.value,name:f.name.value,icon_png,clear_icon:f.clear.checked})
      notify('已保存。')
      navigate('items')
    }catch(x){err.textContent=x.message}finally{button.disabled=false}
  }
  $('#customs').onclick=async e=>{
    const t=e.target.closest('[data-edit],[data-reset]')
    if(!t)return
    if(t.dataset.edit){
      const c=list.find(x=>x.original===t.dataset.edit)
      f.original.value=c.original
      f.name.value=c.name
      showPreview()
      return form.scrollIntoView({block:'start'})
    }
    if(!confirm('恢复默认名称和图标？'))return
    try{
      await api('/inventory/item-custom','PUT',{original:t.dataset.reset,name:'',clear_icon:true})
      navigate('items')
    }catch(x){notify(x.message)}
  }
}
