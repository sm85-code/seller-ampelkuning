import {useState} from 'react'
import {Sheet} from './Sheet'

export function imageSource(value:unknown):string|undefined{
 if(typeof value!=='string')return
 try{const u=new URL(value);if(u.protocol==='https:'&&!u.username&&!u.password)return u.href}catch{/* Invalid source: show placeholder */}
}

export function ProductPhoto({src,title,large=false}:{src:unknown;title:string;large?:boolean}){
 const url=imageSource(src)
 const [failed,setFailed]=useState(false),[open,setOpen]=useState(false)
 if(!url||failed)return <span className={'product-photo photo-placeholder '+(large?'photo-large':'')} role="img" aria-label="Foto tidak tersedia"><svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.5"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="2"/><path d="m3 18 6-6 4 4 4-4 4 4"/></svg></span>
 return <><button type="button" className={'product-photo '+(large?'photo-large':'')} aria-label={'Perbesar foto '+title} onClick={()=>setOpen(true)}><img src={url} alt={title} loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(true)}/></button>{open&&<Sheet title="Foto produk" onClose={()=>setOpen(false)}><img className="photo-preview" src={url} alt={title} referrerPolicy="no-referrer"/></Sheet>}</>
}
