import {useEffect,useState} from 'react'
import {api,err,query,type Account} from '../api'
import {formatWib} from '../format'
import {useOnline} from './Feedback'

type SyncState={synced:boolean;synced_at:string|null;pending:boolean;reason:string|null}

export function StoreSync({account,platform,onSynced}:{account:Account;platform:string;onSynced:()=>void}){
 const [state,setState]=useState<SyncState|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const online=useOnline()
 const [version,setVersion]=useState(0)
 const scope=account.id+'|'+platform
 useEffect(()=>{
  const controller=new AbortController()
  let timer:ReturnType<typeof setTimeout>|undefined
  let wasPending=false
  setState(null);setError('')
  async function load(){
   try{
    const result=await api<SyncState>('/sync/stores'+query({account_id:account.id,platform}),'GET',undefined,controller.signal)
    if(controller.signal.aborted)return
    setState(result);setError('')
    if(wasPending&&result.synced)onSynced()
    wasPending=result.pending
    if(result.pending)timer=setTimeout(load,5000)
   }catch(e){if(!controller.signal.aborted)setError(err(e))}
  }
  if(online)void load()
  return()=>{controller.abort();if(timer)clearTimeout(timer)}
 },[scope,version,online])
 async function sync(){
  setBusy(true);setError('')
  try{
   const result=await api<SyncState>('/sync/stores','POST',{account_id:account.id,platform})
   setState(result);setVersion(v=>v+1)
   if(result.synced)onSynced()
  }catch(e){setError(err(e))}finally{setBusy(false)}
 }
 return <section className="tracking-update-strip" aria-label="Sinkronisasi Toko">
  <div className="tracking-update-info">
   <strong>{state?.synced?'Tersinkron':'Belum Tersinkron'}</strong>
   <small>{state?.synced_at?'Terakhir: '+formatWib(state.synced_at):'Terakhir: —'}</small>
   {(error||state?.reason)&&<small role="status">{error||state?.reason}</small>}
  </div>
  <button type="button" className="quiet tracking-sync-button" disabled={!online||busy||state?.pending||!state} onClick={()=>void sync()}>{busy||state?.pending?'Menyinkronkan…':'Sinkronkan'}</button>
 </section>
}
