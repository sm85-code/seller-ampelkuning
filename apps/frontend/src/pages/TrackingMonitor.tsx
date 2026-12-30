import {useEffect,useRef,useState} from 'react'
import {api,err,query,type Account,type Row} from '../api'
import {Panel,Alert} from '../App'
import {display,formatWib} from '../format'
import {TrackingSheet,trackingLabel} from './Tracking'
import {Marketplace} from '../ui/OrderCards'
import {MarketplaceTabs,PrimaryChoices,ResponsiveFilters} from '../ui/ResponsiveFilters'
import {shopName} from '../ui/CommerceDetails'
import {useOnline} from '../ui/Feedback'
import {trackingText,courierText} from '../ui/trackingText'
import {SyncBadge,notSynced,type SyncState} from '../ui/ContextSync'
type Snapshot={dataset:string;status:string;synced_at:string|null;stale:boolean;error_code:string|null}
type Result={items:Row[];counts:Record<string,number>;stores:{id:string;name:string;platform?:string}[];couriers:string[];datasets?:Snapshot[];sync?:SyncState;total:number;page_size:number;partial:boolean;stale:boolean;can_refresh:boolean}
const statuses={shipping:'Dalam Perjalanan',delivered:'Diterima',failed:'Gagal Dikirim',returned:'Paket Kembali',exception:'Perlu Perhatian',waiting:'Menunggu Info Pelacakan'}
export function TrackingMonitor({account,superAdmin=false}:{account:Account;superAdmin?:boolean}){
 const [platform,setPlatform]=useState(''),[status,setStatus]=useState(''),[store,setStore]=useState(''),[courier,setCourier]=useState(''),[keyword,setKeyword]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[version,setVersion]=useState(0),[data,setData]=useState<Result|null>(null),[busy,setBusy]=useState(true),[queuing,setQueuing]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[detail,setDetail]=useState<Row|null>(null)
 const online=useOnline()
 const previousQuery=useRef("")
 const q=query({account_id:account.id,platform,status,store_id:store,courier,keyword:search,page,page_size:20})
 useEffect(()=>{
  const controller=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined
  async function load(){
   try{const value=await api<Result>('/dashboard/tracking-monitor'+q,'GET',undefined,controller.signal)
    if(!controller.signal.aborted){setData(value);setError('');if(value.sync?.pending||value.datasets?.some(s=>s.status==='queued'||s.status==='running'))timer=setTimeout(load,10000)}
   }catch(e){if(!controller.signal.aborted){setData(null);setError(err(e))}}
   finally{if(!controller.signal.aborted)setBusy(false)}
  }
  setBusy(true);if(previousQuery.current!==q){setData(null);previousQuery.current=q}void load()
  return()=>{controller.abort();if(timer)clearTimeout(timer)}
 },[q,version])
 async function refresh(){setQueuing(true);setError('');setMessage('');try{await api('/dashboard/tracking-monitor/refresh','POST',{account_id:account.id});setMessage('Pembaruan pelacakan dijadwalkan.');setVersion(v=>v+1)}catch(e){setError(err(e))}finally{setQueuing(false)}}
 const update=(setter:(v:string)=>void,value:string)=>{setter(value);setPage(1)}
 const shops=data?.stores??[],couriers=data?.couriers??[]
 const stamps=(data?.datasets??[]).map(d=>d.synced_at).filter((v):v is string=>!!v).sort()
 const pending=data?.sync?.pending??(data?.datasets?.some(d=>d.status==='queued'||d.status==='running')===true)
 const failed=data?.datasets?.some(d=>!!d.error_code)===true
 const details=(data?.datasets??[]).map(d=>(d.dataset==='tracking:normal'?'Pelacakan Aktif':'Pelacakan Terhenti')+' · '+(d.synced_at?'Diperbaharui di Seller · '+formatWib(d.synced_at):'Belum Diperbarui')+' · '+(d.error_code?'Pembaruan Gagal':d.status==='queued'?'Menunggu Pembaruan':d.status==='running'?'Sedang Diperbarui':d.stale?'Perlu Diperbarui':'Sudah Diperbarui')).join('\n')
 return <><MarketplaceTabs value={platform} onChange={v=>{setStore('');update(setPlatform,v)}}/>
 <section className="tracking-update-strip" aria-label="Pembaruan Pelacakan">
  <div className="tracking-update-info" title={superAdmin?details||undefined:undefined}>
   <SyncBadge state={data?.sync??{...notSynced,synced:stamps.length===(data?.datasets?.length??0)&&stamps.length>0&&!pending&&!failed&&!data?.partial&&!data?.stale,pending,synced_at:stamps[0]??null}}/>
   {(data?.partial||data?.stale||failed)&&<small className="tracking-update-warning" role="status" title="Data pelacakan belum lengkap atau belum diperbarui. Jumlah paket mengikuti informasi terakhir yang tersedia.">{failed?'Pembaruan Gagal':data?.partial?'Data Belum Lengkap':'Data Belum Terbaru'}</small>}
   {message&&<small role="status" className="muted">{message}</small>}
  </div>
  {data?.can_refresh&&<button className="quiet tracking-sync-button" disabled={!online||queuing||pending||busy} onClick={()=>void refresh()}>{queuing||pending?'Menyinkronkan…':'Sinkronkan'}</button>}
 </section>
 <ResponsiveFilters className="tracking-filters" activeCount={[store,courier].filter(Boolean).length} summary={[store?shops.find(s=>s.id===store)?.name||store:'',courier?courierText(courier):''].filter(Boolean)} primary={<><PrimaryChoices label="Status" options={{'':'Semua Status',...statuses}} value={status} onChange={v=>update(setStatus,v)}/></>} search={<form className="search-form" onSubmit={e=>{e.preventDefault();update(setSearch,keyword.trim())}}><label>Nomor Pesanan / Resi / Paket<input value={keyword} maxLength={100} onChange={e=>setKeyword(e.target.value)}/></label><button className="quiet">Cari</button></form>}>
  <label className="tracking-store-filter">Toko<select value={store} onChange={e=>update(setStore,e.target.value)}><option value="">Semua Toko yang Diizinkan</option>{store&&!shops.some(s=>s.id===store)&&<option value={store}>{store}</option>}{shops.map(s=><option value={s.id} key={s.id}>{s.name}{s.platform?' · '+display(s.platform):''}</option>)}</select></label>
  <label>Kurir<select value={courier} onChange={e=>update(setCourier,e.target.value)}><option value="">Semua Kurir</option>{courier&&!couriers.includes(courier)&&<option value={courier}>{courierText(courier)}</option>}{couriers.map(s=><option key={s} value={s}>{courierText(s)}</option>)}</select></label>

 </ResponsiveFilters><Alert message={error}/>{error&&<button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba Lagi</button>}{busy&&<p role="status">Memuat Pelacakan…</p>}
 {data&&<><div className="metrics">{Object.entries(statuses).map(([k,v])=><div className="metric" key={k}><small>{v}</small><strong>{data.partial&&data.total===0?'—':display(data.counts[k])}</strong></div>)}</div>
 <Panel title="Daftar Pengiriman">{data.items.length===0?<p className="muted">Tidak ada data yang tersedia pada hasil ini.</p>:<div className="monitor-grid">{data.items.map((r,i)=><article className="record monitor-card" key={String(r.opOrderPackageLogisticsTraceId??i)}><div><Marketplace platform={r.platform}/><strong className="monitor-identifier" title={display(r.platformOrderSn)}>{display(r.platformOrderSn)}</strong></div><div><span>Toko</span><strong className="monitor-store" title={shops.find(s=>s.id===String(r.shopId))?.name||shopName(r)}>{shops.find(s=>s.id===String(r.shopId))?.name||shopName(r)}</strong></div><div><span>Kurir / resi</span><strong className="monitor-carrier"><span className="monitor-courier">{courierText(r.logisticsCompany)}</span><span className="monitor-identifier" title={display(r.logisticsNo)}>{display(r.logisticsNo)}</span></strong></div><div><span>Status</span><strong>{trackingLabel(r)}{r.status==='pause'?' · Pelacakan terhenti':''}</strong></div><p className="tracking-message">{trackingText(r.lastTraceMessage)}</p><small>{formatWib(r.gmtLastTrace)}</small><button className="quiet" onClick={()=>setDetail(r)}>Lihat Riwayat</button></article>)}</div>}</Panel>
 <div className="pagination"><button className="quiet" disabled={page<=1} onClick={()=>setPage(p=>p-1)}>Sebelumnya</button><span>Halaman {page} · {data.total} hasil</span><button className="quiet" disabled={page*data.page_size>=data.total} onClick={()=>setPage(p=>p+1)}>Berikutnya</button></div></>}
 {detail&&<TrackingSheet accountId={account.id} order={detail} onClose={()=>setDetail(null)}/>}</>
}
