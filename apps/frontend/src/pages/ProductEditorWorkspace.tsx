import type {Account,Row} from '../api'
import {ProductEditorTabs,type ProductSection} from './ProductEditorTabs'
import {ProductActions,ProductTitleActions,ProductAttributeActions} from './Produk'
import {ProductGalleryViewer} from './ProductGalleryViewer'
import {CategoryEditor} from './CategoryEditor'
import {editorImages,editorPackage,editorSkus,skuValues} from './productEditorValues'

export function ProductEditorWorkspace({account,product,detail,platform,status,refresh,initialSection='photos'}:{
 account:Account;product:Row;detail:Row;platform:string;status:string;refresh:()=>void;initialSection?:ProductSection
}){
 if(!account.write_enabled||!account.permissions.products?.includes('write')||status!=='onsale')
  return <p role="alert">Editor tersedia untuk produk aktif dengan izin tulis produk.</p>
 const pkg=editorPackage(detail,platform),skus=editorSkus(product,detail,platform),price=skuValues(skus[0])
 const images=editorImages(detail,platform,product)
 const description=detail.description??detail.notes
 const descriptionSummary=typeof description==='string'?description.replace(/<[^>]*>/g,' ').replace(/&nbsp;/gi,' ').replace(/&amp;/gi,'&').replace(/\s+/g,' ').trim().slice(0,100):''
 const summaries:Partial<Record<ProductSection,string>>={
  photos:images.length?images.length+' foto':'Foto belum tersedia',
  info:String(product.itemTitle??product.title??'Nama belum tersedia'),
  description:descriptionSummary||'Deskripsi belum tersedia',
  variants:skus.length?skus.length+' SKU':'Variasi belum tersedia',
  price:price.price?'Rp '+Number(price.price).toLocaleString('id-ID')+(skus.length>1?' · '+skus.length+' SKU':''):'Harga belum tersedia',
  shipping:pkg.weight?pkg.weight+' kg':'Berat belum tersedia',
  cod:platform==='shopee'?'Tidak tersedia melalui EasyBoss':pkg.cod===null?'Status belum tersedia':pkg.cod?'Aktif':'Nonaktif',
  preorder:pkg.enabled===null?'Status belum tersedia':pkg.enabled?'Aktif'+(pkg.days?' · '+pkg.days+' hari':''):'Nonaktif'
 }
 return <section className="product-editor-workspace" aria-label="Editor Produk">
  <div className="product-editor-context-header"><h2>{String(product.itemTitle??product.title??'Produk')}</h2>
  <p className="product-editor-context">{String(product.shopDisplay??product.shopName??product.shop_name??'')} · {platform}</p></div>
  <ProductEditorTabs initialSection={initialSection} platform={platform} summaries={summaries} render={section=>{
   const common={account,product,platform,status,refresh}
   if(section==='photos'&&platform==='lazada')return <ProductGalleryViewer urls={images}/>
   if(section==='cod'&&platform==='shopee')return <div className="editor-unavailable" role="status"><strong>COD belum dapat diatur di Seller</strong><p>EasyBoss tidak mendukung pembacaan dan perubahan COD Shopee melalui pengaturan ini. Periksa pengaturan COD di Seller Centre Shopee.</p></div>
   if(section==='price')return <ProductActions {...common} detail={detail}/>
   if(section==='category')return <><CategoryEditor {...common} expanded/>{platform==='tiktok'&&<ProductAttributeActions {...common} detail={detail} section={section}/>}</>
   return <>
    {section==='info'&&<ProductTitleActions {...common} expanded/>}
    {section!=='info'&&<ProductAttributeActions {...common} detail={detail} section={section}/>}
    {section==='variants'&&<p className="muted">Nama dan urutan variasi Shopee dapat diubah tanpa mengganti identitas SKU. Penambahan atau penghapusan kombinasi memerlukan editor marketplace yang mendukungnya.</p>}
   </>
  }}/>
 </section>
}
