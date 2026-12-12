import type {ReactNode} from 'react'
import type {Row} from '../api'
import {columnLabel} from '../i18n'
import {display,formatField} from '../format'
export function Detail({row}:{row:Row}){return <dl className="detail">{Object.entries(row).map(([k,v])=><div key={k}><dt>{columnLabel(k)}</dt><dd><FieldValue name={k} value={v}/></dd></div>)}</dl>}
function FieldValue({name,value,currency}:{name:string;value:unknown;currency?:unknown}){
 if(name==='grants'&&Array.isArray(value))return <ul>{value.map((g,i)=><li key={i}>{String(g.account_label||g.easyboss_account_id)} · {g.store_ids===null?'Semua toko':(g.store_ids||[]).join(', ')} · {g.access_level==='baca_tulis'?'Baca & Tulis':'Baca saja'}</li>)}</ul>
 if(['before','after'].includes(name)&&value!==null&&typeof value==='object'&&!Array.isArray(value))return <ul>{Object.entries(value).map(([sku,v])=><li key={sku}>SKU {sku}: {display(v)}</li>)}</ul>
 if(Array.isArray(value))return <ul>{value.map((v,i)=><li key={i}><FieldValue name="" value={v}/></li>)}</ul>
 if(value!==null&&typeof value==='object')return <Detail row={value as Row}/>
 const formatted=formatField(name,value,currency)
 return ['status','state','channel_label','outcome_label','appPackageOperateStatus','active'].includes(name)?<span className={'status-badge status-'+String(value).replace(/[^a-zA-Z0-9_]/g,'')}>{formatted}</span>:<>{formatted}</>
}
export function Records({rows,keys,action,empty='Tidak ada data pada hasil ini.'}:{rows:Row[];keys:string[];action?:(r:Row)=>ReactNode;empty?:string}){
 if(!rows.length)return <p className="empty">{empty}</p>
 const visible=keys.filter(k=>rows.some(r=>k in r))
 return <><div className="desktop-table"><table><thead><tr>{visible.map(k=><th key={k}>{columnLabel(k)}</th>)}{action&&<th>Aksi</th>}</tr></thead><tbody>{rows.map((r,i)=><tr key={i}>{visible.map(k=><td key={k}><FieldValue name={k} value={r[k]} currency={r.currency}/></td>)}{action&&<td>{action(r)}</td>}</tr>)}</tbody></table></div><div className="mobile-cards">{rows.map((r,i)=><article className="record" key={i}>{visible.map(k=><div key={k}><span>{columnLabel(k)}</span><strong><FieldValue name={k} value={r[k]} currency={r.currency}/></strong></div>)}{action&&action(r)}</article>)}</div></>
}
export function Metrics({row,keys}:{row:Row;keys:string[]}){return <div className="metrics">{keys.map(k=><div className="metric" key={k}><small>{columnLabel(k)}</small><strong>{formatField(k,row[k])}</strong></div>)}</div>}
export function Skeleton(){return <div role="status" className="skeleton"><span>Memuat data…</span><i/><i/><i/></div>}
export {display}
