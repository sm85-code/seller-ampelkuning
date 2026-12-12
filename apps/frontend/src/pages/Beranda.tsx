import {useEffect,useState} from 'react'
import {api,err,query,type Account,type Row} from '../api'
import {Alert,Panel} from '../App'
import {Skeleton} from '../ui/Records'
import {display} from '../format'
type Overview={account:Row;platforms:Row[];totals:Row;write_mode:Row;scope_filtered:boolean}
export function Beranda({account,go}:{account:Account;go:(page:string)=>void}){
 const [data,setData]=useState<Overview|null>(null),[error,setError]=useState(''),[version,setVersion]=useState(0),[busy,setBusy]=useState(true)
 useEffect(()=>{const c=new AbortController();setBusy(true);setError('');api<Overview>('/dashboard/overview'+query({account_id:account.id}),'GET',undefined,c.signal).then(r=>{if(!c.signal.aborted)setData(r)}).catch(e=>{if(!c.signal.aborted)setError(err(e))}).finally(()=>{if(!c.signal.aborted)setBusy(false)});return()=>c.abort()},[account.id,version])
 const retry=()=>setVersion(v=>v+1)
 if(busy)return <Skeleton/>
 if(error||!data?.account)return <><Alert message={error||'Tidak dapat memuat beranda.'}/><button className="quiet" onClick={retry}>Coba lagi</button></>
 return <><Panel title="Koneksi EasyBoss" action={<button className="quiet" onClick={retry}>Muat ulang</button>}><p className="status-badge">{display(data.account.connection_label)}</p>{data.account.connection!=='terhubung'&&<p>Hubungi Super Admin jika masalah berlanjut.</p>}<p>{data.write_mode.user_can_write_orders||data.write_mode.user_can_write_products?'Boleh tulis dengan konfirmasi':'Baca saja'}</p></Panel>{data.scope_filtered&&<p className="notice">Dibatasi pada toko yang diizinkan</p>}<div className="metrics">{[['active_store_count','Toko aktif'],['orders_to_process','Pesanan perlu diproses']].map(([k,label])=><div className="metric" key={k}><small>{label}</small><strong>{display(data.totals[k])}</strong></div>)}</div><div className="metrics">{data.platforms.map(p=><div className="metric" key={String(p.platform)}><h2>{display(p.platform)}</h2><p>Toko aktif: {display(p.active_store_count)}</p><p>Perlu diproses: {display(p.orders_to_process)}</p>{Boolean(p.error)&&<><p> Tidak dapat dimuat</p><button className="quiet" onClick={retry}>Coba lagi</button></>}</div>)}</div><Panel title="Aksi cepat"><div className="actions">{account.permissions.orders?.includes('read')&&<button className="primary" onClick={()=>{sessionStorage.setItem('seller-order-tab','waitProcess');go('orders')}}>Lihat pesanan perlu diproses</button>}{account.permissions.products?.includes('read')&&<button className="quiet" onClick={()=>go('products')}>Cari produk</button>}<button className="quiet" onClick={()=>go('activity')}>Riwayat Aksi</button></div></Panel></>
}
