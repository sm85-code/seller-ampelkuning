import {api,query,type Row} from '../api'
import {marketplaceIds} from './ResponsiveFilters'

export const platformValues=(platform:string)=>platform?[platform]:[...marketplaceIds]
export async function platformReads(path:string,params:Record<string,string|number>,platform:string,signal:AbortSignal){
 const results:{platform:string;data:Row}[]=[]
 for(const p of platformValues(platform)){
  if(signal.aborted)throw new Error('Dibatalkan.')
  results.push({platform:p,data:await api<Row>(path+query({...params,platform:p}),'GET',undefined,signal)})
 }
 return results
}
export function combinePlatformRows(results:{platform:string;data:Row}[],field:string,page:number):Row{
 const rows=results.flatMap(({platform,data})=>(Array.isArray(data[field])?data[field] as Row[]:[]).map(r=>({...r,platform:r.platform??platform})))
 const total=results.every(x=>typeof x.data.total==='number')?results.reduce((n,x)=>n+Number(x.data.total),0):null
 const complete=results.every(x=>x.data.complete===true)
 const stamps=results.map(x=>x.data.synced_at).filter((v):v is string=>typeof v==='string').sort()
 const marketStamps=results.map(x=>x.data.marketplace_synced_at).filter((v):v is string=>typeof v==='string').sort()
 const nativeStatuses=[...new Set(results.flatMap(x=>Array.isArray(x.data.native_statuses)?x.data.native_statuses as string[]:[]))].sort()
 return {[field]:rows,total,complete,next_page:complete||page>=1000?null:page+1,
  scope_filtered:results.some(x=>x.data.scope_filtered===true),scoped_total:results.some(x=>x.data.scoped_total===true),
  source:results.every(x=>x.data.source==='EasyBoss snapshot')?'EasyBoss snapshot':results.every(x=>x.data.source==='snapshot')?'snapshot':'mixed',
  synced_at:stamps.length===results.length?stamps[0]:null,stale:results.some(x=>x.data.stale===true),
  native_statuses:nativeStatuses,can_refresh:field==='products'&&results.some(x=>x.data.can_refresh===true),
  ...(field==='products'?{marketplace_synced_at:marketStamps.length===results.length?marketStamps[0]:null,marketplace_error:results.some(x=>!!x.data.marketplace_error),marketplace_failed_stores:[...new Set(results.flatMap(x=>Array.isArray(x.data.marketplace_failed_stores)?x.data.marketplace_failed_stores as string[]:[]))],catalog_refresh_platforms:results.filter(x=>x.data.can_refresh===true).map(x=>x.platform),
   sync_status:results.some(x=>['queued','running'].includes(String(x.data.sync_status)))?'running':results.some(x=>x.data.sync_status==='failed')?'failed':'success'}:{}),
  ...(field==='stores'?{can_manage_visibility:results.every(x=>x.data.can_manage_visibility===true)}:{}),
  per_marketplace_page:true}
}


export async function readCatalog(params:Record<string,string|number>,platform:string,page:number,signal:AbortSignal){
 const parts=await platformReads('/dashboard/product-catalog',params,platform,signal)
 if(!platform)return combinePlatformRows(parts,'products',page)
 const part=parts[0].data
 return {...part,products:(Array.isArray(part.products)?part.products as Row[]:[]).map(p=>({...p,platform})),
  catalog_refresh_platforms:part.can_refresh===true?[platform]:[]} as Row
}
