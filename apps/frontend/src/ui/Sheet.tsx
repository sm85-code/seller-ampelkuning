import {useEffect,useRef,type ReactNode} from 'react'
import {createPortal} from 'react-dom'

const stack: HTMLElement[]=[]
let previousOverflow=''
let rootWasInert=false
const focusable='button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex="0"]'
export function Sheet({title,onClose,children,wide=false,busy=false,fullscreen=false}:{title:string;onClose:()=>void;children:ReactNode;wide?:boolean;busy?:boolean;fullscreen?:boolean}){
 const ref=useRef<HTMLDivElement>(null)
 const close=useRef(onClose);close.current=onClose
 const locked=useRef(busy);locked.current=busy
 useEffect(()=>{
  const el=ref.current!;const previous=document.activeElement as HTMLElement|null
  const parent=stack.at(-1);parent?.setAttribute('aria-hidden','true');parent?.setAttribute('inert','')
  if(!stack.length){previousOverflow=document.body.style.overflow;document.body.style.overflow='hidden';const root=document.getElementById('root');rootWasInert=root?.hasAttribute('inert')??false;root?.setAttribute('inert','')}
  stack.push(el);el.focus()
  const key=(e:KeyboardEvent)=>{
   if(stack.at(-1)!==el)return
   if(e.key==='Escape'&&!locked.current){e.preventDefault();close.current()}
   if(e.key==='Tab'){
    const items=Array.from(el.querySelectorAll<HTMLElement>(focusable))
    if(!items.length){e.preventDefault();return}
    const first=items[0],last=items[items.length-1]
    if(e.shiftKey&&(document.activeElement===first||document.activeElement===el)){e.preventDefault();last.focus()}
    else if(!e.shiftKey&&(document.activeElement===last||document.activeElement===el)){e.preventDefault();first.focus()}
   }
  }
  document.addEventListener('keydown',key)
  return()=>{document.removeEventListener('keydown',key);const index=stack.indexOf(el);if(index>=0)stack.splice(index,1);const top=stack.at(-1);top?.removeAttribute('aria-hidden');top?.removeAttribute('inert');if(!top){document.body.style.overflow=previousOverflow;if(!rootWasInert)document.getElementById('root')?.removeAttribute('inert')} if(previous?.isConnected)previous.focus()}
 },[])
 return createPortal(<div className="sheet-overlay" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)onClose()}}><div ref={ref} className={'sheet '+(wide?'sheet-wide':'')+(fullscreen?' sheet-fullscreen':'')} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}><div className="sheet-handle"/><header className="sheet-header"><div><p className="eyebrow">AMPEL KUNING · SELLER</p><h2>{title}</h2></div><button className="quiet sheet-close" disabled={busy} onClick={onClose}>Tutup</button></header><div className="sheet-body">{children}</div></div></div>,document.body)
}
