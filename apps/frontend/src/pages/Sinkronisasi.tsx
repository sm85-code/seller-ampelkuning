import {useEffect,useState} from 'react'
import {api,err,query,type Account,type User} from '../api'
import {Alert,Panel} from '../App'
import {useOnline} from '../ui/Feedback'

type Slot={dataset:string;status:string;attempts:number;row_count:number|null;synced_at:string|null;error_code:string|null;interval_minutes:number|null;next_due_at:string|null}
const stateLabels:Record<string,string>={not_synced:'Belum disinkronkan',queued:'Dalam antrean',running:'Berjalan',success:'Berhasil',failed:'Gagal'}
const domains:Record<string,string>={stores:'Toko',orders:'Pesanan',products:'Produk',tracking:'Pelacakan logistik'}
const platforms:Record<string,string>={shopee:'Shopee',tiktok:'TikTok Shop',lazada:'Lazada'}
const errors:Record<string,string>={product_changed:'Produk berubah; menunggu snapshot baru',incomplete_source:'Data sumber belum lengkap',source_changed:'Data sumber berubah saat dibaca',missing_identity:'Identitas data tidak lengkap',snapshot_limit:'Batas ukuran data tercapai',upstream_unavailable:'EasyBoss tidak tersedia',access_disabled:'Hak akses atau layanan tidak aktif',lease_exhausted:'Batas percobaan tercapai'}
const date=(s:string|null)=>s?new Date(s).toLocaleString('id-ID',{timeZone:'Asia/Jakarta'}):'—'

function DatasetRow({slot,superAdmin,online,busy,onQueue}:{slot:Slot;superAdmin:boolean;online:boolean;busy:boolean;onQueue:(dataset:string,interval?:number|null)=>Promise<void>}){
 const [interval,setIntervalValue]=useState(slot.interval_minutes===null?'':String(slot.interval_minutes))
 useEffect(()=>{setIntervalValue(slot.interval_minutes===null?'':String(slot.interval_minutes))},[slot.interval_minutes])
 const [domain,platform,variant]=slot.dataset.split(':')
 const sub=domain==='tracking'?(platform==='normal'?'Normal':'Terhenti'):(platforms[platform]||platform)+(variant?' · '+(variant==='onsale'?'Aktif':variant==='waitProcess'?'Perlu diproses':'Nonaktif'):'')
 const active=slot.status==='queued'||slot.status==='running'
 return <section className="panel" aria-label={slot.dataset}>
  <h3>{domains[domain]||domain} · {sub}</h3>
  <p><strong>{stateLabels[slot.status]||slot.status}</strong>{slot.row_count!==null?' · '+slot.row_count.toLocaleString('id-ID')+' data':''}</p>
  <p className="muted">Berhasil diperbarui: {date(slot.synced_at)} WIB · Jadwal berikutnya: {date(slot.next_due_at)} WIB</p>
  {slot.error_code&&<p role="status">{errors[slot.error_code]||'Sinkronisasi belum berhasil.'}{slot.synced_at?' Data sebelumnya tetap tersimpan.':''}</p>}
  <div className="actions"><button className="primary" disabled={!online||busy||active} onClick={()=>void onQueue(slot.dataset)}>Sinkronkan data</button></div>
  {superAdmin&&<form onSubmit={e=>{e.preventDefault();void onQueue(slot.dataset,interval===''?null:Number(interval))}}><label>Interval otomatis (menit; kosong = nonaktif)<input type="number" min={5} max={1440} value={interval} onChange={e=>setIntervalValue(e.target.value)}/></label><button className="quiet" disabled={!online||busy}>Simpan jadwal</button></form>}
 </section>
}

export function Sinkronisasi({account,user}:{account:Account;user:User}){
 const [slots,setSlots]=useState<Slot[]>([]),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[version,setVersion]=useState(0)
 const online=useOnline()
 useEffect(()=>{
  const controller=new AbortController()
  let timer:ReturnType<typeof setTimeout>|undefined
  async function load(){
   try{const data=await api<{datasets:Slot[]}>('/sync/datasets'+query({account_id:account.id}),'GET',undefined,controller.signal)
    if(controller.signal.aborted)return
    setSlots(data.datasets);setError('')
   }catch(e){if(!controller.signal.aborted)setError(err(e))}
   if(!controller.signal.aborted&&online)timer=setTimeout(load,10000)
  }
  if(online)void load()
  return()=>{controller.abort();if(timer)clearTimeout(timer)}
 },[account.id,version,online])
 async function queue(dataset:string,interval?:number|null){
  setBusy(true);setError('');setNotice('')
  try{const slot=await api<Slot>('/sync/datasets','POST',{account_id:account.id,dataset,...(interval!==undefined?{interval_minutes:interval}:{})})
   setSlots(old=>old.map(x=>x.dataset===slot.dataset?slot:x));setNotice('Permintaan sinkronisasi tersimpan.');setVersion(v=>v+1)
  }catch(e){setError(err(e))}finally{setBusy(false)}
 }
 return <><Alert message={error}/>{notice&&<p role="status">{notice}</p>}<Panel title="Sinkronisasi data Seller"><p>Refresh data EasyBoss ke penyimpanan Seller. Tidak mengubah pesanan, harga, stok, atau status pada marketplace.</p><p className="muted">Daftar pesanan/produk dan ringkasan beranda memakai snapshot lengkap yang masih segar. Muat ulang membuka data live. Pelacakan mencakup normal dan terhenti. Refresh ini tidak memicu aksi sinkronisasi marketplace.</p></Panel>{slots.map(slot=><DatasetRow key={account.id+slot.dataset} slot={slot} superAdmin={user.role==='super_admin'} online={online} busy={busy} onQueue={queue}/>)}</>
}
