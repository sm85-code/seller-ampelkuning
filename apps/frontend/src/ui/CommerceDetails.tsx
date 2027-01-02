import {useState,type ReactNode} from 'react'
import {productPriceRange} from '../productPrice'
import type {Row} from '../api'
import {display,formatField,formatWib} from '../format'
import {columns} from '../i18n'
import {ProductPhoto,imageSource} from './ProductPhoto'

export function rowObject(v:unknown):Row{return v&&typeof v==='object'&&!Array.isArray(v)?v as Row:{}}
export function rowArray(v:unknown):Row[]{return Array.isArray(v)?v.filter(x=>x&&typeof x==='object'&&!Array.isArray(x)) as Row[]:[]}
export function shopName(row:Row):string{
 // Directory/platform name is the common field present in orders, products,
 // store listings and tracking. A resolved directory name takes precedence.
 for(const value of [row.shopDisplay,row.platformShopName,row.shopName,row.shopNick]){
  if(typeof value==='string'&&value.trim()&&!value.includes('@'))return value.replace(/\s+/g,' ').trim()
 }
 return 'Nama toko belum tersedia'
}
const fieldLabel=(key:string)=>columns[key]||key.replace(/([a-z])([A-Z])/g,'$1 $2').replace(/_/g,' ').replace(/^./,s=>s.toUpperCase())
export const plainDescription=(v:unknown)=>typeof v==='string'?v.replace(/<\s*br\s*\/?>|<\s*\/\s*(?:p|div|li|h[1-6])\s*>/gi,'\n').replace(/<[^>]*>/g,'').replace(/&nbsp;/gi,' ').replace(/&amp;/gi,'&').replace(/&lt;/gi,'<').replace(/&gt;/gi,'>'):display(v)
export function DataFields({row,keys,currency}:{row:Row;keys?:string[];currency?:unknown}){
 const fields=(keys??Object.keys(row)).filter(k=>row[k]!=null&&String(row[k]).trim()!==''&&(!Array.isArray(row[k])||(row[k] as unknown[]).length>0)&&!(k==='platformSkuId'&&String(row[k])==='0'))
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
 const title=String(product.itemTitle??product.title??detail.itemName??detail.productName??'Produk')
 const info=['itemSku','condition','site','currency','status','productTags','sellingFormat','isPreOwned','isNotForSale']
 const descriptions=['description','descriptionEn','notes','shortNotes','shortDescriptionEn','packageContent','packageContentsEn']
 const attributes=['attributeList','productAttributes','subAttributeValueMap','categoryList','saleAttributeConfigList','saleAttributeValueMap','standardiseTierVariation']
 const logistics=['weight','dimension','packageWeight','packageWeightUnit','packageDimensionUnit','packageLength','packageWidth','packageHeight','logisticList','deliveryServices','preOrder','preorderEnable','preorderDays','preOrderType','isCodOpen','itemDangerous','shippingInsuranceRequirement','dangers']
 const variants=['modelList','skus','skuMap','wholesaleList']
 const brand=rowObject(detail.brand)
 const category=typeof product.breadcrumb==='string'?product.breadcrumb.split('>').map(s=>s.trim()).filter(Boolean):[]
 const skuRows=rowArray(product.skus)
 const dim=rowObject(detail.dimension)
 const length=dim.packageLength??detail.packageLength, width=dim.packageWidth??detail.packageWidth,height=dim.packageHeight??detail.packageHeight
 const unit=detail.packageDimensionUnit==='metric'||product.platform==='shopee'?'cm':detail.packageDimensionUnit==='imperial'?'inci':null
 const weight=detail.packageWeight??detail.weight??product.weight
 const weightUnit=detail.packageWeightUnit==='KILOGRAM'||detail.packageWeightUnit==='kg'||product.platform==='shopee'?'kg':detail.packageWeightUnit==='GRAM'||detail.packageWeightUnit==='g'?'g':detail.packageWeightUnit==='POUND'||detail.packageWeightUnit==='lb'?'lb':null
 const channels=rowArray(detail.logisticList)
 const preorder=rowObject(detail.preOrder)
 const pre=preorder.isPreOrder??detail.isPreOrder??detail.preorderEnable
 const days=preorder.daysToShip??detail.daysToShip??detail.preorderDays
 const otherKeys=Object.keys(detail).filter(k=>![...info,...descriptions,...attributes,...logistics,...variants,'imageUrls','imgUrls','images','itemName','productName','title','shopId'].includes(k))
 const numeric=(x:unknown)=>typeof x==='number'||typeof x==='string'&&/^\d+(\.\d+)?$/.test(x)?Number(x).toLocaleString('id-ID',{maximumFractionDigits:4}):display(x)
 return <section className="product-detail product-workspace"><ProductGallery product={product} detail={detail}/><h3>{title}</h3><p className="muted">{shopName(product)} · {display(product.platform)} · {display(product.status)}</p>
 <div className="product-metrics"><div><small>Harga Jual</small><strong>{productPriceRange(product)}</strong></div><div><small>Total Stok</small><strong>{display(product.stock)}</strong></div></div>
 {canWrite&&<button type="button" className="primary" onClick={()=>document.getElementById('edit-price-stock')?.scrollIntoView({block:'start',behavior:'smooth'})}>Edit harga & stok</button>}
 <DataSection title="Identitas dan Kategori" open>
 <DataFields row={{brandName:product.brandName??detail.brandName??brand.brandName,condition:detail.condition,site:detail.site,currency:detail.currency??product.currency,skuCount:product.skuCount??skuRows.length,status:product.status}}/>
 {category.length>0&&<div className="category-path" aria-label="Kategori Produk">{category.map((s,i)=><span key={i}>{s}</span>)}</div>}
 <DataFields row={detail} keys={info.filter(k=>!['condition','site','currency','status'].includes(k))}/>
 </DataSection>
 <DataSection title="Varian, SKU, Harga dan Stok" open>{skuRows.length?<div className="variant-list">{skuRows.map((s,i)=><div className="variant-row" key={String(s.itemSkuId??s.platformSkuId??i)}><ProductPhoto src={s.picUrl} title={String(s.skuSubName??'Varian')}/><div><strong>{display(s.skuSubName??s.outerSkuId)}</strong><small>SKU: {display(s.outerSkuId??s.platformSkuId)}</small><div className="variant-metrics"><span>{formatField('salePrice',s.salePrice??s.originalPrice,product.currency)}{s.originalPrice!=null&&s.salePrice!=null&&Number(s.originalPrice)!==Number(s.salePrice)&&<small>Normal: {formatField('originalPrice',s.originalPrice,product.currency)}</small>}</span><span>Stok: {display(s.stock)}</span></div></div></div>)}</div>:<p className="muted">Data varian belum tersedia.</p>}</DataSection>
 <DataSection title="Deskripsi Produk"><DataFields row={detail} keys={descriptions}/></DataSection>
 <DataSection title="Kategori, Atribut dan Variasi"><DataFields row={detail} keys={attributes}/></DataSection>
 <DataSection title="Berat, Dimensi dan Pengiriman">
 <div className="logistics-summary"><div><small>Berat</small><strong>{numeric(weight)}{weight!=null&&weightUnit?' '+weightUnit:''}</strong>{weight!=null&&!weightUnit&&<small>Satuan Belum Terverifikasi</small>}</div><div><small>Panjang × Lebar × Tinggi</small><strong>{[length,width,height].map(numeric).join(' × ')}{unit?' '+unit:''}</strong>{!unit&&<small>Satuan Belum Terverifikasi</small>}</div></div>
 {channels.length>0&&<div className="shipping-channel-list">{channels.map((c,i)=><div key={String(c.logisticId??i)}><div><strong>{display(c.logisticName)}</strong>{c.estimatedShippingFee!=null&&<small>{formatField('estimatedShippingFee',c.estimatedShippingFee,product.currency)}</small>}</div><span className={'status-badge '+(c.enabled===true||String(c.enabled)==='1'?'status-completed':'')}>{c.enabled===true||String(c.enabled)==='1'?'Aktif':c.enabled===false||String(c.enabled)==='0'?'Nonaktif':'Tidak diketahui'}</span></div>)}</div>}
 <DataFields row={{isPreOrder:pre,daysToShip:days,itemDangerous:detail.itemDangerous,isCodOpen:detail.isCodOpen}}/>
 <DataSection title="Data Logistik Teknis"><DataFields row={detail} keys={logistics}/></DataSection>
 </DataSection>
 <DataSection title="Rincian SKU dan Inventaris Marketplace"><DataFields row={detail} keys={variants}/></DataSection>
 <DataSection title="Informasi Teknis dan Tambahan Marketplace"><DataFields row={product} keys={['platformItemId','itemId','itemNum','shopId','cid']}/><DataFields row={detail} keys={otherKeys}/></DataSection>
 <p className="muted">Nama produk, harga, stok, deskripsi, berat dan dimensi dapat diedit sesuai kontrak marketplace. Pengaturan tambahan tersedia menurut platform dan izin akun.</p>
 </section>
}
export function ProductListCard({row,action,sku=false}:{row:Row;action?:ReactNode;sku?:boolean}){
 const title=String(sku?(row.skuSubName||row.outerSkuId||'Varian'):row.itemTitle??row.title??'Produk')
 return <article className="product-list-card"><div className="product-list-main"><ProductPhoto key={String(row.picUrl)} src={row.picUrl} title={title}/><div><strong>{title}</strong><small>{sku?display(row.outerSkuId):shopName(row)}</small>{!sku&&<small>{row.platform?display(row.platform)+' · ':''}{display(row.status)}</small>}</div></div><div className="product-metrics"><div><small>Harga</small><strong>{sku?formatField('salePrice',row.salePrice??row.originalPrice??row.price,row.currency):productPriceRange(row)}</strong></div><div><small>{!sku&&!['EasyBoss stock batch','EasyBoss product detail'].includes(String(row.stock_source))?'Stok · Belum Terverifikasi':'Stok'}</small><strong>{display(row.stock)}</strong></div></div>{sku&&<DataFields row={row} keys={['platformSkuId','itemSkuId','reservedStock','packageLength','packageWidth','packageHeight','packageWeight']}/>}
 {action&&<div className="actions">{action}</div>}</article>
}
