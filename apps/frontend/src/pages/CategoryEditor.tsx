import {useEffect,useRef,useState} from 'react'
import {api,err,type Account,type Row} from '../api'
import {Alert} from '../App'
import {Sheet} from '../ui/Sheet'
import {notify,useOnline} from '../ui/Feedback'
type ParentRule={id:string;value:string;required:boolean}
type Choice={id:string;name:string;parents?:ParentRule[]|null}
type CustomValue={value:string;unit:string}
type CustomSpec={type:string;units:string[];parent:ParentRule|null;parents?:ParentRule[]}
type Attribute={id:string;name:string;required:boolean;multiple:boolean;editable:boolean;options:Choice[];current:string[][];custom?:CustomSpec|null;parents?:ParentRule[]|null}
type CategoryData={categories:Choice[];selected:string;current:string;attributes:Attribute[];brands:Choice[];brand_id:string;size_chart_supported:boolean}
export function CategoryEditor({account,product,platform,status,refresh,expanded=false}:{account:Account;product:Row;platform:string;status:string;refresh:()=>void;expanded?:boolean}){
 const [data,setData]=useState<CategoryData|null>(null),[category,setCategory]=useState(''),[filter,setFilter]=useState(''),[brand,setBrand]=useState(''),[brandQuery,setBrandQuery]=useState(''),[changes,setChanges]=useState<Record<string,string[]>>({}),[ack,setAck]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[preview,setPreview]=useState<Row|null>(null)
 const [customChanges,setCustomChanges]=useState<Record<string,CustomValue>>({})
 const pending=useRef(false),online=useOnline()
 const started=useRef(false)
 useEffect(()=>{if(expanded&&!started.current&&online&&account.write_enabled&&account.permissions.products?.includes('write')&&status==='onsale'&&['shopee','tiktok'].includes(platform)){started.current=true;void load()}},[expanded,online,account.write_enabled,account.permissions.products,status,platform])
 if(!account.write_enabled||!account.permissions.products?.includes('write')||status!=='onsale')return null
 if(!['shopee','tiktok'].includes(platform))return <details open={expanded?true:undefined} className="data-section"><summary>Editor Lanjutan Lazada</summary><p>Kategori, merek, struktur variasi dan foto yang tidak didukung editor Seller perlu diubah melalui editor asli EasyBoss. ID produk: {String(product.platformItemId??'—')}.</p><a href="https://www.easyboss.com/lazada/item/item" target="_blank" rel="noopener noreferrer">Buka daftar produk Lazada di EasyBoss</a></details>
 const target={account_id:account.id,store_id:String(product.shopId),product_id:String(product.itemId),platform,status,title:String(product.itemTitle??product.title??'')}
 async function load(next?:string,search='',preserve=false){
  if(pending.current||!online)return
  pending.current=true;setBusy(true);setError('');setPreview(null)
  try{
   const res=await api<Row>('/dashboard/product-actions/detail','POST',{...target,include_categories:true,...(next?{category_lookup_id:next}:{}),brand_query:search})
   const d=(res.detail as Row)?.categoryEditor as CategoryData
   if(!d||!Array.isArray(d.categories)||!Array.isArray(d.attributes))throw new Error('Pilihan kategori belum tersedia.')
   setData(d);setCategory(d.selected)
   if(!preserve){setBrand(d.brand_id);setChanges({});setCustomChanges({});setAck(false);setBrandQuery('')}
  }catch(e){setError(err(e))}finally{pending.current=false;setBusy(false)}
 }
 const migration=!!data&&category!==data.current
 const currentCustom=(a:Attribute):CustomValue=>customChanges[a.id]??{value:a.current[0]?.[2]??'',unit:a.current[0]?.[1]??''}
 const selectedIds=(id:string)=>Object.prototype.hasOwnProperty.call(customChanges,id)?(customChanges[id].value?['0']:[]):changes[id]??data?.attributes.find(p=>p.id===id)?.current.map(v=>v[0])??[]
 const matches=(rules:ParentRule[]|null|undefined)=>rules?.filter(p=>selectedIds(p.id).includes(p.value))??[]
 const active=(rules:ParentRule[]|null|undefined)=>rules!==null&&(!rules?.length||matches(rules).length>0)
 const rulesFor=(a:Attribute)=>a.parents!==undefined?a.parents:a.custom?.parents??(a.custom?.parent?[a.custom.parent]:[])
 const optionsFor=(a:Attribute)=>a.options.filter(o=>active(o.parents))
 const customActive=(a:Attribute)=>active(rulesFor(a))&&(!a.options.length||optionsFor(a).length>0)
 const required=(a:Attribute)=>customActive(a)&&(rulesFor(a)?.length?matches(rulesFor(a)).some(p=>p.required):a.required)
 const customInvalid=data?.attributes.some(a=>a.custom&&!!currentCustom(a).value&&(!customActive(a)||a.custom.units.length>0&&!a.custom.units.includes(currentCustom(a).unit)))
 const dependentInvalid=data?.attributes.some(a=>!a.custom&&selectedIds(a.id).some(id=>!customActive(a)||a.options.some(o=>o.id===id&&!active(o.parents))))
 const missing=data?.attributes.some(a=>required(a)&&(a.custom&&!migration?!currentCustom(a).value.trim():!selectedIds(a.id).length))
 const changed=!!data&&(migration||Object.keys(changes).length>0||Object.keys(customChanges).length>0||platform==='shopee'&&brand!==data.brand_id)
 const valid=!!data&&changed&&!missing&&!customInvalid&&!dependentInvalid&&(!migration||ack)&&(platform!=='shopee'||!!brand)&&!data.size_chart_supported
 async function submit(real:boolean){
  if(pending.current||!online||!valid)return
  if(real&&(typeof preview?.intent_token!=='string'||!window.confirm('Simpan perubahan kategori, atribut atau merek? Periksa dampaknya pada produk.')))return
  pending.current=true;setBusy(true);setError('')
  try{
   const result=await api<Row>('/dashboard/product-actions/attribute','POST',{...target,attribute:'category',category_id:category,category_values:changes,...(platform==='shopee'?{brand_id:brand,...(Object.keys(customChanges).length?{category_custom_values:customChanges}:{})}:{}),confirm_category_change:ack,dry_run:!real,confirm:real,...(real?{intent_token:preview?.intent_token}:{})})
   if(!real)setPreview(result)
   else{setPreview(null);notify(result.applied===true?'Perubahan kategori terverifikasi.':'Perubahan belum terverifikasi; periksa produk sebelum mengulang.',result.applied!==true);if(result.applied===true)refresh()}
  }catch(e){setError(err(e));setPreview(null)}finally{pending.current=false;setBusy(false)}
 }
 const categoryName=(id:unknown)=>data?.categories.find(c=>c.id===String(id))?.name??String(id??'—')
 const summary=(value:unknown)=>{
  const x=(value as Row)?.attribute as Row
  const attributes=(x?.attributes??{}) as Record<string,string[][]>
  return <><p><strong>{categoryName(x?.category_id)}</strong></p>{x?.brand!=null&&<p>Merek: {String((x.brand as Row).brandName??'—')}</p>}<dl className="data-fields">{Object.entries(attributes).map(([id,v])=>{const a=data?.attributes.find(a=>a.id===id);return <div key={id}><dt>{a?.name??'Atribut '+id}</dt><dd>{v.map(([vid,unit,custom])=>[custom||a?.options.find(o=>o.id===vid)?.name||('ID '+vid),unit].filter(Boolean).join(' ')).join(', ')}</dd></div>})}</dl></>
 }
 const editValues=(id:string,values:string[])=>{setChanges(v=>({...v,[id]:values}));setPreview(null)}
 const editCustom=(id:string,value:CustomValue)=>{setCustomChanges(v=>({...v,[id]:value.value?value:{value:'',unit:''}}));setPreview(null)}
 return <details open={expanded?true:undefined} className="data-section"><summary>Edit Kategori, Atribut dan Merek</summary><div className="data-section-body">
 {!data?(busy?<p role="status">Memuat kategori dan atribut…</p>:<button className="quiet" disabled={busy||!online} onClick={()=>void load()}>Muat kategori marketplace</button>):<>
 <label>Cari Kategori<input value={filter} disabled={busy} placeholder="Nama atau ID kategori" onChange={e=>setFilter(e.target.value)}/></label>
 <label>Kategori<select value={category} disabled={busy} onChange={e=>void load(e.target.value)}>{data.categories.filter(c=>c.id===category||c.name.toLowerCase().includes(filter.toLowerCase())||c.id.includes(filter)).map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
 {migration&&<><p className="muted">Mengganti kategori dapat memengaruhi SKU, harga, stok, dan kelayakan publikasi. Atribut kategori lama akan diganti; lengkapi kategori baru.</p><label className="select-order"><input type="checkbox" checked={ack} disabled={busy} onChange={e=>{setAck(e.target.checked);setPreview(null)}}/>Saya menyetujui perubahan kategori dan dampaknya.</label></>}
 {platform==='shopee'&&<><label>Cari Merek<input value={brandQuery} disabled={busy} onChange={e=>setBrandQuery(e.target.value)}/></label><button className="quiet" disabled={busy||!online} onClick={()=>void load(category,brandQuery,true)}>Cari merek terdaftar</button><label>Merek<select disabled={busy} value={brand} onChange={e=>{setBrand(e.target.value);setPreview(null)}}><option value="">Pilih merek</option>{data.brands.map(b=><option value={b.id} key={b.id}>{b.name}</option>)}</select></label></>}
 {data.size_chart_supported&&<p className="muted">Kategori ini mempunyai aturan ukuran khusus. Gunakan editor resmi untuk menghindari hilangnya tabel ukuran.</p>}
 {data.attributes.map(a=>{const current=a.current.map(v=>v[0]),selected=changes[a.id]??current;return <div className="data-section-body" key={a.id}>
 <strong>{a.name}{required(a)?' *':''}</strong>
 {a.custom&&!migration?<>
 {customActive(a)?<><input aria-label={a.name} value={currentCustom(a).value} maxLength={200} inputMode={['FLOAT_TYPE','INT_TYPE'].includes(a.custom.type)?'decimal':'text'} disabled={busy} onChange={e=>editCustom(a.id,{...currentCustom(a),value:e.target.value})}/>
 {a.custom.units.length>0&&<label>Satuan<select aria-label={a.name+' - Satuan'} value={currentCustom(a).unit} disabled={busy||!currentCustom(a).value} onChange={e=>editCustom(a.id,{...currentCustom(a),unit:e.target.value})}><option value="">Pilih Satuan</option>{a.custom.units.map(u=><option key={u} value={u}>{u}</option>)}</select></label>}</>:<><p className="muted">Aktif setelah pilihan atribut induk sesuai aturan kategori.</p>{currentCustom(a).value&&<button className="quiet" disabled={busy} onClick={()=>editCustom(a.id,{value:"",unit:""})}>Kosongkan nilai yang tidak aktif</button>}</>}
 {Object.prototype.hasOwnProperty.call(customChanges,a.id)&&<button className="quiet" disabled={busy} onClick={()=>{setCustomChanges(v=>Object.fromEntries(Object.entries(v).filter(([k])=>k!==a.id)));setPreview(null)}}>Pulihkan nilai awal</button>}
 </>:!customActive(a)?<><p className="muted">Atribut tidak aktif karena pilihan induk.</p>{a.editable&&selected.length>0&&<button className="quiet" disabled={busy} onClick={()=>editValues(a.id,[])}>Kosongkan nilai yang tidak aktif</button>}</>:!a.editable||!a.options.length?<p className="muted">{a.current.map(v=>v[2]||v[0]).join(', ')||'Belum terisi'} · Gunakan editor resmi untuk nilai khusus.</p>:a.multiple?<details className="editor-attribute-choices"><summary>{selected.length?selected.map(id=>a.options.find(o=>o.id===id)?.name??id).join(', '):'Pilih nilai'}</summary><div className="variant-list">{a.options.filter(o=>selected.includes(o.id)||active(o.parents)).map(o=><label className="select-order" key={o.id}><input type="checkbox" checked={selected.includes(o.id)} disabled={busy||!active(o.parents)&&!selected.includes(o.id)} onChange={e=>editValues(a.id,e.target.checked?[...selected,o.id]:selected.filter(id=>id!==o.id))}/>{o.name}</label>)}{selected.some(id=>!a.options.some(o=>o.id===id))&&<p className="muted">Nilai lama dipertahankan. Kosongkan secara eksplisit untuk memilih nilai baru.</p>}{!required(a)&&<button className="quiet" disabled={busy} onClick={()=>editValues(a.id,[])}>Kosongkan atribut</button>}</div></details>:<select aria-label={a.name} value={selected[0]??''} disabled={busy} onChange={e=>editValues(a.id,e.target.value?[e.target.value]:[])}><option value="">Tidak diisi</option>{current.filter(id=>!a.options.some(o=>o.id===id)).map(id=><option key={id} value={id} disabled>Nilai lama: {a.current.find(v=>v[0]===id)?.[2]||id}</option>)}{a.options.map(o=><option key={o.id} value={o.id} disabled={!active(o.parents)}>{o.name}</option>)}</select>}
 {Object.prototype.hasOwnProperty.call(changes,a.id)&&<button className="quiet" disabled={busy} onClick={()=>{setChanges(v=>Object.fromEntries(Object.entries(v).filter(([k])=>k!==a.id)));setPreview(null)}}>Pulihkan nilai awal</button>}
 </div>})}
 <button className="primary" disabled={!valid||busy||!online} onClick={()=>void submit(false)}>Pratinjau kategori &amp; atribut</button>
 </>}
 <p className="muted">Perubahan struktur variasi atau nilai atribut khusus yang belum didukung dilakukan melalui editor asli EasyBoss. ID produk: {String(product.platformItemId??'—')}.</p><a href={platform==='shopee'?'https://www.easyboss.com/shopee/item/item':'https://www.easyboss.com/tiktok/item/item'} target="_blank" rel="noopener noreferrer">Buka daftar produk marketplace di EasyBoss</a>
 <Alert message={error}/>
 {preview&&<Sheet title="Konfirmasi Kategori dan Atribut" busy={busy} onClose={()=>setPreview(null)}>{(Array.isArray(preview.changes)?preview.changes as Row[]:[]).map((c,i)=><div key={i}><h4>Sebelum</h4>{summary(c.before)}<h4>Sesudah</h4>{summary(c.after)}</div>)}<p className="muted">Seller akan memeriksa ulang kategori, atribut, merek, dan data SKU setelah perubahan.</p><button className="primary" disabled={busy||!online||!valid} onClick={()=>void submit(true)}>Konfirmasi perubahan kategori</button></Sheet>}
 </div></details>
}

