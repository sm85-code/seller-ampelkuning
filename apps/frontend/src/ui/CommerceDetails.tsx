import type {ReactNode} from 'react'
import type {Row} from '../api'
import {display,formatField,formatWib} from '../format'
import {columns} from '../i18n'
import {ProductPhoto,imageSource} from './ProductPhoto'

export function rowObject(v:unknown):Row{return v&&typeof v==='object'&&!Array.isArray(v)?v as Row:{}}
export function rowArray(v:unknown):Row[]{return Array.isArray(v)?v.filter(x=>x&&typeof x==='object'&&!Array.isArray(x)) as Row[]:[]}
export function shopName(row:Row):string{
 return String(row.shopName||row.platformShopName||row.shopNick||row.shopDisplay||'Nama toko belum tersedia')
}
const fieldLabel=(key:string)=>columns[key]||key.replace(/([a-z])([A-Z])/g,'$1 $2').replace(/_/g,' ').replace(/^./,s=>s.toUpperCase())
export const plainDescription=(v:unknown)=>typeof v==='string'?v.replace(/<\s*br\s*\/?>|<\s*\/\s*(?:p|div|li|h[1-6])\s*>/gi,'\n').replace(/<[^>]*>/g,'').replace(/&nbsp;/gi,' ').replace(/&amp;/gi,'&').replace(/&lt;/gi,'<').replace(/&gt;/gi,'>'):display(v)
export function DataFields({row,keys,currency}:{row:Row;keys?:string[];currency?:unknown}){
 const fields=(keys??Object.keys(row)).filter(k=>row[k]!=null&&row[k]!==''&&(!Array.isArray(row[k])||(row[k] as unknown[]).length>0))
 if(!fields.length)return <p className="muted">Data tidak tersedia.</p>
 return <dl className="data-fields">{fields.map(k=><div key={k}><dt>{fieldLabel(k)}</dt><dd><DataValue field={k} v={row[k]} currency={currency??row.currency}/></dd></div>)}</dl>
}
function DataValue({field,v,currency}:{field:string;v:unknown;currency?:unknown}){
 if(Array.isArray(v))return <div className="data-array">{v.filter(x=>x!=null).map((x,i)=><div key={i}><DataValue field={field} v={x} currency={currency}/></div>)}</div>
 if(v&&typeof v==='object')return <DataFields row={v as Row} currency={currency}/>
 if(/^(imageUrls|imgUrls|images|picUrl|imageUrl|colorThumbnail)$/.test(field)&&imageSource(v))return <ProductPhoto src={v} title="Foto asli produk"/>
 if(/^(description|descriptionEn|notes|shortNotes|shortDescriptionEn)$/.test(field))return <span className="product-description">{plainDescription(v)}</span>
 return <>{formatField(field,v,currency)}</>
}
export function DataSection({title,children,open=false}:{title:string;children:ReactNode;open?:boolean}){
 return <details className="data-section" open={open||undefined}><summary>{title}</summary><div className="data-section-body">{children}</div></details>
}
export function ProductGallery({product,detail}:{product:Row;detail:Row}){
 const pictures=[...['imageUrls','imgUrls','images'].flatMap(k=>Array.isArray(detail[k])?detail[k] as unknown[]:[]),product.picUrl]
 const urls=[...new Set(pictures.map(imageSource).filter((x):x is string=>!!x))]
 const title=String(product.itemTitle??product.title??detail.itemName??detail.productName??'Produk')
 return <div className="product-gallery">{urls.length?<><ProductPhoto key={urls[0]} src={urls[0]} title={title} large/><div className="gallery-thumbnails">{urls.slice(1).map((url,i)=><ProductPhoto key={url} src={url} title={title+' '+(i+2)}/>)}</div></>:<ProductPhoto src={null} title={title} large/>}</div>
}
export function ProductDetail({product,detail,canWrite}:{product:Row;detail:Row;canWrite:boolean}){
 const title=String(product.itemTitle??product.title??detail.itemName??detail.productName??detail.title??'Produk')
 const info=['itemSku','categoryId','cid','brand','brandName','brandId','condition','site','currency','itemStatus','productStatus','status','productTags','sellingFormat','isPreOwned','isNotForSale']
 const descriptions=['description','descriptionEn','notes','shortNotes','shortDescriptionEn','packageContent','packageContentsEn']
 const attributes=['attributeList','productAttributes','subAttributeValueMap','categoryList','saleAttributeConfigList','saleAttributeValueMap','standardiseTierVariation']
 const logistics=['weight','dimension','packageWeight','packageWeightUnit','packageDimensionUnit','packageLength','packageWidth','packageHeight','logisticList','deliveryServices','preOrder','preorderEnable','preorderDays','preOrderType','isCodOpen','itemDangerous','shippingInsuranceRequirement','dangers']
 const variants=['modelList','skus','skuMap','wholesaleList']
 const others=Object.keys(detail).filter(k=>![...info,...descriptions,...attributes,...logistics,...variants,'imageUrls','imgUrls','images','itemName','productName','title','shopId'].includes(k))
 return <section className="product-detail"><ProductGallery product={product} detail={detail}/><h3>{title}</h3><p className="muted">{shopName(product)} · {display(product.platform)} · {display(product.status)}</p>
 <div className="product-metrics"><div><small>Harga</small><strong>{formatField('salePrice',product.salePrice??product.originalPrice??product.price,product.currency)}</strong></div><div><small>Stok</small><strong>{display(product.stock)}</strong></div></div>
 {canWrite&&<button type="button" className="primary" onClick={()=>document.getElementById('edit-price-stock')?.scrollIntoView({block:'start',behavior:'smooth'})}>Edit harga & stok</button>}
 <DataSection title="Identitas & kategori" open><DataFields row={product} keys={['platformItemId','itemNum','breadcrumb','brandName','weight','skuCount']}/><DataFields row={detail} keys={info}/></DataSection>
 <DataSection title="Deskripsi produk"><DataFields row={detail} keys={descriptions}/></DataSection>
 <DataSection title="Kategori, atribut & variasi"><DataFields row={detail} keys={attributes}/></DataSection>
 <DataSection title="Berat, dimensi & pengiriman"><DataFields row={detail} keys={logistics}/></DataSection>
 <DataSection title="Rincian SKU & inventaris marketplace"><DataFields row={detail} keys={variants}/></DataSection>
 <DataSection title="Informasi tambahan marketplace"><DataFields row={detail} keys={others}/></DataSection>
 <p className="muted">Harga dan stok dapat diedit jika diizinkan. Atribut lain ditampilkan dari EasyBoss; edit langsung belum tersedia untuk atribut tanpa kontrak tulis terverifikasi.</p>
 </section>
}
export function ProductListCard({row,action,sku=false}:{row:Row;action?:ReactNode;sku?:boolean}){
 const title=String(sku?(row.skuSubName||row.outerSkuId||'Varian'):row.itemTitle??row.title??'Produk')
 return <article className="product-list-card"><div className="product-list-main"><ProductPhoto key={String(row.picUrl)} src={row.picUrl} title={title}/><div><strong>{title}</strong><small>{sku?display(row.outerSkuId):shopName(row)}</small>{!sku&&<small>{display(row.status)}</small>}</div></div><div className="product-metrics"><div><small>Harga</small><strong>{formatField('salePrice',row.salePrice??row.originalPrice??row.price,row.currency)}</strong></div><div><small>Stok</small><strong>{display(row.stock)}</strong></div></div>{sku&&<DataFields row={row} keys={['platformSkuId','itemSkuId','reservedStock','packageLength','packageWidth','packageHeight','packageWeight']}/>}
 {action&&<div className="actions">{action}</div>}</article>
}
