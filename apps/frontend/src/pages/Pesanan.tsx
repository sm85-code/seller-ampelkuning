import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {columns} from '../i18n'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
export function ShippingActions({account,order,refresh}:{account:Account;order:Row;refresh:()=>void}){
 const [preview,setPreview]=useState<Row|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('')
 const [method,setMethod]=useState('platform_default'),[slot,setSlot]=useState(''),[slug,setSlug]=useState(''),[branchId,setBranchId]=useState(''),[tracking,setTracking]=useState('')
 const pending=useRef(false)
 const online=useOnline()
 const canWrite=account.write_enabled&&account.permissions.orders?.includes('write')
 const target={account_id:account.id,order_id:String(order.platformOrderSn),store_id:String(order.shopId)}
 async function run(action:'options'|'arrange'|'label'){
  if(pending.current||!online)return
  pending.current=true;setBusy(true);setError('');setMessage('')
  let sent=false
  try{
   if(action==='options'){setMethod('platform_default');setSlot('');setSlug('');setBranchId('');setTracking('');setPreview(await api<Row>('/dashboard/order-actions/options','POST',target))}
   if(action==='arrange'){
    const chosen=slot?JSON.parse(slot):{}
    const selection={...target,method,...(method==='pickUp'?chosen:{}),...(method==='dropOff'?{...(slug?{slug}:{}),...(branchId?{branch_id:branchId}:{}),...(tracking?{tracking_no:tracking}:{})}:{})}
    const dry=await api<Row>('/dashboard/order-actions/arrange','POST',{...selection,dry_run:true,confirm:false})
    if(typeof dry.intent_token!=='string')throw new Error('Token konfirmasi tidak tersedia.')
    sent=true
    await api<Row>('/dashboard/order-actions/arrange','POST',{...selection,dry_run:false,confirm:true,intent_token:dry.intent_token})
    setMessage('Pesanan berhasil diproses. Muat ulang untuk memeriksa status.');notify('Pesanan berhasil diproses.');setPreview(null);refresh()
   }
   if(action==='label'){
    const result=await api<Row>('/dashboard/order-actions/label','POST',target)
    const bytes=Uint8Array.from(atob(String(result.pdf_base64)),c=>c.charCodeAt(0))
    const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}))
    const link=document.createElement('a');link.href=url;link.download='resi-'+target.order_id+'.pdf';link.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
   }
  }catch(e){setError(err(e));notify(err(e),true);if(action==='arrange'&&sent)setPreview(null)}finally{pending.current=false;setBusy(false)}
 }
 return <div className="shipping-actions"><Alert message={preview?'':error}/>{message&&<p role="status">{message}</p>}
 {!account.write_enabled?<p className="notice">Mode tulis belum diaktifkan Super Admin.</p>:!canWrite?<p className="notice">Anda tidak memiliki izin tulis pesanan.</p>:null}
 <button className="quiet" disabled={busy||!online} onClick={()=>void run('options')}>{canWrite&&(!order.order_status||order.order_status==='to_process'||order.order_status==='unknown')?'Proses & Atur Pengiriman':'Periksa pengiriman / resi'}</button>
 {preview&&<div className="shipping-modal" role="dialog" aria-modal="true" aria-label="Pratinjau pengiriman"><div className="panel">
 <h2>Pratinjau pengiriman</h2><Alert message={error}/><p>Nomor: {target.order_id}</p><p>Kurir: {display(preview.courier)}</p><p>Metode: {display(preview.collection_method)}</p>
 {canWrite&&Array.isArray(preview.supported_methods)&&preview.supported_methods.length>0&&<label>Metode pengiriman<select value={method} onChange={e=>{setMethod(e.target.value);setSlot('');setSlug('');setBranchId('');setTracking('')}}>{preview.supported_methods.map(m=><option key={String(m)} value={String(m)}>{m==='pickUp'?'Dijemput kurir (pickup)':m==='dropOff'?'Antar sendiri (drop-off)':'Bawaan platform'}</option>)}</select></label>}
 {method==='pickUp'&&Array.isArray(preview.pickup_slots)&&preview.pickup_slots.length>0&&<label>Jadwal jemput<select value={slot} onChange={e=>setSlot(e.target.value)}><option value="">Pilih jadwal</option>{(preview.pickup_slots as Row[]).map((s,i)=><option key={i} value={JSON.stringify({pickup_time_id:s.pickup_time_id,address_id:s.address_id})}>{display(s.date)} {display(s.time_text)} · Alamat {display(s.address_id)}</option>)}</select></label>}
 {method==='dropOff'&&Array.isArray(preview.dropoff_slugs)&&preview.dropoff_slugs.length>0&&<label>Kode kurir drop-off<select value={slug} onChange={e=>setSlug(e.target.value)}><option value="">Pilih kode kurir</option>{preview.dropoff_slugs.map(s=><option key={String(s)}>{String(s)}</option>)}</select></label>}
 {method==='dropOff'&&Array.isArray(preview.dropoff_branch_ids)&&preview.dropoff_branch_ids.length>0&&<label>Cabang drop-off<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">Pilih cabang</option>{preview.dropoff_branch_ids.map(s=><option key={String(s)}>{String(s)}</option>)}</select></label>}
 {method==='dropOff'&&preview.platform==='shopee'&&<label>Nomor resi (jika kurir non-terintegrasi)<input value={tracking} onChange={e=>setTracking(e.target.value)} maxLength={100}/></label>}
 {canWrite&&preview.pickup_dropoff_selection_available===true&&<p className="muted">Pilih metode serta slot atau cabang yang diwajibkan sebelum konfirmasi.</p>}
 <div className="actions">{canWrite&&Array.isArray(preview.supported_methods)&&preview.supported_methods.includes(method)&&<button className="primary" disabled={busy||!online||(method==='pickUp'&&Array.isArray(preview.pickup_slots)&&preview.pickup_slots.length>0&&!slot)||(method==='dropOff'&&((Array.isArray(preview.dropoff_slugs)&&preview.dropoff_slugs.length>0&&!slug)||(Array.isArray(preview.dropoff_branch_ids)&&preview.dropoff_branch_ids.length>0&&!branchId)))} onClick={()=>{if(window.confirm('Proses pesanan nyata ini dengan metode dan pilihan yang ditampilkan?'))void run('arrange')}}>Konfirmasi proses</button>}
 {preview.label_available===true&&<button className="quiet" disabled={busy} onClick={()=>void run('label')}>Cetak Resi</button>}
 <button className="quiet" disabled={busy} onClick={()=>setPreview(null)}>Tutup</button></div></div></div>}
 </div>
}
