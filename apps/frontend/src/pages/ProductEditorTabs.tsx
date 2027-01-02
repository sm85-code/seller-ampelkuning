import {useId,useState,type ReactNode} from 'react'
import './ProductEditorTabs.css'

export type ProductSection='photos'|'info'|'category'|'description'|'variants'|'price'|'shipping'|'preorder'
export const productSections: {id:ProductSection;label:string;hint:string}[]=[
 {id:'photos',label:'Foto Produk',hint:'Foto utama dan galeri'},
 {id:'info',label:'Nama Produk',hint:'Nama yang tampil di marketplace'},
 {id:'category',label:'Kategori dan Atribut',hint:'Kategori, merek, dan atribut produk'},
 {id:'description',label:'Deskripsi Produk',hint:'Deskripsi yang tampil kepada pembeli'},
 {id:'variants',label:'Variasi dan SKU',hint:'Pilihan variasi dan kode SKU'},
 {id:'price',label:'Harga dan Stok',hint:'Harga normal dan stok per SKU'},
 {id:'shipping',label:'Pengiriman',hint:'Berat, ukuran paket, dan layanan'},
 {id:'preorder',label:'Preorder dan COD',hint:'Pengaturan persiapan dan pembayaran'}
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
 const [active,setActive]=useState<ProductSection>(initialSection)
 const [visited,setVisited]=useState<ProductSection[]>([initialSection])
 function select(next:ProductSection){
  setActive(next)
  setVisited(old=>old.includes(next)?old:[...old,next])
 }
 return <div className="product-editor-sections">
  <nav className="product-editor-nav" aria-label="Bagian editor produk">
   <label className="product-editor-mobile-nav">Bagian produk
    <select value={active} onChange={e=>select(e.target.value as ProductSection)}>
     {productSections.map(s=><option key={s.id} value={s.id}>{s.label}</option>)}
    </select>
   </label>
   <div className="product-editor-nav-list">
    {productSections.map(s=><button key={s.id} type="button" className="product-editor-nav-item"
     aria-current={active===s.id?'page':undefined} onClick={()=>select(s.id)}>{s.label}</button>)}
   </div>
  </nav>
  <div className="product-editor-content">
   {productSections.filter(s=>visited.includes(s.id)).map(s=><section key={s.id} className="product-editor-panel"
    data-section={s.id} hidden={active!==s.id} aria-labelledby={id+'-'+s.id}>
    <header className="product-editor-panel-heading"><h3 id={id+'-'+s.id}>{s.label}</h3>
     <p>{summaries?.[s.id]||s.hint}</p></header>
    {render(s.id)}
   </section>)}
   <p className="product-editor-help">Perubahan diperiksa melalui pratinjau sebelum dikirim ke marketplace.</p>
  </div>
 </div>
}
