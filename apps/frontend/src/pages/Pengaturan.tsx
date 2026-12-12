import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {columns} from '../i18n'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
export function Settings({user,onLogout,onRefresh}:{user:User;onLogout:()=>void;onRefresh:()=>void}){
 const [permission,setPermission]=useState(typeof Notification==='undefined'?'unsupported':Notification.permission),[error,setError]=useState('')
 const online=useOnline(),[install,setInstall]=useState<(Event & {prompt:()=>Promise<void>})|null>(null)
 useEffect(()=>{const receive=(e:Event)=>{e.preventDefault();setInstall(e as Event & {prompt:()=>Promise<void>})};window.addEventListener('beforeinstallprompt',receive);return()=>window.removeEventListener('beforeinstallprompt',receive)},[])
 async function changePassword(e:FormEvent<HTMLFormElement>){e.preventDefault();const form=e.currentTarget;setError('');try{await api('/auth/change-password','POST',fields(form));form.reset();notify('Password berhasil diubah.')}catch(e){setError(err(e));notify(err(e),true)}}
 async function request(){try{setPermission(await Notification.requestPermission())}catch(e){setError(err(e))}}
 return <><Panel title="Profil"><p>{user.full_name} · {user.email}</p><div className="actions"><button className="quiet" onClick={onRefresh}>Muat ulang akun & izin</button><button className="primary" onClick={onLogout}>Keluar</button></div></Panel><Panel title="Notifikasi perangkat"><Alert message={error}/><p>Status izin: {({granted:'Diizinkan',denied:'Ditolak',default:'Belum ditentukan',unsupported:'Tidak didukung'} as Record<string,string>)[permission]}</p><button className="quiet" disabled={permission!=='default'} onClick={request}>Minta izin notifikasi</button><p className="muted">Izin lokal saja. Pengiriman push dari server belum diaktifkan. Jika ditolak, ubah izin di pengaturan browser.</p></Panel>{user.role==='staff'&&<Panel title="Ubah password"><Alert message={error}/><form onSubmit={changePassword}><Field label="Password saat ini" name="current_password" type="password"/><Field label="Password baru" name="new_password" type="password" minLength={12}/><button className="primary" disabled={!online}>Ubah password</button></form></Panel>}<Panel title="Pasang aplikasi"><button className="quiet" disabled={!install} onClick={()=>{if(install)void install.prompt().then(()=>setInstall(null))}}>Pasang aplikasi</button><p>Gunakan menu browser “Instal aplikasi” atau “Tambahkan ke layar utama” jika tersedia. Data akun tidak disimpan untuk akses luring.</p></Panel></>
}
