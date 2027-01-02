import {useEffect,useState,useRef,type FormEvent} from 'react'
import {sectionKinds,type ProductSection} from './ProductEditorTabs'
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
 return <div className="product-actions" id="edit-price-stock"><h3>SKU / Varian · Harga dan Stok</h3><Records variant="sku" rows={skus.map(s=>({...s,currency:product.currency}))} keys={['picUrl','platformSkuId','itemSkuId','skuSubName','outerSkuId','salePrice','originalPrice','stock','packageLength','packageWidth','packageHeight','packageWeight']}/>
 <Alert message={error}/>{message&&<p role="status">{message}</p>}
 {!canWrite?<p className="notice">Aksi tulis produk tidak diizinkan untuk akun atau status ini.</p>:<><label>SKU<select value={selected} disabled={busy} onChange={e=>{setSku(e.target.value);reset()}}><option value="">Pilih SKU</option>{skus.map(s=><option key={String(s.platformSkuId)} value={String(s.platformSkuId)}>{display(s.skuSubName??s.platformSkuId)}</option>)}</select></label>
 {platform==="shopee"&&<p className="muted">Harga yang diedit adalah harga normal, bukan harga promosi. Seller menggunakan detail SKU terbaru dan memeriksa ulang API batch sebelum perubahan.</p>}<label>Harga Baru (Rp)<input inputMode="numeric" value={price===""?"":price.replace(/\B(?=(\d{3})+(?!\d))/g,".")} disabled={busy} onChange={e=>{const v=e.target.value.replace(/\./g,"");if(/^\d*$/.test(v)){setPrice(v);reset()}}}/></label>
 <label>Stok Baru<input inputMode="numeric" value={stock} disabled={busy} onChange={e=>{setStock(e.target.value);reset()}}/></label>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void run(false)}>Pratinjau harga / stok</button>
 {preview&&<Sheet title="Sebelum / Sesudah" busy={busy} onClose={()=>setPreview(null)}><div className="price-preview">{Array.isArray(preview.changes)&&(preview.changes as Row[]).map((c,i)=><div key={i}><strong>{display(c.kind)}</strong><p>Sebelum: {formatChange(c.kind,c.before)}</p><p>Sesudah: {formatChange(c.kind,c.after)}</p></div>)}<button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void run(true)}>Konfirmasi perubahan nyata</button></div></Sheet>}</>}
 </div>
}

export function ProductTitleActions({account,product,platform,status,refresh,expanded=false}:{account:Account;product:Row;platform:string;status:string;refresh:()=>void;expanded?:boolean}){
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
 return <details open={expanded?true:undefined} className="data-section product-title-edit"><summary>Edit Nama Produk</summary><div className="data-section-body">
 <label>Nama Baru<textarea value={name} onChange={e=>{setName(e.target.value);setPreview(null)}} maxLength={255} disabled={busy}/></label>
 <Alert message={error}/>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void submit(false)}>Pratinjau nama produk</button>
 {preview&&<Sheet title="Konfirmasi Nama Produk" busy={busy} onClose={()=>setPreview(null)}><p>Sebelum: {display((Array.isArray(preview.changes)?(preview.changes as Row[])[0]?.before:undefined)??initial)}</p><p>Sesudah: {display((Array.isArray(preview.changes)?(preview.changes as Row[])[0]?.after:undefined)??name)}</p><button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void submit(true)}>Konfirmasi nama baru</button></Sheet>}
 </div></details>
}

const attributeLabels:Record<string,string>={notes:'Deskripsi',weight:'Berat paket (kg)',dims:'Dimensi paket (cm)',parent_sku:'SKU induk',cod:'COD',preorder:'Preorder',sku_code:'Kode SKU varian',gallery:'Foto galeri',brand:'Merek',logistics:'Layanan logistik',sku_image:'Foto varian Shopee',variants:'Nama dan Urutan Variasi'}
function attributeText(v:unknown):string{
 if(typeof v==='boolean')return v?'Aktif':'Nonaktif'
 if(Array.isArray(v))return v.map(attributeText).join(' × ')
 if(v&&typeof v==='object')return Object.entries(v).map(([k,n])=>k+': '+attributeText(n)).join('\n')
 return display(v)
}
type ProductAttributeProps={account:Account;product:Row;detail:Row;platform:string;status:string;refresh:()=>void;section?:ProductSection}
export function ProductAttributeActions(props:ProductAttributeProps){
 const {platform,detail,section}=props
 const available=['notes','weight','dims',...(platform==='shopee'?['parent_sku','preorder','sku_code','gallery','sku_image','logistics',...(detail.salePropType==='multiple'&&Array.isArray(detail.standardiseTierVariation)?['variants']:[])]:platform==='tiktok'?['cod','sku_code','gallery','brand','logistics']:['preorder'])]
 const fields=sectionKinds(section,available)
 if(section&&fields.length>1)return <div className="product-editor-fields">{fields.map(field=><section key={field} className="product-editor-field">
  <h3>{attributeLabels[field]}</h3><ProductAttributeForm {...props} onlyKind={field}/>
 </section>)}</div>
 return <ProductAttributeForm {...props}/>
}
function ProductAttributeForm({account,product,detail,platform,status,refresh,section,onlyKind}:ProductAttributeProps & {onlyKind?:string}){
 const available=['notes','weight','dims',...(platform==='shopee'?['parent_sku','preorder','sku_code','gallery','sku_image','logistics',...(detail.salePropType==='multiple'&&Array.isArray(detail.standardiseTierVariation)?['variants']:[])]:platform==='tiktok'?['cod','sku_code','gallery','brand','logistics']:['preorder'])]
 const options=sectionKinds(section,available).filter(k=>!onlyKind||k===onlyKind)
 const [kind,setKind]=useState(options[0]??'notes'),[text,setText]=useState(()=>section==='description'&&platform==='shopee'&&typeof detail.description==='string'&&detail.descriptionType==='normal'?detail.description:''),[mode,setMode]=useState(()=>section==='description'&&platform==='shopee'&&typeof detail.description==='string'&&detail.descriptionType==='normal'?'replace':'append'),[weight,setWeight]=useState(''),[dims,setDims]=useState(['','','']),[enabled,setEnabled]=useState(false),[days,setDays]=useState(''),[all,setAll]=useState(false)
 const initialImages=platform==='shopee'?detail.imageUrls:detail.imgUrls
 const initialGallery=section==='photos'&&Array.isArray(initialImages)?initialImages.filter((s):s is string=>typeof s==='string'&&s.startsWith('https://')):[]
 const [skuId,setSkuId]=useState(''),[brandId,setBrandId]=useState(''),[imageOrder,setImageOrder]=useState<number[]>(()=>initialGallery.map((_,i)=>i+1))
 const [galleryMode,setGalleryMode]=useState(section==='photos'?'edit':'order'),[imageUrls,setImageUrls]=useState<string[]>(()=>initialGallery),[newImage,setNewImage]=useState('')
 type VariantChoice={source_index:number;name:string}
 type VariantAxis=VariantChoice&{options:VariantChoice[]}
 const [variantAxes,setVariantAxes]=useState<VariantAxis[]>(()=>section==='variants'&&options[0]==='variants'?(Array.isArray(detail.standardiseTierVariation)?detail.standardiseTierVariation as Row[]:[]).map((t,i)=>({source_index:i,name:String(t.variationName??''),options:(Array.isArray(t.variationOptionList)?t.variationOptionList as Row[]:[]).map((o,j)=>({source_index:j,name:String(o.variationOptionName??'')}))})):[])
 const [variantOption,setVariantOption]=useState(''),[variantImage,setVariantImage]=useState('')
 const [shippingOptions,setShippingOptions]=useState<Row[]>([]),[serviceIds,setServiceIds]=useState<string[]>([]),[loadingOptions,setLoadingOptions]=useState(false)
 const [preview,setPreview]=useState<Row|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const pending=useRef(false),online=useOnline()
 useEffect(()=>{if(onlyKind==='logistics'&&account.write_enabled&&account.permissions.products?.includes('write')&&status==='onsale')void loadShipping()},[onlyKind,account.write_enabled,account.permissions.products,status])
 if(!account.write_enabled||!account.permissions.products?.includes('write')||status!=='onsale')return null
 const skus=Array.isArray(product.skus)?product.skus as Row[]:[]
 const brands=Array.isArray(detail.brandOptions)?detail.brandOptions as Row[]:[]
 const images=(platform==='shopee'?detail.imageUrls:detail.imgUrls)
 const gallery=Array.isArray(images)?images.filter((s):s is string=>typeof s==='string'&&s.startsWith('https://')):[]
 const allNeeded=platform==='lazada'&&['weight','dims'].includes(kind)
 const validNumber=(v:string,places:number)=>new RegExp('^\\d{1,5}(?:\\.\\d{1,'+places+'})?$').test(v)&&Number(v)>0&&Number(v)<=10000
 const valid=(kind==='variants'?variantAxes.length>0&&variantAxes.every(a=>a.name.trim()===a.name&&!!a.name&&a.options.every(o=>o.name.trim()===o.name&&!!o.name)):kind==='notes'?!!text.trim()&&text.length<=16000:kind==='parent_sku'?text.trim()===text&&text.length<=100:kind==='sku_code'?!!skuId&&text.trim()===text&&text.length<=100:kind==='gallery'?(galleryMode==='order'?imageOrder.length>1&&imageOrder.some((x,i)=>x!==i+1):imageUrls.length>0&&imageUrls.length<=9&&imageUrls.every(u=>u.startsWith('https://'))&&new Set(imageUrls).size===imageUrls.length&&JSON.stringify(imageUrls)!==JSON.stringify(gallery)):kind==='sku_image'?!!variantOption&&(!variantImage||variantImage.startsWith('https://')):kind==='logistics'?!loadingOptions&&shippingOptions.length>0&&(platform==='tiktok'||serviceIds.length>0):kind==='brand'?!!brandId&&brands.some(b=>String(b.brandId)===brandId):kind==='weight'?validNumber(weight,platform==='shopee'?3:2):kind==='dims'?dims.every(v=>validNumber(v,2)):kind==='preorder'&&enabled?/^[0-9]+$/.test(days)&&Number(days)>=1&&Number(days)<=30:true)&&(!allNeeded||all)
 const reset=()=>{setPreview(null);setError('')}
 const target={account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:String(product.itemTitle??product.title??''),attribute:kind,...(kind==='variants'?{variant_axes:variantAxes}:kind==='notes'?{text,description_mode:mode}:kind==='parent_sku'?{text}:kind==='sku_code'?{text,platform_sku_id:skuId}:kind==='gallery'?(galleryMode==='order'?{image_order:imageOrder}:{image_urls:imageUrls}):kind==='logistics'?{service_ids:serviceIds}:kind==='sku_image'?{variation_option:[0,Number(variantOption)],variation_image:variantImage}:kind==='brand'?{brand_id:brandId}:kind==='weight'?{weight_kg:weight}:kind==='dims'?{dimensions_cm:dims}:kind==='cod'?{enabled}:{enabled,...(enabled?{days:Number(days)}:{})}),...(allNeeded?{all_variants:all}:{})}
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
 const changeKind=(v:string)=>{setKind(v);if(v==='variants')setVariantAxes(tiers.map((t,i)=>({source_index:i,name:String(t.variationName??''),options:(Array.isArray(t.variationOptionList)?t.variationOptionList as Row[]:[]).map((o,j)=>({source_index:j,name:String(o.variationOptionName??'')}))})));setText(v==='parent_sku'?String(detail.itemSku??''):'');setWeight('');setDims(['','','']);setEnabled(false);setDays('');setAll(false);setSkuId('');setBrandId('');setImageOrder(gallery.map((_,i)=>i+1));setImageUrls([...gallery]);setGalleryMode('order');setNewImage('');setVariantOption('');setVariantImage('');setShippingOptions([]);setServiceIds([]);reset();if(v==='logistics'){void loadShipping()}}
 async function uploadPhoto(file:File,variant=false){
  if(pending.current||!online)return
  if(!['image/jpeg','image/png'].includes(file.type)||file.size>3*1024*1024){setError('Gunakan JPG atau PNG maksimal 3 MB.');return}
  if(!window.confirm('Unggah gambar ini ke penyimpanan marketplace? Produk tidak akan berubah sampai atribut disimpan.'))return
  pending.current=true;setBusy(true);reset()
  try{
   const encoded=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]??'');reader.onerror=()=>reject(new Error('Gagal membaca foto.'));reader.readAsDataURL(file)})
   const r=await api<Row>('/dashboard/product-actions/photo-upload','POST',{account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:String(product.itemTitle??product.title??''),mime_type:file.type,image_base64:encoded,confirm:true})
   if(typeof r.image_url!=='string'||!r.image_url.startsWith('https://'))throw new Error('URL foto tidak terverifikasi.')
   if(variant)setVariantImage(r.image_url)
   else {setGalleryMode('edit');setImageUrls(v=>v.length<9&&!v.includes(String(r.image_url))?[...v,String(r.image_url)]:v)}
  }catch(e){setError(err(e))}finally{pending.current=false;setBusy(false)}
 }
 const tiers=Array.isArray(detail.standardiseTierVariation)?detail.standardiseTierVariation as Row[]:[]
 const variantOptions=Array.isArray(tiers[0]?.variationOptionList)?tiers[0].variationOptionList as Row[]:[]
 async function loadShipping(){
  setLoadingOptions(true)
  try{
   const r=await api<Row>('/dashboard/product-actions/detail','POST',{account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:String(product.itemTitle??product.title??''),include_logistics:true})
   const d=r.detail as Row
   setShippingOptions(Array.isArray(d?.logisticsOptions)?d.logisticsOptions as Row[]:[])
   const list=platform==='shopee'?(Array.isArray(d?.logisticList)?d.logisticList as Row[]:[]).filter(x=>x.enabled===true).map(x=>String(x.logisticId)):(Array.isArray(d?.deliveryServices)?d.deliveryServices as Row[]:[]).map(x=>String(x.deliveryServiceId))
   setServiceIds(list)
  }catch(e){setError(err(e))}finally{setLoadingOptions(false)}
 }
 const changes=Array.isArray(preview?.changes)?preview.changes as Row[]:[]
 if(section&&!options.length)return <p className="muted">Pengaturan bagian ini belum didukung untuk platform atau produk ini.</p>
 return <details open={section?true:undefined} className="data-section product-attribute-edit"><summary>Edit Atribut Produk</summary><div className="data-section-body">
 {options.length>1&&<label>Atribut<select value={kind} disabled={busy} onChange={e=>changeKind(e.target.value)}>{options.map(k=><option key={k} value={k}>{attributeLabels[k]}</option>)}</select></label>}
 {kind==='notes'&&<><label>Mode Deskripsi<select value={mode} disabled={busy} onChange={e=>{setMode(e.target.value);reset()}}><option value="append">Tambahkan teks (pertahankan deskripsi lama)</option><option value="replace">Ganti deskripsi dengan teks baru</option></select></label><p className="muted">{mode==='replace'?'Teks baru menggantikan isi deskripsi termasuk format dan gambar yang tertanam. Foto galeri tidak diubah.':'Teks ditambahkan di akhir; isi lama dipertahankan.'}</p><label>Teks Deskripsi<textarea value={text} maxLength={16000} disabled={busy} onChange={e=>{setText(e.target.value);reset()}}/></label></>}
 {kind==='parent_sku'&&<label>SKU Induk Baru<input value={text} maxLength={100} disabled={busy} onChange={e=>{setText(e.target.value);reset()}}/></label>}
 {kind==='sku_code'&&<><label>Varian<select value={skuId} disabled={busy} onChange={e=>{setSkuId(e.target.value);setText(String(skus.find(s=>String(s.platformSkuId)===e.target.value)?.outerSkuId??''));reset()}}><option value="">Pilih varian</option>{skus.map(s=><option key={String(s.platformSkuId)} value={String(s.platformSkuId)}>{String(s.skuSubName??s.outerSkuId??s.platformSkuId)}</option>)}</select></label><label>Kode SKU Baru<input value={text} maxLength={100} disabled={busy} onChange={e=>{setText(e.target.value);reset()}}/></label></>}
 {kind==='gallery'&&<>{!section&&<label>Mode Foto<select value={galleryMode} disabled={busy} onChange={e=>{setGalleryMode(e.target.value);reset()}}><option value="order">Atur urutan foto</option><option value="edit">Tambah, hapus atau ganti foto</option></select></label>}<p className="muted">Foto pertama menjadi foto utama. Atur urutan, hapus, atau tambah foto sebelum membuka pratinjau.</p>
 {galleryMode==='order'?<><button type="button" className="quiet" onClick={()=>{setGalleryMode('edit');reset()}}>Kelola foto</button><div className="variant-list photo-grid">{imageOrder.map((id,i)=><div className="variant-row" key={id}><ProductPhoto src={gallery[id-1]} title={'Foto '+id}/><strong>{i===0?'Foto utama':'Foto '+(i+1)}</strong><div className="actions"><button type="button" className="quiet" aria-label={'Naikkan foto '+(i+1)} disabled={busy||i===0} onClick={()=>{setImageOrder(v=>v.map((x,j)=>j===i?v[i-1]:j===i-1?v[i]:x));reset()}}>↑</button><button type="button" className="quiet" aria-label={'Turunkan foto '+(i+1)} disabled={busy||i===imageOrder.length-1} onClick={()=>{setImageOrder(v=>v.map((x,j)=>j===i?v[i+1]:j===i+1?v[i]:x));reset()}}>↓</button></div></div>)}</div></>:<>
 <div className="variant-list photo-grid">{imageUrls.map((src,i)=><div className="variant-row" key={i}>
 <ProductPhoto src={src} title={'Foto '+(i+1)}/><strong>{i===0?'Foto utama':'Foto '+(i+1)}</strong>
 <div className="actions"><button type="button" className="quiet" aria-label={'Naikkan foto '+(i+1)} disabled={busy||i===0} onClick={()=>{setImageUrls(v=>v.map((x,j)=>j===i?v[i-1]:j===i-1?v[i]:x));reset()}}>↑</button>
 <button type="button" className="quiet" aria-label={'Turunkan foto '+(i+1)} disabled={busy||i===imageUrls.length-1} onClick={()=>{setImageUrls(v=>v.map((x,j)=>j===i?v[i+1]:j===i+1?v[i]:x));reset()}}>↓</button>
 <button type="button" className="quiet" aria-label={'Hapus foto '+(i+1)} disabled={busy||imageUrls.length===1} onClick={()=>{setImageUrls(v=>v.filter((_,j)=>j!==i));reset()}}>Hapus</button></div>
 <details><summary>Ganti URL</summary><label>URL foto {i+1}<input type="url" value={src} disabled={busy} onChange={e=>{setImageUrls(v=>v.map((s,j)=>j===i?e.target.value:s));reset()}}/></label></details>
 </div>)}
 <label className="photo-upload">+ Tambah Foto<input type="file" accept="image/jpeg,image/png" disabled={busy||imageUrls.length>=9} onChange={e=>{const file=e.target.files?.[0];if(file)void uploadPhoto(file);e.target.value=""}}/><small>JPG/PNG, maks. 3 MB</small></label>
 </div>
 <label>URL Foto Tambahan<input type="url" value={newImage} disabled={busy||imageUrls.length>=9} onChange={e=>setNewImage(e.target.value)}/></label>
 <button type="button" className="quiet" disabled={busy||imageUrls.length>=9||!newImage.startsWith('https://')||imageUrls.includes(newImage)} onClick={()=>{setImageUrls(v=>[...v,newImage]);setNewImage('');reset()}}>Tambahkan foto</button>
 </>}</>}
 {kind==='variants'&&<><p className="muted">Variasi Shopee: ubah urutan variasi dan pilihan, atau nama variasi kustom. Nama standar kategori dikunci. SKU, harga, stok, dan identitas model dipertahankan.</p>{variantAxes.map((axis,i)=><div className="data-section-body" key={axis.source_index}><label>Nama Variasi {i+1}<input value={axis.name} maxLength={30} disabled={busy||Number(tiers[axis.source_index]?.variationId??0)>0} onChange={e=>{setVariantAxes(v=>v.map((a,j)=>j===i?{...a,name:e.target.value}:a));reset()}}/></label><div className="actions"><button className="quiet" disabled={busy||i===0} onClick={()=>{setVariantAxes(v=>v.map((a,j)=>j===i?v[i-1]:j===i-1?v[i]:a));reset()}}>Naikkan variasi</button><button className="quiet" disabled={busy||i===variantAxes.length-1} onClick={()=>{setVariantAxes(v=>v.map((a,j)=>j===i?v[i+1]:j===i+1?v[i]:a));reset()}}>Turunkan variasi</button></div>{axis.options.map((o,j)=><div key={o.source_index}><label>Pilihan {j+1}<input value={o.name} maxLength={30} disabled={busy||Number(tiers[axis.source_index]?.variationId??0)>0} onChange={e=>{setVariantAxes(v=>v.map((a,k)=>k===i?{...a,options:a.options.map((x,l)=>l===j?{...x,name:e.target.value}:x)}:a));reset()}}/></label><div className="actions">{[-1,1].map(delta=><button key={delta} className="quiet" disabled={busy||j+delta<0||j+delta>=axis.options.length} onClick={()=>{setVariantAxes(v=>v.map((a,k)=>k===i?{...a,options:a.options.map((x,l)=>l===j?a.options[j+delta]:l===j+delta?a.options[j]:x)}:a));reset()}}>{delta===-1?'Naikkan pilihan':'Turunkan pilihan'}</button>)}</div></div>)}</div>)}</>}
 {kind==='sku_image'&&<><p className="muted">Pilih satu pilihan variasi pertama. Struktur, harga, dan stok varian tidak diubah.</p><label>Pilihan Variasi<select value={variantOption} disabled={busy} onChange={e=>{setVariantOption(e.target.value);setVariantImage(String(variantOptions[Number(e.target.value)]?.imageUrl??''));reset()}}><option value="">Pilih variasi</option>{variantOptions.map((v,i)=><option key={i} value={String(i)}>{String(v.variationOptionName)}</option>)}</select></label>{variantOption&&<><ProductPhoto src={variantImage} title="Foto varian"/><label>Unggah Foto Varian<input type="file" accept="image/jpeg,image/png" disabled={busy} onChange={e=>{const file=e.target.files?.[0];if(file)void uploadPhoto(file,true);e.target.value=""}}/></label><label>URL Foto Varian<input type="url" value={variantImage} disabled={busy} onChange={e=>{setVariantImage(e.target.value);reset()}}/></label><label>Gunakan Foto Galeri<select value="" disabled={busy} onChange={e=>{setVariantImage(e.target.value);reset()}}><option value="">Pilih foto galeri</option>{gallery.map((u,i)=><option key={i} value={u}>Foto {i+1}</option>)}</select></label><button className="quiet" disabled={busy||!variantImage} onClick={()=>{setVariantImage('');reset()}}>Hapus foto varian</button></>}</>}
 {kind==='logistics'&&<><p className="muted">{platform==='tiktok'?'Kosongkan pilihan untuk memakai pengiriman default platform. Layanan kustom harus sesuai batas berat dan dimensi.':'Pilih layanan pengiriman yang akan diaktifkan. Minimal satu layanan harus aktif.'}</p>{loadingOptions?<p>Memuat pilihan pengiriman…</p>:<div className="variant-list">{shippingOptions.map(s=><label className="select-order" key={String(s.id)}><input type="checkbox" checked={serviceIds.includes(String(s.id))} disabled={busy||s.eligible===false&&!serviceIds.includes(String(s.id))} onChange={e=>{setServiceIds(v=>e.target.checked?[...v,String(s.id)]:v.filter(x=>x!==String(s.id)));reset()}}/>{String(s.name)}{s.eligible===false?' (paket tidak memenuhi batas)':''}</label>)}</div>}{!loadingOptions&&shippingOptions.length===0&&<button className="quiet" onClick={()=>void loadShipping()}>Muat ulang pilihan</button>}</>}
 {kind==='brand'&&<label>Merek yang Diotorisasi<select value={brandId} disabled={busy} onChange={e=>{setBrandId(e.target.value);reset()}}><option value="">Pilih merek</option>{brands.map(b=><option key={String(b.brandId)} value={String(b.brandId)}>{String(b.brandName)}</option>)}</select></label>}
 {kind==='weight'&&<label>Berat Baru (kg)<input inputMode="decimal" value={weight} disabled={busy} onChange={e=>{setWeight(e.target.value.replace(',','.'));reset()}}/></label>}
 {kind==='dims'&&<div className="product-metrics">{['Panjang','Lebar','Tinggi'].map((label,i)=><label key={label}>{label} (cm)<input inputMode="decimal" value={dims[i]} disabled={busy} onChange={e=>{setDims(d=>d.map((v,j)=>j===i?e.target.value.replace(',','.'):v));reset()}}/></label>)}</div>}
 {(kind==='cod'||kind==='preorder')&&<label>Status<select value={String(enabled)} disabled={busy} onChange={e=>{setEnabled(e.target.value==='true');reset()}}><option value="false">Nonaktif</option><option value="true">Aktif</option></select></label>}
 {kind==='preorder'&&platform==='lazada'&&<p className="muted">Aktivasi preorder hanya berlaku untuk toko dalam whitelist resmi Lazada. Masukkan jumlah hari yang disetujui Lazada; marketplace dapat menolak apabila toko tidak memenuhi syarat.</p>}
 {kind==='preorder'&&enabled&&<label>Hari Persiapan<input inputMode="numeric" value={days} disabled={busy} onChange={e=>{setDays(e.target.value);reset()}}/></label>}
 {allNeeded&&<label className="select-order"><input type="checkbox" checked={all} disabled={busy} onChange={e=>{setAll(e.target.checked);reset()}}/> Terapkan ke seluruh varian Lazada; nilai setiap SKU ditampilkan pada pratinjau.</label>}
 <Alert message={error}/>
 <button className="quiet" disabled={busy||!online||!valid} onClick={()=>void submit(false)}>Pratinjau atribut</button>
 {preview&&<Sheet title="Konfirmasi Atribut Produk" busy={busy} onClose={()=>setPreview(null)}><p>{attributeLabels[kind]}</p>{changes.map((c,i)=><div key={i} className="price-preview"><strong>Sebelum</strong>{kind==='gallery'&&Array.isArray((c.before as Row)?.attribute)?<div className="gallery-preview">{((c.before as Row).attribute as string[]).map((src,i)=><ProductPhoto key={i} src={src} title={'Foto '+(i+1)}/>)}</div>:<pre className="attribute-preview">{attributeText((c.before as Row)?.attribute)}</pre>}<strong>Sesudah</strong>{kind==='gallery'&&Array.isArray((c.after as Row)?.attribute)?<div className="gallery-preview">{((c.after as Row).attribute as string[]).map((src,i)=><ProductPhoto key={i} src={src} title={'Foto '+(i+1)}/>)}</div>:<pre className="attribute-preview">{attributeText((c.after as Row)?.attribute)}</pre>}</div>)}<button className="primary" disabled={busy||!online||typeof preview.intent_token!=='string'} onClick={()=>void submit(true)}>Konfirmasi atribut baru</button></Sheet>}
 </div></details>
}

