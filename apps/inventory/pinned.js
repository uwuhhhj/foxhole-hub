// 置顶小窗：用浏览器的「文档画中画」置顶，不支持的浏览器退回普通小窗口。浏览器同时只允许一个置顶窗口。
import {notify} from './ui.js'

/** 必须由点击触发。返回新窗口，没打开时返回 null。onClose 在窗口关闭时调用。 */
export async function openPinned({title,className,width,height,onClose}){
  const pinned='documentPictureInPicture' in window
  let win=null
  try{win=pinned?await window.documentPictureInPicture.requestWindow({width,height}):window.open('','hub-mini',`popup,width=${width},height=${height}`)}catch{}
  if(!win){notify('小窗没有打开，请检查浏览器是否拦截了弹出窗口。');return null}
  const doc=win.document
  doc.title=title
  doc.documentElement.lang='zh-CN'
  doc.head.replaceChildren(...['/style.css','/board.css'].map(path=>{
    const link=doc.createElement('link')
    link.rel='stylesheet';link.href=new URL(path,location.href).href
    return link
  }))
  doc.body.className=className
  doc.body.replaceChildren(doc.createElement('main'))
  win.addEventListener('pagehide',onClose)
  if(!pinned)notify('这个浏览器不支持置顶，已打开普通小窗口。用新版 Chrome 或 Edge 可以置顶。')
  return win
}
