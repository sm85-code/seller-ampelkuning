import {useEffect,useState,type ReactNode} from 'react'
import {Sheet} from './Sheet'

export function useCompactScreen(){
 const [mobile,setMobile]=useState(()=>typeof window.matchMedia==='function'&&window.matchMedia('(max-width: 640px)').matches)
 useEffect(()=>{
  if(typeof window.matchMedia!=='function')return
  const media=window.matchMedia('(max-width: 640px)')
  const change=()=>setMobile(media.matches)
  change();media.addEventListener?.('change',change)
  return()=>media.removeEventListener?.('change',change)
 },[])
 return mobile
}

/** Verbose supporting information remains accessible without pushing the mobile list below the fold. */
export function ResponsiveDetails({title,children}:{title:string;children:ReactNode}){
 const mobile=useCompactScreen()
 return mobile?<details className="compact-source-details"><summary>{title}</summary><div>{children}</div></details>:<>{children}</>
}

/** Primary navigation stays outside the secondary-filter sheet at every size. */
export const marketplaceOptions={'':'Semua',shopee:'Shopee',tiktok:'TikTok',lazada:'Lazada'}
export const marketplaceIds=['shopee','tiktok','lazada'] as const

/** Marketplace selection is a top-level tab group, never a secondary filter. */
export function MarketplaceTabs({value,onChange}:{value:string;onChange:(v:string)=>void}){
 return <div className="marketplace-tabs" role="group" aria-label="Platform">{Object.entries(marketplaceOptions).map(([id,name])=><button type="button" key={id} className="chip" aria-pressed={id===value} onClick={()=>onChange(id)}>{name}</button>)}</div>
}
export function PrimaryChoices({label,options,value,onChange,className=''}:{label:string;options:Record<string,string>;value:string;onChange:(v:string)=>void;className?:string}){
 const mobile=useCompactScreen()
 if(!mobile)return <label className={className}>{label}<select value={value} onChange={e=>onChange(e.target.value)}>{Object.entries(options).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
 return <div className={'primary-choices '+className}><div className="primary-choice-strip" role="group" aria-label={label}>{Object.entries(options).map(([id,name])=><button type="button" key={id} className="chip" aria-pressed={id===value} onClick={()=>onChange(id)}>{name}</button>)}</div></div>
}

/** Keep query state in the page. Only the presentation changes at 640px. */
export function ResponsiveFilters({children,search,actions,primary,after,className='',activeCount=0,summary=[],desktopSheet=false,onOpen,onApply,applyDisabled=false}:{children?:ReactNode;search?:ReactNode;actions?:ReactNode;primary?:ReactNode;after?:ReactNode;className?:string;activeCount?:number;summary?:(string|{label:string;removeLabel:string;onRemove:()=>void})[];desktopSheet?:boolean;onOpen?:()=>void;onApply?:()=>void;applyDisabled?:boolean}){
 const mobile=useCompactScreen()
 const [open,setOpen]=useState(false)
 useEffect(()=>{if(!mobile&&!desktopSheet)setOpen(false)},[mobile,desktopSheet])
 if((!mobile&&!desktopSheet)||className==='refresh-only')return <div className={'filters '+className}>{primary}{children}{search}{actions}</div>
 if(className==='primary-only')return <div className="primary-only-bar">{primary}{actions}</div>
 return <div className={"mobile-filter-bar"+(desktopSheet?" order-filter-bar":"")}>
  {primary}<div className={'mobile-filter-row'+(search?'':' filter-row-no-search')}>{search}<button type="button" className="quiet filter-trigger" aria-haspopup="dialog" aria-expanded={open} onClick={()=>{onOpen?.();setOpen(true)}}><svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M4 7h16M7 12h10M10 17h4"/><circle cx="8" cy="7" r="2" fill="var(--panel)"/><circle cx="15" cy="12" r="2" fill="var(--panel)"/></svg>Filter{activeCount>0&&<span className="filter-count" aria-label={activeCount+' filter aktif'}>{activeCount}</span>}</button></div>
  {summary.length>0&&<div className="filter-summary" aria-label="Filter aktif">{summary.filter(Boolean).map((value,i)=>typeof value==='string'?<span key={i}>{value}</span>:<button key={i} type="button" className="filter-summary-remove" aria-label={value.removeLabel} onClick={value.onRemove}>{value.label}<span aria-hidden="true">×</span></button>)}</div>}
  {after}
  {open&&<Sheet title="Filter" onClose={()=>setOpen(false)}><div className="mobile-filter-fields">{children}</div>{actions&&<div className="filter-sheet-actions">{actions}</div>}<button type="button" className="primary filter-done" disabled={applyDisabled} onClick={()=>{onApply?.();setOpen(false)}}>{desktopSheet?"Tampilkan Hasil":"Tampilkan hasil"}</button></Sheet>}
 </div>
}
