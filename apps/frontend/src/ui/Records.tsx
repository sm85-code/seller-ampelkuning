import type {ReactNode} from 'react'
import {productPriceRange} from '../productPrice'
import {OrderCard,Marketplace} from './OrderCards'
import {ProductListCard} from './CommerceDetails'
import {ProductPhoto} from './ProductPhoto'
import type {Row} from '../api'
import {columnLabel} from '../i18n'
import {display,formatField,formatChange} from '../format'
export function Detail({row}:{row:Row}){return <dl className="detail">{Object.entries(row).map(([k,v])=><div key={k}><dt>{columnLabel(k)}</dt><dd><FieldValue name={k} value={v} currency={row.currency} kind={row.kind}/></dd></div>)}</dl>}
function FieldValue({name,value,currency,kind}:{name:string;value:unknown;currency?:unknown;kind?:unknown}){
 if(name==='grants'&&Array.isArray(value))return <ul>{value.map((g,i)=><li key={i}>{String(g.account_label||g.easyboss_account_id)} · {g.store_ids===null?'Semua Toko':(g.store_ids||[]).join(', ')} · {g.access_level==='baca_tulis'?'Baca & Tulis':'Baca saja'}</li>)}</ul>
 if(name==='platform')return <Marketplace platform={value}/>
 if(name==='picUrl')return <ProductPhoto key={String(value)} src={value} title="Foto produk"/>
 if(['before','after'].includes(name))return <>{formatChange(kind,value)}</>
 if(Array.isArray(value))return <ul>{value.map((v,i)=><li key={i}><FieldValue name="" value={v}/></li>)}</ul>
 if(value!==null&&typeof value==='object')return <Detail row={value as Row}/>
 const formatted=formatField(name,value,currency)
 return ['status','state','channel_label','outcome_label','appPackageOperateStatus','order_status','order_phase','active'].includes(name)?<span className={'status-badge status-'+String(value).replace(/[^a-zA-Z0-9_]/g,'')}>{formatted}</span>:<>{formatted}</>
}
function StoreCard({row,action}:{row:Row;action?:ReactNode}){
 const state=String(row.operational_status??(row.status==='normal'||row.status==='active'?'active':row.status==='inactive'||row.status==='disabled'||row.status==='offline'?'inactive':'unknown'))
 const badge=state==='active'?'Aktif':state==='inactive'?'Nonaktif':'Belum terverifikasi'
 const id=formatField('shopId',row.shopId),region=display(row.site)
 const name=display(row.shopDisplay)
 return <article className="store-list-card" aria-label={name}>
  <div className="store-card-heading"><strong className="store-card-name" title={name}>{name}</strong><span className={'status-badge status-'+(state==='active'?'active':state==='inactive'?'inactive':'unknown')} title={'Status EasyBoss: '+display(row.status)}>{badge}</span></div>
  <div className="store-card-meta"><Marketplace platform={row.platform}/><span className="store-card-id" title={'ID Toko: '+id}>ID {id}</span><span className="store-card-region" title={'Wilayah: '+region}>{region}</span></div>
  {action&&<div className="store-card-actions">{action}</div>}
 </article>
}
export function Records({rows,keys,action,variant,shipping,selection,empty='Tidak ada data pada hasil ini.'}:{rows:Row[];keys:string[];action?:(r:Row)=>ReactNode;variant?:'orders'|'products'|'activity'|'sku'|'stores';shipping?:(r:Row)=>ReactNode;selection?:(r:Row)=>ReactNode;empty?:string}){
 if(!rows.length)return <div className="empty"><span className="empty-icon" aria-hidden="true">◇</span><p>{empty}</p></div>
 const visible=keys.filter(k=>rows.some(r=>k in r))
 return <>{variant!=='orders'&&<div className="desktop-table"><table><thead><tr>{selection&&<th>Pilih</th>}{visible.map(k=><th key={k} data-field={k}>{columnLabel(k)}</th>)}{(action||shipping)&&<th>Aksi</th>}</tr></thead><tbody>{rows.map((r,i)=><tr key={i}>{selection&&<td>{selection(r)}</td>}{visible.map(k=><td key={k} data-field={k}>{variant==='products'&&k==='salePrice'?productPriceRange(r):<FieldValue name={k} value={r[k]} currency={r.currency} kind={r.kind}/>}</td>)}{(action||shipping)&&<td><div className="desktop-row-actions">{shipping?.(r)}{action?.(r)}</div></td>}</tr>)}</tbody></table></div>}<div className={'mobile-cards'+(variant==='orders'?' order-card-grid':variant==='stores'?' store-card-grid':'')}>{rows.map((r,i)=>variant==='orders'?<OrderCard key={JSON.stringify([r.platform,r.shopId,r.platformOrderSn,r.opOrderPackageId??i])} row={r} action={action?.(r)} shipping={shipping?.(r)} selection={selection?.(r)}/>:variant==='stores'?<StoreCard key={String(r.platform)+':'+String(r.shopId??i)} row={r} action={action?.(r)}/>:variant==='products'||variant==='sku'?<ProductListCard key={String(r.platform??"")+":"+String(r.shopId??"")+":"+String(r.itemSkuId??r.itemId??i)} row={r} action={action?.(r)} sku={variant==='sku'}/>:<article className={'record '+(variant==='activity'?'activity-card':'')} key={i}>{visible.map(k=><div key={k}><span>{columnLabel(k)}</span><strong><FieldValue name={k} value={r[k]} currency={r.currency} kind={r.kind}/></strong></div>)}{action&&action(r)}</article>)}</div></>
}
export function Metrics({row,keys}:{row:Row;keys:string[]}){return <div className="metrics">{keys.map(k=><div className="metric" key={k}><small>{columnLabel(k)}</small><strong>{formatField(k,row[k])}</strong></div>)}</div>}
export function Skeleton(){return <div role="status" className="skeleton"><span>Memuat data…</span><i/><i/><i/></div>}
export {display}
