import {useEffect,useRef,useState} from 'react'
import {api,err,type Row} from '../api'
import {Sheet} from './Sheet'
import {sourceDate} from '../format'

export type PrintStatus='all'|'unprinted'|'printed'
export const printStatusLabels:Record<PrintStatus,string>={all:'Semua',unprinted:'Belum Dicetak',printed:'Sudah Dicetak'}
export type LabelTarget={account_id:string;order_id:string;store_id:string;package_id?:string}
export type LabelReceipt=LabelTarget & {package_id:string;printed_at:string}
export const labelTarget=(account:string,row:Row):LabelTarget=>({account_id:account,order_id:String(row.platformOrderSn),store_id:String(row.shopId),...(row.opOrderPackageId!=null?{package_id:String(row.opOrderPackageId)}:{})})
export const labelKey=(account:string,row:Row)=>JSON.stringify([account,String(row.shopId??''),String(row.platformOrderSn??''),String(row.opOrderPackageId??'')])
export function latestPrint(...values:unknown[]){
 const valid=values.filter(v=>Number.isFinite(sourceDate(v).getTime()))
 return valid.sort((a,b)=>sourceDate(b).getTime()-sourceDate(a).getTime())[0]??null
}
export function labelClosed(row:Row){
 return [row.order_status,row.order_phase].some(v=>['cancelled','return','unpaid','cancel_requested'].includes(String(v)))
}
export function canRequestLabel(row:Row){
 // Cached eligibility can predate the expanded historical status contract.
 // The server rechecks the actual package on every retrieval.
 return !labelClosed(row)&&(row.labelAvailable===true||row.order_status==='completed'||!!(row.logisticsNo||row.trackingNo))
}
export const printedAt=(row:Row)=>latestPrint(row.label_printed_at,row.seller_printed_at,row.gmtPrintWaybill)
export function matchesPrintStatus(row:Row,status:PrintStatus){
 return status==='all'||(status==='printed'?printedAt(row)!=null:canRequestLabel(row)&&printedAt(row)==null)
}
function receipt(target:LabelTarget,res:Row,onPrinted?: (r:LabelReceipt)=>void){
 if(typeof res.seller_printed_at==='string'&&typeof res.package_id==='string'&&
   res.order_id===target.order_id&&res.store_id===target.store_id&&
   (!target.package_id||target.package_id===res.package_id)&&Number.isFinite(sourceDate(res.seller_printed_at).getTime()))
  onPrinted?.({...target,package_id:res.package_id,printed_at:res.seller_printed_at})
}
export async function loadLabels(targets:LabelTarget[],signal?:AbortSignal,onPrinted?: (r:LabelReceipt)=>void){
 if(!targets.length||targets.length>20)throw new Error('Pilih 1–20 pesanan.')
 // A single label is already an official PDF. Preserve its original bytes;
 // no PDF re-encoding, page copy or extra lazy-loaded library on mobile.
 if(targets.length===1){
  try{
   const res=await api<Row>('/dashboard/order-actions/label','POST',targets[0],signal)
   if(typeof res.pdf_base64!=='string'||!res.pdf_base64.startsWith('JVBERi0'))throw new Error('PDF tidak valid')
   const bytes=Uint8Array.from(atob(res.pdf_base64),c=>c.charCodeAt(0))
   receipt(targets[0],res,onPrinted)
   return {bytes,count:1,failed:[] as string[]}
  }catch(e){if(signal?.aborted)throw e;return {bytes:null,count:0,failed:[targets[0].order_id]}}
 }
 const {PDFDocument}=await import('pdf-lib')
 const combined=await PDFDocument.create(),failed:string[]=[]
 let count=0
 for(const target of targets){
  if(signal?.aborted)throw new Error('Dibatalkan.')
  try{
   const res=await api<Row>('/dashboard/order-actions/label','POST',target,signal)
   if(typeof res.pdf_base64!=='string'||!res.pdf_base64.startsWith('JVBERi0'))throw new Error('PDF tidak valid')
   const source=await PDFDocument.load(Uint8Array.from(atob(res.pdf_base64),c=>c.charCodeAt(0)))
   const pages=await combined.copyPages(source,source.getPageIndices())
   if(!pages.length)throw new Error('PDF kosong')
   for(const page of pages)combined.addPage(page)
   count++
   receipt(target,res,onPrinted)
  }catch(e){if(signal?.aborted)throw e;failed.push(target.order_id)}
 }
 return {bytes:count?await combined.save():null,count,failed}
}
export function LabelPdf({targets,onClose,onPrinted}:{targets:LabelTarget[];onClose:()=>void;onPrinted?: (r:LabelReceipt)=>void}){
 const [url,setUrl]=useState(''),[busy,setBusy]=useState(true),[error,setError]=useState(''),[failed,setFailed]=useState<string[]>([]),[count,setCount]=useState(0)
 const targetsRef=useRef(targets)
 const printedRef=useRef(onPrinted);printedRef.current=onPrinted
 const [retry,setRetry]=useState(0)
 useEffect(()=>{
  setUrl('');setError('');setFailed([]);setCount(0);setBusy(true)
  const c=new AbortController()
  let objectUrl=''
  loadLabels(targetsRef.current,c.signal,r=>{if(!c.signal.aborted)printedRef.current?.(r)}).then(r=>{
   if(c.signal.aborted)return
   setFailed(r.failed);setCount(r.count)
   if(!r.bytes){setError('Tidak ada PDF resi yang berhasil diambil.');return}
   objectUrl=URL.createObjectURL(new Blob([new Uint8Array(r.bytes)],{type:'application/pdf'}));setUrl(objectUrl)
  }).catch(e=>{if(!c.signal.aborted)setError(err(e))}).finally(()=>{if(!c.signal.aborted)setBusy(false)})
  return()=>{c.abort();if(objectUrl)URL.revokeObjectURL(objectUrl)}
 },[retry])
 return <Sheet title="Pratinjau PDF Resi" wide onClose={onClose}>
 {busy&&<p role="status">Mengambil PDF resmi dari EasyBoss…</p>}
 {error&&<p role="alert" className="alert">{error}</p>}
 {failed.length>0&&<p role="alert" className="alert">Resi gagal / tidak tersedia: {failed.join(', ')}. Tidak disertakan dalam PDF.</p>}
 {!busy&&failed.length>0&&<button type="button" className="quiet" onClick={()=>setRetry(n=>n+1)}>Coba Ambil Resi Lagi</button>}
 {url&&<><p>{count} dari {targets.length} resi tersedia. Waktu cetak dicatat saat PDF berhasil diambil; bukan konfirmasi printer. Tidak mengatur pengiriman.</p><iframe className="label-pdf-preview" title="PDF resi" src={url}/><div className="actions"><a className="quiet pdf-link" href={url} download={targets.length===1?'resi-'+targets[0].order_id+'.pdf':'resi-massal.pdf'}>Unduh PDF</a><a className="primary pdf-link" href={url} target="_blank" rel="noopener noreferrer">Buka & Cetak PDF</a></div><p className="muted">Jika pratinjau tidak didukung HP, buka PDF atau unduh lalu cetak melalui penampil PDF perangkat.</p></>}
 </Sheet>
}
