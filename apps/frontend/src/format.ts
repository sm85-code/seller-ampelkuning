import {translations} from './i18n'
export function formatWib(input:unknown):string{
 if(input==null||input==='')return '—'
 const n=typeof input==='number'||(typeof input==='string'&&/^\d{9,13}$/.test(input))?Number(input):NaN
 const iso=typeof input==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(input)?input+'Z':input
 const date=Number.isFinite(n)?new Date(Math.abs(n)<1e12?n*1000:n):new Date(typeof iso==='string'?iso:NaN)
 if(!Number.isFinite(date.getTime()))return '—'
 const parts=new Intl.DateTimeFormat('id-ID',{timeZone:'Asia/Jakarta',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(date)
 const get=(key:string)=>parts.find(x=>x.type===key)?.value||''
 return `${get('day')} ${get('month')} ${get('year')}, ${get('hour')}:${get('minute')} WIB`
}
export function formatRupiah(input:unknown){const n=typeof input==='number'||(typeof input==='string'&&input.trim())?Number(input):NaN;return Number.isFinite(n)?'Rp'+n.toLocaleString('id-ID'):'—'}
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
 if(/^(gmt|created_at|last_login_at|reviewed_at|generated_at)/.test(key))return formatWib(input)
 if(/^(price|salePrice|originalPrice|orderAmount|exchanged.*Amount.*)$/.test(key)&&(!currency||currency==='IDR'))return formatRupiah(input)
 return display(input)
}
