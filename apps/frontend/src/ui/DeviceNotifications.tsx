import {useEffect,useState} from 'react'
import {api,err} from '../api'

type DeviceStatus={configured:boolean;public_key:string|null;registered:boolean}
const supported=()=>window.isSecureContext&&typeof Notification!=='undefined'&&'serviceWorker' in navigator&&'PushManager' in window
function keyBytes(key:string){
 const decoded=atob(key.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-key.length%4)%4))
 return Uint8Array.from(decoded,c=>c.charCodeAt(0))
}
async function registration(){
 return await navigator.serviceWorker.getRegistration() || await navigator.serviceWorker.register('/sw.js')
}
async function bounded<T>(promise:Promise<T>,ms:number,message:string):Promise<T>{
 let timer:ReturnType<typeof setTimeout>|undefined
 try{return await Promise.race([promise,new Promise<T>((_,reject)=>{timer=setTimeout(()=>reject(new Error(message)),ms)})])}
 finally{if(timer!==undefined)clearTimeout(timer)}
}
async function activeRegistration(){
 await bounded(registration(),15000,'Service Worker belum siap. Muat ulang halaman, lalu coba lagi.')
 return await bounded(navigator.serviceWorker.ready,15000,'Service Worker belum aktif. Muat ulang halaman, lalu coba lagi.')
}
async function subscribe(reg:ServiceWorkerRegistration,key:Uint8Array<ArrayBuffer>){
 const options={userVisibleOnly:true,applicationServerKey:key}
 try{
  if(await reg.pushManager.permissionState(options)==='denied')
   throw new DOMException('Izin push ditolak','NotAllowedError')
  return await bounded(reg.pushManager.subscribe(options),30000,'Pendaftaran ke layanan push belum selesai. Periksa koneksi dan coba lagi.')
 }catch(e){
  if(e instanceof DOMException&&e.name==='NotAllowedError')
   throw new Error('Browser menolak pendaftaran push. Gunakan profil browser biasa (bukan mode privat), izinkan notifikasi situs, lalu coba lagi.')
  if(e instanceof DOMException&&e.name==='AbortError')
   throw new Error('Browser gagal terhubung ke layanan push. Gunakan Chrome atau Firefox dalam profil biasa, periksa koneksi, lalu coba lagi.')
  throw e
 }
}
async function observeTest(tag:string){
 const reg=await activeRegistration()
 for(let i=0;i<20;i++){
  if((await reg.getNotifications({tag})).some(n=>n.tag===tag))return true
  await new Promise(resolve=>setTimeout(resolve,1000))
 }
 return false
}
export function DeviceNotifications(){
 const [permission,setPermission]=useState(supported()?Notification.permission:'unsupported')
 const [status,setStatus]=useState<DeviceStatus|null>(null)
 const [active,setActive]=useState(false),[local,setLocal]=useState(false),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[failure,setFailure]=useState('')
 async function refresh(){
  const data=await api<DeviceStatus>('/notifications/device')
  setStatus(data)
  if(supported()){
   setPermission(Notification.permission)
   const reg=await navigator.serviceWorker.getRegistration()
   const sub=await reg?.pushManager.getSubscription()
   setLocal(Boolean(sub))
   setActive(Boolean(data.registered&&sub&&Notification.permission==='granted'))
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
    const allowed=Notification.permission==='default'?await Notification.requestPermission():Notification.permission;setPermission(allowed)
    if(allowed!=='granted')throw new Error('Izin notifikasi belum diberikan.')
    const reg=await activeRegistration()
    const key=keyBytes(status.public_key)
    let sub=await reg.pushManager.getSubscription()
    if(sub&&(!status.registered||!sub.options.applicationServerKey||Array.from(new Uint8Array(sub.options.applicationServerKey)).join(',')!==Array.from(key).join(','))){
     if(!await sub.unsubscribe()&&await reg.pushManager.getSubscription())throw new Error('Subscription lama belum bisa dihapus. Nonaktifkan notifikasi, lalu coba lagi.')
     sub=null
    }
    sub=sub||await subscribe(reg,key)
    const info=sub.toJSON()
    await api('/notifications/device','PUT',{endpoint:info.endpoint,keys:info.keys})
    setMessage('Notifikasi server diaktifkan pada perangkat ini.')
   }else if(action==='disable'){
    await api('/notifications/device','DELETE')
    const sub=await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()
    if(sub)await sub.unsubscribe()
    setActive(false);setLocal(false);setMessage('Notifikasi perangkat dinonaktifkan.')
   }else{
    const result=await api<{accepted:boolean;tag?:string}>('/notifications/test','POST')
    setMessage('Penyedia push menerima tes. Memeriksa notifikasi pada perangkat…')
    const observed=result.tag?await observeTest(result.tag).catch(()=>false):false
    setMessage(observed?'Tes berhasil: notifikasi diterima dan ditampilkan oleh browser.':'Penyedia push menerima tes, tetapi tampilan notifikasi belum terverifikasi. Periksa pusat notifikasi perangkat Anda.')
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
   <button className="quiet" disabled={busy||(!status?.registered&&!local)} onClick={()=>void act('disable')}>Nonaktifkan Notifikasi</button>
  </div>
  <p className="muted">Notifikasi pesanan baru dikirim oleh server untuk akun dan toko yang dapat Anda akses. Aktifkan pada setiap perangkat yang diinginkan. Gunakan profil browser biasa, bukan mode privat. Jika izin ditolak, ubah izin di pengaturan browser. Keluar dari akun menonaktifkan notifikasi pada perangkat ini.</p>
 </div>
}
