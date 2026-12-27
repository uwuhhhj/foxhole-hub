// 「卫星」页，登录 CASE 侦察地图：成员粘贴或填写本人在 CASE 网站得到的验证码，核对是哪个浏览器在等待后再确认。管理员另可核对差异、同步和首次导入。
import {$, api, admin, notify, title, esc, time, showError} from './ui.js'

const triggers={auto:'定时同步',manual:'手动同步',init:'首次导入'}
const SLOW={timeout:90000}
const names=(label,list)=>list.length?`<details><summary>${label} ${list.length} 人</summary><p>${list.map(esc).join('、')}</p></details>`:`<p>${label} 0 人</p>`
const counts=r=>`合格 ${r.eligible} 人 · CASE 现有 ${r.remote} 人 · 一致 ${r.unchanged} 人`
const reportHtml=r=>`<p>${counts(r)}</p>${names('新增',r.add)}${names('移除',r.remove)}${names('改名',r.update)}
  ${r.warnings.map(w=>`<p class="error">${esc(w)}</p>`).join('')}`

function lastHtml(last){
  if(!last)return '<p class="muted">服务启动后还没有同步过。</p>'
  return `<p><b>${last.code?'已停止':'已上传并核对一致'}</b> · ${triggers[last.trigger]} · ${time(last.at)}</p>
    ${last.reasons.map(x=>`<p class="error">${esc(x)}</p>`).join('')}${last.code&&!last.reasons.length?`<p class="error">${esc(last.code)}</p>`:''}
    ${last.report?`<p>${last.code==='case_mismatch'?'上传后':'同步前'}：${counts(last.report)} · 新增 ${last.report.add.length} · 移除 ${last.report.remove.length} · 改名 ${last.report.update.length}</p>`:''}`
}

function country(code){
  try{return code&&new Intl.DisplayNames(['zh-CN'],{type:'region'}).of(code)}catch{return ''}
}
const ago=s=>s<60?`${s} 秒前`:`${Math.floor(s/60)} 分钟前`
// 验证码为 8 位字母或数字，中间可有横线。整段就是验证码，或文字里带 K7QM-4X2P 这种写法时才认。
const codeIn=text=>(text.trim().match(/^[a-z0-9]{4}[\s-]?[a-z0-9]{4}$/i)||text.match(/\b[A-Z0-9]{4}-[A-Z0-9]{4}\b/)||[''])[0]
const step=(n,heading,body)=>`<li><b class="sat-no">${n}</b><div><h3>${heading}</h3>${body}</div></li>`

const loginHtml=host=>`<ol class="sat-steps" id="case-steps">
  ${step(1,'去 CASE 拿验证码',`<p>点中间的<b>「使用军团网站登录」</b>，不要点小黑盒或 Discord。页面会显示一个 8 位验证码，复制它。</p><p>英文页面上的按钮是「Sign in with your group's website」。</p>
    <a class="sat-open" href="${esc(host)}" target="_blank" rel="noopener">打开 CASE ↗</a>`)}
  ${step(2,'回到这里粘贴',`<form id="case-login"><button class="primary" type="button" id="case-paste">粘贴验证码</button>
      <div class="sat-code"><input name="code" required maxlength="32" aria-label="验证码" placeholder="或手动输入" autocomplete="off" autocapitalize="characters" spellcheck="false"><button type="submit">下一步</button></div>
      <p role="alert" class="error"></p></form>`)}
  ${step(3,'核对并确认','<p>这里会显示是哪个浏览器在登录。确认是你本人后，CASE 页面几秒内自动登录。</p>')}
</ol>
<div id="case-confirm" class="sat-confirm" hidden></div>
<p class="sat-warn">只用自己刚拿到的验证码。填了别人发来的，对方就会以你的身份登录。</p>
<details class="sat-help"><summary>遇到问题</summary><ul>
  <li>验证码 10 分钟内有效，只能用一次。过期或已使用，就在 CASE 重新获取。</li>
  <li>在 CASE 重新获取后，之前的验证码会失效，请用最新的。</li>
  <li>想在手机或另一台电脑上看 CASE，就在那台设备上打开 CASE，把它显示的验证码手动输入到这里。</li>
  <li>CASE 提示你不在成员名单里，请联系管理员。</li></ul></details>`

const waitingHtml=w=>`<h3>是你本人在登录吗？</h3>
  <dl><dt>登录身份</dt><dd>${esc(w.name)}</dd>
    <dt>浏览器</dt><dd>${esc(w.browser||'未知')}（${esc(w.system||'未知系统')}）</dd>
    <dt>验证码显示于</dt><dd>${ago(w.asked_seconds_ago)}</dd>
    ${country(w.country)?`<dt>地区</dt><dd>${esc(country(w.country))}<small>用 VPN 或加速器时不准</small></dd>`:''}</dl>
  <p>自己屏幕上的 CASE 正显示这个验证码，才点确认。验证码是别人发来的，请点「不是我」。</p>
  <p role="alert" class="error"></p><div class="footer"><button type="button" id="case-no">不是我</button><button type="button" class="primary" id="case-yes">是我，确认登录</button></div>`
const doneHtml=`<h3 tabindex="-1">已确认登录</h3><p>回到刚才显示验证码的 CASE 页面，几秒内会自动进入。</p>
  <button type="button" id="case-again">再登录一台设备</button>`

function login(form){
  const input=form.elements.code, error=form.querySelector('.error'), panel=$('#case-confirm'), steps=$('#case-steps')
  const buttons=form.querySelectorAll('button')
  const back=()=>{panel.hidden=true;panel.replaceChildren();form.reset();steps.hidden=false}
  const busy=on=>buttons.forEach(b=>b.disabled=on)
  let checking=false
  const check=async code=>{
    if(checking)return
    checking=true;busy(true);error.textContent=''
    try{
      const waiting=await api('/case/login/check','POST',{code},{timeout:60000})
      if(!form.isConnected)return
      panel.innerHTML=waitingHtml(waiting)
      steps.hidden=true;panel.hidden=false
      $('#case-no').onclick=()=>{back();notify('没有登录。这个验证码过期后会自动失效。')}
      $('#case-yes').onclick=()=>finish(code)
      $('#case-no').focus()
    }catch(x){showError(error,x)}finally{checking=false;busy(false)}
  }
  const finish=async code=>{
    const both=[$('#case-yes'),$('#case-no')], wrong=panel.querySelector('.error')
    both.forEach(b=>b.disabled=true);wrong.textContent=''
    try{
      await api('/case/login','POST',{code},{timeout:60000})
      if(!form.isConnected)return
      panel.innerHTML=doneHtml
      $('#case-again').onclick=back
      panel.querySelector('h3').focus()
    }catch(x){
      // 验证码已不能用时回到输入框，其余错误可以再点一次。
      if(/^case_(unknown_code|code_used|code_expired)$/.test(x.code)){back();showError(error,x)}
      else{showError(wrong,x);both.forEach(b=>b.disabled=false)}
    }
  }
  form.onsubmit=e=>{e.preventDefault();check(input.value.trim())}
  $('#case-paste').onclick=async()=>{
    error.textContent=''
    let text
    try{text=await navigator.clipboard.readText()}
    catch{error.textContent='浏览器不允许读取剪贴板。请在输入框里按 Ctrl+V，手机上长按粘贴。';input.focus();return}
    const code=codeIn(text)
    if(!code){error.textContent='剪贴板里没有验证码。请先在 CASE 页面复制，再点一次。';return}
    input.value=code
    check(code)
  }
  // 直接粘贴到输入框时也自动进入核对。
  input.onpaste=e=>{
    const code=codeIn(e.clipboardData?.getData('text')||'')
    if(!code)return
    e.preventDefault();input.value=code;check(code)
  }
}

export async function casePage(show,navigate){
  const [info,status]=await Promise.all([api('/case'),admin()?api('/case/status'):null])
  const staging=info.host.includes('//staging-')
  if(!show(title('CASE','卫星','用本站账号登录 CASE 侦察地图，不用另外注册。')+
    `<section class="panel guide"><div class="bar"><h2>登录 CASE</h2>${staging?'<span class="muted">目前是测试站</span>':''}</div><div class="row"><div class="case-body">${info.login?loginHtml(info.host):'<p>CASE 登录还没有开启。</p>'}</div></div></section>`+
    (status?`<section class="panel guide"><div class="bar"><h2>名单同步</h2><div class="group"><button id="case-preview">核对差异</button><button id="case-sync" ${status.write&&!status.missing.length?'':'disabled'}>立即同步</button></div></div>
      <div class="row"><div class="case-body"><p>${status.environment==='production'?'正式环境':'测试环境'} · 合作组 ${esc(status.group||'未填写')} · 写入${status.write?'已开启':'未开启'}</p>
      ${status.missing.length?`<p class="error">服务器还缺少或填错了：${status.missing.map(esc).join('、')}</p>`:''}
      <p class="muted">资格为启用中的普通成员和管理员。写入开启后每 15 分钟完整同步一次；审核、改权、停用和改名后马上同步，失去资格的人立即移除。</p>
      <div id="case-last">${lastHtml(status.last)}</div><div id="case-report"></div><p role="alert" class="error" id="case-error"></p></div></div></section>`:'')))return
  const form=$('#case-login')
  if(form)login(form)
  if(!status)return
  const act=async(button,work)=>{
    button.disabled=true;$('#case-error').textContent=''
    try{await work()}
    catch(x){
      showError($('#case-error'),x)
      try{$('#case-last').innerHTML=lastHtml((await api('/case/status')).last)}catch{}
    }finally{button.disabled=false}
  }
  $('#case-preview').onclick=e=>act(e.currentTarget,async()=>{
    $('#case-report').innerHTML='<p class="muted">核对中…</p>'
    try{
      const r=await api('/case/preview','GET',undefined,SLOW)
      const first=status.write&&!r.remote&&r.eligible&&!r.warnings.length
      $('#case-report').innerHTML=`<h3>核对结果</h3>${reportHtml(r)}${first?`<button id="case-init">首次导入 ${r.eligible} 人</button>`:''}`
      if(first)$('#case-init').onclick=b=>{
        if(!confirm(`把 ${r.eligible} 名成员的 ID 和游戏名称上传到 CASE？`))return
        act(b.currentTarget,async()=>{await api('/case/init','POST',{expected:r.eligible},SLOW);notify('首次导入完成。');navigate('case')})
      }
    }catch(x){$('#case-report').innerHTML='';throw x}
  })
  $('#case-sync').onclick=e=>{
    if(!confirm('现在同步名单到 CASE？'))return
    act(e.currentTarget,async()=>{const r=await api('/case/sync','POST',undefined,SLOW);$('#case-last').innerHTML=lastHtml(r);notify('已同步。')})
  }
}
