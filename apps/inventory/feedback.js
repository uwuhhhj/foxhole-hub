import {$, api, admin, dialog, modal, notify, title, foot, esc, empty, time} from './ui.js'

const kinds={bug:'BUG',idea:'建议',other:'其他'}

export async function feedback(show,navigate){
  const list=await api('/feedback')
  if(!show(title('FEEDBACK','BUG 与意见反馈','所有成员可提交和查看。管理员处理后标记完成。','<button class="primary" id="new">＋ 提交反馈</button>')+
    `<div class="tools"><select id="kind" aria-label="类型"><option value="">全部类型</option>${Object.entries(kinds).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select>
      <select id="status" aria-label="状态"><option value="open">待处理</option><option value="done">已处理</option><option value="">全部</option></select></div><div class="panel" id="items"></div>`))return
  const reload=()=>navigate('feedback')
  $('#new').onclick=()=>modal('提交反馈',`<form>
    <label>类型<select name="kind">${Object.entries(kinds).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>
    <label>内容<textarea name="text" required maxlength="2000" rows="6" placeholder="遇到的问题或建议，越具体越好"></textarea></label>
    <label>联系方式（选填）<input name="contact" maxlength="100" placeholder="游戏名或其他方便追问的方式"></label>
    ${foot('提交')}</form>`,async values=>{
      await api('/feedback','POST',values)
      dialog.close()
      notify('已提交，感谢反馈。')
      reload()
    })
  const render=()=>{
    const kind=$('#kind').value, status=$('#status').value
    const rows=list.filter(f=>(!kind||f.kind===kind)&&(!status||f.status===status))
    $('#items').innerHTML=rows.map(f=>`<div class="row"><div><b>${kinds[f.kind]}</b> <span class="badge ${f.status==='done'?'active':'paused'}">${f.status==='done'?'已处理':'待处理'}</span>
      <p class="note-text">${esc(f.text)}</p><p class="muted">${esc(f.author)}${f.contact?' · '+esc(f.contact):''} · ${time(f.at)}</p></div>
      <div class="group">${admin()?`<button data-toggle="${f.id}">${f.status==='done'?'重新打开':'标记完成'}</button>`:''}
      ${admin()||f.mine?`<button class="danger" data-del="${f.id}">删除</button>`:''}</div></div>`).join('')||empty('暂无反馈')
  }
  $('#kind').onchange=$('#status').onchange=render
  $('#items').onclick=async e=>{
    const t=e.target.closest('[data-toggle],[data-del]')
    if(!t)return
    const id=Number(t.dataset.toggle||t.dataset.del), f=list.find(x=>x.id===id)
    t.disabled=true
    try{
      if(t.dataset.toggle){
        Object.assign(f,await api('/feedback/'+id,'PATCH',{status:f.status==='done'?'open':'done'}))
      }else{
        if(!confirm('删除这条反馈？'))return
        await api('/feedback/'+id,'DELETE')
        list.splice(list.indexOf(f),1)
      }
      render()
    }catch(err){notify(err.message)}finally{t.disabled=false}
  }
  render()
}
