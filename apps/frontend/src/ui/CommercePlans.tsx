import {useState} from 'react'
import {formatRupiah} from '../format'
export type Months=1|3|6|12
export type CommercialSettings={bank_name:string;bank_account:string;bank_holder:string;whatsapp:string;discount_3:number;discount_6:number;annual_free_months:number}
export type CommercialPlan={id:string;name:string;modules:string[];staff_limit:number|null;trial_eligible?:boolean;monthly_idr:number;totals:Record<string,number>}
export type Catalog={plans:CommercialPlan[];trial_days:number;discount_3:number;discount_6:number;annual_free_months:number;bank_name:string;whatsapp:string}
export const monthsOptions:Months[]=[1,3,6,12]
export function waLink(number:string,message:string){return 'https://wa.me/'+(number.startsWith('0')?'62'+number.slice(1):number)+'?text='+encodeURIComponent(message)}
export function Check(){return <svg className="commerce-check" viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="m4 10 4 4 8-8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/></svg>}
export function planFeatures(plan:CommercialPlan){
 const modules=new Set(plan.modules),features:string[]=[]
 if(modules.has('home'))features.push('Beranda')
 if(modules.has('orders'))features.push('Pesanan & Cetak Resi Massal','Pelacakan Pengiriman','Notifikasi Pesanan Baru')
 if(modules.has('products'))features.push('Kelola Produk')
 if(modules.has('sync'))features.push('Sinkronisasi Otomatis')
 if(modules.has('automation'))features.push('Proses Otomatis Pesanan')
 if(modules.has('reports'))features.push('Laporan Keuangan & Profit')
 features.push(modules.has('staff')&&plan.staff_limit!==0?plan.staff_limit===null?'Staf Tanpa Batas':'Hingga '+plan.staff_limit+' Akun Staf · Izin per Toko':'1 Akun Pemilik · Tanpa Staf')
 if(plan.id==='pro')features.push('Dukungan Prioritas')
 return features
}
export function DurationSwitch({catalog,months,onChange,annualLabel=false}:{catalog:Catalog;months:Months;onChange:(v:Months)=>void;annualLabel?:boolean}){
 const labels:Record<Months,string>={1:'',3:catalog.discount_3?'Hemat '+catalog.discount_3+'%':'',6:catalog.discount_6?'Hemat '+catalog.discount_6+'%':'',12:catalog.annual_free_months?'Gratis '+catalog.annual_free_months+' Bulan':''}
 return <div className="commerce-duration" role="group" aria-label="Durasi Paket">{monthsOptions.map(m=><button type="button" key={m} aria-pressed={m===months} onClick={()=>onChange(m)}><span>{m===12&&annualLabel?'Tahunan':m+' Bulan'}</span>{labels[m]&&<small>{labels[m]}</small>}</button>)}</div>
}
export function PlanShowcase({catalog,activePlan,onChoose,busy=false,publicView=false}:{catalog:Catalog;activePlan?:string|null;onChoose:(plan:CommercialPlan,months:Months)=>void;busy?:boolean;publicView?:boolean}){
 const [months,setMonths]=useState<Months>(1)
 return <div className="commerce-showcase"><DurationSwitch catalog={catalog} months={months} onChange={setMonths} annualLabel={publicView}/><div className="commerce-plans">{(['starter','bisnis','pro'].flatMap(id=>catalog.plans.filter(p=>p.id===id))).map(plan=>{
 const total=plan.totals[String(months)],monthly=Math.round(total/months),saving=plan.monthly_idr*months-total
 const current=activePlan===plan.id
 return <article key={plan.id} className={'commerce-plan '+(plan.id==='bisnis'?'commerce-plan-featured':'')}><div className="commerce-plan-heading"><h3>{plan.name}</h3>{plan.id==='bisnis'&&<span className="commerce-popular">Paling Populer</span>}</div>
 <p className="commerce-plan-sub">{plan.id==='starter'?'Operasional Toko Sehari-Hari':plan.id==='bisnis'?'Otomasi untuk Operasional Toko':'Kendali Lengkap untuk Tim Besar'}</p>
 <div className="commerce-price">{saving>0&&<del>{formatRupiah(plan.monthly_idr)}/Bulan</del>}<div><strong>{formatRupiah(monthly)}</strong><small>/Bulan</small></div></div>
 <p className="commerce-total">{formatRupiah(total)} / {months} Bulan{saving>0&&<span> · Hemat {formatRupiah(saving)}</span>}</p>
 <button type="button" className={plan.id==='bisnis'?'primary':'quiet'} disabled={busy} onClick={()=>onChoose(plan,months)}>{publicView?((plan.trial_eligible??plan.id!=='pro')?'Coba Gratis '+catalog.trial_days+' Hari':'Pilih Paket'):current?'Perpanjang Paket':'Pilih Paket'}</button>
 <div className="commerce-feature-list">{planFeatures(plan).map(feature=><div key={feature}><Check/><span>{feature}</span></div>)}<div><Check/><span>Tanpa Batas Toko</span></div></div>
 </article>})}</div>{catalog.plans.length===0&&<p className="muted">Paket Belum Tersedia.</p>}</div>
}
