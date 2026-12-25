import {useEffect,useState} from 'react'
import {api,err,query,type Row} from '../api'
import {display,formatWib} from '../format'
import {Sheet} from '../ui/Sheet'
import {courierText,timelineEvent} from '../ui/trackingText'
const labels:Record<string,string>={wait:'Menunggu info pelacakan',notFound:'Resi tidak ditemukan',inTransit:'Dalam perjalanan',undelivered:'Pengiriman gagal',pickUp:'Tiba / siap diambil',delivered:'Diterima',alert:'Perlu perhatian',transitTooLong:'Pengiriman berlangsung lama',returned:'Paket kembali'}
const legacyLabels:Record<string,string>={'Menunggu pencarian':labels.wait,'Diduga bermasalah':labels.alert,'Jangka pengiriman lama':labels.transitTooLong,'Status asli belum dipetakan':'Status belum diketahui'}
export const trackingLabel=(r:Row)=>{const label=String(r.tracking_status_label??r.logisticsStatusName??'Status belum diketahui');return labels[String(r.logisticsStatus)]??legacyLabels[label]??label}

export function canTrackOrder(row:Row){
 return row.order_status==='shipping'&&['shipping','partially_shipping','awaiting_receipt'].includes(String(row.order_phase??row.order_status))&&Boolean(row.platformOrderSn&&row.shopId)
}

export function TrackingSheet({accountId,order,onClose}:{accountId:string;order:Row;onClose:()=>void}){
 const [rows,setRows]=useState<Row[]>([]),[busy,setBusy]=useState(true),[error,setError]=useState(''),[version,setVersion]=useState(0)
 const orderNumber=String(order.platformOrderSn),storeId=String(order.shopId)
 useEffect(()=>{
  const c=new AbortController();setBusy(true);setError('');setRows([])
  api<{tracking:Row[]}>('/dashboard/tracking/'+encodeURIComponent(orderNumber)+query({account_id:accountId,store_id:storeId}),'GET',undefined,c.signal)
   .then(data=>{if(!c.signal.aborted)setRows(data.tracking)})
   .catch(e=>{if(!c.signal.aborted)setError(err(e))})
   .finally(()=>{if(!c.signal.aborted)setBusy(false)})
  return()=>c.abort()
 },[accountId,orderNumber,storeId,version])
 return <Sheet title="Lacak Pengiriman" onClose={onClose}>
  <div className="tracking-order-heading"><span>Nomor Pesanan</span><strong>{orderNumber}</strong></div>
  <p className="muted">Riwayat pengiriman dari EasyBoss · waktu WIB</p><button className="quiet" disabled={busy} onClick={()=>setVersion(v=>v+1)}>Muat ulang riwayat</button>
  {busy?<p role="status">Memuat pelacakan…</p>:error?<><p role="alert" className="alert">{error}</p><button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba lagi</button></>:rows.length===0?<div><p className="muted">Pelacakan belum tersedia di EasyBoss. Status marketplace saja: {display(order.order_phase??order.order_status)}.</p><p>Resi: {display(order.logisticsNo??order.trackingNo)} · {courierText(order.logisticsCompany??order.shippingMethod)}</p></div>:rows.map((row,i)=><section className="panel tracking-package" key={String(row.opOrderPackageLogisticsTraceId??i)}>
   <div className="tracking-package-head"><div><small>No. Resi</small><strong>{display(row.logisticsNo)}</strong></div><span className="status-badge">{trackingLabel(row)}</span></div>
   <p className="tracking-carrier">{courierText(row.logisticsCompany)}</p>
   <dl className="tracking-package-dates"><div><dt>Aktivitas Terakhir</dt><dd>{formatWib(row.gmtLastTrace)}</dd></div><div><dt>Terakhir Diperbarui</dt><dd>{formatWib(row.gmtLastRsync)}</dd></div></dl>
   {row.timeline_available===false||!Array.isArray(row.events)||!row.events.length?<p className="muted">Riwayat perjalanan belum tersedia. Untuk sementara, hanya status pengiriman yang ditampilkan.</p>:<ol className="tracking-timeline" aria-label="Riwayat Progres Pengiriman">{(row.events as Row[]).map((event,index)=>{const entry=timelineEvent(event);return <li key={index}><div className="timeline-content"><time>{formatWib(event.updateTime)}</time>{entry.title&&<strong className="timeline-title">{entry.title}</strong>}{entry.description&&<p className="tracking-message">{entry.description}</p>}{entry.sourceStatus&&<small className="timeline-source">Status Marketplace: {entry.sourceStatus}</small>}</div></li>})}</ol>}
  </section>)}
 </Sheet>
}
