import {useEffect,useState,type ReactNode} from 'react'
import {Sheet} from './Sheet'

function useCompactScreen(){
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

/** Keep query state in the page. Only the presentation changes at 640px. */
export function ResponsiveFilters({children,search,actions,className='',activeCount=0,summary=[]}:{children:ReactNode;search?:ReactNode;actions?:ReactNode;className?:string;activeCount?:number;summary?:string[]}){
 const mobile=useCompactScreen()
 const [open,setOpen]=useState(false)
 useEffect(()=>{if(!mobile)setOpen(false)},[mobile])
 if(!mobile||className==='refresh-only')return <div className={'filters '+className}>{children}{search}{actions}</div>
 return <div className="mobile-filter-bar">
  <div className="mobile-filter-row">{search}<button type="button" className="quiet filter-trigger" aria-haspopup="dialog" aria-expanded={open} onClick={()=>setOpen(true)}><svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M4 7h16M7 12h10M10 17h4"/><circle cx="8" cy="7" r="2" fill="var(--panel)"/><circle cx="15" cy="12" r="2" fill="var(--panel)"/></svg>Filter{activeCount>0&&<span className="filter-count" aria-label={activeCount+' filter aktif'}>{activeCount}</span>}</button></div>
  {summary.length>0&&<div className="filter-summary" aria-label="Filter aktif">{summary.filter(Boolean).map((value,i)=><span key={i}>{value}</span>)}</div>}
  {open&&<Sheet title="Filter" onClose={()=>setOpen(false)}><div className="mobile-filter-fields">{children}</div>{actions&&<div className="filter-sheet-actions">{actions}</div>}<button type="button" className="primary filter-done" onClick={()=>setOpen(false)}>Tampilkan hasil</button></Sheet>}
 </div>
}
