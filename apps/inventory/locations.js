import {api, dialog, modal, notify, foot, esc, options, types, warehouse, admin} from './ui.js'

/** 地点标签四选一，决定仓库归哪一类：前线、中转、后勤计入总库存，其他只供明细查询。旧的「临时」等标签已由 025 迁移改为其他。 */
export const TIERS=['后勤','中转','前线','其他']
export const tierField=(value='其他')=>{
  const now=TIERS.includes(value)?value:'其他'
  return `<label>地点标签<select name="tier" required>${TIERS.map(t=>`<option value="${t}" ${t===now?'selected':''}>${t}</option>`).join('')}</select></label>`
}

export function editLocation(loc,done){
  modal('编辑地点',`<form><div class="grid">
    <label>地区<input name="region" required maxlength="180" value="${esc(loc.region)}"></label>
    <label>城镇<input name="town" required maxlength="180" value="${esc(loc.town)}"></label>
    <label>设施<input name="structure" required maxlength="180" value="${esc(loc.structure)}"></label>
    ${tierField(loc.tier)}</div>
    <p class="sub">修改后，此地点下的 ${loc.warehouses} 个仓库都会显示新的位置。游戏表头按新名称匹配仓库。</p>
    ${foot('保存地点')}</form>`,async values=>{
      await api('/inventory/locations/'+encodeURIComponent(loc.id),'PUT',{...values,version:loc.version})
      dialog.close()
      notify('地点已更新。')
      done()
    })
}

export function removeLocation(loc,done){
  modal('删除地点',`<form><p>删除空地点「${esc([loc.region,loc.town,loc.structure].join(' / '))}」？此操作不可撤销，之后导入同名表头会重新创建。</p>
    ${foot('确认删除')}</form>`,async()=>{
      await api('/inventory/locations/'+encodeURIComponent(loc.id)+'?version='+loc.version,'DELETE')
      dialog.close()
      notify('地点已删除。')
      done()
    })
}

export function locationNote(loc,done){
  modal('地点备注',`<form><label>${esc([loc.region,loc.town,loc.structure].join(' / '))}
    <textarea name="note" maxlength="2000" rows="5">${esc(loc.note)}</textarea></label>
    <p class="sub">所有成员可见。留空即清除。</p>${foot('保存备注')}</form>`,async({note})=>{
      await api('/inventory/locations/'+encodeURIComponent(loc.id)+'/note','PATCH',{note,version:loc.version})
      dialog.close()
      done()
    })
}

export function mapNote(region,current,done){
  modal('地图备注 · '+region,`<form><label>备注
    <textarea name="note" maxlength="2000" rows="5">${esc(current?.note)}</textarea></label>
    <p class="sub">记录整张地图的情况，所有成员可见。留空即清除。</p>${foot('保存备注')}</form>`,async({note})=>{
      await api('/inventory/map-notes/'+encodeURIComponent(region),'PUT',{note,version:current?.version||0})
      dialog.close()
      done()
    })
}

export async function editWarehouse(w,done){
  const places=(await api('/inventory/locations')).map(l=>[l.id,[l.region,l.town,l.structure].join(' / ')])
  const choices=Object.entries(types).filter(([k])=>admin()||k!=='Public')
  modal('编辑仓库 · '+w.name,`<form>
    <label>仓库名<input name="name" required maxlength="180" value="${esc(w.name)}"></label>
    <label>仓库类型<select name="access">${options(choices,w.access)}</select></label>
    <label>所属地点<select name="location_id">${options(places,w.location_id)}</select></label>
    <p class="sub">库存和采集时间保持不变。要新建地点，请先用游戏表头或「新建仓库」创建。</p>
    ${foot('保存仓库')}</form>`,async values=>{
      const saved=await api(warehouse(w.id),'PATCH',{...values,version:w.version})
      dialog.close()
      notify('仓库信息已更新 · v'+saved.version)
      done(saved)
    })
}
