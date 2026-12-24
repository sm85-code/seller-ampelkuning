import {useEffect,useState} from 'react'
import {api,err} from '../api'

type DeviceStatus={configured:boolean;public_key:string|null;registered:boolean}
const supported=()=>typeof Notification!=='undefined'&&'serviceWorker' in navigator&&'PushManager' in window
function keyBytes(key:string){
 const decoded=atob(key.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-key.length%4)%4))
 return Uint8Array.from(decoded,c=>c.charCodeAt(0))
}
async function registration(){
 return await navigator.serviceWorker.getRegistration() || await navigator.serviceWorker.register('/sw.js')
}
async function activeRegistration(){
 await registration()
 return await navigator.serviceWorker.ready
}
export function DeviceNotifications(){
 const [permission,setPermission]=useState(supported()?Notification.permission:'unsupported')
 const [status,setStatus]=useState<DeviceStatus|null>(null)
 const [active,setActive]=useState(false),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[failure,setFailure]=useState('')
 async function refresh(){
  const data=await api<DeviceStatus>('/notifications/device')
  setStatus(data)
  if(supported()){
   setPermission(Notification.permission)
   const reg=await navigator.serviceWorker.getRegistration()
   setActive(Boolean(data.registered&&await reg?.pushManager.getSubscription()&&Notification.permission==='granted'))
  }
 }
 useEffect(()=>{let alive=true
  const check=()=>{if(alive)void refresh().catch(e=>{if(alive)setFailure(err(e))})}
  check();window.addEventListener('focus',check)
  return()=>{alive=false;window.removeEventListener('focus',check)}
 },[])
 async function act(action:'enable'|'disable'|'test'){
  setBusy(true);setFailure('');setMessage('')
  try{
   if(action==='enable'){
    if(!status?.public_key)throw new Error('Web Push belum dikonfigurasi.')
    const allowed=await Notification.requestPermission();setPermission(allowed)
    if(allowed!=='granted')throw new Error('Izin notifikasi belum diberikan.')
    const reg=await activeRegistration()
    const key=keyBytes(status.public_key)
    let sub=await reg.pushManager.getSubscription()
    if(sub&&sub.options.applicationServerKey&&Array.from(new Uint8Array(sub.options.applicationServerKey)).join(',')!==Array.from(key).join(',')){
     await sub.unsubscribe();sub=null
    }
    sub=sub||await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key})
    const info=sub.toJSON()
    await api('/notifications/device','PUT',{endpoint:info.endpoint,keys:info.keys})
    setMessage('Notifikasi server diaktifkan pada perangkat ini.')
   }else if(action==='disable'){
    await api('/notifications/device','DELETE')
    const sub=await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()
    if(sub)await sub.unsubscribe()
    setActive(false);setMessage('Notifikasi perangkat dinonaktifkan.')
   }else{
    await api('/notifications/test','POST')
    setMessage('Tes dikirim dan diterima penyedia push. Periksa notifikasi perangkat Anda.')
   }
  }catch(e){setFailure(err(e))}
  finally{setBusy(false);await refresh().catch(e=>setFailure(err(e)))}
 }
 return <div>
  <p>Status Izin: {({granted:'Diizinkan',denied:'Ditolak',default:'Belum Ditentukan',unsupported:'Tidak Didukung'} as Record<string,string>)[permission]}</p>
  <p>Status Server: {status===null?'Memeriksa…':!status.configured?'Belum Dikonfigurasi':active?'Aktif':'Belum Aktif'}</p>
  {failure&&<p role="alert" className="error">{failure}</p>}{message&&<p role="status">{message}</p>}
  <div className="actions">
   <button className="primary" disabled={busy||!status?.configured||permission==='unsupported'||permission==='denied'||active} onClick={()=>void act('enable')}>Aktifkan Notifikasi</button>
   <button className="quiet" disabled={busy||!active||!status?.configured} onClick={()=>void act('test')}>Tes Notifikasi</button>
   <button className="quiet" disabled={busy||!status?.registered} onClick={()=>void act('disable')}>Nonaktifkan Notifikasi</button>
  </div>
  <p className="muted">Notifikasi pesanan baru dikirim oleh server untuk akun dan toko yang dapat Anda akses. Aktifkan pada setiap perangkat yang diinginkan. Jika izin ditolak, ubah izin di pengaturan browser. Keluar dari akun menonaktifkan notifikasi pada perangkat ini.</p>
 </div>
}
