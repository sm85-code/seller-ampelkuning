import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {columns} from '../i18n'
import {formatChange} from '../format'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
import {Sheet} from '../ui/Sheet'
export function ProductActions({account,product,platform,status,refresh}:{account:Account;product:Row;platform:string;status:string;refresh:()=>void}){
 const [price,setPrice]=useState(''),[stock,setStock]=useState(''),[sku,setSku]=useState(''),[preview,setPreview]=useState<Row|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('')
 const pending=useRef(false)
 const skus=Array.isArray(product.skus)?product.skus as Row[]:[]
 const online=useOnline()
 const canWrite=account.write_enabled&&account.permissions.products?.includes('write')&&status==='onsale'
 const target={account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:String(product.itemTitle??product.title??'')}
 const selected=sku||(skus.length===1?String(skus[0].platformSkuId):'')
 const valid=!!selected&&(price!==''||stock!=='')&&(price===''||(/^\d+$/.test(price)&&Number(price)>0&&Number(price)<=1e12))&&(stock===''||(/^\d+$/.test(stock)&&Number(stock)<=1e9))
 const reset=()=>{setPreview(null);setMessage('')}
 async function run(real:boolean){
  if(pending.current||!online||!canWrite||!valid)return
  const token=preview?.intent_token
  if(real&&(typeof token!=='string'||!window.confirm('Ubah harga/stok nyata untuk SKU ini?')))return
  pending.current=true;setBusy(true);setError('');setMessage('')
  try{
   const result=await api<Row>('/dashboard/product-actions/price-stock','POST',{...target,platform_sku_id:selected,...(price!==''?{price:Number(price)}:{}),...(stock!==''?{stock:Number(stock)}:{}),dry_run:!real,confirm:real,...(real?{intent_token:token}:{})})
   if(real){setPreview(null);setMessage(result.applied===true?'Perubahan terverifikasi.':'Perubahan belum seluruhnya terverifikasi. Periksa hasil sebelum mengulang. '+(Array.isArray(result.outcomes)?(result.outcomes as Row[]).map(o=>' SKU '+selected+': '+display(o.kind)+' — '+display(o.status)).join('; '):''));notify(result.applied===true?'Perubahan terverifikasi.':'Hasil belum pasti. Periksa sebelum mengulang.',result.applied!==true);if(result.applied===true)refresh()}
   else setPreview(result)
  }catch(e){setError(err(e));notify(err(e),true);setPreview(null)}finally{pending.current=false;setBusy(false)}
 }
 return <div className="product-actions" id="edit-price-stock"><h3>SKU / varian · Harga & stok</h3><Records variant="sku" rows={skus.map(s=>({...s,currency:product.currency}))} keys={['picUrl','platformSkuId','itemSkuId','skuSubName','outerSkuId','salePrice','originalPrice','stock','packageLength','packageWidth','packageHeight','packageWeight']}/>
 <Alert message={error}/>{message&&<p role="status">{message}</p>}
 {!canWrite?<p className="notice">Aksi tulis produk tidak diizinkan untuk akun atau status ini.</p>:<><label>SKU<select value={selected} disabled={busy} onChange={e=>{setSku(e.target.value);reset()}}><option value="">Pilih SKU</option>{skus.map(s=><option key={String(s.platformSkuId)} value={String(s.platformSkuId)}>{display(s.skuSubName??s.platformSkuId)}</option>)}</select></label>
 <label>Harga baru (Rp)<input inputMode="numeric" value={price===""?"":price.replace(/\B(?=(\d{3})+(?!\d))/g,".")} disabled={busy} onChange={e=>{const v=e.target.value.replace(/\./g,"");if(/^\d*$/.test(v)){setPrice(v);reset()}}}/></label>
 <label>Stok baru<input inputMode="numeric" value={stock} disabled={busy} onChange={e=>{setStock(e.target.value);reset()}}/></label>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void run(false)}>Pratinjau harga / stok</button>
 {preview&&<Sheet title="Sebelum / sesudah" busy={busy} onClose={()=>setPreview(null)}><div className="price-preview">{Array.isArray(preview.changes)&&(preview.changes as Row[]).map((c,i)=><div key={i}><strong>{display(c.kind)}</strong><p>Sebelum: {formatChange(c.kind,c.before)}</p><p>Sesudah: {formatChange(c.kind,c.after)}</p></div>)}<button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void run(true)}>Konfirmasi perubahan nyata</button></div></Sheet>}</>}
 </div>
}
