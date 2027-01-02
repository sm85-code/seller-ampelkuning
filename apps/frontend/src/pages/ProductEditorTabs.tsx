import {useId,useState,type ReactNode} from 'react'
import './ProductEditorTabs.css'

export type ProductSection='photos'|'info'|'category'|'description'|'variants'|'price'|'shipping'|'preorder'|'cod'
type Group='Informasi Produk'|'Penjualan'|'Pengiriman dan Pembayaran'
export const productSections: {id:ProductSection;label:string;hint:string;group:Group}[]=[
 {id:'photos',label:'Foto Produk',hint:'Foto utama dan galeri',group:'Informasi Produk'},
 {id:'info',label:'Nama Produk',hint:'Nama yang tampil di marketplace',group:'Informasi Produk'},
 {id:'category',label:'Kategori dan Atribut',hint:'Kategori, merek, dan atribut',group:'Informasi Produk'},
 {id:'description',label:'Deskripsi Produk',hint:'Deskripsi untuk pembeli',group:'Informasi Produk'},
 {id:'variants',label:'Variasi dan SKU',hint:'Pilihan variasi dan kode SKU',group:'Penjualan'},
 {id:'price',label:'Harga dan Stok',hint:'Harga normal dan stok per SKU',group:'Penjualan'},
 {id:'shipping',label:'Pengiriman',hint:'Berat, ukuran dan layanan',group:'Pengiriman dan Pembayaran'},
 {id:'preorder',label:'Preorder',hint:'Waktu persiapan produk',group:'Pengiriman dan Pembayaran'},
 {id:'cod',label:'COD',hint:'Pembayaran di tempat',group:'Pengiriman dan Pembayaran'}
]
const groups:Group[]=['Informasi Produk','Penjualan','Pengiriman dan Pembayaran']
export function sectionKinds(section:ProductSection|undefined, available:string[]):string[]{
 if(!section)return available
 const kinds:Record<ProductSection,string[]>={
  info:[],description:['notes'],price:[],variants:['variants','parent_sku','sku_code','sku_image'],
  photos:['gallery'],shipping:['weight','dims','logistics'],preorder:['preorder'],cod:['cod'],category:['brand']
 }
 return kinds[section].filter(k=>available.includes(k))
}
function Chevron(){return <svg aria-hidden="true" viewBox="0 0 20 20" fill="none"><path d="m7 4 6 6-6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/></svg>}
export function ProductEditorTabs({render,initialSection='photos',summaries,platform='shopee'}:{
 render:(section:ProductSection)=>ReactNode;initialSection?:ProductSection;summaries?:Partial<Record<ProductSection,string>>;platform?:string
}){
 const id=useId()
 const [active,setActive]=useState<ProductSection>(initialSection)
 const [visited,setVisited]=useState<ProductSection[]>([initialSection])
 const [overview,setOverview]=useState(initialSection==='photos')
 const sections=productSections.filter(s=>s.id==='cod'?platform==='shopee'||platform==='tiktok':s.id==='preorder'?platform!=='tiktok':true)
 function select(next:ProductSection){
  setActive(next)
  setVisited(old=>old.includes(next)?old:[...old,next])
  setOverview(false)
 }
 return <div className={'product-editor-sections '+(overview?'is-mobile-overview':'is-mobile-detail')}>
  <nav className="product-editor-nav" aria-label="Bagian editor produk">
   {groups.map(group=><div className="product-editor-group" key={group}>
    <h3>{group}</h3>
    {sections.filter(s=>s.group===group).map(s=><button key={s.id} type="button" className="product-editor-nav-item"
     aria-label={s.label} aria-current={active===s.id?'page':undefined} onClick={()=>select(s.id)}>
      <span className="product-editor-nav-text"><strong>{s.label}</strong><small>{summaries?.[s.id]||s.hint}</small></span><Chevron/>
    </button>)}
   </div>)}
  </nav>
  <div className="product-editor-content">
   <button className="product-editor-back" type="button" onClick={()=>setOverview(true)}><span aria-hidden="true">‹</span> Semua bagian</button>
   {sections.filter(s=>visited.includes(s.id)).map(s=><section key={s.id} className="product-editor-panel"
    data-section={s.id} hidden={active!==s.id} aria-labelledby={id+'-'+s.id}>
    <header className="product-editor-panel-heading"><h3 id={id+'-'+s.id}>{s.label}</h3>
     <p>{s.hint}</p></header>
    {render(s.id)}
   </section>)}
   <p className="product-editor-help">Perubahan diperiksa melalui pratinjau sebelum dikirim ke marketplace.</p>
  </div>
 </div>
}
