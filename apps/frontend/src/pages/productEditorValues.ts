import type {Row} from '../api'

const object=(v:unknown):Row=>v!==null&&typeof v==='object'&&!Array.isArray(v)?v as Row:{}
const scalar=(v:unknown):string=>typeof v==='string'||typeof v==='number'?String(v):''
const integer=(v:unknown):string=>{
 const s=scalar(v)
 return /^\d+(?:\.0+)?$/.test(s)?String(Number(s)):''
}
export function editorPackage(detail:Row,platform:string){
 const dimensions=platform==='shopee'?object(detail.dimension):detail
 const pre=object(detail.preOrder)
 const raw=pre.isPreOrder??detail.isPreOrder??detail.preorderEnable
 const enabled=raw===true||raw===1||raw==='Yes'||raw==='1'?true:
  raw===false||raw===0||raw==='No'||raw==='0'?false:null
 return {
  weight:scalar(platform==='shopee'?detail.weight:detail.packageWeight??detail.weight),
  dims:['packageLength','packageWidth','packageHeight'].map(k=>scalar(dimensions[k])),
  enabled,days:scalar(pre.daysToShip??detail.daysToShip??detail.preorderDays),
  cod:detail.isCodOpen===true||detail.isCodOpen===1||detail.isCodOpen==='1'?true:
   detail.isCodOpen===false||detail.isCodOpen===0||detail.isCodOpen==='0'?false:null
 }
}
export function editorSkus(product:Row,detail:Row,platform:string):Row[]{
 const listed=Array.isArray(product.skus)?product.skus as Row[]:[]
 if(platform!=='shopee'||!Array.isArray(detail.modelList))return listed.filter(s=>s.platformSkuId!=null)
 const models=detail.modelList as Row[]
 return models.flatMap(model=>{
  const id=scalar(model.modelId)
  if(!id)return []
  const match=listed.find(s=>scalar(s.platformSkuId)===id)
  if(!match&&!(detail.hasModel===false&&models.length===1&&id==='0'))return []
  const price=object(model.priceInfo),stock=object(model.stockInfo)
  return [{...match,platformSkuId:id,outerSkuId:model.modelSku??match?.outerSkuId,
   skuSubName:match?.skuSubName??model.name??(id==='0'?'Produk utama':id),
   originalPrice:price.originalPrice??match?.originalPrice,
   salePrice:price.currentPrice??match?.salePrice,
   stock:stock.currentStock??match?.stock}]
 })
}
export function skuValues(sku:Row|undefined){
 return {price:integer(sku?.originalPrice??sku?.salePrice),stock:integer(sku?.stock)}
}
export function editorFieldSummary(field:string,detail:Row,product:Row,platform:string):string{
 const pkg=editorPackage(detail,platform)
 const known=(v:string)=>v||'Belum tersedia'
 if(field==='weight')return pkg.weight?pkg.weight+' kg':'Belum tersedia'
 if(field==='dims')return pkg.dims.every(Boolean)?pkg.dims.join(' × ')+' cm':'Belum tersedia'
 if(field==='preorder'||field==='cod'){
  const enabled=field==='cod'?pkg.cod:pkg.enabled
  return enabled===null?'Belum tersedia':enabled?(field==='preorder'&&pkg.days?'Aktif · '+pkg.days+' hari':'Aktif'):'Nonaktif'
 }
 if(field==='parent_sku')return known(scalar(detail.itemSku))
 if(field==='sku_code')return editorSkus(product,detail,platform).length+' SKU'
 if(field==='variants')return Array.isArray(detail.standardiseTierVariation)?detail.standardiseTierVariation.length+' variasi':'Belum tersedia'
 if(field==='sku_image')return 'Foto pilihan variasi'
 if(field==='logistics')return 'Layanan pengiriman'
 if(field==='brand')return known(scalar(detail.brandName))
 return ''
}

// Lazada detail uses images, while Shopee and TikTok use different fields.
export function editorImages(detail:Row,platform:string,product:Row={}):string[]{
 const raw=platform==='shopee'?detail.imageUrls:platform==='lazada'?detail.images:detail.imgUrls
 const candidates=Array.isArray(raw)?raw:[]
 const urls=candidates.filter((v):v is string=>{
  if(typeof v!=='string')return false
  try{const u=new URL(v);return u.protocol==='https:'&&!u.username&&!u.password}catch{return false}
 })
 if(urls.length)return [...new Set(urls)]
 const fallback=product.picUrl
 if(typeof fallback==='string'){
  try{const u=new URL(fallback);if(u.protocol==='https:'&&!u.username&&!u.password)return [fallback]}catch{/* invalid URL */}
 }
 return []
}
