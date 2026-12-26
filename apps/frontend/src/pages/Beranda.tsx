import {useEffect,useState} from 'react'
import {api,err,query,type Account,type Row} from '../api'
import {Alert,Panel,NavIcon} from '../App'
import {display,formatWib,formatRupiah} from '../format'
import {Marketplace} from '../ui/OrderCards'
import {MarketplaceTabs} from '../ui/ResponsiveFilters'
type Overview={account:Row;platforms:Row[];totals:Row;scope_filtered:boolean;generated_at?:string;source?:string;synced_at?:string;today_date?:string;stale?:boolean;refresh_pending?:boolean}
const platforms=['shopee','tiktok','lazada']
const operational=[['active_store_count','Toko Aktif'],['orders_to_process','Perlu Diproses'],['orders_to_ship','Menunggu Kirim'],['orders_shipping','Sedang Dikirim']]
export function Beranda({account,go}:{account:Account;go:(page:string)=>void}){
 const [data,setData]=useState<Overview|null>(null),[error,setError]=useState(''),[version,setVersion]=useState(0),[busy,setBusy]=useState(true)
 const path='/dashboard/overview'+query({account_id:account.id,snapshot_only:"true"})
 useEffect(()=>{const c=new AbortController();setBusy(true);setError('');api<Overview>(path+(version?'&refresh_snapshot=true':''),'GET',undefined,c.signal).then(r=>{if(!c.signal.aborted)setData(r)}).catch(e=>{if(!c.signal.aborted)setError(err(e))}).finally(()=>{if(!c.signal.aborted)setBusy(false)});return()=>c.abort()},[path,version])
 useEffect(()=>{if(data?.refresh_pending!==true||busy)return
  const c=new AbortController();const timer=setTimeout(()=>{api<Overview>(path,'GET',undefined,c.signal).then(r=>{if(!c.signal.aborted)setData(r)}).catch(()=>{if(!c.signal.aborted)setData(previous=>previous?{...previous,refresh_pending:false,stale:true}:previous)})},8000)
  return()=>{clearTimeout(timer);c.abort()}
 },[path,data,busy])
 const retry=()=>setVersion(v=>v+1)
 const [platform,setPlatform]=useState('')
 const totals=platform?data?.platforms.find(x=>x.platform===platform):data?.totals
 const pending=busy&&!data
 const connected=data?.account.connection==='terhubung'
 const metric=(value:unknown)=>pending?'…':display(value)
 const orderShortcut=(tab:string)=>{sessionStorage.setItem('seller-order-tab',tab);sessionStorage.setItem('seller-order-platform',platform);sessionStorage.setItem('seller-order-period','all');go('orders')}
 const reportShortcut=()=>{sessionStorage.setItem('seller-report-platform',platform);go('reports')}
 return <>
  <section className="home-connection-strip" aria-label="Koneksi EasyBoss">
   <strong>Koneksi EasyBoss</strong>
   <span title="Status Berdasarkan Sesi Tersimpan" className={'status-badge status-'+(connected?'active':pending?'pending':'failed')}>{pending?'Memeriksa…':data?display(data.account.connection_label):'Belum Terverifikasi'}</span>
   <button className="quiet" onClick={retry} disabled={busy}>Muat Ulang</button>
  </section>
  {pending&&<p role="status" className="muted">Memuat ringkasan marketplace… Menu sudah dapat digunakan.</p>}
  {data?.source==='snapshot'&&<p role="status" className="home-snapshot-stamp muted">{data.synced_at?'Diperbaharui di Seller · '+formatWib(data.synced_at):'Snapshot Belum Tersedia'}{data.refresh_pending?' · Pembaruan di Latar Belakang':data.stale?' · Data Belum Terbaru':''}</p>}
  {error&&<><Alert message={error}/><button className="quiet" onClick={retry}>Coba Lagi</button></>}
  {(data?.scope_filtered||account.store_ids!==null)&&<p className="notice">Dibatasi pada toko yang diizinkan</p>}
  <MarketplaceTabs value={platform} onChange={setPlatform}/>
  <h2 className="home-section-title">Ringkasan Hari Ini</h2>
  <div className="metrics home-today-grid">
   <div className="metric overview-metric"><small>Jumlah Pesanan Hari Ini</small><strong>{metric(totals?.orders_today)}</strong></div>
   <div className="metric overview-metric"><small>Omzet Hari Ini</small><strong>{pending?'…':formatRupiah(totals?.turnover_today)}</strong></div>
  </div>
  <p className="home-metric-note muted">WIB · Omzet Kotor Pesanan, Tidak Termasuk Batal, Retur, dan Belum Bayar.</p>
  <h2 className="home-section-title">Ringkasan Operasional</h2>
  <div className="metrics home-totals">{operational.map(([k,label])=><div className="metric overview-metric" key={k}><span className="metric-icon" aria-hidden="true"><NavIcon id={k==='active_store_count'?'stores':'orders'}/></span><small>{label}</small><strong>{metric(totals?.[k])}</strong></div>)}</div>
  <h2 className="home-section-title">Marketplace</h2>
  <div className="home-marketplaces">{platforms.filter(p=>!platform||p===platform).map(platform=>{const p=data?.platforms.find(x=>x.platform===platform);return <article className="home-marketplace" key={platform}>
   <Marketplace platform={platform}/><dl>{operational.map(([key,label])=><div key={key}><dt>{label}</dt><dd>{metric(p?.[key])}</dd></div>)}</dl>
   {p?.store_count===0&&!p.error&&<p className="muted">Belum ada toko pada marketplace ini.</p>}{Boolean(p?.error)&&<div className="home-marketplace-error"><span>Tidak dapat dimuat</span><button className="quiet" onClick={retry} disabled={busy}>Coba Lagi</button></div>}
  </article>})}</div>
  <Panel title="Aksi Cepat"><div className="home-quick-actions">{account.permissions.orders?.includes('read')&&<><button className="primary" onClick={()=>orderShortcut('waitProcess')}>Lihat Pesanan Perlu Diproses</button><button className="quiet" onClick={()=>orderShortcut('waitShip')}>Lihat Pesanan Menunggu Kirim</button></>}{account.permissions.reports?.includes('read')&&<button className="quiet" onClick={reportShortcut}>Lihat Laporan</button>}</div></Panel>
 </>
}
