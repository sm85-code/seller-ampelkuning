import {useEffect,useRef,useState} from 'react'
import {api,err,type Row} from '../api'
import {Sheet} from './Sheet'

export type LabelTarget={account_id:string;order_id:string;store_id:string}
export const labelTarget=(account:string,row:Row):LabelTarget=>({account_id:account,order_id:String(row.platformOrderSn),store_id:String(row.shopId)})
export async function loadLabels(targets:LabelTarget[],signal?:AbortSignal){
 if(!targets.length||targets.length>20)throw new Error('Pilih 1–20 pesanan.')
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
  }catch(e){if(signal?.aborted)throw e;failed.push(target.order_id)}
 }
 return {bytes:count?await combined.save():null,count,failed}
}
export function LabelPdf({targets,onClose}:{targets:LabelTarget[];onClose:()=>void}){
 const [url,setUrl]=useState(''),[busy,setBusy]=useState(true),[error,setError]=useState(''),[failed,setFailed]=useState<string[]>([]),[count,setCount]=useState(0)
 const targetsRef=useRef(targets)
 useEffect(()=>{
  const c=new AbortController()
  let objectUrl=''
  loadLabels(targetsRef.current,c.signal).then(r=>{
   if(c.signal.aborted)return
   setFailed(r.failed);setCount(r.count)
   if(!r.bytes){setError('Tidak ada PDF resi yang berhasil diambil.');return}
   objectUrl=URL.createObjectURL(new Blob([new Uint8Array(r.bytes)],{type:'application/pdf'}));setUrl(objectUrl)
  }).catch(e=>{if(!c.signal.aborted)setError(err(e))}).finally(()=>{if(!c.signal.aborted)setBusy(false)})
  return()=>{c.abort();if(objectUrl)URL.revokeObjectURL(objectUrl)}
 },[])
 return <Sheet title="Pratinjau PDF resi" wide onClose={onClose}>
 {busy&&<p role="status">Mengambil PDF resmi dari EasyBoss…</p>}
 {error&&<p role="alert" className="alert">{error}</p>}
 {failed.length>0&&<p role="alert" className="alert">Resi gagal / tidak tersedia: {failed.join(', ')}. Tidak disertakan dalam PDF.</p>}
 {url&&<><p>{count} dari {targets.length} resi tersedia. Tidak mengatur pengiriman.</p><iframe className="label-pdf-preview" title="PDF resi" src={url}/><div className="actions"><a className="quiet pdf-link" href={url} download={targets.length===1?'resi-'+targets[0].order_id+'.pdf':'resi-massal.pdf'}>Unduh PDF</a><a className="primary pdf-link" href={url} target="_blank" rel="noopener noreferrer">Buka & cetak PDF</a></div><p className="muted">Jika pratinjau tidak didukung HP, buka PDF atau unduh lalu cetak melalui penampil PDF perangkat.</p></>}
 </Sheet>
}
