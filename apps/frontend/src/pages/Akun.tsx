import {useEffect,useState} from 'react'
import {api,err,type Account,type Row,type User} from '../api'
import {Alert,Panel} from '../App'
import {Records,Skeleton} from '../ui/Records'
import {ConfirmDialog,notify,useOnline} from '../ui/Feedback'

export function Akun({user,accounts,onAdd,onChanged}:{user:User;accounts:Account[];onAdd:()=>void;onChanged:()=>Promise<void>}){
 const admin=user.role==='super_admin',online=useOnline()
 const [all,setAll]=useState<Row[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const [pending,setPending]=useState<{id:string;body:Row;message:string}|null>(null)
 const [version,setVersion]=useState(0)
 useEffect(()=>{
  if(!admin)return
  const c=new AbortController();setBusy(true);setError('')
  api<Row[]>('/admin/accounts','GET',undefined,c.signal)
   .then(r=>{if(!c.signal.aborted)setAll(r)})
   .catch(e=>{if(!c.signal.aborted)setError(err(e))})
   .finally(()=>{if(!c.signal.aborted)setBusy(false)})
  return()=>c.abort()
 },[admin,version])
 const rows=admin?all.map(r=>({...r,session_status:accounts.find(a=>a.id===r.id)?.session_status||'unavailable'})):accounts.map(a=>({...a}))
 async function change(){
  if(!pending||!online||busy)return
  const target=pending;setPending(null);setBusy(true);setError('')
  try{await api('/admin/accounts/'+encodeURIComponent(target.id),'PATCH',target.body);notify('Izin akun berhasil diperbarui.');await onChanged();setVersion(v=>v+1)}
  catch(e){setError(err(e));notify(err(e),true)}finally{setBusy(false)}
 }
 function ask(r:Row,body:Row,message:string){setPending({id:String(r.id),body,message})}
 return <Panel title="Daftar akun EasyBoss" action={user.role!=='staff'&&(!user.service||user.service.modules.includes('stores'))?<button className="quiet" disabled={!online} onClick={onAdd}>Tambah akun</button>:undefined}>
  <Alert message={error}/>{error&&<button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba lagi</button>}
  {pending&&<ConfirmDialog message={pending.message} cancel={()=>setPending(null)} confirm={()=>void change()}/>}
  {busy?<Skeleton/>:<Records rows={rows} keys={['account_label','state','session_status','read_enabled','write_enabled']} action={admin?r=><div className="actions">
   <button className="quiet" disabled={!online} onClick={()=>ask(r,{active:r.state!=='active'},'Ubah status aktif akun ini?')}>{r.state==='active'?'Nonaktifkan':'Aktifkan'}</button>
   <button className="quiet" disabled={!online} onClick={()=>ask(r,{read_enabled:!r.read_enabled},'Ubah izin baca akun ini?')}>{r.read_enabled?'Matikan baca':'Izinkan baca'}</button>
   <button className="quiet" disabled={!online} onClick={()=>ask(r,{write_enabled:!r.write_enabled},r.write_enabled?'Matikan izin aksi tulis akun ini?':'Izinkan aksi tulis pesanan dan produk nyata untuk akun ini?')}>{r.write_enabled?'Matikan aksi tulis':'Izinkan aksi tulis'}</button>
  </div>:undefined}/>}
 </Panel>
}
