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
export function combinePlatformRows(results:{platform:string;data:Row}[],field:string,page:number){
 const rows=results.flatMap(({platform,data})=>(Array.isArray(data[field])?data[field] as Row[]:[]).map(r=>({...r,platform:r.platform??platform})))
 const total=results.every(x=>typeof x.data.total==='number')?results.reduce((n,x)=>n+Number(x.data.total),0):null
 const complete=results.every(x=>x.data.complete===true)
 const stamps=results.map(x=>x.data.synced_at).filter((v):v is string=>typeof v==='string').sort()
 const nativeStatuses=[...new Set(results.flatMap(x=>Array.isArray(x.data.native_statuses)?x.data.native_statuses as string[]:[]))].sort()
 return {[field]:rows,total,complete,next_page:complete||page>=1000?null:page+1,
  scope_filtered:results.some(x=>x.data.scope_filtered===true),scoped_total:results.some(x=>x.data.scoped_total===true),
  source:results.every(x=>x.data.source==='EasyBoss snapshot')?'EasyBoss snapshot':results.every(x=>x.data.source==='snapshot')?'snapshot':'mixed',
  synced_at:stamps.length===results.length?stamps[0]:null,stale:results.some(x=>x.data.stale===true),
  native_statuses:nativeStatuses,can_refresh:false,per_marketplace_page:true}
}
const reportAmounts=['exchangedOrderAmount','exchangedOrderProfit','exchangedOrderAlreadySettledAmountTotal',
 'exchangedOrderUnSettledAmountTotal','exchangedCostAmount','exchangedRefundAmount','exchangedEscrowAmount']
const isReportNumber=(v:unknown)=> (typeof v==='number'||typeof v==='string'&&/^-?\d+(\.\d+)?$/.test(v))&&Number.isFinite(Number(v))
export function combineReports(results:{platform:string;data:Row}[]){
 const fields=[...new Set(['orderCount',...reportAmounts,...results.flatMap(x=>Object.keys(x.data))])]
 return Object.fromEntries(fields.map(k=>{
  // An explicit zero order count is evidence of an empty marketplace.
  // Missing amounts on a nonempty/unknown marketplace must stay unknown.
  const values=results.map(({data})=>data[k]==null&&reportAmounts.includes(k)&&isReportNumber(data.orderCount)&&Number(data.orderCount)===0?0:data[k])
  const known=results.length>0&&values.every(isReportNumber)
  return [k,known?values.reduce<number>((n,v)=>n+Number(v),0):null]
 }))
}
