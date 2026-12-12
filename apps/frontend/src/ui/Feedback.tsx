import {useEffect,useRef,useState} from 'react'
export function useOnline(){const [online,setOnline]=useState(navigator.onLine);useEffect(()=>{const update=()=>setOnline(navigator.onLine);window.addEventListener('online',update);window.addEventListener('offline',update);return()=>{window.removeEventListener('online',update);window.removeEventListener('offline',update)}},[]);return online}
type Notice={message:string;failed?:boolean;reload?:boolean}
export function notify(message:string,failed=false){window.dispatchEvent(new CustomEvent('seller-toast',{detail:{message,failed}}))}
export function Toast(){
 const [notice,setNotice]=useState<Notice|null>(null)
 useEffect(()=>{const receive=(e:Event)=>setNotice((e as CustomEvent<Notice>).detail);window.addEventListener('seller-toast',receive);return()=>window.removeEventListener('seller-toast',receive)},[])
 useEffect(()=>{if(!notice||notice.reload)return;const timer=setTimeout(()=>setNotice(null),5000);return()=>clearTimeout(timer)},[notice])
 return notice&&<div className={'toast '+(notice.failed?'toast-error':'toast-success')} role="status" aria-live="polite">{notice.message}{notice.reload&&<button className="quiet" onClick={()=>location.reload()}>Muat ulang</button>}<button className="quiet" aria-label="Tutup pemberitahuan" onClick={()=>setNotice(null)}>Tutup</button></div>
}
export function ConfirmDialog({message,confirm,cancel}:{message:string;confirm:()=>void;cancel:()=>void}){
 const ref=useRef<HTMLButtonElement>(null)
 useEffect(()=>{const previous=document.activeElement as HTMLElement|null;ref.current?.focus();return()=>previous?.focus()},[])
 return <div className="shipping-modal" role="dialog" aria-modal="true" aria-label="Konfirmasi tindakan" onKeyDown={e=>{if(e.key==='Escape')cancel();if(e.key==='Tab'){e.preventDefault();const buttons=e.currentTarget.querySelectorAll('button');(document.activeElement===buttons[0]?buttons[1]:buttons[0]).focus()}}}><div className="panel"><h2>Konfirmasi tindakan</h2><p>{message}</p><div className="actions"><button ref={ref} className="quiet" onClick={cancel}>Batal</button><button className="primary" onClick={confirm}>Konfirmasi</button></div></div></div>
}
