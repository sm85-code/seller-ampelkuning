import {useState,type ReactNode,type CSSProperties} from 'react'
import type {Row} from '../api'
import {display,formatField,formatRupiah,formatWib,sourceDate} from '../format'
import {ProductPhoto} from './ProductPhoto'
import {DataFields,DataSection,rowArray,rowObject,shopName} from './CommerceDetails'
import {notify} from './Feedback'
import {courierText} from './trackingText'
import {labelClosed,printedAt} from './LabelPdf'

export function OrderSummary({rows,counts,activeTab,onSelect,tabs,totalAmount,missingAmountCount,totalCount,badgeScope}:{rows:Row[];counts?:Record<string,number|null>;activeTab?:string;onSelect?:(tab:string)=>void;tabs?:Record<string,string>;totalAmount?:unknown;missingAmountCount?:unknown;totalCount?:unknown;badgeScope?:string}){
 const count=(status:string)=>counts?counts[status]??'—':rows.filter(r=>r.order_status===status).length
 const shortcuts=[{label:'Perlu Diproses',n:count('to_process'),tone:'warn',tab:'waitProcess'},{label:'Menunggu Kirim',n:count('to_ship'),tone:'info',tab:'waitShip'},{label:'Sedang Dikirim',n:count('shipping'),tone:'success',tab:'waitReceiverConfirm'},{label:'Menunggu Konfirmasi Platform',n:count('submit_platform'),tone:'info',tab:'submitPlatform'}]
 const statuses=tabs?['all','waitProcess','waitShip','waitReceiverConfirm',...Object.keys(tabs).filter(k=>!['all','waitProcess','waitShip','waitReceiverConfirm'].includes(k))]:[]
 return <section className={'order-summary '+(tabs?'compact-order-summary':'')} aria-label="Ringkasan Pesanan"><div className="summary-heading"><strong>Ringkasan Pesanan</strong><small>{typeof totalCount==="number"?"Semua halaman · "+totalCount.toLocaleString("id-ID")+" pesanan":counts?"Semua halaman · sesuai filter":"Memuat total pesanan"}</small></div>{badgeScope&&<p className="muted order-badge-scope">Antrean Aktif · {badgeScope}</p>}{tabs?<div className="primary-choice-strip order-status-strip" role="group" aria-label="Status pesanan">{statuses.map(id=>{const shortcut=shortcuts.find(x=>x.tab===id);return <button key={id} type="button" className={'chip '+(shortcut?.tone??'')} aria-pressed={activeTab===id} aria-label={'Filter pesanan: '+tabs[id]+(shortcut?' ('+shortcut.n+')':'')} title={tabs[id]} onClick={()=>onSelect?.(id)}>{shortcut?.label??tabs[id]}{shortcut&&<strong>{shortcut.n}</strong>}</button>})}</div>:<div className="order-stats">{shortcuts.map(({label,n,tone,tab})=>onSelect?<button type="button" key={tab} className={'order-stat order-stat-action '+tone} aria-label={'Filter pesanan: '+label} aria-pressed={activeTab===tab} onClick={()=>onSelect(tab)}><small>{label}</small><strong>{n}</strong></button>:<div key={tab} className={'order-stat '+tone}><small>{label}</small><strong>{n}</strong></div>)}</div>}<div className="summary-total"><span>Total Nilai Pesanan{typeof missingAmountCount==="number"&&missingAmountCount>0?<small> · {missingAmountCount} nilai belum tersedia</small>:null}</span><strong>{formatRupiah(totalAmount)}</strong></div></section>
}

function deadline(value:unknown){
 const remaining=sourceDate(value).getTime()-Date.now()
 return !Number.isFinite(remaining)?'':remaining<0?'Lewat batas kirim':remaining<=86400000?'Batas kirim < 24 jam':''
}
export function phase(row:Row){return String(row.order_phase??row.order_status??'unknown')}
export function orderStatus(row:Row){return display(phase(row))}
function CopyNumber({value,label,empty="—"}:{value:unknown;label:string;empty?:string}){
 const [copied,setCopied]=useState(false)
 const sn=String(value??'')
 async function copy(){try{await navigator.clipboard.writeText(sn);setCopied(true);notify(label+' disalin.')}catch{notify('Tidak dapat menyalin '+label.toLowerCase()+'.',true)}}
 return <div className="copy-number" style={{'--identifier-chars':Math.max(1,sn.length)} as CSSProperties}><strong title={sn||undefined}>{sn||empty}</strong>{sn&&<button type="button" className="icon-button" aria-label={'Salin '+label.toLowerCase()+' '+sn} onClick={()=>void copy()}>{copied?'✓':<svg aria-hidden="true" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.7"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/></svg>}</button>}</div>
}
export function Marketplace({platform}:{platform:unknown}){
 const p=String(platform??'unknown').toLowerCase()
 const brand=['shopee','tiktok','lazada'].includes(p)?p:null
 return <span className={'platform-pill platform-'+p}>{brand&&<img className="marketplace-logo" src={'/marketplaces/'+brand+'.svg'} alt="" width="16" height="16"/>}<span className="marketplace-name">{display(p)}</span></span>
}
function Items({row,detail=false}:{row:Row;detail?:boolean}){
 const items=rowArray(row.items)
 return <section className="order-items">{items.length?items.map((item,i)=><div className="order-item" key={String(item.opOrderItemId??i)}><ProductPhoto key={String(item.picUrl)} src={item.picUrl} title={String(item.title??'Produk')}/><div><strong>{display(item.title)}</strong>{String(item.skuSubName??'').trim()&&<small>Varian: {display(item.skuSubName)}</small>}<span>Jumlah: {display(item.quantity??item.itemQuantity)}</span>{detail&&<DataFields row={{...item,...(row.platform==='shopee'&&item.weight!=null&&String(item.weight).trim()!==''&&Number.isFinite(Number(item.weight))?{weight:formatField('weight',item.weight)+' kg'}:{})}} keys={['platformOuterSkuId','platformSkuId','originalPrice','discountedPrice','weight','warehouseName','trackingCode']} currency={row.currency}/>}</div></div>):<p className="muted">Rincian produk tidak tersedia{row.itemQuantity!=null?' · Jumlah '+display(row.itemQuantity):''}</p>}</section>
}
export function OrderCard({row,action,shipping,selection,detail=false}:{row:Row;action?:ReactNode;shipping?:ReactNode;selection?:ReactNode;detail?:boolean}){
 const state=phase(row),tracking=row.logisticsNo||row.trackingNo
 const closed=labelClosed(row)
 const printed=printedAt(row)
 const urgency=['to_process','to_ship','packed','ready_to_ship','awaiting_collection','to_process_easyboss'].includes(state)?deadline(row.gmtLastDelivery):''
 return <article className={'order-card '+(detail?'order-card-detail':'')}>
 {detail?<header className={'order-identities '+(selection?'has-selection':'')}>
 <div className="order-number-row">{selection&&<div className="order-selection">{selection}</div>}<div className="order-number"><CopyNumber value={row.platformOrderSn} label="Nomor pesanan"/></div></div>
 <div className={'order-tracking'+(detail?' labeled-tracking':'')}>{detail&&<small className="identity-label">No. Resi</small>}<CopyNumber value={tracking} label="Nomor resi"/></div>
 <div className="order-meta-row"><div className="order-marketplace"><Marketplace platform={row.platform}/></div><span aria-hidden="true">·</span><small className="order-buyer">{display(row.buyerDisplay)}</small></div>
 <small className="order-courier" title={courierText(row.logisticsCompany??row.shippingMethod)}>{courierText(row.logisticsCompany??row.shippingMethod)}</small>
 </header>:<header className="order-list-header">
  <div className="order-header-meta">
   <div className="order-header-buyer">{selection&&<div className="order-selection">{selection}</div>}<Marketplace platform={row.platform}/><span aria-hidden="true">·</span><small className="order-buyer">{display(row.buyerDisplay)}</small></div>
   <small className="order-courier" title={courierText(row.logisticsCompany??row.shippingMethod)}>{courierText(row.logisticsCompany??row.shippingMethod)}</small>
  </div>
  <div className="order-header-id"><small className="identity-label">No. Pesanan</small><CopyNumber value={row.platformOrderSn} label="Nomor pesanan" empty="-"/></div>
  <div className="order-header-id"><small className="identity-label">No. Resi</small><CopyNumber value={tracking} label="Nomor resi" empty="-"/></div>
 </header>}
 <Items row={row} detail={detail}/>
 <div className="order-status-line"><span className={'status-badge status-'+state}>{orderStatus(row)}</span>{printed?<span className="status-badge label-print-status label-printed" title="Waktu terbaru pengambilan PDF resmi dari Seller atau cetak yang tercatat di EasyBoss">Resi Dicetak · {formatWib(printed)}</span>:!closed?<span className="status-badge label-print-status label-unprinted">Resi Belum Tercatat Dicetak</span>:null}
 {state==='packed'&&<small>Belum dikonfirmasi siap dikirim di Lazada.</small>}</div>
 <dl className="order-dates order-facts"><div><dt>Tanggal Pesan</dt><dd>{formatWib(row.gmtOrderStart)}</dd></div><div className={urgency?'deadline':''}><dt>Batas Kirim</dt><dd>{formatWib(row.gmtLastDelivery)}{urgency&&<small>{urgency}</small>}</dd></div><div><dt>Metode Bayar</dt><dd>{String(row.isCod)==='1'?'COD':display(row.paymentMethod)}</dd></div><div><dt>Kota Tujuan</dt><dd>{display(row.city)}</dd></div></dl>
 <div className="order-money"><div><small>Toko</small><strong>{shopName(row)}</strong>{shopName(row)==='Nama toko belum tersedia'&&row.shopId!=null&&<small>ID toko: {display(row.shopId)}</small>}</div><div><small>Nilai Pesanan</small><strong>{formatField('orderAmount',row.orderAmount,row.currency)}</strong>{row.platform==='shopee'&&row.shopeeNetIncome!=null&&(!closed||Number(row.shopeeNetIncome)!==0)&&<div className="net-income"><small>Pendapatan Bersih{row.shopeeIncomeSettled===true?'':' (belum final)'}</small><strong>{formatRupiah(row.shopeeNetIncome)}</strong></div>}</div></div>
 {(detail||String(row.buyerMessage??"").trim())&&<div className="order-note"><small>Catatan Pembeli</small><p>{display(row.buyerMessage||null)}</p></div>}
 {(action||(!closed&&shipping))&&<footer className="order-footer">{!closed&&shipping}{action}</footer>}
 </article>
}
export function OrderDetail({row}:{row:Row}){
 const amount=rowObject(row.amountDetail),income=rowObject(row.incomeDetail)
 // Keep the source amounts unchanged. Display the product value once and
 // prefer the settlement's actual freight (including an explicit zero).
 const present=(...values:unknown[])=>values.find(v=>v!=null&&String(v).trim()!=='')
 const payment={...row,productAmount:present(row.productAmount,amount.productAmount,income.productAmount),actualShippingCost:present(income.actualShippingCost,row.actualShippingCost,amount.actualShippingCost)}
 const unique=(key:string)=>!['productAmount','actualShippingCost'].includes(key)
 const extra=Object.fromEntries(Object.entries(amount).filter(([key,value])=>unique(key)&&(row[key]===undefined||row[key]===null||String(row[key])!==String(value))))
 const settlement=Object.fromEntries(Object.entries(income).filter(([key])=>unique(key)))
 return <div className="order-detail"><OrderCard row={row} detail/>
 <DataSection title="Pembayaran dan Nilai Transaksi" open><DataFields row={payment} keys={['productAmount','discountAmount','payAmount','estimatedShippingFee','actualShippingCost','commissionFee','escrowAmount','refundAmount','currency','gmtPay','gmtSettlement']} currency={row.currency}/>{Object.keys(extra).length>0&&<DataFields row={extra} currency={row.currency}/>}</DataSection>
 <DataSection title="Rincian Pendapatan dari EasyBoss"><p className="muted">Rincian pencairan marketplace. Ongkos kirim aktual ditampilkan pada bagian pembayaran & nilai transaksi.</p><DataFields row={settlement} currency={row.currency}/></DataSection>
 <DataSection title="Pengiriman dan Logistik" open><DataFields row={row} keys={['logisticsNo','logisticsCompany','logisticsMethod','deliveryOption','gmtReadyToShip','gmtDelivery','gmtFinish','label_printed_at','gmtPrintWaybill','seller_printed_at','sellerNote','cancelBy','cancelReason','gmtRefund']}/></DataSection>
 <DataSection title="Referensi dan Status Sumber"><p className="muted">Informasi sumber untuk pencocokan dengan EasyBoss atau marketplace. Status operasional Seller mengikuti kondisi pengiriman terkini.</p><DataFields row={row} keys={['platformPackageId','appPackageNo','platformPackageNo','platformOrderStatus','platformPackageStatus','logisticsChannel']}/></DataSection>
 {row.recipient!=null&&<DataSection title="Informasi Penerima"><DataFields row={rowObject(row.recipient)}/></DataSection>}
 </div>
}
export function Chips({label,options,value,onChange}:{label:string;options:Record<string,string>;value:string;onChange:(v:string)=>void}){
 return <div className="chip-group"><span>{label}</span><div className="chip-scroll" role="group" aria-label={label}>{Object.entries(options).map(([id,name])=><button type="button" className={'chip '+(id===value?'chip-active':'')} aria-pressed={id===value} key={id} onClick={()=>onChange(id)}>{name}</button>)}</div></div>
}
