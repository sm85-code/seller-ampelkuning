import {useEffect,useRef,useState} from 'react'
import {api,err,query,type Row} from '../api'
import {formatWib} from '../format'
import {ConfirmDialog,useOnline} from './Feedback'

export type Target={kind:'orders'|'order_numbers'|'products';platform?:string;store_id?:string;order_numbers?:string[]}
export type SyncState={synced:boolean;pending:boolean;synced_at:string|null;reason:string|null;progress_status?:string|null;progress_done?:number;progress_total?:number;progress_at?:string|null;snapshot_at?:string|null;latest_synced_at?:string|null;progress_unit?:string;baseline?:boolean}
export type SyncJob=Target&SyncState&{baseline?:boolean}
export const notSynced:SyncState={synced:false,pending:false,synced_at:null,reason:null}
export const canSyncRow=(r:Row)=>['shopee','tiktok','lazada'].includes(String(r.platform))&&/^[A-Za-z0-9_-]{1,100}$/.test(String(r.shopId??''))&&/^[A-Za-z0-9_-]{1,100}$/.test(String(r.platformOrderSn??''))
export function groupOrders(rows:Row[]):Target[]{
 const groups=new Map<string,Target>()
 for(const r of rows){
  if(!canSyncRow(r))continue
  const key=JSON.stringify([r.platform,r.shopId])
  const target=groups.get(key)??{kind:'order_numbers',platform:String(r.platform),store_id:String(r.shopId),order_numbers:[]}
  if(!target.order_numbers!.includes(String(r.platformOrderSn)))target.order_numbers!.push(String(r.platformOrderSn))
  groups.set(key,target)
 }
 return [...groups.values()]
}
export function jobStatus(jobs:SyncJob[],target:Target):SyncState{
 const matching=jobs.filter(j=>j.kind===target.kind&&(target.kind==='orders'||(j.platform===target.platform&&j.store_id===target.store_id))&&
  (target.kind!=='order_numbers'||j.baseline||target.order_numbers?.every(n=>j.order_numbers?.includes(n))))
 return matching.find(j=>!j.baseline)??matching[0]??notSynced
}
export function SyncBadge({state,compact=false}:{state:SyncState;compact?:boolean}){
 if(compact){
  const stamp=formatWib(state.latest_synced_at??state.synced_at)
  const time=stamp.replace(/^.*?, (\d{2}):(\d{2}) WIB$/, '$1.$2 WIB')
  const reason=state.reason?.trim().replace(/\s+/g,' ')
  const progress=state.progress_status
  const label=progress==='success'?null:progress==='failed'?(reason?'Gagal: '+reason:'Gagal'):progress==='running'?'Berjalan '+(state.progress_done??0)+'/'+(state.progress_total??0)+' '+(state.progress_unit??'Tahap'):progress==='queued'||state.pending?('Antre'+(reason?' · '+reason:'')):reason||null
  return <span className="context-sync-status context-sync-compact" role="status"><strong className={'status-badge status-'+(state.synced?'ok':'pending')}>{state.synced?'Tersinkron':'Belum Tersinkron'}</strong><small className="sync-time" title={stamp}>{time}</small>{label&&<small className="sync-progress" title={label}>· {label}</small>}</span>
 }
 const progress=state.progress_status
 const label=progress==='queued'?'Antre':progress==='running'?'Berjalan '+(state.progress_done??0)+'/'+(state.progress_total??0)+' '+(state.progress_unit??'Tahap'):progress==='success'?'Selesai':progress==='failed'?'Gagal':state.pending?'Antre':null
 return <span className="context-sync-status"><strong className={'status-badge status-'+(state.synced?'ok':'pending')}>{state.synced?'Tersinkron':'Belum Tersinkron'}</strong><small>{state.snapshot_at?'Sinkron Marketplace Terakhir:':'Terakhir:'} {formatWib(state.latest_synced_at??state.synced_at)}</small>{state.latest_synced_at&&state.synced_at&&state.latest_synced_at!==state.synced_at&&<small>Cakupan Tertua: {formatWib(state.synced_at)}</small>}{state.snapshot_at&&<small>Data Diperbarui: {formatWib(state.snapshot_at)}</small>}{(label||state.reason)&&<small role="status">{[label,state.progress_at?formatWib(state.progress_at):null,state.reason].filter(Boolean).join(' · ')}</small>}</span>
}
export function useContextSync({accountId,domain,enabled,onSynced}:{accountId:string;domain:'orders'|'products';enabled:boolean;onSynced:()=>void}){
 const online=useOnline(),[jobs,setJobs]=useState<SyncJob[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[version,setVersion]=useState(0)
 const [confirm,setConfirm]=useState<{targets:Target[];message:string}|null>(null)
 const callbacks=useRef(onSynced);callbacks.current=onSynced
 const pending=useRef(false)
 const scope=accountId+'|'+domain
 useEffect(()=>{pending.current=false;setJobs([]);setError('');setConfirm(null)},[scope])
 useEffect(()=>{
  if(!enabled||!online)return
  const c=new AbortController()
  let timer:ReturnType<typeof setTimeout>|undefined
  async function load(){
   try{
    const data=await api<{items:SyncJob[]}>('/sync/operations'+query({account_id:accountId,domain}),'GET',undefined,c.signal)
    if(c.signal.aborted)return
    const items=Array.isArray(data.items)?data.items:[]
    setJobs(items);setError('')
    const active=items.some(j=>j.pending)
    if(pending.current&&!active&&items.some(j=>j.synced))callbacks.current()
    pending.current=active
    timer=setTimeout(load,active?5000:30000)
   }catch(e){if(!c.signal.aborted){setError(err(e));timer=setTimeout(load,30000)}}
  }
  void load()
  return()=>{c.abort();if(timer)clearTimeout(timer)}
 },[scope,enabled,online,version])
 async function submit(targets:Target[]){
  setConfirm(null);setBusy(true);setError('')
  try{
   const data=await api<{items:SyncJob[]}>('/sync/operations','POST',{account_id:accountId,targets})
   const incoming=Array.isArray(data.items)?data.items:[]
   setJobs(old=>[...incoming,...old.filter(j=>!incoming.some(n=>n.kind===j.kind&&n.platform===j.platform&&n.store_id===j.store_id&&JSON.stringify(n.order_numbers)===JSON.stringify(j.order_numbers)))])
   pending.current=incoming.some(j=>j.pending)||pending.current;setVersion(v=>v+1)
  }catch(e){setError(err(e))}finally{setBusy(false)}
 }
 function request(targets:Target[]){
  if(!targets.length||!online||busy)return
  if(targets.some(t=>(t.order_numbers?.length??0)>20)){setError('Maksimal 20 Nomor Pesanan Per Toko');return}
  const message=targets[0].kind==='orders'?'Sinkronkan Semua Pesanan Akun Aktif (Perubahan 30 Hari Terakhir)?':targets[0].kind==='products'?'Sinkronkan Produk Toko Terpilih?':'Sinkronkan '+targets.reduce((n,t)=>n+(t.order_numbers?.length??0),0)+' Pesanan Terpilih?'
  setConfirm({targets,message})
 }
 return {jobs,busy:busy||!online,error,request,dialog:confirm?<ConfirmDialog message={confirm.message} cancel={()=>setConfirm(null)} confirm={()=>void submit(confirm.targets)}/>:null}
}
