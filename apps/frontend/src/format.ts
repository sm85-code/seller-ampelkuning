import {translations} from './i18n'
import {courierText} from './ui/trackingText'
export function sourceDate(input:unknown):Date{
 const n=typeof input==='number'||(typeof input==='string'&&/^\d{9,13}$/.test(input))?Number(input):NaN
 // EasyBoss's space-separated wall clock is UTC+8 (confirmed against ERP);
 // ISO values without a zone retain the pre-existing UTC contract.
 const iso=typeof input==='string'&&/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(input)?input.replace(' ','T')+'+08:00':typeof input==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(input)?input+'Z':input
 return Number.isFinite(n)?new Date(Math.abs(n)<1e12?n*1000:n):new Date(typeof iso==='string'?iso:NaN)
}
export function formatWib(input:unknown):string{
 const date=sourceDate(input)
 if(!Number.isFinite(date.getTime()))return '—'
 const parts=new Intl.DateTimeFormat('id-ID',{timeZone:'Asia/Jakarta',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(date)
 const get=(key:string)=>parts.find(x=>x.type===key)?.value||''
 return `${get('day')} ${get('month')} ${get('year')}, ${get('hour')}:${get('minute')} WIB`
}
export function formatRupiah(input:unknown){
 let raw=typeof input==='string'?input.trim():input
 if(typeof raw==='string'&&/^Rp\s*/i.test(raw)){
  let value=raw.replace(/^Rp\s*/i,'')
  if(/^-?\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(value))value=value.replace(/\./g,'').replace(',','.')
  else if(/^-?\d+,\d{1,2}$/.test(value))value=value.replace(',','.')
  raw=value
 }
 const n=typeof raw==='number'||(typeof raw==='string'&&/^-?\d+(\.\d+)?$/.test(raw))?Number(raw):NaN
 return Number.isFinite(n)?'Rp'+n.toLocaleString('id-ID',{maximumFractionDigits:2}):'—'
}
export function formatChange(kind:unknown,input:unknown):string{
 if(input!==null&&typeof input==='object'&&!Array.isArray(input))return Object.entries(input).map(([sku,v])=>'SKU '+sku+': '+formatChange(kind,v)).join(' · ')
 if(kind==='price')return formatRupiah(input)
 if(kind==='stock'&&(typeof input==='number'||typeof input==='string'&&/^\d+$/.test(input)))return Number(input).toLocaleString('id-ID')
 return display(input)
}
export function display(input:unknown):string{
 if(input==null)return '—'
 if(typeof input==='boolean')return input?'Ya':'Tidak'
 if(typeof input==='number')return input.toLocaleString('id-ID')
 if(typeof input==='string')return translations[input]||input
 if(Array.isArray(input))return input.map(display).join(' · ')
 if(typeof input==='object')return Object.values(input).map(display).join(' · ')
 return '—'
}
export function formatField(key:string,input:unknown,currency?:unknown){
 if(/(?:Id|ID|SkuId|Channel)$/.test(key)&&input!=null&&(typeof input==='number'||typeof input==='string'))return String(input)
 if(key==='countryName')return display(input)
 if(/^(logisticsCompany|shippingMethod)$/.test(key))return courierText(input)
 if(/^(weight|packageWeight)$/.test(key)&&input!=null&&input!==''){
  const n=Number(input)
  return Number.isFinite(n)?n.toLocaleString('id-ID',{maximumFractionDigits:4}):display(input)
 }
 if(/^(gmt|created_at|last_login_at|reviewed_at|generated_at|label_printed_at|seller_printed_at|createTime|updateTime)/.test(key))return formatWib(input)
 if(['actualShippingCost','finalShippingFee'].includes(key)&&(!currency||currency==='IDR'))return formatRupiah(typeof input==='number'||typeof input==='string'&&/^-?\d+(\.\d+)?$/.test(input)?Math.abs(Number(input)):input)
 if(/^(discountedAmount|finalShippingFee|sellerOrderProcessingFee|sellerReturnRefundAmount|sellerCoinCashBack|shippingFeeRebate|coin|voucher|voucherSeller|sellerRebate|insurancePremium|buyerServiceFee|vat|hasSettleAmount|shippingFee|actualProductPaidPrice)$/i.test(key)&&(!currency||currency==='IDR'))return formatRupiah(input)
 if(/^(price|salePrice|originalPrice|discountedPrice|currentPrice|orderAmount|productAmount|payAmount|escrowAmount|refundAmount|discountAmount|commissionFee|actualShippingCost|estimatedShippingFee|buyerPaidShippingFee|settlementAmount|totalAmount|buyerTotalAmount|sellerDiscount|platformDiscount|affiliateCommission|platformCommission|paymentFee|salesFee|flatFee|serviceFee|sellerTransactionFee|exchanged.*(?:Amount|Profit).*)$/i.test(key)&&(!currency||currency==='IDR'))return formatRupiah(input)
 return display(input)
}

export const planLabel=(name:string)=>name==='Order & Product Management'?'Pengelolaan Pesanan dan Produk':name
