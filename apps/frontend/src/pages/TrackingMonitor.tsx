import {useEffect,useState} from 'react'
import {api,err,query,type Account,type Row} from '../api'
import {Panel,Alert} from '../App'
import {display,formatWib} from '../format'
import {TrackingSheet,trackingLabel} from './Tracking'
import {Marketplace} from '../ui/OrderCards'
import {PrimaryChoices,ResponsiveDetails,ResponsiveFilters} from '../ui/ResponsiveFilters'
import {shopName} from '../ui/CommerceDetails'
import {useOnline} from '../ui/Feedback'
import {trackingText,courierText} from '../ui/trackingText'
type Snapshot={dataset:string;status:string;synced_at:string|null;stale:boolean;error_code:string|null}
type Result={items:Row[];counts:Record<string,number>;stores:{id:string;name:string;platform?:string}[];couriers:string[];datasets:Snapshot[];total:number;page_size:number;partial:boolean;stale:boolean;can_refresh:boolean}
const statuses={shipping:'Dalam Perjalanan',delivered:'Diterima',failed:'Gagal Dikirim',returned:'Paket Kembali',exception:'Perlu Perhatian',waiting:'Menunggu Info Pelacakan'}
export function TrackingMonitor({account}:{account:Account}){
 const [platform,setPlatform]=useState(''),[status,setStatus]=useState(''),[store,setStore]=useState(''),[courier,setCourier]=useState(''),[keyword,setKeyword]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[version,setVersion]=useState(0),[data,setData]=useState<Result|null>(null),[busy,setBusy]=useState(true),[queuing,setQueuing]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[detail,setDetail]=useState<Row|null>(null)
 const online=useOnline()
 const q=query({account_id:account.id,platform,status,store_id:store,courier,keyword:search,page,page_size:20})
 useEffect(()=>{
  const controller=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined
  async function load(){
   try{const value=await api<Result>('/dashboard/tracking-monitor'+q,'GET',undefined,controller.signal)
    if(!controller.signal.aborted){setData(value);setError('');if(value.datasets.some(s=>s.status==='queued'||s.status==='running'))timer=setTimeout(load,10000)}
   }catch(e){if(!controller.signal.aborted){setData(null);setError(err(e))}}
   finally{if(!controller.signal.aborted)setBusy(false)}
  }
  setBusy(true);setData(null);void load()
  return()=>{controller.abort();if(timer)clearTimeout(timer)}
 },[q,version])
 async function refresh(){setQueuing(true);setError('');setMessage('');try{await api('/dashboard/tracking-monitor/refresh','POST',{account_id:account.id});setMessage('Pembaruan pelacakan dijadwalkan. Tidak ada perubahan pesanan.');setVersion(v=>v+1)}catch(e){setError(err(e))}finally{setQueuing(false)}}
 const update=(setter:(v:string)=>void,value:string)=>{setter(value);setPage(1)}
 const shops=data?.stores??[],couriers=data?.couriers??[]
 return <><Panel title="Sumber Data" action={<button className="quiet" disabled={busy} onClick={()=>setVersion(v=>v+1)}>Muat ulang</button>}>
  <ResponsiveDetails title="Informasi dan Sinkronisasi EasyBoss"><p className="muted">Pantau perjalanan paket dan temukan pengiriman yang perlu perhatian. Informasi diperbarui dari EasyBoss. Paket terlambat tidak dihitung jika batas waktu pengiriman belum diketahui.</p>
  {data?.datasets.map(d=><p key={d.dataset}><strong>{d.dataset==='tracking:normal'?'Pelacakan aktif':'Pelacakan terhenti'}</strong> · {d.synced_at?'Terakhir diperbarui '+formatWib(d.synced_at):'Belum diperbarui'} · {d.error_code?'Pembaruan gagal; menampilkan data terakhir':d.status==='queued'?'Menunggu pembaruan':d.status==='running'?'Sedang diperbarui':d.stale?'Perlu diperbarui':'Sudah diperbarui'}</p>)}
  {data?.can_refresh&&<button className="primary" disabled={!online||queuing||data.datasets.some(s=>s.status==='queued'||s.status==='running')} onClick={()=>void refresh()}>Sinkronkan pelacakan</button>}
  </ResponsiveDetails>
  {(data?.partial||data?.stale)&&<p className="notice">Data pelacakan belum lengkap atau belum diperbarui. Jumlah paket mengikuti informasi terakhir yang tersedia.</p>}
  {message&&<p role="status">{message}</p>}
 </Panel>
 <ResponsiveFilters activeCount={[store,courier].filter(Boolean).length} summary={[store?shops.find(s=>s.id===store)?.name||store:'',courier?courierText(courier):''].filter(Boolean)} primary={<><PrimaryChoices label="Platform" options={{'':'Semua',shopee:'Shopee',tiktok:'TikTok',lazada:'Lazada'}} value={platform} onChange={v=>{setStore('');update(setPlatform,v)}}/><PrimaryChoices label="Status" options={{'':'Semua Status',...statuses}} value={status} onChange={v=>update(setStatus,v)}/></>} search={<form className="search-form" onSubmit={e=>{e.preventDefault();update(setSearch,keyword.trim())}}><label>Nomor Pesanan / Resi / Paket<input value={keyword} maxLength={100} onChange={e=>setKeyword(e.target.value)}/></label><button className="quiet">Cari</button></form>}>
  <label className="tracking-store-filter">Toko<select value={store} onChange={e=>update(setStore,e.target.value)}><option value="">Semua toko yang diizinkan</option>{store&&!shops.some(s=>s.id===store)&&<option value={store}>{store}</option>}{shops.map(s=><option value={s.id} key={s.id}>{s.name}{s.platform?' · '+display(s.platform):''}</option>)}</select></label>
  <label>Kurir<select value={courier} onChange={e=>update(setCourier,e.target.value)}><option value="">Semua kurir</option>{courier&&!couriers.includes(courier)&&<option value={courier}>{courierText(courier)}</option>}{couriers.map(s=><option key={s} value={s}>{courierText(s)}</option>)}</select></label>

 </ResponsiveFilters><Alert message={error}/>{error&&<button className="quiet" onClick={()=>setVersion(v=>v+1)}>Coba lagi</button>}{busy&&<p role="status">Memuat pemantauan…</p>}
 {data&&<><div className="metrics">{Object.entries(statuses).map(([k,v])=><div className="metric" key={k}><small>{v}</small><strong>{data.partial&&data.total===0?'—':display(data.counts[k])}</strong></div>)}</div>
 <Panel title="Daftar Pengiriman">{data.items.length===0?<p className="muted">Tidak ada data yang tersedia pada hasil ini.</p>:<div className="monitor-grid">{data.items.map((r,i)=><article className="record monitor-card" key={String(r.opOrderPackageLogisticsTraceId??i)}><div><Marketplace platform={r.platform}/><strong className="monitor-identifier" title={display(r.platformOrderSn)}>{display(r.platformOrderSn)}</strong></div><div><span>Toko</span><strong className="monitor-store" title={shops.find(s=>s.id===String(r.shopId))?.name||shopName(r)}>{shops.find(s=>s.id===String(r.shopId))?.name||shopName(r)}</strong></div><div><span>Kurir / resi</span><strong className="monitor-carrier"><span className="monitor-courier">{courierText(r.logisticsCompany)}</span><span className="monitor-identifier" title={display(r.logisticsNo)}>{display(r.logisticsNo)}</span></strong></div><div><span>Status</span><strong>{trackingLabel(r)}{r.status==='pause'?' · Pelacakan terhenti':''}</strong></div><p className="tracking-message">{trackingText(r.lastTraceMessage)}</p><small>{formatWib(r.gmtLastTrace)}</small><button className="quiet" onClick={()=>setDetail(r)}>Lihat riwayat</button></article>)}</div>}</Panel>
 <div className="pagination"><button className="quiet" disabled={page<=1} onClick={()=>setPage(p=>p-1)}>Sebelumnya</button><span>Halaman {page} · {data.total} hasil</span><button className="quiet" disabled={page*data.page_size>=data.total} onClick={()=>setPage(p=>p+1)}>Berikutnya</button></div></>}
 {detail&&<TrackingSheet accountId={account.id} order={detail} onClose={()=>setDetail(null)}/>}</>
}
