export const orderPeriods={all:'Semua Waktu',today:'Hari Ini',last7:'7 Hari Terakhir',last30:'30 Hari Terakhir',month:'Bulan Ini',custom:'Rentang Kustom'} as const
export type OrderPeriodKey=keyof typeof orderPeriods
export type OrderPeriod={period:OrderPeriodKey;from:string;to:string}
export const emptyOrderPeriod:OrderPeriod={period:'all',from:'',to:''}

function wibToday(){
 const parts=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Jakarta',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date())
 return ['year','month','day'].map(key=>parts.find(p=>p.type===key)?.value).join('-')
}
export function chooseOrderPeriod(period:OrderPeriodKey,previous:OrderPeriod):OrderPeriod{
 if(period==='all')return {...emptyOrderPeriod}
 const today=wibToday()
 if(period==='custom')return {period,from:previous.from||today,to:previous.to||today}
 const first=new Date(today+'T00:00:00Z')
 if(period==='last7')first.setUTCDate(first.getUTCDate()-6)
 if(period==='last30')first.setUTCDate(first.getUTCDate()-29)
 if(period==='month')first.setUTCDate(1)
 return {period,from:first.toISOString().slice(0,10),to:today}
}
export const defaultOrderPeriod=()=>chooseOrderPeriod("last7",emptyOrderPeriod)
// Operational queues must not silently hide older unfinished orders.
export const defaultOrderPeriodForTab=(tab:string)=>
 ['waitProcess','waitShip','waitReceiverConfirm','submitPlatform'].includes(tab)?{...emptyOrderPeriod}:defaultOrderPeriod()
export function validOrderPeriod(value:OrderPeriod){
 return value.period==='all'||(/^\d{4}-\d{2}-\d{2}$/.test(value.from)&&/^\d{4}-\d{2}-\d{2}$/.test(value.to)&&value.from<=value.to&&value.to<'9999-12-31')
}
export function orderPeriodParams(value:OrderPeriod):Record<string,string>{
 if(value.period==='all')return {}
 return value.period==='custom'?{period:'custom',date_from:value.from,date_to:value.to}:{period:value.period}
}
export function orderPeriodLabel(value:OrderPeriod){
 const format=(v:string)=>v.split('-').reverse().join('/')
 return value.period==='custom'?format(value.from)+' – '+format(value.to):orderPeriods[value.period]
}
export function OrderPeriodFields({value,onChange}:{value:OrderPeriod;onChange:(v:OrderPeriod)=>void}){
 return <div className="order-period-fields">
  <label>Periode<select value={value.period} onChange={e=>onChange(chooseOrderPeriod(e.target.value as OrderPeriodKey,value))}>{Object.entries(orderPeriods).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
  <div className="order-period-dates">
   <label>Dari Tanggal<input type="date" value={value.from} onChange={e=>onChange({...value,period:'custom',from:e.target.value})}/></label>
   <label>Sampai Tanggal<input type="date" value={value.to} min={value.from||undefined} onChange={e=>onChange({...value,period:'custom',to:e.target.value})}/></label>
  </div>
  <p className="muted">Berdasarkan tanggal pesan (WIB), termasuk tanggal awal dan akhir.</p>
  {!validOrderPeriod(value)&&<p role="alert" className="notice">Isi kedua tanggal dan pastikan rentangnya valid.</p>}
 </div>
}
