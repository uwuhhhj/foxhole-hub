// 浏览器端 CSV / XLSX 导出，无依赖。XLSX 为手工拼装的最小 OOXML，ZIP 采用 STORE。
const enc=new TextEncoder()

export function stamp(date=new Date()) {
  const p=n=>String(n).padStart(2,'0')
  return `${date.getFullYear()}${p(date.getMonth()+1)}${p(date.getDate())}-${p(date.getHours())}${p(date.getMinutes())}`
}

function save(filename, blob) {
  const url=URL.createObjectURL(blob), a=document.createElement('a')
  a.href=url
  a.download=filename
  a.hidden=true
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}

const csvCell=v=>{
  if(v==null) return ''
  if(typeof v==='number') return Number.isFinite(v)?String(v):''
  let s=String(v)
  if(/^[=+\-@\t\r]/.test(s)) s="'"+s
  return /[",\r\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s
}

export function downloadCsv(filename, rows) {
  const text=rows.map(r=>r.map(csvCell).join(',')).join('\r\n')+'\r\n'
  save(filename,new Blob(['﻿'+text],{type:'text/csv;charset=utf-8'}))
}

const bad=/[^\t\n\r\x20-퟿-�\u{10000}-\u{10FFFF}]/gu
const xml=v=>String(v).replace(bad,'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')
const col=i=>{let s='';for(i++;i>0;i=Math.floor((i-1)/26)) s=String.fromCharCode(65+(i-1)%26)+s;return s}
const width=s=>[...s].reduce((n,c)=>n+(c.codePointAt(0)>0x2e7f?2:1),0)

function sheetNames(sheets) {
  const used=new Set()
  return sheets.map(({name})=>{
    let base=String(name??'').replace(bad,'').replace(/[[\]:*?/\\]/g,' ').trim().replace(/^'+|'+$/g,'').trim().slice(0,31).trim()||'Sheet'
    let n=base
    for(let k=2;used.has(n.toLowerCase());k++) {
      const suf=` (${k})`
      n=base.slice(0,31-suf.length).trim()+suf
    }
    used.add(n.toLowerCase())
    return n
  })
}

function sheetXml({rows=[],bold=[]}) {
  const b=new Set(bold), w=[]
  const body=rows.map((row,r)=>{
    const s=b.has(r)?' s="1"':''
    const cells=(row||[]).map((v,c)=>{
      if(v==null||(typeof v==='number'&&!Number.isFinite(v))) return ''
      const ref=col(c)+(r+1), t=typeof v==='number'?String(v):String(v).replace(bad,'')
      w[c]=Math.max(w[c]||0,Math.max(...t.split('\n').map(width)))
      return typeof v==='number'?`<c r="${ref}"${s}><v>${v}</v></c>`
        :`<c r="${ref}"${s} t="inlineStr"><is><t xml:space="preserve">${xml(t)}</t></is></c>`
    }).join('')
    return `<row r="${r+1}">${cells}</row>`
  }).join('')
  const cols=w.map((n,i)=>n==null?'':`<col min="${i+1}" max="${i+1}" width="${Math.min(60,Math.max(8,n+2))}" customWidth="1"/>`).join('')
  return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    +(cols?`<cols>${cols}</cols>`:'')+`<sheetData>${body}</sheetData></worksheet>`
}

const crcTable=Array.from({length:256},(_,n)=>{for(let k=0;k<8;k++) n=n&1?0xedb88320^(n>>>1):n>>>1;return n>>>0})
const crc32=d=>{let c=-1;for(const x of d) c=crcTable[(c^x)&255]^(c>>>8);return (c^-1)>>>0}

function zip(files) {
  const parts=[], dir=[]
  let off=0
  const TIME=0, DATE=(2020-1980)<<9|1<<5|1
  for(const [name,text] of files) {
    const n=enc.encode(name), d=enc.encode(text), crc=crc32(d)
    const h=new DataView(new ArrayBuffer(30))
    h.setUint32(0,0x04034b50,true);h.setUint16(4,20,true);h.setUint16(6,0x800,true);h.setUint16(8,0,true)
    h.setUint16(10,TIME,true);h.setUint16(12,DATE,true);h.setUint32(14,crc,true)
    h.setUint32(18,d.length,true);h.setUint32(22,d.length,true);h.setUint16(26,n.length,true);h.setUint16(28,0,true)
    const c=new DataView(new ArrayBuffer(46))
    c.setUint32(0,0x02014b50,true);c.setUint16(4,20,true);c.setUint16(6,20,true);c.setUint16(8,0x800,true)
    c.setUint16(10,0,true);c.setUint16(12,TIME,true);c.setUint16(14,DATE,true);c.setUint32(16,crc,true)
    c.setUint32(20,d.length,true);c.setUint32(24,d.length,true);c.setUint16(28,n.length,true)
    c.setUint32(42,off,true)
    parts.push(h,n,d);dir.push(c,n)
    off+=30+n.length+d.length
  }
  const size=dir.reduce((s,p)=>s+p.byteLength,0), e=new DataView(new ArrayBuffer(22))
  e.setUint32(0,0x06054b50,true);e.setUint16(8,files.length,true);e.setUint16(10,files.length,true)
  e.setUint32(12,size,true);e.setUint32(16,off,true)
  return [...parts,...dir,e]
}

export function downloadXlsx(filename, sheets) {
  if(!sheets?.length) sheets=[{name:'Sheet',rows:[]}]
  const names=sheetNames(sheets), head='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
  const R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
  const files=[
    ['[Content_Types].xml',head+'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      +'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      +'<Default Extension="xml" ContentType="application/xml"/>'
      +'<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
      +'<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
      +names.map((_,i)=>`<Override PartName="/xl/worksheets/sheet${i+1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('')
      +'</Types>'],
    ['_rels/.rels',head+'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      +`<Relationship Id="rId1" Type="${R}/officeDocument" Target="xl/workbook.xml"/></Relationships>`],
    ['xl/workbook.xml',head+`<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="${R}"><sheets>`
      +names.map((n,i)=>`<sheet name="${xml(n)}" sheetId="${i+1}" r:id="rId${i+1}"/>`).join('')+'</sheets></workbook>'],
    ['xl/_rels/workbook.xml.rels',head+'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      +names.map((_,i)=>`<Relationship Id="rId${i+1}" Type="${R}/worksheet" Target="worksheets/sheet${i+1}.xml"/>`).join('')
      +`<Relationship Id="rId${names.length+1}" Type="${R}/styles" Target="styles.xml"/></Relationships>`],
    ['xl/styles.xml',head+'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
      +'<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
      +'<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
      +'<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
      +'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
      +'<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
      +'<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'],
    ...sheets.map((s,i)=>[`xl/worksheets/sheet${i+1}.xml`,sheetXml(s)])
  ]
  save(filename,new Blob(zip(files),{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}))
}
