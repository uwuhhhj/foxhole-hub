// 炮击：自己写距离和方位角，或者关注另一个人写的，在置顶小窗里用大字显示。
import {$, state, api, esc, notify, title} from './ui.js'
import {openPinned} from './pinned.js'

const EVERY=2000, OLD=300
let list=[], got=0, broken=false, win=null, timer=null, timerIn=null
// 关注的是谁的：'' 为自己写的，否则为对方那条的编号。
let follow=localStorage.getItem('aim-follow')||'', followName=localStorage.getItem('aim-name')||''
// 关注对象上一次的数值，用来显示改了多少。
let last=null, shift=null

const pinnedOpen=()=>!!win&&!win.closed
const own=()=>list.find(a=>a.mine), target=()=>follow?list.find(a=>String(a.id)===follow):own()
const deg=n=>n.toFixed(1), metres=n=>String(+n.toFixed(1))
const signed=(n,unit)=>n?`${n>0?'+':'−'}${+Math.abs(n).toFixed(1)}${unit}`:''
const compass=n=>['北','东北','东','东南','南','西南','西','西北'][Math.round(n/45)%8]
const aged=a=>a.age+Math.floor((Date.now()-got)/1000)
const ago=s=>s<60?`${s} 秒前`:s<3600?`${Math.floor(s/60)} 分钟前`:`${Math.floor(s/3600)} 小时前`

function accept(next){
  list=next;got=Date.now();broken=false
  const a=target()
  if(a&&last?.id===a.id&&last.version!==a.version){
    // 方位角的变化取较短的一侧，例如 359 到 1 是 +2。
    const turn=((a.azimuth-last.azimuth+540)%360)-180
    shift={distance:a.distance-last.distance,azimuth:turn}
  }else if(last?.id!==a?.id)shift=null
  last=a||null
}
async function pull(){
  try{accept(await api('/aims'))}catch{broken=true}
  draw()
}
/** 小窗开着就用小窗的定时器，主页面切到后台也不会变慢。两处都不看时停止读取。 */
function tick(){
  if(timer)timerIn?.clearTimeout(timer)
  timer=null
  if(!state.user||state.page!=='aim'&&!pinnedOpen())return
  timerIn=pinnedOpen()?win:window
  timer=timerIn.setTimeout(async()=>{if(pinnedOpen()||!document.hidden)await pull();tick()},EVERY)
}
function setFollow(id){
  follow=id;followName=list.find(a=>String(a.id)===id)?.game_name||''
  localStorage.setItem('aim-follow',follow);localStorage.setItem('aim-name',followName)
  last=target()||null;shift=null
  draw()
}

/* 显示部分：主页面和小窗共用 */
function reading(){
  const a=target()
  if(!a)return `<p class="aim-none">${follow?`${esc(followName||'对方')}现在没有写，或者已经撤下。`:'还没有写。填好距离和方位角后发送。'}</p>`
  const old=aged(a)
  const change=(v,unit)=>signed(v,unit)?`<em>${signed(v,unit)}</em>`:''
  return `<div class="aim-read" data-version="${a.id}:${a.version}"><div><small>距离</small><b>${metres(a.distance)}<i>米</i></b>${change(shift?.distance,' 米')}</div>
    <div><small>方位角</small><b>${deg(a.azimuth)}<i>°</i></b>${change(shift?.azimuth,'°')||`<span>${compass(a.azimuth)}</span>`}</div></div>
    ${a.note?`<p class="aim-note">${esc(a.note)}</p>`:''}<p class="aim-age ${old>OLD?'aim-old':''}">${ago(old)}更新</p>`
}
const form=()=>`<form class="aim-form" data-send>
  ${[['distance','距离','米',5000,[-25,-5,5,25]],['azimuth','方位角','°',360,[-5,-1,1,5]]].map(([name,label,unit,max,steps])=>`<label>${label}（${unit}）<input name="${name}" type="number" inputmode="decimal" min="0" max="${max}" step="0.1" required></label>
  <div class="aim-steps" role="group" aria-label="微调${label}">${steps.map(n=>`<button type="button" data-nudge="${name}" data-by="${n}">${n>0?'+':'−'}${Math.abs(n)}</button>`).join('')}</div>`).join('')}
  <label>备注<input name="note" maxlength="60" placeholder="例如：2 号碉堡，可不填"></label>
  <div class="aim-send"><button type="button" data-clear>撤下</button><button class="primary">发送</button></div></form>`
const roots=()=>[state.page==='aim'&&$('#aim'),pinnedOpen()&&win.document.querySelector('main')].filter(Boolean)
/** 没在改的表单跟着最新数值走；正在改的不动。 */
function fill(root,force){
  const f=root.querySelector('[data-send]'), a=own()
  if(!f||f.dataset.dirty&&!force)return
  for(const k of ['distance','azimuth','note'])f.elements[k].value=a?(k==='note'?a.note:k==='azimuth'?deg(a.azimuth):metres(a.distance)):''
  delete f.dataset.dirty
  f.querySelector('[data-clear]').hidden=!a
}
function put(root,q,html){
  const el=root.querySelector(q)
  if(el&&el.innerHTML!==html)el.innerHTML=html
}
function draw(){
  for(const root of roots()){
    const before=root.querySelector('.aim-read')?.dataset.version, box=root.querySelector('.aim-now')
    if(box){
      box.innerHTML=`${broken?'<p class="aim-broken" role="alert">连接断开，数字可能过时</p>':''}${reading()}`
      const now=box.querySelector('.aim-read')
      if(before&&now&&before!==now.dataset.version)now.classList.add('aim-fresh')
    }
    const options=`<option value="">我自己写的</option>${list.filter(a=>!a.mine).map(a=>`<option value="${a.id}">${esc(a.game_name)}${a.note?'，'+esc(a.note):''}</option>`).join('')}${
      follow&&!list.some(a=>String(a.id)===follow)?`<option value="${esc(follow)}">${esc(followName)}（没有写）</option>`:''}`
    const select=root.querySelector('[data-follow-select]')
    if(select&&select.dataset.html!==options){select.innerHTML=options;select.dataset.html=options}
    if(select)select.value=follow
    const edit=root.querySelector('.aim-edit')
    if(edit)edit.hidden=!!follow
    put(root,'.aim-list',list.filter(a=>!a.mine).map(a=>{
      const on=String(a.id)===follow
      return `<li class="${on?'on':''}"><span><strong>${esc(a.game_name)}</strong><small>${esc(a.note)}</small></span><b>${metres(a.distance)} 米</b><b>${deg(a.azimuth)}°</b><small>${ago(aged(a))}</small><button data-follow="${on?'':a.id}" aria-pressed="${on}">${on?'取消关注':'关注'}</button></li>`
    }).join('')||'<li class="aim-none">现在没有其他人写。</li>')
    fill(root)
  }
}

async function send(f){
  const v=f.elements, body={distance:+v.distance.value,azimuth:+v.azimuth.value,note:v.note.value.trim()}
  try{accept(await api('/aims/me','PUT',body));delete f.dataset.dirty;for(const r of roots())fill(r,true)}
  catch(e){broken=true;notify(e.message)}
  draw()
}
async function click(e){
  const b=e.target.closest('button'), d=b?.dataset
  if(!d)return
  if('pin' in d)return pin()
  if('follow' in d)return setFollow(d.follow)
  if('clear' in d){
    try{accept(await api('/aims/me','DELETE'));for(const r of roots())fill(r,true)}catch(x){notify(x.message)}
    return draw()
  }
  if(!d.nudge)return
  // 微调直接发送；另一个数还没填时只改输入框。
  const f=b.form, input=f.elements[d.nudge], next=(+input.value||0)+ +d.by
  input.value=d.nudge==='azimuth'?deg((next+360)%360):metres(Math.min(5000,Math.max(0,next)))
  f.dataset.dirty='1'
  if(f.checkValidity())send(f)
}
function listen(root){
  root.onclick=click
  root.onsubmit=e=>{e.preventDefault();send(e.target)}
  root.oninput=e=>{const f=e.target.closest('[data-send]');if(f)f.dataset.dirty='1'}
  root.onchange=e=>{if('followSelect' in e.target.dataset)setFollow(e.target.value)}
}
const chooser='<select data-follow-select aria-label="显示谁写的"></select>'
async function pin(){
  if(pinnedOpen())return win.focus()
  const opened=await openPinned({title:'距离和方位角',className:'aim-mini',width:320,height:400,onClose:()=>{if(win===opened){win=null;tick()}}})
  if(!opened)return
  win=opened
  const main=win.document.querySelector('main')
  main.innerHTML=`${chooser}<div class="aim-now"></div><div class="aim-edit">${form()}</div>`
  listen(main)
  draw()
  tick()
}
document.addEventListener('signed-out',()=>{if(pinnedOpen())win.close();win=null;list=[];last=shift=null})

export async function aim(show){
  accept(await api('/aims'))
  if(!show(title('FIRE CONTROL','炮击','写下距离和方位角，其他人可以关注；打开小窗后边玩边看。','<button class="primary" data-pin>打开置顶小窗</button>')+
    `<div id="aim"><section class="aim-card"><h2>小窗显示${chooser}</h2><div class="aim-now"></div></section>
      <section class="aim-card"><h2>我写的</h2>${form()}</section>
      <section class="aim-card aim-wide"><h2>其他人写的</h2><ul class="aim-list"></ul></section></div>
    <p class="muted">小窗要置顶在游戏上面，游戏需用无边框窗口模式。超过 12 小时没更新的不再显示。</p>`))return
  listen($('#aim'))
  document.querySelector('.title [data-pin]').onclick=pin
  draw()
  tick()
}
