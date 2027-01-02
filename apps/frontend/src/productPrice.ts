import type {Row} from './api'
import {formatField} from './format'

// Match the ERP catalogue's base and maximum SKU price fields.
export function productPriceRange(row:Row):string {
 const base=row.salePrice??row.originalPrice??row.price
 const maximum=row.maxSkuSalePrice??row.maxSkuOriginalPrice
 const numeric=(v:unknown):number=>typeof v==='number'||typeof v==='string'&&/^\d+(\.\d+)?$/.test(v.trim())?Number(v):NaN
 const low=numeric(base),high=numeric(maximum)
 const label=formatField('salePrice',base,row.currency)
 return Number.isFinite(low)&&low>=0&&Number.isFinite(high)&&high>low
  ?label+' – '+formatField('salePrice',maximum,row.currency):label
}
