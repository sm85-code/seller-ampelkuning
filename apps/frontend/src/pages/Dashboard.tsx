import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {formatWib} from '../format'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
import {ShippingActions} from './Pesanan'
import {ReadyShipButton} from '../ui/ReadyShipButton'
import {TrackingSheet,canTrackOrder} from './Tracking'
import {StoreSync} from '../ui/StoreSync'
import {useContextSync,groupOrders,canSyncRow,jobStatus,SyncBadge,notSynced,type Target} from '../ui/ContextSync'
import {ProductActions,ProductTitleActions,ProductAttributeActions} from './Produk'
import {CategoryEditor} from './CategoryEditor'
import {ProductEditorWorkspace} from './ProductEditorWorkspace'
import type {ProductSection} from './ProductEditorTabs'
import {Sheet} from '../ui/Sheet'
import {MarketplaceTabs,PrimaryChoices,ResponsiveFilters,useCompactScreen,marketplaceOptions} from '../ui/ResponsiveFilters'
import {platformReads,combinePlatformRows,readCatalog} from '../ui/MarketplaceReads'
import {OrderSummary,OrderDetail,phase} from '../ui/OrderCards'
import {ProductDetail,rowObject,shopName} from '../ui/CommerceDetails'
import {LabelPdf,labelTarget,labelKey,latestPrint,labelClosed,canRequestLabel,printedAt,matchesPrintStatus,printStatusLabels,type PrintStatus,type LabelTarget,type LabelReceipt} from '../ui/LabelPdf'
import {OrderPeriodFields,defaultOrderPeriodForTab,defaultOrderPeriod,chooseOrderPeriod,validOrderPeriod,orderPeriodParams,orderPeriodLabel,type OrderPeriod} from '../ui/OrderPeriod'
const paths:Record<Menu,string>={home:'summary',stores:'stores',orders:'orders',products:'products',collect_box:'collect-box',reports:'reports'}
const orderKeys=['platformOrderSn','platform','shopDisplay','order_phase','logisticsNo','orderAmount','gmtOrderStart','gmtLastDelivery']
const orderTabs={all:'Semua',waitProcess:'Perlu Diproses',waitShip:'Menunggu Kirim',submitPlatform:'Menunggu Konfirmasi Platform',waitReceiverConfirm:'Sedang Dikirim / Menunggu Penerimaan',finished:'Selesai',closed:'Ditutup / Batal / Retur'}
const productKeys=['picUrl','itemTitle','title','platform','shopDisplay','salePrice','originalPrice','stock','skuCount','status']
export function Dashboard({account,menu,freshOrders=false,canSync=false,superAdmin=false}:{account:Account;menu:Menu;freshOrders?:boolean;canSync?:boolean;superAdmin?:boolean}){
 const mobile=useCompactScreen()
 const fromPush=menu==='orders'&&(freshOrders||new URLSearchParams(location.search).has('order_push'))
 const [platform,setPlatform]=useState(()=>{const saved=menu==='orders'?(fromPush?null:sessionStorage.getItem('seller-order-platform')):menu==='reports'?sessionStorage.getItem('seller-report-platform'):null;return saved!==null&&['','shopee','tiktok','lazada'].includes(saved)?saved:menu==='orders'?'':'shopee'}),[tab,setTab]=useState(()=>fromPush?'all':sessionStorage.getItem('seller-order-tab')||'all'),[status,setStatus]=useState('onsale'),[keyword,setKeyword]=useState(''),[search,setSearch]=useState(''),[page,setPage]=useState(1),[store,setStore]=useState(''),[from,setFrom]=useState(()=>defaultOrderPeriod().from),[to,setTo]=useState(()=>defaultOrderPeriod().to),[basis,setBasis]=useState('start'),[data,setData]=useState<Row|null>(null),[detail,setDetail]=useState<Row|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(true),[reload,setReload]=useState(fromPush?1:0)
 const initialPeriod=()=>defaultOrderPeriodForTab(tab)
 const [orderPeriod,setOrderPeriod]=useState<OrderPeriod>(initialPeriod),[pendingPeriod,setPendingPeriod]=useState<OrderPeriod>(initialPeriod)
 const [periodManual,setPeriodManual]=useState(false),[pendingPeriodManual,setPendingPeriodManual]=useState(false)
 const badgeAllTime=!periodManual&&!search
 const [printStatus,setPrintStatus]=useState<PrintStatus>('all'),[pendingPrintStatus,setPendingPrintStatus]=useState<PrintStatus>('all')
 const printParams:Record<string,string>=printStatus==='all'?{}:{print_status:printStatus}
 const dateParams=menu==='orders'&&!search?orderPeriodParams(orderPeriod):{}
 useEffect(()=>{if(menu==='orders'){for(const k of ['seller-order-tab','seller-order-platform','seller-order-period'])sessionStorage.removeItem(k)}if(menu==='reports')sessionStorage.removeItem('seller-report-platform');if(fromPush){const url=new URL(location.href);url.searchParams.delete('order_push');history.replaceState(history.state,'',url.href)}},[menu])
 const [searchBy,setSearchBy]=useState('all'),[nativeStatus,setNativeStatus]=useState('')
 const params:Record<string,string|number>={account_id:account.id,...(reload===0&&(menu==="orders"||menu==="products"||menu==="stores")?{prefer_snapshot:"true"}:{})}
 if(menu!=='collect_box')params.platform=platform
 if(menu==='orders'){Object.assign(params,{tab,page,page_size:20,include_total_value:"true",...(badgeAllTime?{badge_all_time:"true"}:{}),...dateParams,...printParams,...(search?{order_number:search}:{})})}
 if(menu==='products')Object.assign(params,{status,keyword:search,page,page_size:20,search_by:searchBy,native_status:nativeStatus,fallback_live:'true'})
 if(menu==='products')delete params.prefer_snapshot
 if((menu==='orders'||menu==='products')&&store)params.store_id=store
 if(menu==='reports')Object.assign(params,{date_from:from,date_to:to,basis})
 const [showHidden,setShowHidden]=useState(false),[visibilityBusy,setVisibilityBusy]=useState(false)
 if(menu==='stores'&&showHidden)params.include_hidden='true'
 const q=query(params)
 const requestKey=[menu,q,reload].join('|')
 const [dataKey,setDataKey]=useState('')
 const [autoShipping,setAutoShipping]=useState(false)
 const [counts,setCounts]=useState<Record<string,number|null>>({})
 const refreshAfterDetail=useRef(false)
 const refreshWanted=useRef(fromPush)
 const refreshList=()=>{if(menu==="orders")refreshWanted.current=true;setReload(n=>n+1)}
 const activeFilter=menu==='orders'&&platform==='shopee'&&['waitProcess','waitShip'].includes(tab)
 const combinedActive=menu==='orders'&&!platform&&['waitProcess','waitShip'].includes(tab)
 const [selected,setSelected]=useState<string[]>([])
 const [labels,setLabels]=useState<LabelTarget[]>([])
 const [trackingOrder,setTrackingOrder]=useState<{accountId:string;order:Row}|null>(null)
 useEffect(()=>setTrackingOrder(null),[account.id,menu])
 const [printReceipts,setPrintReceipts]=useState<Record<string,string>>({})
 const rowKey=(r:Row)=>labelKey(account.id,r)
 const printedNeedsRefresh=useRef(false)
 const refreshPrintResults=()=>{if(printedNeedsRefresh.current){printedNeedsRefresh.current=false;setPage(1);setReload(n=>n+1)}}
 const onPrinted=(r:LabelReceipt)=>{
  const key=JSON.stringify([r.account_id,r.store_id,r.order_id,r.package_id])
  setPrintReceipts(old=>({...old,[key]:String(latestPrint(old[key],r.printed_at))}))
  if(printStatus!=='all')printedNeedsRefresh.current=true
  if(printStatus==='unprinted')setSelected(old=>old.filter(k=>k!==key))
 }
 const withPrint=(r:Row):Row=>{
  const printed=printReceipts[rowKey(r)]
  if(!printed)return r
  return {...r,seller_printed_at:latestPrint(r.seller_printed_at,printed),
    label_printed_at:latestPrint(r.label_printed_at,r.gmtPrintWaybill,printed)}
 }
 const syncAllowed=canSync&&account.write_enabled&&account.permissions[menu]?.includes('write')===true
 const toggle=(r:Row)=>setSelected(v=>v.includes(rowKey(r))?v.filter(k=>k!==rowKey(r)):selectionLimit(r,v)?v:[...v,rowKey(r)])
 useEffect(()=>{setSelected([])},[q,search,reload])
 useEffect(()=>{
  if(menu!=='orders'||busy||!data||dataKey!==requestKey||['snapshot','order_number_live'].includes(String(data.source)))return
  const c=new AbortController()
  setCounts({})
  const load=async()=>{
   const reconciled=rowObject(data.status_counts)
   const stages=platform==='shopee'?(activeFilter&&typeof reconciled.to_process==='number'&&typeof reconciled.to_ship==='number'?[['shipping','waitReceiverConfirm']]:[['to_process','waitProcess'],['shipping','waitReceiverConfirm']]):[['to_process','waitProcess'],['to_ship','waitShip'],['shipping','waitReceiverConfirm']]
   for(const [key,stage] of stages){
    try{
     const params={account_id:account.id,tab:stage,...dateParams,...printParams,...(store?{store_id:store}:{}),...(search?{order_number:search}:{}),snapshot_only:"true"}
     const r=platform?await api<Row>('/dashboard/order-counts'+query({...params,platform}),'GET',undefined,c.signal):await platformReads('/dashboard/order-counts',params,platform,c.signal).then(parts=>({count:parts.every(x=>typeof x.data.count==='number')?parts.reduce((n,x)=>n+Number(x.data.count),0):null} as Row))
     if(!c.signal.aborted){const both=rowObject(r.status_counts);setCounts(v=>({...v,[key]:typeof r.count==='number'?r.count:null,...(platform==='shopee'&&stage==='waitProcess'?{to_ship:typeof both.to_ship==='number'?both.to_ship:null}:{})}))}
    }catch{if(!c.signal.aborted)setCounts(v=>({...v,[key]:null}))}
   }
  }
  void load()
  return()=>c.abort()
 },[menu,account.id,platform,store,reload,busy,data,activeFilter,dataKey,requestKey])

 const [platformDetail,setPlatformDetail]=useState<Row>({})
 const [productLoading,setProductLoading]=useState(false)
 const [productLoadError,setProductLoadError]=useState('')
 const [editMode,setEditMode]=useState(false)
 const [editSection,setEditSection]=useState<ProductSection>('photos')
 const storeScope=[account.id,platform,menu,reload].join('|')
 const [storeResult,setStoreResult]=useState<{key:string;rows:Row[]}>({key:'',rows:[]})
 const storeOptions=storeResult.key===storeScope?storeResult.rows:[]
 const storesLoaded=storeResult.key===storeScope
 const hiddenStoreIds=new Set(storeOptions.filter(r=>r.hidden===true&&!storeOptions.some(v=>v.hidden!==true&&String(v.shopId)===String(r.shopId))).map(r=>String(r.shopId)))
 const isHiddenStore=(r:Row)=>storeOptions.some(v=>v.hidden===true&&String(v.shopId)===String(r.shopId)&&String(v.platform)===String(r.platform||platform))
 const changePlatform=(value:string)=>{setStore('');setPage(1);setPlatform(value);if(menu==='products')setNativeStatus('')}
 useEffect(()=>{
  if((menu!=='orders'&&menu!=='products')||storesLoaded||(menu==='orders'&&(busy||dataKey!==requestKey)))return
  const c=new AbortController()
  platformReads('/dashboard/stores',{account_id:account.id,for_menu:menu,include_hidden:'true',...(reload===0||menu==='products'?{prefer_snapshot:"true"}:{}),...(menu==="orders"?{snapshot_only:"true"}:{})},platform,c.signal).then(parts=>combinePlatformRows(parts,'stores',1)).then(r=>{
   if(!c.signal.aborted)setStoreResult({key:storeScope,rows:Array.isArray(r.stores)?r.stores as Row[]:[]})
  }).catch(()=>{if(!c.signal.aborted)setStoreResult({key:storeScope,rows:[]})})
  return()=>c.abort()
 },[account.id,platform,menu,reload,storeScope,storesLoaded,busy,dataKey,requestKey])
 // Resolve names once per account/platform result, then use the same map
 // in every card, detail, table and filter. Never match by name or position.
 const stores=new Map<string,string>()
 const currentRows=dataKey===requestKey?['stores','orders','products','recent_orders'].flatMap(k=>Array.isArray(data?.[k])?data[k] as Row[]:[]):[]
 for(const r of [...storeOptions,...currentRows]){
  if(r.shopId==null||hiddenStoreIds.has(String(r.shopId))||isHiddenStore(r))continue
  const id=String(r.shopId),name=shopName(r)
  if(account.store_ids&&!account.store_ids.includes(id))continue
  if(name!=='Nama toko belum tersedia'&&(!stores.has(id)||stores.get(id)==='Nama belum tersedia · '+id))stores.set(id,name)
  else if(!stores.has(id))stores.set(id,'Nama belum tersedia · '+id)
 }
 for(const id of account.store_ids??[])if(!stores.has(id)&&!hiddenStoreIds.has(id))stores.set(id,'Nama belum tersedia · '+id)
 const withStore=(r:Row):Row=>{
  const match=storeOptions.find(s=>String(s.shopId)===String(r.shopId))
  const unavailable=match?.operational_status==='inactive'||match?.operational_status==='unknown'
  return {...r,...(match?.operational_status?{operational_status:match.operational_status}:{}),...(unavailable&&menu!=='orders'?{labelAvailable:false}:{}),shopDisplay:stores.get(String(r.shopId))?.startsWith('Nama belum tersedia · ')?shopName(r):stores.get(String(r.shopId))||shopName(r),
    ...(r.platformOrderSn!=null?{order_phase:phase(r)}:{})}
 }
 const unavailable=(r:Row)=>{const s=storeOptions.find(s=>String(s.shopId)===String(r.shopId));return s?.operational_status==='inactive'||s?.operational_status==='unknown'}
 const detailRequest=useRef<AbortController|null>(null)
 useEffect(()=>()=>detailRequest.current?.abort(),[q])
 useEffect(()=>{const c=new AbortController();setData(null);setDetail(null);setBusy(true);setError('');(()=>{
   const force=menu==='orders'&&refreshWanted.current;refreshWanted.current=false
   if(menu==='products')return readCatalog(params,platform,page,c.signal)
   const path='/dashboard/'+paths[menu]
   if(!platform&&menu==='stores')return platformReads(path,params,platform,c.signal).then(parts=>combinePlatformRows(parts,'stores',page))
   return api<Row>(path+q+(force?'&refresh_snapshot=true':''),'GET',undefined,c.signal)
  })().then(r=>{if(!c.signal.aborted){setData(r);setDataKey(requestKey)}}).catch(e=>{if(!c.signal.aborted){setError(err(e))}}).finally(()=>{if(!c.signal.aborted)setBusy(false)});return()=>c.abort()},[menu,q,reload])
 useEffect(()=>{if(menu!=='orders'||dataKey!==requestKey||data?.refresh_pending!==true||detail)return
  const c=new AbortController();const timer=setTimeout(()=>{api<Row>('/dashboard/orders'+q,'GET',undefined,c.signal).then(r=>{if(!c.signal.aborted){setData(r);setDataKey(requestKey)}}).catch(()=>{if(!c.signal.aborted)setData(previous=>previous?{...previous,refresh_pending:false,stale:true}:previous)})},8000)
  return()=>{clearTimeout(timer);c.abort()}
 },[menu,q,data,dataKey,requestKey,detail])
 useEffect(()=>{setPage(1)},[platform,tab,status,search,store,searchBy,nativeStatus])
 const catalogPending=menu==='products'&&['queued','running'].includes(String(data?.sync_status))
 useEffect(()=>{
  if(menu!=='products'||!catalogPending||dataKey!==requestKey||detail)return
  const c=new AbortController()
  const timer=setTimeout(()=>{
   readCatalog(params,platform,page,c.signal).then(result=>{
    if(!c.signal.aborted)setData(result)
   }).catch(()=>{if(!c.signal.aborted)setData(previous=>previous?{...previous,sync_status:'failed',stale:true}:previous)})
  },8000)
  return()=>{clearTimeout(timer);c.abort()}
 },[menu,catalogPending,data,dataKey,requestKey,detail])
 const refreshProduct=()=>{setReload(n=>n+1)}
 async function openProduct(r:Row,editing:boolean|ProductSection=false){
  detailRequest.current?.abort()
  const c=new AbortController();detailRequest.current=c
  setError('');setEditMode(!!editing);setEditSection(typeof editing==='string'?editing:'photos')
  setProductLoadError('');setProductLoading(true);setPlatformDetail({})
  // Open immediately using the catalog row. Mount edit forms only after live detail arrives.
  setDetail(withStore({...r,platform:String(r.platform||platform)}))
  try{
   const d=await api<Row>('/dashboard/product-actions/detail','POST',{account_id:account.id,platform:String(r.platform||platform),status,store_id:String(r.shopId),product_id:String(r.itemId),title:String(r.itemTitle??r.title??'')},c.signal)
   if(!c.signal.aborted){setDetail(withStore({...d.product as Row,platform:String(r.platform||platform)}));setPlatformDetail(rowObject(d.detail))}
  }catch(e){if(!c.signal.aborted)setProductLoadError(err(e))}
  finally{if(!c.signal.aborted)setProductLoading(false)}
 }
 async function open(id:string,shipping=false,shopId?:string){setAutoShipping(shipping);detailRequest.current?.abort();const c=new AbortController();detailRequest.current=c;setError('');setDetail(null);try{const d=await api<Row>('/dashboard/'+paths[menu]+'/'+encodeURIComponent(id)+query({...params,...(shopId?{store_id:shopId}:{})}),'GET',undefined,c.signal);if(!c.signal.aborted){const fresh=withStore((d.order||d.product) as Row);setDetail(fresh);if((activeFilter||combinedActive&&fresh.platform==='shopee')&&data&&Array.isArray(data.orders)&&(data.orders as Row[]).some(r=>rowKey(r)===rowKey(fresh))&&(fresh.order_status!==(tab==='waitProcess'?'to_process':'to_ship')||phase(fresh)==='hold'))refreshAfterDetail.current=true;if(menu==="orders")setData(previous=>previous&&Array.isArray(previous.orders)?{...previous,orders:(previous.orders as Row[]).map(r=>rowKey(r)===rowKey(fresh)?{...r,order_status:fresh.order_status,order_phase:fresh.order_phase,labelAvailable:fresh.labelAvailable,logisticsNo:fresh.logisticsNo,trackingNo:fresh.trackingNo,platformOrderStatus:fresh.platformOrderStatus,platformPackageStatus:fresh.platformPackageStatus,appPackageOperateStatus:fresh.appPackageOperateStatus,gmtPrintWaybill:fresh.gmtPrintWaybill,label_printed_at:latestPrint(r.label_printed_at,fresh.label_printed_at),seller_printed_at:latestPrint(r.seller_printed_at,fresh.seller_printed_at)}:r)}:previous)}}catch(e){if(!c.signal.aborted)setError(err(e))}}
 const rows=(key:string)=>(Array.isArray(data?.[key])?data[key]:[]) as Row[]
 const filtered=(dataKey===requestKey?rows('orders'):[]).map(withStore).map(withPrint).filter(r=>!(activeFilter||combinedActive&&r.platform==='shopee')||(r.order_status===(tab==='waitProcess'?'to_process':'to_ship')&&phase(r)!=='hold')).filter(r=>matchesPrintStatus(r,printStatus))
 const reconciledCounts=rowObject(data?.status_counts)
 const selectTab=(next:string)=>{setPage(1);if(next!==tab){const period=defaultOrderPeriodForTab(next);setOrderPeriod(period);setPendingPeriod(period);setPeriodManual(false);setPendingPeriodManual(false);setTab(next)}}
 const sync=useContextSync({accountId:account.id,domain:menu==='products'?'products':'orders',enabled:canSync&&(menu==='orders'||menu==='products'),onSynced:()=>{if(detail)refreshAfterDetail.current=true;else refreshList()}})
 const syncRow=(r:Row)=>canSyncRow(r)&&!unavailable(r)
 function selectionLimit(r:Row,keys:string[]){
  if(!syncAllowed)return keys.length>=20
  return filtered.filter(x=>String(x.shopId)===String(r.shopId)&&String(x.platform)===String(r.platform)&&keys.includes(rowKey(x))).length>=20
 }
 const selectedSyncRows=filtered.filter(r=>syncRow(r)&&selected.includes(rowKey(r)))
 const selectedTargets=groupOrders(selectedSyncRows)
 const orderState=(r:Row)=>jobStatus(sync.jobs,groupOrders([r])[0]??{kind:'order_numbers'})
 const orderButton=(r:Row)=>syncAllowed&&syncRow(r)?<button type="button" className="quiet context-sync-button" disabled={sync.busy||(orderState(r).pending&&!orderState(r).baseline)} onClick={()=>sync.request(groupOrders([r]))}>Sinkronkan</button>:null
 const allTarget:Target={kind:'orders'}
 const allState=jobStatus(sync.jobs,allTarget)
 const storeMatches=storeOptions.filter(r=>String(r.shopId)===store&&r.hidden!==true&&r.operational_status!=='inactive'&&r.operational_status!=='unknown')
 const productTarget:Target|null=store&&storeMatches.length===1?{kind:'products',platform:String(storeMatches[0].platform||platform),store_id:store}:null
 const productState=productTarget?jobStatus(sync.jobs,productTarget):notSynced
 const eligibleRows=filtered.filter(canRequestLabel)
 const selectedRows=eligibleRows.filter(r=>selected.includes(rowKey(r)))
 const unprintedRows=eligibleRows.filter(r=>printedAt(r)==null)
 const preferredRows=unprintedRows.length?unprintedRows:eligibleRows
 const preferredKeys=preferredRows.slice(0,20).map(rowKey)
 const preferredSelected=preferredKeys.length>0&&preferredKeys.every(k=>selected.includes(k))&&selectedRows.length===preferredKeys.length
 const mixedPrintStatus=unprintedRows.length>0&&unprintedRows.length<eligibleRows.length
 const clearPrintStatus=()=>{setPrintStatus('all');setPendingPrintStatus('all');setPage(1)}
 const summaryCounts=dataKey!==requestKey?{to_process:null,to_ship:null,shipping:null,submit_platform:null}:['snapshot','order_number_live'].includes(String(data?.source))?Object.fromEntries(['to_process','to_ship','shipping','submit_platform'].map(k=>[k,typeof reconciledCounts[k]==='number'?reconciledCounts[k]:null])):{...(dataKey===requestKey?counts:{}),...(activeFilter&&typeof reconciledCounts.to_process==='number'&&typeof reconciledCounts.to_ship==='number'?{to_process:reconciledCounts.to_process,to_ship:reconciledCounts.to_ship}:{})}
 const products=rows('products').map(withStore)
 const emptyReportMarkets=menu==='reports'&&dataKey===requestKey&&Array.isArray(data?.empty_marketplaces)?data.empty_marketplaces as string[]:[]
 const reportEmptyLabels=emptyReportMarkets.map(p=>marketplaceOptions[p as keyof typeof marketplaceOptions]||p).join(', ')
 const noReportStores=emptyReportMarkets.length===(platform?1:3)

 async function changeVisibility(r:Row){setVisibilityBusy(true);setError('');try{await api('/dashboard/stores/visibility','POST',{account_id:account.id,platform:r.platform,store_id:String(r.shopId),hidden:r.hidden!==true});setReload(n=>n+1)}catch(e){setError(err(e))}finally{setVisibilityBusy(false)}}
 const refreshButton=<button className="quiet refresh-icon" aria-label="Muat Ulang" title="Muat Ulang" onClick={refreshList} disabled={menu==='stores'&&busy}><svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M20 11a8 8 0 1 0-2 6M20 4v7h-7"/></svg></button>
 const filterLabels=[...(menu==='products'?[...(searchBy!=='all'?[({title:'Nama Produk',id:'ID Produk',sku:'SKU / Varian'} as Record<string,string>)[searchBy]||searchBy]:[]),...(nativeStatus?[display(nativeStatus)]:[])]:[]),...(store&&(menu==='orders'||menu==='products')?[stores.get(store)||store]:[]),...(menu==='orders'&&search?['Semua Waktu (Pencarian)']:menu==='orders'?[orderPeriodLabel(orderPeriod)]:[]),...(menu==='orders'&&printStatus!=='all'?[{label:printStatusLabels[printStatus],removeLabel:'Hapus Filter Status Cetak',onRemove:clearPrintStatus}]:[]),...(menu==='orders'&&search?['Nomor Pesanan: '+search]:[]),...(menu==='reports'?[from+' – '+to,basis==='start'?'Pesanan':'Pencairan']:[])]
 return <>{sync.dialog}{sync.error&&<Alert message={sync.error}/>} {trackingOrder?.accountId===account.id&&<TrackingSheet accountId={trackingOrder.accountId} order={trackingOrder.order} onClose={()=>setTrackingOrder(null)}/>} {labels.length>0&&<LabelPdf targets={labels} onClose={()=>{setLabels([]);refreshPrintResults()}} onPrinted={onPrinted}/>} {menu!=='collect_box'&&<MarketplaceTabs value={platform} onChange={changePlatform}/>}{menu==='stores'&&canSync&&<StoreSync key={account.id+'|'+platform} account={account} platform={platform} onSynced={refreshList}/>} {menu==='orders'&&data&&!mobile&&<OrderSummary rows={filtered} totalAmount={dataKey===requestKey?data?.total_order_amount:undefined} totalCount={dataKey===requestKey?data?.total:undefined} missingAmountCount={dataKey===requestKey?data?.amount_missing_count:undefined} counts={summaryCounts} badgeScope={search?'Hasil Pencarian':badgeAllTime?'Semua Waktu':orderPeriodLabel(orderPeriod)} activeTab={tab} onSelect={selectTab}/>} {menu!=='stores'&&<ResponsiveFilters className={menu==='orders'?'order-filters':menu==='collect_box'?'refresh-only':''} activeCount={filterLabels.length-(menu==='orders'&&!search&&orderPeriod.period==='all'?1:0)} summary={filterLabels} desktopSheet={menu==='orders'} onOpen={()=>{setPendingPeriod(orderPeriod.period==='custom'?orderPeriod:chooseOrderPeriod(orderPeriod.period,orderPeriod));setPendingPrintStatus(printStatus);setPendingPeriodManual(periodManual)}} onApply={()=>{if(menu==='orders'){setOrderPeriod(pendingPeriod);setPeriodManual(pendingPeriodManual);setPrintStatus(pendingPrintStatus);setPage(1)}}} applyDisabled={menu==='orders'&&!validOrderPeriod(pendingPeriod)} search={(menu==='orders'||menu==='products')?<form className="search-form" onSubmit={e=>{e.preventDefault();if(menu==="orders"){setPage(1);setSearch(keyword.trim())}else setSearch(keyword)}}><label>{menu==='orders'?'Nomor Pesanan (Semua Halaman)':'Cari Produk'}<input value={keyword} onChange={e=>setKeyword(e.target.value)} maxLength={100}/></label><button className="quiet" disabled={menu==="orders"&&!keyword.trim()&&!search}>Cari</button></form>:undefined} actions={menu==='products'?undefined:refreshButton} primary={<>{menu==='orders'&&!mobile&&<PrimaryChoices label="Status" className="order-status-select" options={orderTabs} value={tab} onChange={selectTab}/>}{menu==='products'&&<PrimaryChoices label="Status Penjualan" options={{onsale:'Aktif Dijual',offline:'Tidak Aktif Dijual'}} value={status} onChange={v=>{setStatus(v);setNativeStatus('')}}/>}</>} after={menu==='orders'&&mobile?<OrderSummary rows={filtered} totalAmount={dataKey===requestKey?data?.total_order_amount:undefined} totalCount={dataKey===requestKey?data?.total:undefined} missingAmountCount={dataKey===requestKey?data?.amount_missing_count:undefined} counts={summaryCounts} badgeScope={search?'Hasil Pencarian':badgeAllTime?'Semua Waktu':orderPeriodLabel(orderPeriod)} activeTab={tab} onSelect={selectTab} tabs={orderTabs}/>:undefined}>{menu==='orders'&&<><OrderPeriodFields value={pendingPeriod} onChange={value=>{setPendingPeriod(value);setPendingPeriodManual(true)}}/>{search&&<p className="muted">Pencarian Nomor Pesanan mencakup semua waktu. Periode ini berlaku kembali setelah pencarian dikosongkan.</p>}<label>Status Cetak<select value={pendingPrintStatus} onChange={e=>setPendingPrintStatus(e.target.value as PrintStatus)}>{Object.entries(printStatusLabels).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label></>} {menu==='products'&&<><label className="product-search-kind">Cari Berdasarkan<select value={searchBy} onChange={e=>{setSearchBy(e.target.value);setPage(1)}}><option value="all">Nama, ID, SKU & Varian</option><option value="title">Nama Produk</option><option value="id">ID Produk</option><option value="sku">SKU / Varian</option></select></label><label>Status Asli Produk<select value={nativeStatus} onChange={e=>{setNativeStatus(e.target.value);setPage(1)}}><option value="">Semua Status</option>{nativeStatus&&!(data?.native_statuses as string[]|undefined)?.includes(nativeStatus)&&<option value={nativeStatus}>{display(nativeStatus)}</option>}{Array.isArray(data?.native_statuses)&&(data.native_statuses as string[]).map(s=><option key={s} value={s}>{display(s)}</option>)}</select></label></>}{(menu==='orders'||menu==='products')&&<>{!storesLoaded?<label>Toko<select disabled value=""><option value="">Memuat daftar toko…</option></select></label>:stores.size>0&&<label>Toko<select value={store} onChange={e=>setStore(e.target.value)}><option value="">Semua Toko</option>{[...stores].map(([id,name])=><option key={id} value={id}>{name}{storeOptions.find(s=>String(s.shopId)===id)?.operational_status==='inactive'?' · Nonaktif':storeOptions.find(s=>String(s.shopId)===id)?.operational_status==='unknown'?' · Belum terverifikasi':''}</option>)}</select></label>}</>}{menu==='reports'&&<><label>Dari<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label><label>Sampai<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label><label>Dasar Tanggal<select value={basis} onChange={e=>setBasis(e.target.value)}><option value="start">Pesanan</option><option value="settlement">Pencairan</option></select></label></>}</ResponsiveFilters>}<Alert message={error}/>{error&&<button className="quiet retry-action" onClick={()=>setReload(n=>n+1)}>Coba lagi</button>}{busy&&menu!=='stores'&&<Skeleton/>}{detail&&<Sheet fullscreen={menu==="products"||menu==="orders"} title={menu==='products'?(editMode?'Edit Produk':'Detail Produk'):menu==='orders'?'Detail Pesanan':'Detail'} wide onClose={()=>{if(menu==='products'){detailRequest.current?.abort();setProductLoading(false);setProductLoadError('')}setDetail(null);refreshPrintResults();if(refreshAfterDetail.current){refreshAfterDetail.current=false;setPage(1);refreshList()}}}>{menu==='products'&&(productLoading||productLoadError)?<section className="product-load-state" aria-live="polite">
  <h2>{String(detail.itemTitle??detail.title??'Produk')}</h2>
  {productLoading?<><p className="muted">Memuat detail produk dari marketplace…</p><Skeleton/></>:<><Alert message={productLoadError}/><button className="quiet" onClick={()=>void openProduct(detail,editMode?editSection:false)}>Coba lagi</button></>}
 </section>:menu==='products'&&editMode?<ProductEditorWorkspace initialSection={editSection} account={account} product={detail} detail={platformDetail} platform={String(detail.platform||platform)} status={status} refresh={refreshProduct}/>:<>{menu==='products'?<ProductDetail product={withStore(detail)} detail={platformDetail} canWrite={!!(account.write_enabled&&account.permissions.products?.includes('write')&&status==='onsale')}/>:menu==='orders'?<><OrderDetail row={withPrint(withStore(detail))}/>{canSync&&<div className="context-sync-strip"><SyncBadge state={orderState(detail)}/>{orderButton(detail)}</div>}</>:<Detail row={detail}/>}{menu==='products'&&<ProductTitleActions key={'title-'+String(detail.itemId)+String(detail.shopId)} account={account} product={detail} platform={String(detail.platform||platform)} status={status} refresh={refreshProduct}/>}{menu==='products'&&<CategoryEditor key={'category-'+String(detail.itemId)+String(detail.shopId)} account={account} product={detail} platform={String(detail.platform||platform)} status={status} refresh={refreshProduct}/>}{menu==='products'&&<ProductAttributeActions key={'attributes-'+String(detail.itemId)+String(detail.shopId)} account={account} product={detail} detail={platformDetail} platform={String(detail.platform||platform)} status={status} refresh={refreshProduct}/>}{menu==='products'&&<ProductActions key={String(detail.itemId)+String(detail.shopId)} account={account} product={detail} platform={String(detail.platform||platform)} status={status} refresh={refreshProduct}/>}{menu==='orders'&&!labelClosed(detail)&&(!unavailable(detail)||canRequestLabel(detail))&&<ShippingActions key={String(detail.platformOrderSn)+String(detail.shopId)} account={account} order={withPrint(detail)} autoOpen={autoShipping} refresh={refreshList} onPrinted={onPrinted}/>}</>}</Sheet>}{menu==='stores'&&<Panel title="Daftar Toko" action={refreshButton}><label className="store-visibility-toggle"><input type="checkbox" checked={showHidden} onChange={e=>setShowHidden(e.target.checked)}/> Tampilkan Toko Tersembunyi</label>{busy?<Skeleton/>:data?<>{data.scope_filtered===true&&<p className="notice">Hanya toko yang diizinkan.</p>}<Records rows={rows('stores').map(withStore)} keys={['shopDisplay','shopId','platform','site','status','operational_status']} variant="stores" action={r=><>{r.hidden===true&&<span className="muted">{r.hidden_reason==='manual'?'Disembunyikan Manual':'Disembunyikan Otomatis'}</span>}{data.can_manage_visibility===true&&<button type="button" className="quiet" disabled={visibilityBusy} onClick={()=>void changeVisibility(r)}>{r.hidden===true?'Tampilkan':'Sembunyikan'}</button>}</>} empty={data.complete===true&&data.total===0?"Belum ada toko pada marketplace ini.":"Tidak ada data pada hasil ini."}/></>:<p className="muted">Daftar toko belum tersedia.</p>}</Panel>}{data&&<>{menu!=='stores'&&data.scope_filtered===true&&<p className="notice">Hanya toko yang diizinkan. Total akun tidak ditampilkan; hasil per halaman dapat kosong.</p>}{menu==='home'&&<><div className="metrics"><div className="metric"><small>Sesi EasyBoss</small><strong className="session-value">{display((data.account as Row)?.session_status)}</strong></div><div className="metric"><small>Toko</small><strong>{display(data.store_count)}</strong></div><div className="metric"><small>Pesanan</small><strong>{display(data.order_count)}</strong></div></div><Panel title="Pesanan Terbaru"><Records rows={rows('recent_orders').map(withStore)} keys={orderKeys}/></Panel></>}{menu==='orders'&&<><Panel title="Daftar Pesanan" action={syncAllowed?<button type="button" className="quiet context-sync-button" disabled={sync.busy||(allState.pending&&!allState.baseline)} onClick={()=>sync.request([allTarget])}>Sinkronkan Semua</button>:undefined}>{canSync&&<div className="context-sync-strip"><SyncBadge state={allState} compact/></div>}{superAdmin&&data.source==='order_number_live'&&<p role="status" className="muted">Hasil Pencarian Langsung EasyBoss · Semua Waktu</p>}{superAdmin&&data.source==='snapshot'&&Array.isArray(data.missing_platforms)&&data.missing_platforms.length>0&&<p role="status" className="muted">Total Belum Tersedia Untuk Semua Marketplace.</p>}{!account.write_enabled&&<p className="notice">Mode tulis belum diaktifkan Super Admin.</p>}<div className="bulk-resi"><div className="bulk-actions"><label className="bulk-select"><input type="checkbox" disabled={!preferredKeys.length} checked={preferredSelected} onChange={e=>setSelected(e.target.checked?preferredKeys:[])}/><span>{unprintedRows.length?'Pilih Belum Dicetak':'Pilih Semua'} ({preferredRows.length})</span></label>{mixedPrintStatus&&<button type="button" className="bulk-all" onClick={()=>setSelected(eligibleRows.slice(0,20).map(rowKey))}>Pilih Semua ({eligibleRows.length})</button>}</div>{syncAllowed&&<button type="button" className="quiet context-sync-button" disabled={sync.busy||!selectedTargets.length||selectedTargets.some(t=>{const state=jobStatus(sync.jobs,t);return state.pending&&!state.baseline})} onClick={()=>sync.request(selectedTargets)}>Sinkronkan Terpilih ({selectedSyncRows.length})</button>}<button className="primary" disabled={!selectedRows.length||selectedRows.length>20} onClick={()=>setLabels(selectedRows.map(r=>labelTarget(account.id,r)))}>Cetak PDF ({selectedRows.length})</button></div><Records rows={filtered} keys={orderKeys} variant="orders" empty={data.source==='snapshot'&&data.total===null?(data.refresh_pending===true?'Snapshot sedang disiapkan.':'Snapshot belum tersedia. Gunakan Muat Ulang atau hubungi Super Admin.') :data.complete===true&&data.total===0?(printStatus!=='all'?'Tidak ada pesanan sesuai Status Cetak.':tab==='waitProcess'?'Tidak ada pesanan yang perlu diproses.':tab==='waitShip'?'Tidak ada pesanan menunggu kirim.':'Tidak ada pesanan pada status ini.'):'Tidak ada pesanan pada halaman ini.'} selection={r=>canRequestLabel(r)||syncAllowed&&syncRow(r)?<label className="select-order"><input type="checkbox" aria-label={(canRequestLabel(r)?'Pilih resi ':'Pilih Pesanan ')+r.platformOrderSn} checked={selected.includes(rowKey(r))} disabled={selectionLimit(r,selected)&&!selected.includes(rowKey(r))} onChange={()=>toggle(r)}/><span className="select-order-text">{syncAllowed?'Pilih Pesanan':'Pilih resi'}</span></label>:null} shipping={r=>labelClosed(r)?null:<>{!unavailable(r)&&<ReadyShipButton account={account} order={r} refresh={refreshList}/>} {canRequestLabel(r)?<button className="primary" onClick={()=>setLabels([labelTarget(account.id,r)])}>Cetak Resi</button>:unavailable(r)?<span className="muted">Toko tidak tersedia</span>:<button className="primary" onClick={()=>void open(String(r.platformOrderSn),true,String(r.shopId))}>{r.order_status==='to_process'&&account.write_enabled&&account.permissions.orders?.includes('write')?'Atur Pengiriman':['shipping','completed','to_ship'].includes(String(r.order_status))?'Cek & Cetak Resi':'Pengiriman / Resi'}</button>}</>} action={r=><>{canSync&&<SyncBadge state={orderState(r)} compact/>} {orderButton(r)}{canTrackOrder(r)&&<button className="quiet" onClick={()=>setTrackingOrder({accountId:account.id,order:r})} aria-label="Lacak Pengiriman" title="Lacak Pengiriman">Lacak</button>}<button className="quiet" onClick={()=>open(String(r.platformOrderSn),false,String(r.shopId))}>Rincian</button></>}/></Panel></>}{menu==='products'&&<Panel title="Katalog" action={syncAllowed?<button type="button" className="quiet catalog-sync-button" disabled={!productTarget||sync.busy||(productState.pending&&!productState.baseline)} onClick={()=>productTarget&&sync.request([productTarget])}>{productState.pending?'Menyinkronkan…':'Sinkronkan'}</button>:undefined}><div className="catalog-update">{canSync&&productTarget?<SyncBadge state={productState} compact/>:canSync?<small className="muted">Pilih Toko Untuk Sinkronisasi Produk</small>:<SyncBadge compact state={{synced:!!data.synced_at&&!!data.marketplace_synced_at&&!data.stale&&!data.marketplace_error&&!catalogPending,synced_at:typeof data.marketplace_synced_at==='string'?data.marketplace_synced_at:null,pending:catalogPending,reason:data.marketplace_error?'Sinkronisasi Marketplace Belum Terverifikasi':data.stale===true?'Data Belum Terbaru':null}}/>}{superAdmin&&<>{Array.isArray(data.marketplace_failed_stores)&&data.marketplace_failed_stores.length>0&&<small role="status" className="muted">Toko Belum Terverifikasi: {(data.marketplace_failed_stores as string[]).join(', ')}</small>}</>}{canSync&&data.stale===true&&<small className="muted">Data Belum Terbaru</small>}{data.scoped_total===true&&<small className="muted">Total Sesuai Toko yang Diizinkan</small>}</div>{status==='offline'&&<p className="notice">Pengeditan Tersedia untuk Produk Aktif.</p>}<Records rows={products} keys={productKeys} variant="products" action={r=><><button className="quiet" disabled={r.itemId==null||r.shopId==null||unavailable(r)} onClick={()=>void openProduct(r)}>{unavailable(r)?'Toko tidak tersedia':'Rincian'}</button>
 {account.write_enabled&&account.permissions.products?.includes('write')&&status==='onsale'&&<><button className="quiet" disabled={r.itemId==null||r.shopId==null||unavailable(r)} onClick={()=>void openProduct(r,'price')}>Atur Harga/Stok</button><button className="primary" disabled={r.itemId==null||r.shopId==null||unavailable(r)} onClick={()=>void openProduct(r,'photos')}>Ubah</button></>}</>}/></Panel>}{(menu==='orders'||menu==='products')&&<div className="pagination"><button className="quiet" disabled={page===1} onClick={()=>setPage(p=>p-1)}>Sebelumnya</button><span title={menu==="products"?undefined:data.source==="snapshot"?"Diperbarui di Seller · "+formatWib(data.synced_at):"Data EasyBoss live"}>Halaman {page}{data.per_marketplace_page===true?' per marketplace':''} · Total {display(data.total)}</span><button className="quiet" disabled={page>=1000||data.complete===true||(!data.scope_filtered&&data.next_page==null)} onClick={()=>setPage(p=>p+1)}>Berikutnya</button></div>}{menu==='collect_box'&&<><Panel title="Kapasitas Koleksi"><Metrics row={{...(data.quota as Row),...(data.month as Row)}} keys={['currentCnt','maxLimit','totalNum','usedNum']}/></Panel><Panel title="Sumber Koleksi"><Records rows={((data.sources as Row).sources as unknown[]).map(v=>typeof v==='object'&&v!==null?v as Row:{source:v})} keys={['source','sourceName','platform','site','name']}/><p className="muted">Daftar item koleksi belum tersedia melalui binding terverifikasi.</p></Panel></>}{menu==='reports'&&<Panel title="Ringkasan Penjualan">{emptyReportMarkets.length>0&&<p role="status" className="muted">Belum ada toko pada {reportEmptyLabels}.{!platform&&!noReportStores?" Ringkasan tetap mencakup marketplace lainnya.":""}</p>}<Metrics row={data} keys={['orderCount','exchangedOrderAmount','exchangedEscrowAmount','exchangedOrderAlreadySettledAmountTotal','exchangedOrderUnSettledAmountTotal','exchangedCostAmount','exchangedRefundAmount']}/><p className="muted report-source-note">Jumlah dan Nilai Pesanan Tidak Termasuk Pesanan Batal. Estimasi Dana Cair, Pencairan, Biaya, dan Pengembalian Berdasarkan Laporan EasyBoss untuk Toko Aktif yang Tidak Disembunyikan.</p>{data.source==='snapshot_and_easyboss'&&!noReportStores&&<p role="status" className="muted report-source-note">{data.synced_at?'Diperbarui di Seller · '+formatWib(data.synced_at):'Snapshot Pesanan Belum Tersedia'}{data.refresh_pending===true?' · Pembaruan di Latar Belakang':data.stale===true?' · Data Belum Terbaru':''}{Array.isArray(data.missing_platforms)&&data.missing_platforms.length>0?' · Jumlah dan nilai belum dapat diverifikasi.':''}</p>}</Panel>}</>}</>
}

