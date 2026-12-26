import {MarketplaceTabs,ResponsiveFilters} from '../ui/ResponsiveFilters'
import {useEffect,useState} from 'react'
import {api,err,query,type Account,type User} from '../api'
import {Alert,Panel} from '../App'
import {Skeleton} from '../ui/Records'
import {useOnline} from '../ui/Feedback'

type Slot={dataset:string;status:string;attempts:number;priority?:number;row_count:number|null;synced_at:string|null;error_code:string|null;interval_minutes:number|null;next_due_at:string|null;marketplace_synced_at?:string|null;marketplace_error?:string|null;marketplace_failed_stores?:string[]}
const stateLabels:Record<string,string>={not_synced:'Belum disinkronkan',queued:'Dalam antrean',running:'Berjalan',success:'Berhasil',failed:'Gagal'}
const domains:Record<string,string>={stores:'Toko',orders:'Pesanan',products:'Produk',tracking:'Pelacakan Logistik'}
const platforms:Record<string,string>={shopee:'Shopee',tiktok:'TikTok Shop',lazada:'Lazada'}
const errors:Record<string,string>={marketplace_access_disabled:'Izin tarik data marketplace belum aktif.',marketplace_unverified:'Penyelesaian tarik data marketplace belum dapat diverifikasi.',marketplace_store_failed:'Sebagian toko gagal ditarik dari marketplace.',marketplace_stock_unverified:'Sebagian stok belum dapat diverifikasi dari EasyBoss.',marketplace_pending:'Tarik data marketplace sedang berlangsung.',product_changed:'Data produk berubah. Menunggu pembaruan berikutnya.',incomplete_source:'Data dari EasyBoss belum lengkap. Coba sinkronkan kembali.',source_changed:'Data berubah selama pengambilan. Coba sinkronkan kembali.',missing_identity:'Identitas data dari EasyBoss tidak lengkap.',product_status_mismatch:'Status produk dari EasyBoss tidak sesuai dengan dataset.',snapshot_limit:'Jumlah atau ukuran data melebihi kapasitas snapshot yang aman. Hubungi Super Admin jika masalah berulang.',upstream_unavailable:'EasyBoss tidak dapat dihubungi atau responsnya belum valid. Coba sinkronkan kembali.',access_disabled:'Hak akses atau layanan pelanggan tidak aktif.',lease_exhausted:'Batas percobaan sinkronisasi tercapai. Coba sinkronkan kembali.',lease_lost:'Sinkronisasi dialihkan ke proses lain.'}

const date=(s:string|null)=>s?new Date(s).toLocaleString('id-ID',{timeZone:'Asia/Jakarta'}):'—'

function DatasetRow({slot,superAdmin,online,busy,onQueue}:{slot:Slot;superAdmin:boolean;online:boolean;busy:boolean;onQueue:(dataset:string,interval?:number|null)=>Promise<void>}){
 const [interval,setIntervalValue]=useState(slot.interval_minutes===null?'':String(slot.interval_minutes))
 useEffect(()=>{setIntervalValue(slot.interval_minutes===null?'':String(slot.interval_minutes))},[slot.interval_minutes])
 const [domain,platform,variant]=slot.dataset.split(':')
 const sub=domain==='tracking'?(platform==='normal'?'Normal':'Terhenti'):(platforms[platform]||platform)+(variant?' · '+(variant==='onsale'?'Aktif':variant==='waitProcess'?'Perlu Diproses':variant==='submitPlatform'?'Menunggu Konfirmasi Platform':'Kelompok Offline'):'')
 const active=slot.status==='running'||(slot.status==='queued'&&(slot.priority??0)>=2&&!slot.error_code)
 return <section className="panel dataset-card" aria-label={slot.dataset}>
  <h3>{domains[domain]||domain} · {sub}</h3>
  <p><strong className={'status-badge status-'+(slot.status==='success'?'ok':slot.status==='failed'?'failed':'pending')}>{stateLabels[slot.status]||slot.status}</strong>{slot.status==='queued'&&!!slot.priority&&<span className="muted"> · {(slot.priority??0)>=3?'Prioritas Perubahan Produk':slot.priority===2?'Prioritas Manual':'Prioritas Awal'}</span>}{slot.row_count!==null?' · '+slot.row_count.toLocaleString('id-ID')+' data':''}</p>
  <p className="muted">Dibaca ke Seller: {date(slot.synced_at)} WIB · Jadwal berikutnya: {date(slot.next_due_at)} WIB</p>
  {(domain==='products'||domain==='orders')&&<p className="muted">Tarik marketplace: {slot.marketplace_synced_at?date(slot.marketplace_synced_at)+' WIB':'Belum Terverifikasi'}{slot.marketplace_error?' · '+(errors[slot.marketplace_error]||'Belum terverifikasi'):''}{slot.marketplace_failed_stores?.length?' · ID Toko: '+slot.marketplace_failed_stores.join(', '):''}</p>}
  {slot.error_code&&<p role="status">{errors[slot.error_code]||'Sinkronisasi belum berhasil.'}{slot.synced_at?' Data sebelumnya tetap tersimpan.':''}</p>}
  <div className="actions"><button className="primary" disabled={!online||busy||active} onClick={()=>void onQueue(slot.dataset)}>Sinkronkan Data</button></div>
  {superAdmin&&<form onSubmit={e=>{e.preventDefault();void onQueue(slot.dataset,interval===''?null:Number(interval))}}><label>Interval Otomatis (menit; Kosong = Nonaktif)<input type="number" min={5} max={1440} value={interval} onChange={e=>setIntervalValue(e.target.value)}/></label><button className="quiet" disabled={!online||busy}>Simpan Jadwal</button></form>}
 </section>
}

export function Sinkronisasi({account,user}:{account:Account;user:User}){
 return <AccountSync key={account.id} account={account} user={user}/>
}

function AccountSync({account,user}:{account:Account;user:User}){
 const [slots,setSlots]=useState<Slot[]>([]),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[version,setVersion]=useState(0)
 const online=useOnline()
 const [loaded,setLoaded]=useState(false),[domain,setDomain]=useState(''),[state,setState]=useState(''),[platform,setPlatform]=useState('')
 useEffect(()=>{
  const controller=new AbortController()
  let timer:ReturnType<typeof setTimeout>|undefined
  async function load(){
   try{const data=await api<{datasets:Slot[]}>('/sync/datasets'+query({account_id:account.id}),'GET',undefined,controller.signal)
    if(controller.signal.aborted)return
    setSlots(data.datasets);setLoaded(true);setError('')
   }catch(e){if(!controller.signal.aborted){setLoaded(true);setError(err(e))}}
   if(!controller.signal.aborted&&online)timer=setTimeout(load,10000)
  }
  if(online)void load()
  return()=>{controller.abort();if(timer)clearTimeout(timer)}
 },[account.id,version,online])
 async function queue(dataset:string,interval?:number|null){
  setBusy(true);setError('');setNotice('')
  try{const slot=await api<Slot>('/sync/datasets','POST',{account_id:account.id,dataset,...(interval!==undefined?{interval_minutes:interval}:{})})
   setSlots(old=>old.map(x=>x.dataset===slot.dataset?slot:x));setNotice('Permintaan sinkronisasi diprioritaskan.');setVersion(v=>v+1)
  }catch(e){setError(err(e))}finally{setBusy(false)}
 }
 async function queueAll(){
  setBusy(true);setError('');setNotice('')
  try{const data=await api<{datasets:Slot[]}>('/sync/datasets/all','POST',{account_id:account.id})
   setSlots(data.datasets);setNotice('Semua dataset akun aktif diprioritaskan. Dataset yang sedang berjalan dilanjutkan.');setVersion(v=>v+1)
  }catch(e){setError(err(e))}finally{setBusy(false)}
 }
 const platformSlots=slots.filter(s=>!platform||s.dataset.split(':')[1]===platform)
 const emptyMarketplace=!!platform&&platformSlots.some(s=>s.dataset==="stores:"+platform&&s.status==="success"&&s.row_count===0&&!s.error_code)
 const visible=platformSlots.filter(s=>(!domain||s.dataset.startsWith(domain+':'))&&(!state||s.status===state))
 return <><Alert message={error}/>{notice&&<p role="status">{notice}</p>}<Panel title="Status Sinkronisasi" action={<button className="primary" disabled={!online||busy||!loaded||!slots.length} onClick={()=>void queueAll()}>Sinkronkan Semua</button>}><p>Tarik data marketplace melalui EasyBoss, kemudian perbarui penyimpanan Seller. Tidak mengubah pesanan, harga, stok, atau status jual pada marketplace.</p><p className="muted">Daftar pesanan dan ringkasan beranda memakai snapshot lengkap terakhir, dengan waktu pembaruan dan penyegaran di latar belakang; katalog produk menampilkan sumber dan kesegaran data. Pelacakan mencakup normal dan terhenti. Waktu baca Seller berbeda dari waktu tarik marketplace. Pesanan rutin dibaca tanpa menunggu antrean native; katalog menunggu hasil native lalu memeriksa stok. Permintaan perubahan produk dan manual didahulukan sebelum jadwal otomatis.</p></Panel>{!loaded&&online&&<Skeleton/>}{loaded&&<><MarketplaceTabs value={platform} onChange={setPlatform}/>{emptyMarketplace&&<p role="status" className="muted">Belum ada toko pada marketplace ini. Dataset tetap dapat disinkronkan.</p>}{platform&&<p className="muted">Dataset pelacakan lintas marketplace tersedia pada tab Semua.</p>}<div className="metrics sync-overview">{[['success','Berhasil'],['queued','Dalam antrean'],['running','Berjalan'],['failed','Gagal']].map(([k,label])=><div className="metric" key={k}><small>{label} · dataset</small><strong>{platformSlots.filter(s=>s.status===k).length}</strong></div>)}</div><ResponsiveFilters activeCount={Number(!!domain)+Number(!!state)} summary={[domains[domain]||"",stateLabels[state]||""].filter(Boolean)} actions={<button className="quiet" disabled={!online} onClick={()=>setVersion(v=>v+1)}>Muat Ulang</button>}><label>Jenis Dataset<select value={domain} onChange={e=>setDomain(e.target.value)}><option value="">Semua</option>{Object.entries(domains).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label><label>Status Dataset<select value={state} onChange={e=>setState(e.target.value)}><option value="">Semua</option>{Object.entries(stateLabels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label></ResponsiveFilters>{visible.length===0&&<p className="empty">Tidak ada dataset pada filter ini.</p>}</>}<div className="dataset-grid">{visible.map(slot=><DatasetRow key={account.id+slot.dataset} slot={slot} superAdmin={user.role==='super_admin'} online={online} busy={busy} onQueue={queue}/>)}</div></>
}
