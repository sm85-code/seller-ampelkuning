import {useEffect,useState} from 'react'
import {api,err,query,type Account,type Row} from '../api'
import {Alert,Panel,NavIcon} from '../App'
import {display,formatWib} from '../format'
import {Marketplace} from '../ui/OrderCards'
import {MarketplaceTabs} from '../ui/ResponsiveFilters'
type Overview={account:Row;platforms:Row[];totals:Row;write_mode:Row;scope_filtered:boolean;generated_at?:string;source?:string;synced_at?:string}
const platforms=['shopee','tiktok','lazada']
export function Beranda({account,go}:{account:Account;go:(page:string)=>void}){
 const [data,setData]=useState<Overview|null>(null),[error,setError]=useState(''),[version,setVersion]=useState(0),[busy,setBusy]=useState(true)
 useEffect(()=>{const c=new AbortController();const timer=window.setTimeout(()=>{c.abort();setData(null);setBusy(false);setError('Pembaruan EasyBoss terlalu lama. Silakan coba lagi.')},60000);setBusy(true);setError('');api<Overview>('/dashboard/overview'+query({account_id:account.id,...(version===0?{prefer_snapshot:"true"}:{})}),'GET',undefined,c.signal).then(r=>{if(!c.signal.aborted)setData(r)}).catch(e=>{if(!c.signal.aborted){setData(null);setError(err(e))}}).finally(()=>{window.clearTimeout(timer);if(!c.signal.aborted)setBusy(false)});return()=>{window.clearTimeout(timer);c.abort()}},[account.id,version])
 const retry=()=>setVersion(v=>v+1)
 const [platform,setPlatform]=useState('')
 const totals=platform?data?.platforms.find(x=>x.platform===platform):data?.totals
 const pending=busy&&!data
 const connected=data?.account.connection==='terhubung'
 const permission=data?(data.write_mode.user_can_write_orders||data.write_mode.user_can_write_products?'Aksi dengan konfirmasi':'Baca saja'):pending?'Memeriksa izin…':'Izin belum terverifikasi'
 const metric=(value:unknown)=>pending?'…':display(value)
 return <>
  <div className="home-connection"><Panel title="Koneksi EasyBoss" action={<button className="quiet" onClick={retry} disabled={busy}>Muat ulang</button>}>
   <div className="connection-status"><span className={'status-badge status-'+(connected?'active':pending?'pending':'failed')}>{pending?'Memeriksa…':data?display(data.account.connection_label):'Belum terverifikasi'}</span>
    {data?.source==='snapshot'&&data.synced_at&&<small className="sync-stamp">Data sinkronisasi {formatWib(data.synced_at)}</small>}</div>
   {data&&!connected&&<p className="muted">Hubungi Super Admin jika masalah berlanjut.</p>}
   <div className="connection-access"><small>Izin Akses</small><strong>{permission}</strong></div>
  </Panel></div>
  {busy&&<p role="status" className="muted">{data?'Memperbarui data…':'Memuat ringkasan marketplace… Menu sudah dapat digunakan.'}</p>}
  {error&&<><Alert message={error}/><button className="quiet" onClick={retry}>Coba lagi</button></>}
  {(data?.scope_filtered||account.store_ids!==null)&&<p className="notice">Dibatasi pada toko yang diizinkan</p>}
  <MarketplaceTabs value={platform} onChange={setPlatform}/>
  <h2 className="home-section-title">Ringkasan Operasional</h2>
  <div className="metrics home-totals">{[['active_store_count','Toko Aktif'],['orders_to_process','Pesanan Perlu Diproses']].map(([k,label])=><div className="metric overview-metric" key={k}><span className="metric-icon" aria-hidden="true"><NavIcon id={k==='active_store_count'?'stores':'orders'}/></span><small>{label}</small><strong>{metric(totals?.[k])}</strong></div>)}</div>
  <h2 className="home-section-title">Marketplace</h2>
  <div className="home-marketplaces">{platforms.filter(p=>!platform||p===platform).map(platform=>{const p=data?.platforms.find(x=>x.platform===platform);return <article className="home-marketplace" key={platform}>
   <Marketplace platform={platform}/><dl><div><dt>Toko Aktif</dt><dd>{metric(p?.active_store_count)}</dd></div><div><dt>Perlu Diproses</dt><dd>{metric(p?.orders_to_process)}</dd></div></dl>
   {Boolean(p?.error)&&<div className="home-marketplace-error"><span>Tidak dapat dimuat</span><button className="quiet" onClick={retry} disabled={busy}>Coba lagi</button></div>}
  </article>})}</div>
  <Panel title="Aksi Cepat"><div className="home-quick-actions">{account.permissions.orders?.includes('read')&&<button className="primary" onClick={()=>{sessionStorage.setItem('seller-order-tab','waitProcess');go('orders')}}>Lihat pesanan perlu diproses</button>}{account.permissions.products?.includes('read')&&<button className="quiet" onClick={()=>go('products')}>Cari produk</button>}<button className="quiet" onClick={()=>go('activity')}>Riwayat</button></div></Panel>
 </>
}
