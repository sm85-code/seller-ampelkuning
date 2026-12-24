import {useEffect,useState} from 'react'
import {api,err,query,type Row} from '../api'
import {display,formatWib} from '../format'
import {Sheet} from '../ui/Sheet'
import {trackingText,courierText} from '../ui/trackingText'
const labels:Record<string,string>={wait:'Menunggu pencarian',notFound:'Resi tidak ditemukan',inTransit:'Dalam perjalanan',undelivered:'Pengiriman gagal',pickUp:'Tiba / siap diambil',delivered:'Diterima',alert:'Diduga bermasalah',transitTooLong:'Jangka pengiriman lama',returned:'Paket kembali'}
export const trackingLabel=(r:Row)=>String(r.tracking_status_label??labels[String(r.logisticsStatus)]??r.logisticsStatusName??'Belum diketahui')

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
  <p className="muted">Riwayat asli EasyBoss · waktu WIB</p><button className="quiet" disabled={busy} onClick={()=>setVersion(v=>v+1)}>Muat ulang riwayat</button>
  {busy?<p role="status">Memuat pelacakan…</p>:error?<><p role="alert" className="alert">{error}</p><button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba lagi</button></>:rows.length===0?<div><p className="muted">Pelacakan belum tersedia di EasyBoss. Status marketplace saja: {display(order.order_phase??order.order_status)}.</p><p>Resi: {display(order.logisticsNo??order.trackingNo)} · {courierText(order.logisticsCompany??order.shippingMethod)}</p></div>:rows.map((row,i)=><section className="panel" key={String(row.opOrderPackageLogisticsTraceId??i)}>
   <p><strong>{display(row.logisticsNo)}</strong></p><p>{courierText(row.logisticsCompany)} · {trackingLabel(row)}</p><p className="muted">Peristiwa terakhir: {formatWib(row.gmtLastTrace)} · Pemeriksaan EasyBoss: {formatWib(row.gmtLastRsync)}</p>
   {row.timeline_available===false||!Array.isArray(row.events)||!row.events.length?<p className="muted">Riwayat perjalanan belum tersedia. Status ringkasan dari EasyBoss, bukan riwayat kurir.</p>:<ol>{(row.events as Row[]).map((event,index)=><li key={index} className="record"><small>{formatWib(event.updateTime)}</small><p className="tracking-message">{trackingText(event.description)}</p></li>)}</ol>}
  </section>)}
 </Sheet>
}
