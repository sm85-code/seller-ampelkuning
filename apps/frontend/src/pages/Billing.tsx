import {ResponsiveFilters} from '../ui/ResponsiveFilters'
import {useEffect,useRef,useState,type FormEvent} from 'react'
import {api,err,query,type User,type Service} from '../api'
import {Alert,Panel} from '../App'
import {planLabel} from '../format'
import {formatRupiah,formatWib} from '../format'
import {useOnline,notify} from '../ui/Feedback'
type Invoice={id:string;number:string;customer_id:string;plan_id:string;plan_name:string;amount_idr:number;period_start:string;period_end:string;due_date:string;status:'paid'|'unpaid';revision:number;created_at:string;paid_at:string|null;payment_note:string;service_applied_at:string|null;overdue:boolean}
type Rate={amount_idr:number;period_days:number}
type Config={payment_instructions:string;rates:Record<string,Rate>}
type Plan={id:string;name:string;active:boolean}
type Customer=User&{service:Service}
type Result={items:Invoice[];total:number;page:number;page_size:number;payment_instructions?:string;service?:Service}
const pageSize=20
function dayLabel(value:string){return new Intl.DateTimeFormat('id-ID',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(value+'T00:00:00Z'))}
function datePlus(value:string,days:number){const d=new Date(value+'T00:00:00Z');if(!Number.isFinite(d.getTime()))return '';d.setUTCDate(d.getUTCDate()+days);return d.toISOString().slice(0,10)}
function InvoiceInfo({invoice}:{invoice:Invoice}){
 return <><div className="summary-heading"><strong>{invoice.number}</strong><span className={'status-badge '+(invoice.status==='paid'?'status-completed':'status-to_process')}>{invoice.status==='paid'?'Lunas':invoice.overdue?'Belum lunas · Lewat jatuh tempo':'Belum lunas'}</span></div>
 <p>{invoice.plan_name} · <strong>{formatRupiah(invoice.amount_idr)}</strong></p><p>Periode: {dayLabel(invoice.period_start)} – {dayLabel(invoice.period_end)}</p><p>Jatuh tempo: {dayLabel(invoice.due_date)}</p>
 {invoice.paid_at&&<p>Verifikasi lunas: {formatWib(invoice.paid_at)}</p>}{invoice.service_applied_at&&<p>Layanan diterapkan: {formatWib(invoice.service_applied_at)}</p>}{invoice.payment_note&&<p className="muted">{invoice.payment_note}</p>}</>
}
function InvoiceEditor({invoice,customer,mutate}:{invoice:Invoice;customer:string;mutate:(path:string,method:string,body:unknown)=>Promise<boolean>}){
 const [status,setStatus]=useState(invoice.status),[note,setNote]=useState(invoice.payment_note),[busy,setBusy]=useState(false)
 const online=useOnline()
 const path='/admin/billing/invoices/'+encodeURIComponent(invoice.id)
 async function submit(e:FormEvent){e.preventDefault();if(!online||busy||!window.confirm('Simpan status pembayaran manual? Masa aktif tidak berubah otomatis.'))return;setBusy(true);try{await mutate(path+'/payment','PATCH',{revision:invoice.revision,status,payment_note:note})}finally{setBusy(false)}}
 async function activate(){if(!online||busy||!window.confirm('Terapkan tagihan lunas ini ke masa aktif pelanggan?'))return;setBusy(true);try{await mutate(path+'/activate','POST',{revision:invoice.revision})}finally{setBusy(false)}}
 return <section className="invoice-card"><p className="muted">{customer}</p><InvoiceInfo invoice={invoice}/><form onSubmit={submit}>
 <label>Status Pembayaran<select value={status} onChange={e=>setStatus(e.target.value as Invoice['status'])}><option value="unpaid">Belum lunas</option><option value="paid">Lunas</option></select></label>
 <label>Catatan Pembayaran (terlihat Pelanggan)<textarea value={note} maxLength={1000} onChange={e=>setNote(e.target.value)}/></label>
 <button className="primary" disabled={!online||busy||status===invoice.status&&note===invoice.payment_note}>Simpan verifikasi manual</button></form>
 {invoice.status==='paid'&&!invoice.service_applied_at&&<button className="quiet" disabled={!online||busy} onClick={()=>void activate()}>Aktifkan / perpanjang layanan</button>}
 {invoice.service_applied_at&&invoice.status==='unpaid'&&<p className="notice">Verifikasi dikoreksi. Masa aktif tetap mengikuti pengaturan layanan; ubah secara eksplisit bila diperlukan.</p>}</section>
}
function NewInvoice({customers,plans,rates,mutate}:{customers:Customer[];plans:Plan[];rates:Record<string,Rate>;mutate:(path:string,method:string,body:unknown)=>Promise<boolean>}){
 const [customer,setCustomer]=useState(''),[plan,setPlan]=useState(''),[amount,setAmount]=useState(''),[start,setStart]=useState(''),[end,setEnd]=useState(''),[due,setDue]=useState(''),[busy,setBusy]=useState(false)
 const online=useOnline()
 const request=useRef<{fingerprint:string;id:string}|null>(null)
 function choosePlan(id:string){setPlan(id);const r=rates[id];setAmount(r?String(r.amount_idr):'');if(start&&r)setEnd(datePlus(start,r.period_days-1))}
 function chooseCustomer(id:string){setCustomer(id);const suggested=customers.find(c=>c.id===id)?.service.plan_id;choosePlan(suggested&&plans.some(p=>p.active&&p.id===suggested)?suggested:'')}
 function changeStart(value:string){setStart(value);const r=rates[plan];if(r&&value)setEnd(datePlus(value,r.period_days-1))}
 async function submit(e:FormEvent){e.preventDefault();if(!online||busy||!customer||!plan||amount===''||!start||!end||!due)return;const body={customer_id:customer,plan_id:plan,amount_idr:Number(amount),period_start:start,period_end:end,due_date:due};const fingerprint=JSON.stringify(body);if(request.current?.fingerprint!==fingerprint)request.current={fingerprint,id:crypto.randomUUID()};setBusy(true);try{if(await mutate('/admin/billing/invoices','POST',{id:request.current.id,...body})){request.current=null;setCustomer('');setPlan('');setAmount('');setStart('');setEnd('');setDue('')}}finally{setBusy(false)}}
 return <form onSubmit={submit}><label>Pelanggan<select required value={customer} onChange={e=>chooseCustomer(e.target.value)}><option value="">Pilih pelanggan disetujui</option>{customers.filter(c=>c.service.stored_status!=='pending').map(c=><option value={c.id} key={c.id}>{c.full_name} · {c.email}</option>)}</select></label>
 <label>Paket Tagihan<select required value={plan} onChange={e=>choosePlan(e.target.value)}><option value="">Pilih paket</option>{plans.filter(p=>p.active).map(p=><option key={p.id} value={p.id}>{planLabel(p.name)}</option>)}</select></label>
 <label>Nominal Tagihan (Rp)<input type="number" required min={0} max={1000000000000} step={1} value={amount} onChange={e=>setAmount(e.target.value)}/></label>
 <label>Awal Periode (WIB)<input type="date" required value={start} onChange={e=>changeStart(e.target.value)}/></label>
 <label>Akhir Periode (inklusif, WIB)<input type="date" required min={start||undefined} value={end} onChange={e=>setEnd(e.target.value)}/></label>
 <label>Jatuh Tempo (WIB)<input type="date" required value={due} onChange={e=>setDue(e.target.value)}/></label>
 <p className="muted">Nominal dan periode dapat disesuaikan. Tagihan baru belum lunas; tidak ada penarikan dana otomatis.</p><button className="primary" disabled={!online||busy||!customer||!plan||amount===''||!start||!end||!due}>Buat tagihan</button></form>
}
function RateEditor({plans,config,mutate}:{plans:Plan[];config:Config;mutate:(path:string,method:string,body:unknown)=>Promise<boolean>}){
 const [id,setId]=useState(''),[amount,setAmount]=useState(''),[days,setDays]=useState(''),[busy,setBusy]=useState(false)
 const online=useOnline()
 function select(id:string){setId(id);setAmount(config.rates[id]?String(config.rates[id].amount_idr):'');setDays(config.rates[id]?String(config.rates[id].period_days):'')}
 async function submit(e:FormEvent){e.preventDefault();if(!online||!id||amount===''||days===''||busy)return;setBusy(true);try{await mutate('/admin/billing/rates/'+encodeURIComponent(id),'PUT',{amount_idr:Number(amount),period_days:Number(days)})}finally{setBusy(false)}}
 return <form onSubmit={submit}><label>Paket Tarif<select required value={id} onChange={e=>select(e.target.value)}><option value="">Pilih paket</option>{plans.map(p=><option key={p.id} value={p.id}>{planLabel(p.name)}{config.rates[p.id]?' · '+formatRupiah(config.rates[p.id].amount_idr):' · Belum diatur'}</option>)}</select></label>
 <label>Tarif Paket (Rp)<input required type="number" min={0} max={1000000000000} step={1} value={amount} onChange={e=>setAmount(e.target.value)}/></label>
 <label>Periode Standar (hari)<input required type="number" min={1} max={3660} step={1} value={days} onChange={e=>setDays(e.target.value)}/></label><button className="primary" disabled={!online||busy||!id||amount===''||days===''}>Simpan tarif</button></form>
}
function Pagination({page,total,setPage}:{page:number;total:number;setPage:(n:number)=>void}){
 return <div className="pagination"><button className="quiet" disabled={page===1} onClick={()=>setPage(page-1)}>Sebelumnya</button><span>Halaman {page} · {total} tagihan</span><button className="quiet" disabled={page*pageSize>=total} onClick={()=>setPage(page+1)}>Berikutnya</button></div>
}
export function BillingAdmin(){
 const [config,setConfig]=useState<Config|null>(null),[plans,setPlans]=useState<Plan[]>([]),[customers,setCustomers]=useState<Customer[]>([]),[instructions,setInstructions]=useState(''),[data,setData]=useState<Result|null>(null),[version,setVersion]=useState(0),[page,setPage]=useState(1),[customer,setCustomer]=useState(''),[status,setStatus]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 useEffect(()=>{const c=new AbortController();Promise.all([api<Config>('/admin/billing/config','GET',undefined,c.signal),api<Plan[]>('/admin/service-plans','GET',undefined,c.signal),api<Customer[]>('/admin/customers','GET',undefined,c.signal)]).then(([cfg,p,u])=>{if(!c.signal.aborted){setConfig(cfg);setPlans(p);setCustomers(u);setInstructions(cfg.payment_instructions)}}).catch(e=>{if(!c.signal.aborted)setError(err(e))});return()=>c.abort()},[version])
 useEffect(()=>{const c=new AbortController();setData(null);api<Result>('/admin/billing/invoices'+query({customer_id:customer,status,page,page_size:pageSize}),'GET',undefined,c.signal).then(v=>{if(!c.signal.aborted)setData(v)}).catch(e=>{if(!c.signal.aborted)setError(err(e))});return()=>c.abort()},[version,page,customer,status])
 const online=useOnline()
 async function mutate(path:string,method:string,body:unknown){setError('');if(!online){setError('Anda sedang offline.');return false}try{await api(path,method,body);notify('Perubahan billing disimpan.');setVersion(v=>v+1);return true}catch(e){setError(err(e));return false}}
 async function saveInstructions(e:FormEvent){e.preventDefault();if(!online||busy)return;setBusy(true);try{await mutate('/admin/billing/config','PUT',{payment_instructions:instructions})}finally{setBusy(false)}}
 return <><Alert message={error}/><Panel title="Ketentuan Pembayaran"><p>Super Admin memutuskan status lunas atau belum lunas. Tidak ada payment gateway. Verifikasi pembayaran tidak mengubah masa aktif kecuali Anda menerapkannya secara eksplisit.</p></Panel>
 {config&&<div className="billing-config-grid"><Panel title="Petunjuk Pembayaran"><form onSubmit={saveInstructions}><label>Petunjuk untuk Pelanggan<textarea value={instructions} maxLength={2000} onChange={e=>setInstructions(e.target.value)}/></label><button className="primary" disabled={!online||busy}>Simpan petunjuk</button></form></Panel><Panel title="Tarif Paket"><RateEditor key={version} plans={plans} config={config} mutate={mutate}/></Panel><Panel title="Buat Tagihan"><NewInvoice customers={customers} plans={plans} rates={config.rates} mutate={mutate}/></Panel></div>}
 <Panel title="Daftar Tagihan"><ResponsiveFilters activeCount={Number(!!customer)+Number(!!status)} summary={[customer?customers.find(c=>c.id===customer)?.full_name||customer:"",status?status==="paid"?"Lunas":"Belum lunas":""].filter(Boolean)}><label>Filter Pelanggan<select value={customer} onChange={e=>{setCustomer(e.target.value);setPage(1)}}><option value="">Semua</option>{customers.map(c=><option key={c.id} value={c.id}>{c.full_name} · {c.email}</option>)}</select></label><label>Filter Pembayaran<select value={status} onChange={e=>{setStatus(e.target.value);setPage(1)}}><option value="">Semua</option><option value="paid">Lunas</option><option value="unpaid">Belum lunas</option></select></label></ResponsiveFilters>
 {data?data.items.length===0?<p className="muted">Belum ada tagihan.</p>:<div className="invoice-grid">{data.items.map(i=><InvoiceEditor key={i.id+':'+i.revision} invoice={i} customer={customers.find(c=>c.id===i.customer_id)?.full_name??i.customer_id} mutate={mutate}/>)}</div>:<p role="status">Memuat tagihan…</p>}
 {data&&<Pagination page={page} total={data.total} setPage={setPage}/>}</Panel></>
}
export function BillingCustomer(){
 const [data,setData]=useState<Result|null>(null),[error,setError]=useState(''),[page,setPage]=useState(1),[version,setVersion]=useState(0)
 useEffect(()=>{const c=new AbortController();setData(null);setError('');api<Result>('/billing/me'+query({page,page_size:pageSize}),'GET',undefined,c.signal).then(v=>{if(!c.signal.aborted)setData(v)}).catch(e=>{if(!c.signal.aborted)setError(err(e))});return()=>c.abort()},[page,version])
 return <><Alert message={error}/><Panel title="Pembayaran" action={<button className="quiet" onClick={()=>setVersion(v=>v+1)}>Muat ulang</button>}><p>Verifikasi dilakukan manual oleh Super Admin, tanpa payment gateway.</p>{data?.payment_instructions?<p style={{whiteSpace:'pre-wrap'}}>{data.payment_instructions}</p>:<p className="muted">Hubungi Super Admin untuk petunjuk pembayaran.</p>}{data?.service&&<p>Masa aktif hingga: {formatWib(data.service.ends_at)}</p>}</Panel>
 {data?<><Panel title="Daftar Tagihan">{data.items.length===0?<p className="muted">Belum ada tagihan.</p>:<div className="invoice-grid">{data.items.map(i=><section className="invoice-card" key={i.id}><InvoiceInfo invoice={i}/></section>)}</div>}</Panel><Pagination page={page} total={data.total} setPage={setPage}/></>:<p role="status">Memuat tagihan…</p>}</>
}
