// CASE 登录：成员填本人在 CASE 网站得到的验证码，核对是哪个浏览器在等待后再确认。管理员另可核对差异、同步和首次导入。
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
const waitingHtml=w=>`<h3>是你本人在登录吗？</h3>
  <p>以 <b>${esc(w.name)}</b> 的身份登录 CASE</p>
  <p>浏览器：<b>${esc(w.browser||'未知')}（${esc(w.system||'未知系统')}）</b><br>验证码显示于 ${ago(w.asked_seconds_ago)}${country(w.country)?`<br>地区：${esc(country(w.country))}（使用 VPN 或加速器时不准，仅供参考）`:''}</p>
  <p>只有你自己打开了 CASE，并在自己的屏幕上看到这个验证码，才点确认。验证码是别人发来的，请点「不是我」。</p>
  <p role="alert" class="error"></p><div class="footer"><button type="button" id="case-no">不是我</button><button type="button" class="primary" id="case-yes">是我，确认登录</button></div>`

export async function casePage(show,navigate){
  const [info,status]=await Promise.all([api('/case'),admin()?api('/case/status'):null])
  if(!show(title('CASE','CASE 登录','用本站账号登录 CASE 侦察地图。')+
    `<section class="panel guide"><div class="bar"><h2>登录</h2>${info.host?`<a class="link" href="${esc(info.host)}" target="_blank" rel="noopener">打开 CASE ›</a>`:''}</div><div class="row"><div class="case-body">${info.login?`<ol>
      <li>打开 CASE，点「Sign in with your group's website」（用军团网站登录），页面会显示一个 8 位验证码。</li>
      <li>把验证码填在下面，核对浏览器后确认，CASE 页面会自动登录。</li></ol>
      <p>只填你自己刚获取的验证码。别人发来的验证码会让对方以你的身份登录。</p>
      <form id="case-login"><label>验证码<input name="code" required maxlength="32" autocomplete="off" autocapitalize="characters" spellcheck="false"></label>
        <p role="alert" class="error"></p><div class="footer"><button class="primary" type="submit">下一步</button></div></form><div id="case-confirm" hidden></div>`:'<p>CASE 登录还没有开启。</p>'}</div></div></section>`+
    (status?`<section class="panel guide"><div class="bar"><h2>名单同步</h2><div class="group"><button id="case-preview">核对差异</button><button id="case-sync" ${status.write&&!status.missing.length?'':'disabled'}>立即同步</button></div></div>
      <div class="row"><div class="case-body"><p>${status.environment==='production'?'正式环境':'测试环境'} · 合作组 ${esc(status.group||'未填写')} · 写入${status.write?'已开启':'未开启'}</p>
      ${status.missing.length?`<p class="error">服务器还缺少或填错了：${status.missing.map(esc).join('、')}</p>`:''}
      <p class="muted">资格为启用中的普通成员和管理员。写入开启后每 15 分钟完整同步一次；审核、改权、停用和改名后马上同步，失去资格的人立即移除。</p>
      <div id="case-last">${lastHtml(status.last)}</div><div id="case-report"></div><p role="alert" class="error" id="case-error"></p></div></div></section>`:'')))return
  const form=$('#case-login')
  if(form)form.onsubmit=async e=>{
    e.preventDefault()
    const button=form.querySelector('[type=submit]'), error=form.querySelector('.error')
    button.disabled=true;error.textContent=''
    const code=form.elements.code.value.trim(), panel=$('#case-confirm')
    const back=()=>{panel.hidden=true;panel.replaceChildren();form.reset();form.hidden=false}
    try{
      panel.innerHTML=waitingHtml(await api('/case/login/check','POST',{code},{timeout:60000}))
      form.hidden=true;panel.hidden=false
      $('#case-no').onclick=()=>{back();notify('没有登录。这个验证码过期后会自动失效。')}
      $('#case-yes').onclick=async b=>{
        const yes=b.currentTarget;yes.disabled=true;panel.querySelector('.error').textContent=''
        try{await api('/case/login','POST',{code},{timeout:60000});back();notify('已确认，请回到显示验证码的 CASE 页面。')}
        catch(x){
          // 验证码已不能用时回到输入框，其余错误可以再点一次。
          if(/^case_(unknown_code|code_used|code_expired)$/.test(x.code)){back();showError(error,x)}
          else showError(panel.querySelector('.error'),x)
        }finally{yes.disabled=false}
      }
    }catch(x){showError(error,x)}finally{button.disabled=false}
  }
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
