// 地点弹窗：地区底图上标出一个地点和附近的建筑。底图在 /game/maps/，建筑位置由本站接口转自官方 War API。
import {api, dialog, modal, esc} from './ui.js'
import {loadJson} from './game.js'

export const kinds={seaport:'海港',depot:'仓库',refinery:'精炼厂',mpf:'大规模生产工厂',factory:'工厂'}
const builtAs={海港:'seaport',仓库:'depot'}
// 地区图实际约 2184 × 1890 米，由官方接口的地图范围换算。
const METERS=[2184,1890]
const gap=(a,b)=>Math.hypot((a.x-b.x)*METERS[0],(a.y-b.y)*METERS[1])
const nearest=(list,p)=>[...list].sort((a,b)=>gap(a,p)-gap(b,p))[0]
const winds=['东','东南','南','西南','西','西北','北','东北']
const way=(from,to)=>winds[(Math.round(Math.atan2((to.y-from.y)*METERS[1],(to.x-from.x)*METERS[0])/(Math.PI/4))+8)%8]
const about=m=>m<1000?`${Math.max(10,Math.round(m/10)*10)} 米`:`${(m/1000).toFixed(1)} 公里`
const key=s=>String(s).toLowerCase().replace(/[^a-z]/g,'')

/** 地区名对应的底图；接受显示名、官方代号和存档里的写法，不认识的返回空。 */
async function regionOf(name){
  const [index,names]=await Promise.all([loadJson('maps/index.json'),loadJson('regions.json')])
  const shown=index.regions[name]?name:names.loose[key(name)]||Object.keys(index.regions).find(r=>key(r)===key(name))
  return index.regions[shown]&&{...index.regions[shown],name:shown}
}

/** 打开地点弹窗。w 是仓库（用它的地点），focus 为空时看地点本身，否则看离它最近的那类建筑；names 是同一地点的仓库名。 */
export async function openMap(w,focus='',names=[]){
  const map=await regionOf(w.region)
  if(!map)throw Error('没有「'+w.region+'」的地图。')
  const found=await api(`/maps/${map.hex}/structures`).catch(()=>null)
  // 敌方建筑用不了，不参与查找。
  const built=(found?.items||[]).filter(s=>s.team!=='WARDENS')
  const label=map.towns.find(t=>t[0].toLowerCase()===w.town.toLowerCase()), town=label&&{x:label[2],y:label[3]}
  const same=built.filter(s=>s.kind===builtAs[w.structure])
  const home=w.x!=null?{x:w.x,y:w.y}:town&&same.length?nearest(same,town):town||{x:.5,y:.5}
  const near=Object.fromEntries(Object.keys(kinds).filter(k=>k!==builtAs[w.structure]).map(k=>[k,nearest(built.filter(s=>s.kind===k),home)]))
  let at=focus, wide=false
  const draw=()=>{
    const p=at&&near[at]||home, [W,H]=map.size, far=gap(home,p)
    // 近看时把地点和目标都放进画面；字号按画面缩放，保持屏幕上约 13 像素。
    const w0=wide?W:Math.min(W,Math.max(innerWidth<700?260:380,far/METERS[0]*W*2.2)), h0=w0*H/W
    const mid=at&&far?{x:(home.x+p.x)/2,y:(home.y+p.y)/2}:p
    const x0=Math.min(W-w0,Math.max(0,mid.x*W-w0/2)), y0=Math.min(H-h0,Math.max(0,mid.y*H-h0/2))
    const px=w0/Math.min(690,innerWidth*.94-36), size=28*px
    const pin=(s,on)=>`<g opacity="${on||s.team!=='WARDENS'?1:.5}">${on?`<circle cx="${s.x*W}" cy="${s.y*H}" r="${22*px}" fill="#171a19" fill-opacity=".75" stroke="#dfb04f" stroke-width="${3*px}"/>`:''}<image href="/game/maps/${s.kind}.webp" x="${s.x*W-size/2}" y="${s.y*H-size/2}" width="${size}" height="${size}"><title>${kinds[s.kind]}</title></image></g>`
    const text=([name,major,x,y])=>wide&&!major&&name!==label?.[0]?'':`<text x="${x*W}" y="${y*H+26*px}" font-size="${(major?14:13)*px}" font-weight="${major?700:500}" text-anchor="middle" fill="#171a19" stroke="#e6dcc3" stroke-width="${3*px}" paint-order="stroke">${esc(name)}</text>`
    const mark=at?{...p,kind:at}:{...p,kind:builtAs[w.structure]||'depot'}
    dialog.querySelector('.atlas').innerHTML=`<svg viewBox="${x0} ${y0} ${w0} ${h0}" role="img" aria-label="${esc(map.name)}地图">
        <image href="/game/maps/${map.image}" width="${W}" height="${H}"/>${map.towns.map(text).join('')}
        ${built.filter(s=>gap(s,p)>1).map(s=>pin(s)).join('')}${at?pin({...home,kind:builtAs[w.structure]||'depot'}):''}${pin(mark,true)}</svg>
      <div class="picks">${[['',w.short],...Object.entries(near).filter(([,s])=>s).map(([k])=>[k,kinds[k]])].map(([k,t])=>`<button data-at="${k}" aria-pressed="${at===k}">${esc(t)}</button>`).join('')}<button class="quiet" data-wide>${wide?'放大附近':'看整张地图'}</button></div>
      <p>${at?near[at]?`离 ${esc(w.short)} 最近的${kinds[at]}，在它的${way(home,p)}边约 ${about(far)}。`:`${esc(map.name)} 没有我方的${kinds[at]}，要到别的地区找。`
        :`${w.short===w.place?`这座${esc(w.structure)}`:`${esc(w.short)}就是 ${esc(map.name)} 的${esc(w.structure)}，`}在 ${esc(w.town)} 附近。${names.length?`我们的仓库：${names.map(esc).join('、')}。`:''}`}</p>
      <small>${found?'':'现在读不到建筑位置，只显示城镇。'}${found?.stale?`建筑位置是 ${new Date(found.at).toLocaleString('zh-CN',{hour12:false})} 的。`:''}${!at&&w.x==null&&found?'位置按城镇推断，下次导入带坐标的库存后会更准。':''}地图来自 Siege Camp 的 <a href="https://github.com/clapfoot/warapi" target="_blank" rel="noopener">War API</a>，CC BY-NC 4.0，已转换格式。</small>`
    dialog.querySelectorAll('[data-at]').forEach(b=>b.onclick=()=>{at=b.dataset.at;draw()})
    dialog.querySelector('[data-wide]').onclick=()=>{wide=!wide;draw()}
  }
  modal(`${w.short} · ${map.name}`,'<div class="hub atlas"></div>',null,true)
  draw()
}
