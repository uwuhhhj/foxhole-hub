import {$, api, admin, superAdmin, title, esc, empty, notify, time, modal, dialog, foot} from './ui.js'

// 桌面同步工具由 GitHub Actions 在 Windows 上构建，固定发布在 sync-client 版本下，不放进本站镜像。
const DOWNLOAD='https://github.com/uwuhhhj/foxhole-hub/releases/download/sync-client/FoxholeHubSync.exe'
const SOURCE='https://github.com/uwuhhhj/foxhole-hub/tree/main/apps/sync-client'

export async function devices(show,navigate){
  const all=admin()&&sessionStorage.getItem('devices-all')==='1'
  const list=await api('/devices'+(all?'?all=true':''))
  if(!show(title('SYNC','同步工具与设备','桌面同步工具读取游戏存档，自动把私人仓库存登记到本站。',
      '<a class="button primary" id="download" href="'+DOWNLOAD+'" rel="noopener">下载 Windows 版</a>')+
    `<section class="panel guide"><div class="bar"><h2>使用步骤</h2><a class="link" href="${SOURCE}" target="_blank" rel="noopener">源码与说明 ›</a></div><div class="row"><ol>
      <li>在下方「新建设备」，复制只显示一次的设备令牌。</li>
      <li>运行同步工具，填写站点地址 <code>${esc(location.origin)}</code> 和设备令牌，选择存档目录后开始同步。</li>
      <li>工具按存档里的采集时间提交，公共仓默认跳过（管理员可开启），整仓为零的仓库会跳过并提示到网页确认。</li></ol>
      <p>设备令牌只能读取仓库和写入库存，不能管理账号。改密码、角色变化或停用账号时，设备会自动失效。不用的设备请及时撤销。</p></div></section>
    <section class="panel"><div class="bar"><h2>${all?(superAdmin()?'全部设备':'本人及普通成员的设备'):'我的设备'}</h2><div class="group">
      ${admin()?`<label class="check"><input type="checkbox" id="all" ${all?'checked':''}>${superAdmin()?'显示所有账号':'显示普通成员'}的设备</label>`:''}
      <button class="primary" id="add">新建设备</button></div></div>
      ${list.map(d=>`<div class="row bar"><span><b>${esc(d.name)}</b>${all?` <small>${esc(d.username)}</small>`:''}<br>
        <small class="muted">创建于 ${time(d.created_at)} · 最近使用 ${d.last_used_at?time(d.last_used_at):'从未'}</small></span>
        <button class="danger" data-revoke="${esc(d.id)}">撤销</button></div>`).join('')||empty('还没有设备')}</section>`))return
  if($('#all'))$('#all').onchange=e=>{sessionStorage.setItem('devices-all',e.target.checked?'1':'0');navigate('devices')}
  $('#add').onclick=()=>modal('新建设备',`<form><label>设备名称<input name="name" required maxlength="60" placeholder="例如：家里电脑"></label>${foot('创建')}</form>`,async({name})=>{
    const d=await api('/devices','POST',{name})
    modal('设备令牌',`<p>令牌只显示这一次，请立即复制到同步工具。</p><input id="token" readonly value="${esc(d.token)}">
      <div class="footer"><button class="primary" id="copy">复制</button><button id="done">完成</button></div>`)
    $('#token').select()
    $('#copy').onclick=async()=>{await navigator.clipboard.writeText(d.token);notify('已复制。')}
    $('#done').onclick=()=>{dialog.close();navigate('devices')}
  })
  document.querySelectorAll('[data-revoke]').forEach(b=>b.onclick=async()=>{
    if(!confirm('撤销后该设备不能再同步，确定？'))return
    try{await api('/devices/'+b.dataset.revoke,'DELETE');notify('已撤销。');navigate('devices')}catch(x){notify(x.message)}
  })
}
