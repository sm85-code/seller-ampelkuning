import {useEffect,useState} from 'react'
import {api,err,query,type Row} from '../api'
import {display,formatWib} from '../format'
import {Sheet} from '../ui/Sheet'
import {trackingText,courierText} from '../ui/trackingText'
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
  <p>Nomor pesanan: <strong>{orderNumber}</strong></p>
  <p className="muted">Riwayat pengiriman dari EasyBoss · waktu WIB</p><button className="quiet" disabled={busy} onClick={()=>setVersion(v=>v+1)}>Muat ulang riwayat</button>
  {busy?<p role="status">Memuat pelacakan…</p>:error?<><p role="alert" className="alert">{error}</p><button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba lagi</button></>:rows.length===0?<div><p className="muted">Pelacakan belum tersedia di EasyBoss. Status marketplace saja: {display(order.order_phase??order.order_status)}.</p><p>Resi: {display(order.logisticsNo??order.trackingNo)} · {courierText(order.logisticsCompany??order.shippingMethod)}</p></div>:rows.map((row,i)=><section className="panel" key={String(row.opOrderPackageLogisticsTraceId??i)}>
   <p><strong>{display(row.logisticsNo)}</strong></p><p>{courierText(row.logisticsCompany)} · {trackingLabel(row)}</p><p className="muted">Aktivitas terakhir: {formatWib(row.gmtLastTrace)} · Terakhir diperbarui: {formatWib(row.gmtLastRsync)}</p>
   {row.timeline_available===false||!Array.isArray(row.events)||!row.events.length?<p className="muted">Riwayat perjalanan belum tersedia. Untuk sementara, hanya status pengiriman yang ditampilkan.</p>:<ol>{(row.events as Row[]).map((event,index)=><li key={index} className="record"><small>{formatWib(event.updateTime)}</small><p className="tracking-message">{trackingText(event.description)}</p></li>)}</ol>}
  </section>)}
 </Sheet>
}
