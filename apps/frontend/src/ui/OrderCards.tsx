import {useState,type ReactNode} from 'react'
import type {Row} from '../api'
import {display,formatField,formatRupiah,formatWib} from '../format'
import {notify} from './Feedback'

export function OrderSummary({rows}:{rows:Row[]}){
 const count=(status:string)=>rows.filter(r=>r.order_status===status).length
 const amounts=rows.map(r=>r.currency&&r.currency!=='IDR'?NaN:typeof r.orderAmount==='number'||typeof r.orderAmount==='string'&&/^-?\d+(\.\d+)?$/.test(r.orderAmount)?Number(r.orderAmount):NaN)
 const known=amounts.filter(Number.isFinite)
 return <section className="order-summary" aria-label="Ringkasan pesanan halaman ini"><div className="summary-heading"><strong>Ringkasan pesanan</strong><small>Halaman ini · {rows.length} pesanan</small></div><div className="order-stats">{[['Perlu diproses',count('to_process'),'warn'],['Siap dikirim',count('to_ship'),'info'],['Sedang dikirim',count('shipping'),'success']].map(([label,n,tone])=><div key={label} className={'order-stat '+tone}><small>{label}</small><strong>{n}</strong></div>)}</div><div className="summary-total"><span>Total nilai pesanan{known.length!==rows.length?' (data tersedia)':''}</span><strong>{known.length?formatRupiah(known.reduce((a,b)=>a+b,0)):'—'}</strong></div></section>
}
function deadline(value:unknown){
 if(value==null||value==='')return ''
 const n=typeof value==='number'||typeof value==='string'&&/^\d{9,13}$/.test(value)?Number(value):NaN
 const iso=typeof value==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(value)?value+'Z':String(value)
 const time=Number.isFinite(n)?(Math.abs(n)<1e12?n*1000:n):Date.parse(iso)
 const remaining=time-Date.now()
 return !Number.isFinite(remaining)?'':remaining<0?'Lewat batas kirim':remaining<=86400000?'Batas kirim < 24 jam':''
}
export function OrderCard({row,action,shipping}:{row:Row;action?:ReactNode;shipping?:ReactNode}){
 const [copied,setCopied]=useState(false)
 const sn=String(row.platformOrderSn??'')
 const platform=String(row.platform??'unknown').toLowerCase()
 const state=String(row.order_status??'unknown')
 const urgency=['to_process','to_ship'].includes(state)?deadline(row.gmtLastDelivery):''
 async function copy(){try{await navigator.clipboard.writeText(sn);setCopied(true);notify('Nomor pesanan disalin.')}catch{notify('Tidak dapat menyalin nomor pesanan.',true)}}
 return <article className="order-card"><header className="order-card-top"><span className={'platform-pill platform-'+platform}>{display(platform)}</span><span className={'status-badge status-'+state}>{display(state)}</span></header><div className="order-number"><strong>{sn||'—'}</strong><button type="button" className="icon-button" aria-label={'Salin nomor pesanan '+sn} disabled={!sn} onClick={()=>void copy()}>{copied?'✓':<svg aria-hidden="true" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.7"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/></svg>}</button></div><div className="order-money"><div><small>{row.shopName||row.platformShopName?'Toko':'ID toko'}</small><strong>{display(row.shopName??row.platformShopName??row.shopId)}</strong></div><div><small>Nilai pesanan</small><strong>{formatField('orderAmount',row.orderAmount,row.currency)}</strong></div></div><dl className="order-dates"><div><dt>Tanggal pesanan</dt><dd>{formatWib(row.gmtOrderStart)}</dd></div><div className={urgency?'deadline':''}><dt>Batas kirim</dt><dd>{formatWib(row.gmtLastDelivery)}{urgency&&<small>{urgency}</small>}</dd></div>{row.courier!=null&&<div><dt>Kurir</dt><dd>{display(row.courier)}</dd></div>}{row.itemCount!=null&&<div><dt>Jumlah item</dt><dd>{display(row.itemCount)}</dd></div>}</dl><footer className="order-footer">{action}{shipping}</footer></article>
}
export function Chips({label,options,value,onChange}:{label:string;options:Record<string,string>;value:string;onChange:(v:string)=>void}){
 return <div className="chip-group"><span>{label}</span><div className="chip-scroll" role="group" aria-label={label}>{Object.entries(options).map(([id,name])=><button type="button" className={'chip '+(id===value?'chip-active':'')} aria-pressed={id===value} key={id} onClick={()=>onChange(id)}>{name}</button>)}</div></div>
}
