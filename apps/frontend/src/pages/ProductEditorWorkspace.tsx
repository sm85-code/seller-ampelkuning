import type {Account,Row} from '../api'
import {ProductEditorTabs,type ProductSection} from './ProductEditorTabs'
import {ProductActions,ProductTitleActions,ProductAttributeActions} from './Produk'
import {CategoryEditor} from './CategoryEditor'

export function ProductEditorWorkspace({account,product,detail,platform,status,refresh,initialSection='photos'}:{
 account:Account;product:Row;detail:Row;platform:string;status:string;refresh:()=>void;initialSection?:ProductSection
}){
 if(!account.write_enabled||!account.permissions.products?.includes('write')||status!=='onsale')
  return <p role="alert">Editor tersedia untuk produk aktif dengan izin tulis produk.</p>
 return <section aria-label="Editor Produk">
  <h2>{String(product.itemTitle??product.title??'Produk')}</h2>
  <p>{String(product.shopName??product.shop_name??'')} · {platform}</p>
  <ProductEditorTabs initialSection={initialSection} summaries={{
   info:String(product.itemTitle??product.title??'Nama belum tersedia'),
   photos:Array.isArray(detail.imageUrls??detail.imgUrls)?((detail.imageUrls??detail.imgUrls) as unknown[]).length+' foto':'Galeri produk'
  }} render={section=>{
   const common={account,product,platform,status,refresh}
   if(section==='price')return <ProductActions {...common}/>
   if(section==='category')return <><CategoryEditor {...common} expanded/>{platform==='tiktok'&&<ProductAttributeActions {...common} detail={detail} section={section}/>}</>
   return <>
    {section==='info'&&<ProductTitleActions {...common} expanded/>}
    {section!=='info'&&<ProductAttributeActions {...common} detail={detail} section={section}/>}
    {section==='variants'&&<p className="muted">Nama dan urutan variasi Shopee dapat diubah tanpa mengganti identitas SKU. Penambahan atau penghapusan kombinasi memerlukan editor marketplace yang mendukungnya.</p>}
   </>
  }}/>
 </section>
}
