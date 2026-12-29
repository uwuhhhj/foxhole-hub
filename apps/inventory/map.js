// 地图弹窗：看一个地点和附近的建筑，以及可复用的地图标记（一张地区图加若干编号红圈）的选点和查看。底图在 /game/maps/，建筑位置由本站接口转自官方 War API。
import {api, dialog, modal, esc} from './ui.js'
import {loadJson} from './game.js'

export const kinds={seaport:'海港',depot:'储备站',refinery:'精炼厂',mpf:'大规模生产工厂',factory:'工厂'}
const builtAs={海港:'seaport',储备站:'depot'}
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

const CREDIT='地图来自 Siege Camp 的 <a href="https://github.com/clapfoot/warapi" target="_blank" rel="noopener">War API</a>，CC BY-NC 4.0，已转换格式。'
// 敌方建筑用不了，不显示。
const structures=hex=>api(`/maps/${hex}/structures`).then(found=>({...found,items:found.items.filter(s=>s.team!=='WARDENS')})).catch(()=>null)
/** 画面里 1 个屏幕像素对应的底图单位，图标和字号按它换算，缩放后大小不变。 */
const unit=w0=>w0/Math.min(690,innerWidth*.94-36)
const townText=(map,[name,major,x,y],px)=>`<text x="${x*map.size[0]}" y="${y*map.size[1]+26*px}" font-size="${(major?14:13)*px}" font-weight="${major?700:500}" text-anchor="middle" fill="#171a19" stroke="#e6dcc3" stroke-width="${3*px}" paint-order="stroke">${esc(name)}</text>`
function pin(map,s,px,on){
  const x=s.x*map.size[0], y=s.y*map.size[1], size=28*px
  return `<g>${on?`<circle cx="${x}" cy="${y}" r="${22*px}" fill="#171a19" fill-opacity=".75" stroke="#dfb04f" stroke-width="${3*px}"/>`:''}<image href="/game/maps/${s.kind}.webp" x="${x-size/2}" y="${y-size/2}" width="${size}" height="${size}"><title>${kinds[s.kind]}</title></image></g>`
}
const ring=(map,p,n,px)=>`<g data-ring="${n}"><circle cx="${p.x*map.size[0]}" cy="${p.y*map.size[1]}" r="${17*px}" fill="#e5352b" fill-opacity=".22" stroke="#e5352b" stroke-width="${3.5*px}"/><text x="${p.x*map.size[0]}" y="${p.y*map.size[1]+5.5*px}" font-size="${16*px}" font-weight="700" text-anchor="middle" fill="#fff" stroke="#7d120c" stroke-width="${3*px}" paint-order="stroke">${n+1}</text></g>`
const sheet=(map,[x0,y0,w0,h0],inner)=>`<svg viewBox="${x0} ${y0} ${w0} ${h0}" role="img" aria-label="${esc(map.name)}地图"><image href="/game/maps/${map.image}" width="${map.size[0]}" height="${map.size[1]}"/>${inner}</svg>`
/** 以 mid 为中心、宽 w0 的画面，不超出底图。 */
function frame(map,mid,w0){
  const [W,H]=map.size, h0=w0*H/W
  return [Math.min(W-w0,Math.max(0,mid.x*W-w0/2)),Math.min(H-h0,Math.max(0,mid.y*H-h0/2)),w0,h0]
}
async function regionByHex(hex){
  const {regions}=await loadJson('maps/index.json'), name=Object.keys(regions).find(r=>regions[r].hex===hex)
  if(!name)throw Error('没有这个地区的地图。')
  return {...regions[name],name}
}
/** 一个点在哪：离最近的城镇多远。 */
function whereabouts(map,p){
  const towns=map.towns.map(([name,,x,y])=>({name,x,y})), t=towns.length&&nearest(towns,p)
  return !t?'':gap(t,p)<60?`${t.name}`:`${t.name} ${way(t,p)}边约 ${about(gap(t,p))}`
}

/** 查看地图标记。mark 是 {hex, label, points:[{x,y}]}。 */
export async function showMark(mark,title){
  const map=await regionByHex(mark.hex), found=await structures(mark.hex), [W,H]=map.size, pts=mark.points
  const xs=pts.map(p=>p.x), ys=pts.map(p=>p.y), box=k=>[Math.min(...k),Math.max(...k)], [l,r]=box(xs), [t,b]=box(ys)
  const near=Math.min(W,Math.max(innerWidth<700?300:420,(r-l)*W*1.5,(b-t)*W*1.5))
  let wide=near>W*.85, focus=-1
  const draw=()=>{
    const w0=wide?W:near, px=unit(w0), view=focus>=0&&!wide?pts[focus]:{x:(l+r)/2,y:(t+b)/2}
    dialog.querySelector('.atlas').innerHTML=sheet(map,frame(map,view,w0),map.towns.filter(x=>!wide||x[1]).map(x=>townText(map,x,px)).join('')+(found?.items||[]).map(s=>pin(map,s,px)).join('')+pts.map((p,n)=>ring(map,p,n,px)).join(''))
      +`<ol class="picks">${pts.map((p,n)=>`<li><button data-at="${n}" aria-pressed="${focus===n}"><b>${n+1}</b> ${esc(whereabouts(map,p))}</button></li>`).join('')}</ol>
      <small><button class="quiet" data-wide>${wide?'放大标记':'看整张地图'}</button>${CREDIT}</small>`
    dialog.querySelectorAll('[data-at]').forEach(b=>b.onclick=()=>{focus=focus===+b.dataset.at?-1:+b.dataset.at;wide=false;draw()})
    dialog.querySelector('[data-wide]').onclick=()=>{wide=!wide;focus=-1;draw()}
  }
  modal(`${title?title+' · ':''}${map.name}`,'<div class="hub atlas"></div>',null,true)
  draw()
}

/** 选一个地图标记：先选地区，再点图加红圈，点红圈删除，可写一句简短说明。返回新标记；清空后确定返回 null，直接关闭返回 undefined。 */
export async function pickMark(mark,start){
  const {regions}=await loadJson('maps/index.json'), names=Object.keys(regions).sort(), LIMIT=20
  const from=mark?await regionByHex(mark.hex):await regionOf(start||'')
  let map=from||{...regions[names[0]],name:names[0]}, found=null
  // 换地区再换回来时，之前点的圈还在。
  const placed=new Map(mark?[[mark.hex,[...mark.points]]]:[]), pts=()=>placed.get(map.hex)||placed.set(map.hex,[]).get(map.hex)
  modal(mark?'修改地图标记':'加地图标记',`<div class="hub atlas"><div class="picks"><select aria-label="地区">${names.map(n=>`<option ${n===map.name?'selected':''}>${esc(n)}</option>`).join('')}</select><span></span><button class="quiet" data-clear>清空</button><button class="solid" data-done>确定</button></div><input data-label maxlength="30" aria-label="标记说明" placeholder="说明，可以不填，例如：取货点" value="${esc(mark?.label||'')}"><div data-sheet></div><small>点地图加红圈，点红圈删掉，最多 ${LIMIT} 个。${CREDIT}</small></div>`,null,true)
  const $=s=>dialog.querySelector(s)
  const draw=()=>{
    const [W,H]=map.size, px=unit(W)
    $('[data-sheet]').innerHTML=sheet(map,[0,0,W,H],map.towns.map(x=>townText(map,x,px*(x[1]?1:.85))).join('')+(found?.items||[]).map(s=>pin(map,s,px)).join('')+pts().map((p,n)=>ring(map,p,n,px)).join(''))
    $('.picks span').textContent=pts().length?`${pts().length} 个红圈`:'还没有红圈'
  }
  const open=async()=>{
    found=null;draw()
    const at=map.hex, got=await structures(at)
    if(dialog.open&&at===map.hex&&$('[data-sheet]')){found=got;draw()}
  }
  $('select').onchange=e=>{map={...regions[e.target.value],name:e.target.value};open()}
  $('[data-clear]').onclick=()=>{pts().length=0;draw()}
  $('[data-sheet]').onclick=e=>{
    const svg=e.target.closest('svg'), old=e.target.closest('[data-ring]')
    if(!svg)return
    if(old)pts().splice(+old.dataset.ring,1)
    else{
      const at=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse()), p={x:+(at.x/map.size[0]).toFixed(4),y:+(at.y/map.size[1]).toFixed(4)}
      // 六边形外面是黑边，不能标。
      if(Math.abs(p.y-.5)>.5||Math.abs(p.x-.5)>.5-Math.abs(p.y-.5)/2||pts().length>=LIMIT)return
      pts().push(p)
    }
    draw()
  }
  open()
  return new Promise(resolve=>{
    dialog.addEventListener('close',()=>resolve(undefined),{once:true})
    $('[data-done]').onclick=()=>{resolve(pts().length?{hex:map.hex,label:$('[data-label]').value.trim(),points:pts()}:null);dialog.close()}
  })
}

/** 打开地点弹窗。w 是仓库（用它的地点），focus 为空时看地点本身，否则看离它最近的那类建筑；names 是同一地点的仓库名。 */
export async function openMap(w,focus='',names=[]){
  const map=await regionOf(w.region)
  if(!map)throw Error('没有「'+w.region+'」的地图。')
  const found=await structures(map.hex), built=found?.items||[]
  const label=map.towns.find(t=>t[0].toLowerCase()===w.town.toLowerCase()), town=label&&{x:label[2],y:label[3]}
  const same=built.filter(s=>s.kind===builtAs[w.structure])
  const home=w.x!=null?{x:w.x,y:w.y}:town&&same.length?nearest(same,town):town||{x:.5,y:.5}
  const near=Object.fromEntries(Object.keys(kinds).filter(k=>k!==builtAs[w.structure]).map(k=>[k,nearest(built.filter(s=>s.kind===k),home)]))
  let at=focus, wide=false
  const draw=()=>{
    const p=at&&near[at]||home, W=map.size[0], far=gap(home,p)
    // 近看时把地点和目标都放进画面；字号按画面缩放，保持屏幕上约 13 像素。
    const w0=wide?W:Math.min(W,Math.max(innerWidth<700?260:380,far/METERS[0]*W*2.2)), px=unit(w0)
    const mid=at&&far?{x:(home.x+p.x)/2,y:(home.y+p.y)/2}:p
    const shown=t=>!wide||t[1]||t[0]===label?.[0]
    const mark=at?{...p,kind:at}:{...p,kind:builtAs[w.structure]||'depot'}
    dialog.querySelector('.atlas').innerHTML=sheet(map,frame(map,mid,w0),map.towns.filter(shown).map(t=>townText(map,t,px)).join('')
      +built.filter(s=>gap(s,p)>1).map(s=>pin(map,s,px)).join('')+(at?pin(map,{...home,kind:builtAs[w.structure]||'depot'},px):'')+pin(map,mark,px,true))+`
      <div class="picks">${[['',w.short],...Object.entries(near).filter(([,s])=>s).map(([k])=>[k,kinds[k]])].map(([k,t])=>`<button data-at="${k}" aria-pressed="${at===k}">${esc(t)}</button>`).join('')}<button class="quiet" data-wide>${wide?'放大附近':'看整张地图'}</button></div>
      <p>${at?near[at]?`离 ${esc(w.short)} 最近的${kinds[at]}，在它的${way(home,p)}边约 ${about(far)}。`:`${esc(map.name)} 没有我方的${kinds[at]}，要到别的地区找。`
        :`${w.short===w.place?`这座${esc(w.structure)}`:`${esc(w.short)}就是 ${esc(map.name)} 的${esc(w.structure)}，`}在 ${esc(w.town)} 附近。${names.length?`我们的仓库：${names.map(esc).join('、')}。`:''}`}</p>
      <small>${found?'':'现在读不到建筑位置，只显示城镇。'}${found?.stale?`建筑位置是 ${new Date(found.at).toLocaleString('zh-CN',{hour12:false})} 的。`:''}${!at&&w.x==null&&found?'位置按城镇推断，下次导入带坐标的库存后会更准。':''}${CREDIT}</small>`
    dialog.querySelectorAll('[data-at]').forEach(b=>b.onclick=()=>{at=b.dataset.at;draw()})
    dialog.querySelector('[data-wide]').onclick=()=>{wide=!wide;draw()}
  }
  modal(`${w.short} · ${map.name}`,'<div class="hub atlas"></div>',null,true)
  draw()
}
