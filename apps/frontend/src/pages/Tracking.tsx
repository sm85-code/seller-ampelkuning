import {useEffect,useState} from 'react'
import {api,err,query,type Row} from '../api'
import {display,formatWib} from '../format'
import {Sheet} from '../ui/Sheet'

export function canTrackOrder(row:Row){
 return row.order_status==='shipping'&&['shipping','partially_shipping'].includes(String(row.order_phase??row.order_status))&&Boolean(row.platformOrderSn&&row.shopId)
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
  <p className="muted">Riwayat asli EasyBoss · waktu WIB</p>
  {busy?<p role="status">Memuat pelacakan…</p>:error?<><p role="alert" className="alert">{error}</p><button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba lagi</button></>:rows.length===0?<p className="muted">Pelacakan belum tersedia di EasyBoss.</p>:rows.map((row,i)=><section className="panel" key={String(row.opOrderPackageLogisticsTraceId??i)}>
   <p><strong>{display(row.logisticsNo)}</strong></p><p>{display(row.logisticsCompany)} · {display(row.logisticsStatusName??row.logisticsStatus)}</p>
   {row.timeline_available===false||!Array.isArray(row.events)||!row.events.length?<p className="muted">Riwayat perjalanan belum tersedia.</p>:<ol>{(row.events as Row[]).map((event,index)=><li key={index} className="record"><small>{formatWib(event.updateTime)}</small><p>{display(event.description)}</p></li>)}</ol>}
  </section>)}
 </Sheet>
}
