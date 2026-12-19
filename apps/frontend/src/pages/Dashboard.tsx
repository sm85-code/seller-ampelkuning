import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {columns} from '../i18n'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
import {ShippingActions} from './Pesanan'
import {ProductActions} from './Produk'
import {Sheet} from '../ui/Sheet'
import {Chips,OrderSummary,OrderDetail,phase} from '../ui/OrderCards'
import {ProductDetail,rowObject,shopName} from '../ui/CommerceDetails'
function today(){return new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Jakarta',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())}
const paths:Record<Menu,string>={home:'summary',stores:'stores',orders:'orders',products:'products',collect_box:'collect-box',reports:'reports'}
const orderKeys=['platformOrderSn','platform','shopDisplay','order_phase','logisticsNo','orderAmount','gmtOrderStart','gmtLastDelivery']
const platformOptions={shopee:'Shopee',tiktok:'TikTok',lazada:'Lazada'}
const orderTabs={all:'Semua',waitProcess:'Perlu diproses',waitShip:'Menunggu kirim',submitPlatform:'Dikirim ke platform',waitReceiverConfirm:'Sedang dikirim / menunggu penerimaan',finished:'Selesai',closed:'Ditutup / batal / retur'}
const productKeys=['picUrl','itemTitle','title','shopDisplay','salePrice','originalPrice','stock','skuCount','status']
export function Dashboard({account,menu}:{account:Account;menu:Menu}){
 const [platform,setPlatform]=useState('shopee'),[tab,setTab]=useState(()=>sessionStorage.getItem('seller-order-tab')||'all'),[status,setStatus]=useState('onsale'),[keyword,setKeyword]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[store,setStore]=useState(''),[from,setFrom]=useState(today),[to,setTo]=useState(today),[basis,setBasis]=useState('start'),[data,setData]=useState<Row|null>(null),[detail,setDetail]=useState<Row|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(true),[reload,setReload]=useState(0)
 useEffect(()=>{if(menu==='orders')sessionStorage.removeItem('seller-order-tab')},[menu])
 const params:Record<string,string|number>={account_id:account.id}
 if(menu!=='collect_box')params.platform=platform
 if(menu==='orders')Object.assign(params,{tab,page,page_size:20})
 if(menu==='products')Object.assign(params,{status,keyword:search,page,page_size:20})
 if((menu==='orders'||menu==='products')&&store)params.store_id=store
 if(menu==='reports')Object.assign(params,{date_from:from,date_to:to,basis})
 const q=query(params)
 const [autoShipping,setAutoShipping]=useState(false)
 const [platformDetail,setPlatformDetail]=useState<Row>({})
 const [storeOptions,setStoreOptions]=useState<Row[]>([])
 const changePlatform=(value:string)=>{setStore('');setPlatform(value)}
 useEffect(()=>{
  setStoreOptions([])
  if(menu!=='orders'&&menu!=='products')return
  const c=new AbortController()
  api<Row>('/dashboard/stores'+query({account_id:account.id,platform,for_menu:menu}),'GET',undefined,c.signal).then(r=>{
   if(!c.signal.aborted&&Array.isArray(r.stores))setStoreOptions(r.stores as Row[])
  }).catch(()=>{/* names on verified list rows remain available */})
  return()=>c.abort()
 },[account.id,platform,menu])
 const withStore=(r:Row):Row=>{
  const match=storeOptions.find(s=>String(s.shopId)===String(r.shopId))
  return {...r,shopDisplay:shopName({...match,...r,shopName:r.shopName||match?.shopName,platformShopName:r.platformShopName||match?.platformShopName}),
    ...(r.platformOrderSn!=null?{order_phase:phase(r)}:{})}
 }
 const detailRequest=useRef<AbortController|null>(null)
 useEffect(()=>()=>detailRequest.current?.abort(),[q])
 useEffect(()=>{const c=new AbortController();setData(null);setDetail(null);setBusy(true);setError('');api<Row>('/dashboard/'+paths[menu]+q,'GET',undefined,c.signal).then(r=>{if(!c.signal.aborted)setData(r)}).catch(e=>{if(!c.signal.aborted)setError(err(e))}).finally(()=>{if(!c.signal.aborted)setBusy(false)});return()=>c.abort()},[menu,q,reload])
 useEffect(()=>{setPage(1)},[platform,tab,status,search,store])
 async function openProduct(r:Row){detailRequest.current?.abort();const c=new AbortController();detailRequest.current=c;setError('');setDetail(null);try{const d=await api<Row>('/dashboard/product-actions/detail','POST',{account_id:account.id,platform,status,store_id:String(r.shopId),product_id:String(r.itemId),title:String(r.itemTitle??r.title??'')},c.signal);if(!c.signal.aborted){setDetail(withStore(d.product as Row));setPlatformDetail(rowObject(d.detail))}}catch(e){if(!c.signal.aborted)setError(err(e))}}
 async function open(id:string,shipping=false){setAutoShipping(shipping);detailRequest.current?.abort();const c=new AbortController();detailRequest.current=c;setError('');setDetail(null);try{const d=await api<Row>('/dashboard/'+paths[menu]+'/'+encodeURIComponent(id)+q,'GET',undefined,c.signal);if(!c.signal.aborted)setDetail(withStore((d.order||d.product) as Row))}catch(e){if(!c.signal.aborted)setError(err(e))}}
 const rows=(key:string)=>(Array.isArray(data?.[key])?data[key]:[]) as Row[]
 const filtered=rows('orders').map(withStore).filter(r=>!search||String(r.platformOrderSn).toLowerCase().includes(search.toLowerCase()))
 const products=rows('products').map(withStore)
 const stores=new Map<string,string>()
 for(const r of [...storeOptions,...filtered,...products])if(r.shopId!=null){const id=String(r.shopId),name=shopName(r);if(!account.store_ids||account.store_ids.includes(id))stores.set(id,name==='Nama toko belum tersedia'?(stores.get(id)||'Nama belum tersedia · '+id):name)}
 for(const id of account.store_ids??[])if(!stores.has(id))stores.set(id,'Nama belum tersedia · '+id)
 return <>{menu==='orders'&&data&&<OrderSummary rows={filtered}/>} {menu==='orders'&&<div className="order-filter-chips"><Chips label="Platform" options={platformOptions} value={platform} onChange={changePlatform}/><Chips label="Status" options={orderTabs} value={tab} onChange={setTab}/></div>}<div className={'filters '+(menu==='orders'?'order-filters':'')}>{menu!=='collect_box'&&<label className={menu==='orders'?'order-select':''}>Platform<select value={platform} onChange={e=>changePlatform(e.target.value)}><option value="shopee">Shopee</option><option value="tiktok">TikTok</option><option value="lazada">Lazada</option></select></label>}{menu==='orders'&&<label className="order-select">Status<select value={tab} onChange={e=>setTab(e.target.value)}>{Object.entries({all:'Semua',waitProcess:'Perlu diproses',waitShip:'Menunggu kirim',submitPlatform:'Dikirim ke platform',waitReceiverConfirm:'Sedang dikirim / menunggu penerimaan',finished:'Selesai',closed:'Ditutup / batal / retur'}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>}{menu==='products'&&<label>Status<select value={status} onChange={e=>setStatus(e.target.value)}><option value="onsale">Aktif dijual</option><option value="offline">Tidak aktif</option></select></label>}{(menu==='orders'||menu==='products')&&<><form className="search-form" onSubmit={e=>{e.preventDefault();setSearch(keyword)}}><label>{menu==='orders'?'Cari nomor (halaman ini)':'Cari produk'}<input value={keyword} onChange={e=>setKeyword(e.target.value)} maxLength={100}/></label><button className="quiet">Cari</button>{menu==='orders'&&<button type="button" className="quiet" disabled={!keyword} onClick={()=>open(keyword.trim())}>Cari nomor persis</button>}</form>{stores.size>0&&<label>Toko<select value={store} onChange={e=>setStore(e.target.value)}><option value="">Semua toko yang diizinkan</option>{[...stores].map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>}</>}{menu==='reports'&&<><label>Dari<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label><label>Sampai<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label><label>Dasar tanggal<select value={basis} onChange={e=>setBasis(e.target.value)}><option value="start">Pesanan</option><option value="settlement">Pencairan</option></select></label></>}<button className="quiet" onClick={()=>setReload(n=>n+1)}>Muat ulang</button></div><Alert message={error}/>{busy&&<Skeleton/>}{detail&&<Sheet title={menu==='products'?'Rincian Produk':menu==='orders'?'Detail Pesanan':'Rincian tersedia'} wide onClose={()=>setDetail(null)}>{menu==='products'?<ProductDetail product={detail} detail={platformDetail} canWrite={!!(account.write_enabled&&account.permissions.products?.includes('write')&&status==='onsale')}/>:menu==='orders'?<OrderDetail row={detail}/>:<Detail row={detail}/>}{menu==='products'&&<ProductActions key={String(detail.itemId)+String(detail.shopId)} account={account} product={detail} platform={platform} status={status} refresh={()=>setReload(n=>n+1)}/>}{menu==='orders'&&<ShippingActions key={String(detail.platformOrderSn)+String(detail.shopId)} account={account} order={detail} autoOpen={autoShipping} refresh={()=>setReload(n=>n+1)}/>}</Sheet>}{data&&<>{data.scope_filtered===true&&<p className="notice">Hanya toko yang diizinkan. Total akun tidak ditampilkan; hasil per halaman dapat kosong.</p>}{menu==='home'&&<><div className="metrics"><div className="metric"><small>Sesi EasyBoss</small><strong className="session-value">{display((data.account as Row)?.session_status)}</strong></div><div className="metric"><small>Toko</small><strong>{display(data.store_count)}</strong></div><div className="metric"><small>Pesanan</small><strong>{display(data.order_count)}</strong></div></div><Panel title="Pesanan terbaru"><Records rows={rows('recent_orders')} keys={orderKeys}/></Panel></>}{menu==='stores'&&<Panel title="Daftar toko"><Records rows={rows('stores')} keys={['shopName','platformShopName','shopId','platform','site','status']}/></Panel>}{menu==='orders'&&<><Panel title="Daftar pesanan">{!account.write_enabled&&<p className="notice">Mode tulis belum diaktifkan Super Admin.</p>}<Records rows={filtered} keys={orderKeys} variant="orders" shipping={r=><button className="primary" onClick={()=>void open(String(r.platformOrderSn),true)}>{r.order_status==='to_process'&&account.write_enabled&&account.permissions.orders?.includes('write')?'Atur pengiriman':['shipping','completed','to_ship'].includes(String(r.order_status))?'Cek & cetak resi':'Pengiriman / resi'}</button>} action={r=><button className="quiet" onClick={()=>open(String(r.platformOrderSn))}>Rincian</button>}/></Panel></>}{menu==='products'&&<Panel title="Produk & stok"><Records rows={products} keys={productKeys} variant="products" action={r=><button className="quiet" disabled={r.itemId==null||r.shopId==null} onClick={()=>void openProduct(r)}>Rincian</button>}/></Panel>}{(menu==='orders'||menu==='products')&&<div className="pagination"><button className="quiet" disabled={page===1} onClick={()=>setPage(p=>p-1)}>Sebelumnya</button><span>Halaman {page} · Total {display(data.total)}</span><button className="quiet" disabled={page>=1000||data.complete===true||(!data.scope_filtered&&data.next_page==null)} onClick={()=>setPage(p=>p+1)}>Berikutnya</button></div>}{menu==='collect_box'&&<><Panel title="Kapasitas Collect Box"><Metrics row={{...(data.quota as Row),...(data.month as Row)}} keys={['currentCnt','maxLimit','totalNum','usedNum']}/></Panel><Panel title="Sumber koleksi"><Records rows={((data.sources as Row).sources as unknown[]).map(v=>typeof v==='object'&&v!==null?v as Row:{source:v})} keys={['source','sourceName','platform','site','name']}/><p className="muted">Daftar item koleksi belum tersedia melalui binding terverifikasi.</p></Panel></>}{menu==='reports'&&<Panel title="Ringkasan laporan EasyBoss"><Metrics row={data} keys={Object.keys(data).filter(k=>k in columns)}/></Panel>}</>}</>
}
