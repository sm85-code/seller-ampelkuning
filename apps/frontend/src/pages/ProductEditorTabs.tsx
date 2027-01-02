import {useId,useState,type ReactNode} from 'react'
import './ProductEditorTabs.css'

export type ProductSection='photos'|'info'|'category'|'description'|'variants'|'price'|'shipping'|'preorder'
const sections: {id:ProductSection;label:string;hint:string}[]=[
 {id:'photos',label:'Foto Produk',hint:'Foto utama, galeri, dan urutan foto'},
 {id:'info',label:'Nama Produk',hint:'Nama yang tampil di marketplace'},
 {id:'category',label:'Kategori dan Atribut',hint:'Kategori, merek, dan atribut produk'},
 {id:'description',label:'Deskripsi Produk',hint:'Teks deskripsi produk'},
 {id:'variants',label:'Variasi dan SKU',hint:'Nama variasi, kode SKU, dan foto varian'},
 {id:'price',label:'Harga dan Stok',hint:'Atur harga dan stok per SKU'},
 {id:'shipping',label:'Pengiriman',hint:'Berat, ukuran paket, dan layanan pengiriman'},
 {id:'preorder',label:'Preorder dan COD',hint:'Status preorder, hari persiapan, dan COD'}
]
export function sectionKinds(section:ProductSection|undefined, available:string[]):string[]{
 if(!section)return available
 const kinds:Record<ProductSection,string[]>={
  info:[],description:['notes'],price:[],variants:['variants','parent_sku','sku_code','sku_image'],
  photos:['gallery'],shipping:['weight','dims','logistics'],preorder:['preorder','cod'],category:['brand']
 }
 return kinds[section].filter(k=>available.includes(k))
}
export function ProductEditorTabs({render,initialSection='photos',summaries}:{
 render:(section:ProductSection)=>ReactNode;initialSection?:ProductSection;summaries?:Partial<Record<ProductSection,string>>
}){
 const id=useId()
 const [active,setActive]=useState<ProductSection|null>(initialSection)
 const [visited,setVisited]=useState<ProductSection[]>([initialSection])
 function select(next:ProductSection){
  setActive(old=>old===next?null:next)
  setVisited(old=>old.includes(next)?old:[...old,next])
 }
 return <div className="product-editor-sections">
  <div className="product-editor-sections-list">
   {sections.map(s=><section key={s.id} className="product-editor-section" data-section={s.id}>
    <button type="button" className="product-editor-heading" id={id+'-heading-'+s.id}
     aria-expanded={active===s.id} aria-controls={id+'-panel-'+s.id} onClick={()=>select(s.id)}>
     <span><strong>{s.label}</strong><small>{summaries?.[s.id]||s.hint}</small></span>
     <span className="product-editor-chevron" aria-hidden="true">{active===s.id?'⌃':'›'}</span>
    </button>
    <div className="product-editor-panel" id={id+'-panel-'+s.id} role="region"
     aria-labelledby={id+'-heading-'+s.id} hidden={active!==s.id}>
     {visited.includes(s.id)&&render(s.id)}
    </div>
   </section>)}
  </div>
  <p className="product-editor-help">Perubahan disimpan per bagian melalui pratinjau dan konfirmasi marketplace.</p>
 </div>
}
