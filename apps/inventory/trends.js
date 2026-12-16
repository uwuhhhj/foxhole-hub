import {$, api, modal, esc, notify} from './ui.js'

const W=900, H=300, PAD={l:56,r:16,t:16,b:34}
const ranges=[[2,'2 天'],[3,'3 天'],[7,'7 天'],[15,'15 天'],[30,'30 天'],[90,'90 天'],[3650,'全部']]
const fmt=(t,long)=>{
  const d=new Date(t), p=n=>String(n).padStart(2,'0')
  return long?`${p(d.getMonth()+1)}-${p(d.getDate())}`:`${p(d.getHours())}:${p(d.getMinutes())}`
}

// 阶梯曲线：每个点的数量保持到下一个点。末尾补到当前时刻。
export function chart(points,now=Date.now()){
  if(!points.length)return '<p class="muted empty">所选范围内没有记录</p>'
  const pts=[...points.map(([t,q])=>[+new Date(t),q])]
  const start=pts[0][0], end=Math.max(now,pts.at(-1)[0]+1)
  pts.push([end,pts.at(-1)[1]])
  const max=Math.max(1,...pts.map(p=>p[1]))*1.1
  const x=t=>PAD.l+(t-start)/(end-start||1)*(W-PAD.l-PAD.r)
  const y=q=>H-PAD.b-q/max*(H-PAD.t-PAD.b)
  let path=`M${x(pts[0][0]).toFixed(1)},${y(pts[0][1]).toFixed(1)}`
  for(let i=1;i<pts.length;i++)path+=`H${x(pts[i][0]).toFixed(1)}V${y(pts[i][1]).toFixed(1)}`
  const area=`${path}V${y(0)}H${x(start)}Z`
  const long=end-start>3*864e5
  const grid=[0,.25,.5,.75,1].map(f=>{const q=Math.round(max*f);return `<line class="grid" x1="${PAD.l}" x2="${W-PAD.r}" y1="${y(q)}" y2="${y(q)}"/>
    <text class="axis" x="${PAD.l-8}" y="${y(q)+4}" text-anchor="end">${q.toLocaleString()}</text>`}).join('')
  const ticks=[0,.25,.5,.75,1].map(f=>{const t=start+(end-start)*f;return `<text class="axis" x="${x(t)}" y="${H-10}" text-anchor="middle">${fmt(t,long)}</text>`}).join('')
  const step=Math.ceil(points.length/90)
  const dots=points.filter((_,i)=>i%step===0||i===points.length-1).map(([t,q])=>`<circle class="dot" cx="${x(+new Date(t))}" cy="${y(q)}" r="3"><title>${new Date(t).toLocaleString('zh-CN',{hour12:false})}　${q.toLocaleString()}</title></circle>`).join('')
  return `<svg class="trend" viewBox="0 0 ${W} ${H}" role="img" aria-label="库存趋势">${grid}${ticks}
    <path class="area" d="${area}"/><path class="line" d="${path}"/>${dots}</svg>`
}

function stats(points){
  if(!points.length)return ''
  const qs=points.map(p=>p[1]), delta=qs.at(-1)-qs[0]
  return `<div class="stats"><span>当前 <b>${qs.at(-1).toLocaleString()}</b></span><span>最高 <b>${Math.max(...qs).toLocaleString()}</b></span>
    <span>最低 <b>${Math.min(...qs).toLocaleString()}</b></span><span>区间变化 <b class="${delta>0?'up':delta<0?'down':''}">${delta>0?'+':''}${delta.toLocaleString()}</b></span></div>`
}

export function showTrend(name){
  modal('库存趋势 · '+name,`<div class="tools"><select id="range" aria-label="时间范围">${ranges.map(([d,l])=>`<option value="${d}" ${d===30?'selected':''}>${l}</option>`).join('')}</select>
    <label class="check"><input type="checkbox" id="legacy">显示旧站曲线</label></div><div id="trend"><p class="muted">读取中…</p></div>
    <p class="muted">全团正常和暂停仓库的合计，箱装与散装按同一物品合并。旧站曲线为迁移前的只读记录，口径不同，单独显示。</p>`,null,true)
  const render=async()=>{
    const days=Number($('#range').value)
    try{
      const data=await api('/inventory/trends?item='+encodeURIComponent(name)+'&days='+days)
      if(!$('#trend'))return
      const cutoff=Date.now()-days*864e5
      const legacy=$('#legacy').checked?data.legacy.filter(([t])=>days>=3650||t>=cutoff).map(([t,q])=>[t,q]):[]
      $('#trend').innerHTML=`${stats(data.points)}${chart(data.points)}
        ${$('#legacy').checked?`<h3 class="sub-head">旧站曲线</h3>${legacy.length?stats(legacy)+chart(legacy,legacy.at(-1)[0]):'<p class="muted">所选范围内没有旧站记录</p>'}`:''}`
    }catch(e){notify(e.message)}
  }
  $('#range').onchange=$('#legacy').onchange=render
  render()
}

