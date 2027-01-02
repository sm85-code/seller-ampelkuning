import {useId,useState,type ReactNode} from 'react'
import './ProductEditorTabs.css'

export type ProductSection='info'|'price'|'variants'|'photos'|'shipping'|'category'
const sections: {id:ProductSection;label:string}[]=[
 {id:'info',label:'Informasi Produk'},{id:'price',label:'Harga dan Stok'},
 {id:'variants',label:'Variasi dan SKU'},{id:'photos',label:'Foto'},
 {id:'shipping',label:'Pengiriman dan Preorder'},{id:'category',label:'Kategori dan Atribut'}
]
export function sectionKinds(section:ProductSection|undefined, available:string[]):string[]{
 if(!section)return available
 const kinds:Record<ProductSection,string[]>={
  info:['notes'],price:[],variants:['variants','parent_sku','sku_code','sku_image'],
  photos:['gallery'],shipping:['preorder','weight','dims','logistics','cod'],category:['brand']
 }
 return kinds[section].filter(k=>available.includes(k))
}
export function ProductEditorTabs({render}:{render:(section:ProductSection)=>ReactNode}){
 const id=useId()
 const [active,setActive]=useState<ProductSection>('info')
 const [visited,setVisited]=useState<ProductSection[]>(['info'])
 function select(next:ProductSection){
  setActive(next)
  setVisited(old=>old.includes(next)?old:[...old,next])
 }
 return <div className="product-editor-tabs">
  <div className="product-editor-tablist" role="tablist" aria-label="Bagian editor produk">
   {sections.map((s,i)=><button key={s.id} type="button" role="tab" id={id+'-tab-'+s.id}
    aria-selected={active===s.id} aria-controls={id+'-panel-'+s.id} tabIndex={active===s.id?0:-1}
    onClick={()=>select(s.id)} onKeyDown={e=>{
     const n=e.key==='ArrowRight'?(i+1)%sections.length:e.key==='ArrowLeft'?(i+sections.length-1)%sections.length:e.key==='Home'?0:e.key==='End'?sections.length-1:-1
     if(n<0)return
     e.preventDefault();select(sections[n].id)
     document.getElementById(id+'-tab-'+sections[n].id)?.focus()
    }}>{s.label}</button>)}
  </div>
  {sections.filter(s=>visited.includes(s.id)).map(s=><div key={s.id} role="tabpanel" id={id+'-panel-'+s.id}
   aria-labelledby={id+'-tab-'+s.id} hidden={active!==s.id}>{render(s.id)}</div>)}
  <p className="product-editor-help">Setiap bagian memiliki pratinjau dan konfirmasi penyimpanan sendiri.</p>
 </div>
}
