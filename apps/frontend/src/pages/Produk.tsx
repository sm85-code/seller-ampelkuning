import {useEffect,useState,useRef,type FormEvent} from 'react'
import {api,err,query,MENUS,type Menu,type Account,type Row,type User} from '../api'
import {Alert,Panel,Field,fields} from '../App'
import {Records,Detail,Metrics,display,Skeleton} from '../ui/Records'
import {columns} from '../i18n'
import {formatChange} from '../format'
import {useOnline,notify,ConfirmDialog} from '../ui/Feedback'
import {Sheet} from '../ui/Sheet'
import {ProductPhoto} from '../ui/ProductPhoto'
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
 {platform==="shopee"&&<p className="muted">Harga yang diedit adalah harga normal, bukan harga promosi. Seller menggunakan detail SKU terbaru dan memeriksa ulang API batch sebelum perubahan.</p>}<label>Harga baru (Rp)<input inputMode="numeric" value={price===""?"":price.replace(/\B(?=(\d{3})+(?!\d))/g,".")} disabled={busy} onChange={e=>{const v=e.target.value.replace(/\./g,"");if(/^\d*$/.test(v)){setPrice(v);reset()}}}/></label>
 <label>Stok baru<input inputMode="numeric" value={stock} disabled={busy} onChange={e=>{setStock(e.target.value);reset()}}/></label>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void run(false)}>Pratinjau harga / stok</button>
 {preview&&<Sheet title="Sebelum / sesudah" busy={busy} onClose={()=>setPreview(null)}><div className="price-preview">{Array.isArray(preview.changes)&&(preview.changes as Row[]).map((c,i)=><div key={i}><strong>{display(c.kind)}</strong><p>Sebelum: {formatChange(c.kind,c.before)}</p><p>Sesudah: {formatChange(c.kind,c.after)}</p></div>)}<button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void run(true)}>Konfirmasi perubahan nyata</button></div></Sheet>}</>}
 </div>
}

export function ProductTitleActions({account,product,platform,status,refresh}:{account:Account;product:Row;platform:string;status:string;refresh:()=>void}){
 const initial=String(product.itemTitle??product.title??'')
 const [name,setName]=useState(initial),[preview,setPreview]=useState<Row|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const pending=useRef(false),online=useOnline()
 if(!account.write_enabled||!account.permissions.products?.includes('write')||status!=='onsale')return null
 const valid=name.trim()===name&&name.length>0&&name.length<=255&&name!==initial
 const target={account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:initial,new_title:name}
 async function submit(real:boolean){
  if(pending.current||!online||!valid)return
  if(real&&(typeof preview?.intent_token!=='string'||!window.confirm('Simpan perubahan nama produk nyata di marketplace?')))return
  pending.current=true;setBusy(true);setError('')
  try{
   const result=await api<Row>('/dashboard/product-actions/title','POST',{...target,dry_run:!real,confirm:real,...(real?{intent_token:preview?.intent_token}:{})})
   if(!real)setPreview(result)
   else{setPreview(null);notify(result.applied===true?'Nama produk terverifikasi.':'Nama produk belum terverifikasi. Jangan ulangi sebelum memeriksa.',result.applied!==true);if(result.applied===true)refresh()}
  }catch(e){setError(err(e));setPreview(null)}finally{pending.current=false;setBusy(false)}
 }
 return <details className="data-section product-title-edit"><summary>Edit nama produk</summary><div className="data-section-body">
 <label>Nama baru<textarea value={name} onChange={e=>{setName(e.target.value);setPreview(null)}} maxLength={255} disabled={busy}/></label>
 <Alert message={error}/>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void submit(false)}>Pratinjau nama produk</button>
 {preview&&<Sheet title="Konfirmasi nama produk" busy={busy} onClose={()=>setPreview(null)}><p>Sebelum: {display((Array.isArray(preview.changes)?(preview.changes as Row[])[0]?.before:undefined)??initial)}</p><p>Sesudah: {display((Array.isArray(preview.changes)?(preview.changes as Row[])[0]?.after:undefined)??name)}</p><button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void submit(true)}>Konfirmasi nama baru</button></Sheet>}
 </div></details>
}

const attributeLabels:Record<string,string>={notes:'Deskripsi',weight:'Berat paket (kg)',dims:'Dimensi paket (cm)',parent_sku:'SKU induk',cod:'COD',preorder:'Preorder',variant_sku:'Kode SKU varian',gallery:'Urutan foto galeri',brand:'Merek'}
function attributeText(v:unknown):string{
 if(typeof v==='boolean')return v?'Aktif':'Nonaktif'
 if(Array.isArray(v))return v.map(attributeText).join(' × ')
 if(v&&typeof v==='object')return Object.entries(v).map(([k,n])=>k+': '+attributeText(n)).join('\n')
 return display(v)
}
export function ProductAttributeActions({account,product,detail,platform,status,refresh}:{account:Account;product:Row;detail:Row;platform:string;status:string;refresh:()=>void}){
 const [kind,setKind]=useState('notes'),[text,setText]=useState(''),[mode,setMode]=useState('append'),[weight,setWeight]=useState(''),[dims,setDims]=useState(['','','']),[enabled,setEnabled]=useState(false),[days,setDays]=useState(''),[all,setAll]=useState(false)
 const [skuId,setSkuId]=useState(''),[brandId,setBrandId]=useState(''),[imageOrder,setImageOrder]=useState<number[]>([])
 const [preview,setPreview]=useState<Row|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const pending=useRef(false),online=useOnline()
 if(!account.write_enabled||!account.permissions.products?.includes('write')||status!=='onsale')return null
 const skus=Array.isArray(product.skus)?product.skus as Row[]:[]
 const brands=Array.isArray(detail.brandOptions)?detail.brandOptions as Row[]:[]
 const images=(platform==='shopee'?detail.imageUrls:detail.imgUrls)
 const gallery=Array.isArray(images)?images.filter((s):s is string=>typeof s==='string'&&s.startsWith('https://')):[]
 const options=['notes','weight','dims',...(platform==='shopee'?['parent_sku','preorder','variant_sku','gallery']:platform==='tiktok'?['cod','variant_sku','gallery','brand']:['preorder'])]
 const allNeeded=platform==='lazada'&&['weight','dims'].includes(kind)
 const validNumber=(v:string,places:number)=>new RegExp('^\\d{1,5}(?:\\.\\d{1,'+places+'})?$').test(v)&&Number(v)>0&&Number(v)<=10000
 const valid=(kind==='notes'?!!text.trim()&&text.length<=16000:kind==='parent_sku'?text.trim()===text&&text.length<=100:kind==='variant_sku'?!!skuId&&text.trim()===text&&text.length<=100:kind==='gallery'?imageOrder.length>1&&imageOrder.some((x,i)=>x!==i+1):kind==='brand'?!!brandId&&brands.some(b=>String(b.brandId)===brandId):kind==='weight'?validNumber(weight,platform==='shopee'?3:2):kind==='dims'?dims.every(v=>validNumber(v,2)):kind==='preorder'&&enabled?/^[0-9]+$/.test(days)&&Number(days)>=1&&Number(days)<=30:true)&&(!allNeeded||all)
 const reset=()=>{setPreview(null);setError('')}
 const target={account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:String(product.itemTitle??product.title??''),attribute:kind,...(kind==='notes'?{text,description_mode:mode}:kind==='parent_sku'?{text}:kind==='variant_sku'?{text,platform_sku_id:skuId}:kind==='gallery'?{image_order:imageOrder}:kind==='brand'?{brand_id:brandId}:kind==='weight'?{weight_kg:weight}:kind==='dims'?{dimensions_cm:dims}:kind==='cod'?{enabled}:{enabled,...(enabled?{days:Number(days)}:{})}),...(allNeeded?{all_variants:all}:{})}
 async function submit(real:boolean){
  if(pending.current||!online||!valid)return
  if(real&&(typeof preview?.intent_token!=='string'||!window.confirm('Simpan perubahan atribut nyata di marketplace?')))return
  pending.current=true;setBusy(true);setError('')
  try{
   const result=await api<Row>('/dashboard/product-actions/attribute','POST',{...target,dry_run:!real,confirm:real,...(real?{intent_token:preview?.intent_token}:{})})
   if(!real)setPreview(result)
   else{setPreview(null);notify(result.applied===true?'Atribut produk terverifikasi.':'Belum ada perubahan terverifikasi. Periksa hasil sebelum mengulang.',result.applied!==true);if(result.applied===true)refresh()}
  }catch(e){setError(err(e));setPreview(null)}finally{pending.current=false;setBusy(false)}
 }
 const changeKind=(v:string)=>{setKind(v);setText(v==='parent_sku'?String(detail.itemSku??''):'');setWeight('');setDims(['','','']);setEnabled(false);setDays('');setAll(false);setSkuId('');setBrandId('');setImageOrder(gallery.map((_,i)=>i+1));reset()}
 const changes=Array.isArray(preview?.changes)?preview.changes as Row[]:[]
 return <details className="data-section product-attribute-edit"><summary>Edit atribut produk</summary><div className="data-section-body">
 <label>Atribut<select value={kind} disabled={busy} onChange={e=>changeKind(e.target.value)}>{options.map(k=><option key={k} value={k}>{attributeLabels[k]}</option>)}</select></label>
 {kind==='notes'&&<><label>Mode deskripsi<select value={mode} disabled={busy} onChange={e=>{setMode(e.target.value);reset()}}><option value="append">Tambahkan teks (pertahankan deskripsi lama)</option><option value="replace">Ganti deskripsi dengan teks baru</option></select></label><p className="muted">{mode==='replace'?'Teks baru menggantikan isi deskripsi termasuk format dan gambar yang tertanam. Foto galeri tidak diubah.':'Teks ditambahkan di akhir; isi lama dipertahankan.'}</p><label>Teks deskripsi<textarea value={text} maxLength={16000} disabled={busy} onChange={e=>{setText(e.target.value);reset()}}/></label></>}
 {kind==='parent_sku'&&<label>SKU induk baru<input value={text} maxLength={100} disabled={busy} onChange={e=>{setText(e.target.value);reset()}}/></label>}
 {kind==='variant_sku'&&<><label>Varian<select value={skuId} disabled={busy} onChange={e=>{setSkuId(e.target.value);setText(String(skus.find(s=>String(s.platformSkuId)===e.target.value)?.outerSkuId??''));reset()}}><option value="">Pilih varian</option>{skus.map(s=><option key={String(s.platformSkuId)} value={String(s.platformSkuId)}>{String(s.skuSubName??s.outerSkuId??s.platformSkuId)}</option>)}</select></label><label>Kode SKU baru<input value={text} maxLength={100} disabled={busy} onChange={e=>{setText(e.target.value);reset()}}/></label></>}
 {kind==='gallery'&&<><p className="muted">Pindahkan foto yang sudah ada. Foto pertama menjadi foto utama. Tidak menghapus atau mengunggah foto.</p><div className="variant-list">{imageOrder.map((id,i)=><div className="variant-row" key={id}><ProductPhoto src={gallery[id-1]} title={'Foto '+id}/><div><strong>{i===0?'Foto utama':'Foto '+(i+1)}</strong><div className="actions"><button className="quiet" aria-label={'Naikkan foto '+(i+1)} disabled={busy||i===0} onClick={()=>{setImageOrder(v=>v.map((x,j)=>j===i?v[i-1]:j===i-1?v[i]:x));reset()}}>↑</button><button className="quiet" aria-label={'Turunkan foto '+(i+1)} disabled={busy||i===imageOrder.length-1} onClick={()=>{setImageOrder(v=>v.map((x,j)=>j===i?v[i+1]:j===i+1?v[i]:x));reset()}}>↓</button></div></div></div>)}</div></>}
 {kind==='brand'&&<label>Merek yang diotorisasi<select value={brandId} disabled={busy} onChange={e=>{setBrandId(e.target.value);reset()}}><option value="">Pilih merek</option>{brands.map(b=><option key={String(b.brandId)} value={String(b.brandId)}>{String(b.brandName)}</option>)}</select></label>}
 {kind==='weight'&&<label>Berat baru (kg)<input inputMode="decimal" value={weight} disabled={busy} onChange={e=>{setWeight(e.target.value.replace(',','.'));reset()}}/></label>}
 {kind==='dims'&&<div className="product-metrics">{['Panjang','Lebar','Tinggi'].map((label,i)=><label key={label}>{label} (cm)<input inputMode="decimal" value={dims[i]} disabled={busy} onChange={e=>{setDims(d=>d.map((v,j)=>j===i?e.target.value.replace(',','.'):v));reset()}}/></label>)}</div>}
 {(kind==='cod'||kind==='preorder')&&<label>Status<select value={String(enabled)} disabled={busy} onChange={e=>{setEnabled(e.target.value==='true');reset()}}><option value="false">Nonaktif</option>{(kind!=='preorder'||platform!=='lazada')&&<option value="true">Aktif</option>}</select></label>}
 {kind==='preorder'&&platform==='lazada'&&<p className="muted">Aktivasi preorder Lazada membutuhkan persetujuan hari per toko. Saat ini hanya penonaktifan yang tersedia.</p>}
 {kind==='preorder'&&enabled&&<label>Hari persiapan<input inputMode="numeric" value={days} disabled={busy} onChange={e=>{setDays(e.target.value);reset()}}/></label>}
 {allNeeded&&<label className="select-order"><input type="checkbox" checked={all} disabled={busy} onChange={e=>{setAll(e.target.checked);reset()}}/> Terapkan ke seluruh varian Lazada; nilai setiap SKU ditampilkan pada pratinjau.</label>}
 <Alert message={error}/>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void submit(false)}>Pratinjau atribut</button>
 {preview&&<Sheet title="Konfirmasi atribut produk" busy={busy} onClose={()=>setPreview(null)}><p>{attributeLabels[kind]}</p>{changes.map((c,i)=><div key={i} className="price-preview"><strong>Sebelum</strong>{kind==='gallery'&&Array.isArray((c.before as Row)?.attribute)?<div className="gallery-preview">{((c.before as Row).attribute as string[]).map((src,i)=><ProductPhoto key={i} src={src} title={'Foto '+(i+1)}/>)}</div>:<pre className="attribute-preview">{attributeText((c.before as Row)?.attribute)}</pre>}<strong>Sesudah</strong>{kind==='gallery'&&Array.isArray((c.after as Row)?.attribute)?<div className="gallery-preview">{((c.after as Row).attribute as string[]).map((src,i)=><ProductPhoto key={i} src={src} title={'Foto '+(i+1)}/>)}</div>:<pre className="attribute-preview">{attributeText((c.after as Row)?.attribute)}</pre>}</div>)}<button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void submit(true)}>Konfirmasi atribut baru</button></Sheet>}
 </div></details>
}
