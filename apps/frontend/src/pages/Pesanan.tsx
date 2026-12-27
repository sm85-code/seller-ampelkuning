import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {columns} from '../i18n'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
import {Sheet} from '../ui/Sheet'
import {ReadyShipButton} from '../ui/ReadyShipButton'
import {LabelPdf,labelTarget,canRequestLabel,type LabelReceipt} from '../ui/LabelPdf'
export function ShippingActions({account,order,refresh,autoOpen=false,onPrinted}:{account:Account;order:Row;refresh:()=>void;autoOpen?:boolean;onPrinted?: (r:LabelReceipt)=>void}){
 const [preview,setPreview]=useState<Row|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('')
 const [method,setMethod]=useState(''),[slot,setSlot]=useState(''),[slug,setSlug]=useState(''),[branchId,setBranchId]=useState(''),[tracking,setTracking]=useState('')
 const [labelOpen,setLabelOpen]=useState(false)
 const pending=useRef(false)
 const online=useOnline()
 const canWrite=account.write_enabled&&account.permissions.orders?.includes('write')
 const target={account_id:account.id,order_id:String(order.platformOrderSn),store_id:String(order.shopId)}
 async function run(action:'options'|'arrange'|'label'){
  if(pending.current||!online)return
  pending.current=true;setBusy(true);setError('');setMessage('')
  let sent=false
  try{
   if(action==='options'){setMethod('');setSlot('');setSlug('');setBranchId('');setTracking('');const options=await api<Row>('/dashboard/order-actions/options','POST',target);const methods=Array.isArray(options.supported_methods)?options.supported_methods:[];const preferred=options.default_method===null?'':typeof options.default_method==='string'?options.default_method:options.platform==='lazada'?'platform_default':methods.includes('dropOff')?'dropOff':methods.length===1&&methods[0]==='platform_default'?'platform_default':'';setMethod(methods.includes(preferred)?preferred:'');setPreview(options)}
   if(action==='arrange'){
    const chosen=slot?JSON.parse(slot):{}
    const selection={...target,method,...(method==='pickUp'?chosen:{}),...(method==='dropOff'?{...(slug?{slug}:{}),...(branchId?{branch_id:branchId}:{}),...(tracking?{tracking_no:tracking}:{})}:{})}
    const dry=await api<Row>('/dashboard/order-actions/arrange','POST',{...selection,dry_run:true,confirm:false})
    if(typeof dry.intent_token!=='string')throw new Error('Token konfirmasi tidak tersedia.')
    sent=true
    await api<Row>('/dashboard/order-actions/arrange','POST',{...selection,dry_run:false,confirm:true,intent_token:dry.intent_token})
    setMessage('Pesanan berhasil diproses. Muat ulang untuk memeriksa status.');notify('Pesanan berhasil diproses.');setPreview(null);refresh()
   }
   if(action==='label')setLabelOpen(true)
  }catch(e){setError(err(e));notify(err(e),true);if(action==='arrange'&&sent)setPreview(null)}finally{pending.current=false;setBusy(false)}
 }
 useEffect(()=>{if(autoOpen){if(canRequestLabel(order))setLabelOpen(true);else void run('options')}},[])
 return <div className="shipping-actions"><Alert message={preview?'':error}/>{message&&<p role="status">{message}</p>}
 {!account.write_enabled?<p className="notice">Mode tulis belum diaktifkan Super Admin.</p>:!canWrite?<p className="notice">Anda tidak memiliki izin tulis pesanan.</p>:null}
 <ReadyShipButton account={account} order={order} refresh={refresh}/>
 {canRequestLabel(order)&&<button className="primary" disabled={busy||!online} onClick={()=>setLabelOpen(true)}>Cetak Resi</button>}
 {!canRequestLabel(order)&&<button className="quiet" disabled={busy||!online} onClick={()=>void run('options')}>{canWrite&&(!order.order_status||order.order_status==='to_process'||order.order_status==='unknown')?'Proses & Atur Pengiriman':'Periksa pengiriman / resi'}</button>}
 {preview&&<Sheet title="Pratinjau Pengiriman" busy={busy} onClose={()=>setPreview(null)}>
 <Alert message={error}/><p>Nomor: {target.order_id}</p><p>Kurir: {display(preview.courier)}</p><p>Metode saat ini: {display(preview.collection_method)}</p>
 {canWrite&&preview.default_method===null&&<p className="notice">{Array.isArray(preview.supported_methods)&&preview.supported_methods.length>0?'Drop-off tidak tersedia. Pilih metode pengiriman secara eksplisit.':'Metode pengiriman belum tersedia untuk paket ini.'}</p>}
 {canWrite&&Array.isArray(preview.supported_methods)&&preview.supported_methods.length>0&&<label>Metode Pengiriman<select value={method} onChange={e=>{setMethod(e.target.value);setSlot('');setSlug('');setBranchId('');setTracking('')}}>{!method&&<option value="">Pilih metode pengiriman</option>}{preview.supported_methods.map(m=><option key={String(m)} value={String(m)}>{m==='pickUp'?'Dijemput kurir (pickup)':m==='dropOff'?'Antar sendiri (drop-off)':preview.platform==='lazada'?'Bawaan platform':'Drop-off (bawaan Seller)'}</option>)}</select></label>}
 {method==='pickUp'&&Array.isArray(preview.pickup_slots)&&preview.pickup_slots.length>0&&<label>Jadwal Jemput<select value={slot} onChange={e=>setSlot(e.target.value)}><option value="">Pilih jadwal</option>{(preview.pickup_slots as Row[]).map((s,i)=><option key={i} value={JSON.stringify({pickup_time_id:s.pickup_time_id,address_id:s.address_id})}>{display(s.date)} {display(s.time_text)} · Alamat {display(s.address_id)}</option>)}</select></label>}
 {method==='dropOff'&&Array.isArray(preview.dropoff_slugs)&&preview.dropoff_slugs.length>0&&<label>Kode Kurir Drop-off<select value={slug} onChange={e=>setSlug(e.target.value)}><option value="">Pilih kode kurir</option>{preview.dropoff_slugs.map(s=><option key={String(s)}>{String(s)}</option>)}</select></label>}
 {method==='dropOff'&&Array.isArray(preview.dropoff_branch_ids)&&preview.dropoff_branch_ids.length>0&&<label>Cabang Drop-off<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">Pilih cabang</option>{preview.dropoff_branch_ids.map(s=><option key={String(s)}>{String(s)}</option>)}</select></label>}
 {method==='dropOff'&&preview.platform==='shopee'&&<label>Nomor Resi (jika Kurir Non-terintegrasi)<input value={tracking} onChange={e=>setTracking(e.target.value)} maxLength={100}/></label>}
 {canWrite&&preview.pickup_dropoff_selection_available===true&&<p className="muted">Pilih metode serta slot atau cabang yang diwajibkan sebelum konfirmasi.</p>}
 <div className="actions">{canWrite&&Array.isArray(preview.supported_methods)&&preview.supported_methods.includes(method)&&<button className="primary" disabled={busy||!online||(method==='pickUp'&&Array.isArray(preview.pickup_slots)&&preview.pickup_slots.length>0&&!slot)||(method==='dropOff'&&((Array.isArray(preview.dropoff_slugs)&&preview.dropoff_slugs.length>0&&!slug)||(Array.isArray(preview.dropoff_branch_ids)&&preview.dropoff_branch_ids.length>0&&!branchId)))} onClick={()=>{if(window.confirm('Proses pesanan nyata ini dengan metode dan pilihan yang ditampilkan?'))void run('arrange')}}>Konfirmasi proses</button>}
 {preview.label_available===true&&<button className="quiet" disabled={busy} onClick={()=>void run('label')}>Cetak Resi</button>}
 </div></Sheet>}
 {labelOpen&&<LabelPdf targets={[labelTarget(account.id,order)]} onClose={()=>setLabelOpen(false)} onPrinted={onPrinted}/>}
 </div>
}
