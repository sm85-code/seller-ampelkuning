import {render,screen,fireEvent,waitFor,cleanup,within} from '@testing-library/react'
import {afterEach,expect,it,vi} from 'vitest'
import {BillingAdmin,BillingCustomer} from './pages/Billing'
import {Layanan,Pelanggan} from './pages/Layanan'
import type {User} from './api'
const service={status:'legacy',stored_status:'legacy',plan_id:'standard',ends_at:null,modules:['orders','products'],overrides:{}}
const customer={id:'A',email:'synthetic@example.invalid',full_name:'Pelanggan Uji',active:true,role:'account_admin',accounts:[],service}
const plan={id:'standard',name:'Standar',active:true}
const invoice={id:'00000000-0000-4000-8000-000000000001',number:'INV-TEST',customer_id:'A',plan_id:'standard',plan_name:'Standar',amount_idr:125000,period_start:'2026-12-24',period_end:'2027-01-22',due_date:'2026-12-24',status:'unpaid',revision:1,created_at:'2026-12-23T17:00:00Z',paid_at:null,payment_note:'',service_applied_at:null,overdue:false}
const json=(v:unknown,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals()})
it('manually marks paid and unpaid independently of service, with explicit activation',async()=>{
 let row={...invoice};const writes:{path:string;body:Record<string,unknown>}[]=[]
 vi.spyOn(window,'confirm').mockReturnValue(true)
 vi.stubGlobal('fetch',vi.fn(async(path:string,init:RequestInit)=>{
  if(init.body){const body=JSON.parse(String(init.body));writes.push({path,body});if(path.endsWith('/payment'))row={...row,status:body.status,revision:row.revision+1,payment_note:body.payment_note};if(path.endsWith('/activate'))row={...row,revision:row.revision+1,service_applied_at:'2026-12-24T00:00:00Z' as never};return json(row)}
  if(path.endsWith('/config'))return json({payment_instructions:'',rates:{standard:{amount_idr:125000,period_days:30}}})
  if(path.endsWith('/service-plans'))return json([plan])
  if(path.endsWith('/customers'))return json([customer])
  return json({items:[row],total:1,page:1,page_size:20})
 }))
 render(<BillingAdmin/>)
 await screen.findByText('INV-TEST')
 fireEvent.change(screen.getByLabelText('Status Pembayaran'),{target:{value:'paid'}})
 fireEvent.click(screen.getByRole('button',{name:'Simpan Verifikasi Manual'}))
 const activate=await screen.findByRole('button',{name:'Aktifkan / Perpanjang Layanan'})
 expect(writes).toEqual([{path:'/api/admin/billing/invoices/'+invoice.id+'/payment',body:{revision:1,status:'paid',payment_note:''}}])
 fireEvent.click(activate)
 await waitFor(()=>expect(writes[1]?.path).toMatch(/\/activate$/))
 await screen.findByText(/Layanan Diterapkan/)
 fireEvent.change(screen.getByLabelText('Status Pembayaran'),{target:{value:'unpaid'}})
 fireEvent.click(screen.getByRole('button',{name:'Simpan Verifikasi Manual'}))
 expect(await screen.findByText(/Verifikasi dikoreksi/)).toBeInTheDocument()
 expect(writes[2].body.status).toBe('unpaid')
 expect(writes.filter(x=>x.path.endsWith('/activate'))).toHaveLength(1)
})
it('prefills an explicitly configured rate but allows a different amount and period',async()=>{
 const writes:{path:string;body:Record<string,unknown>}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string,init:RequestInit)=>{
  if(init.body){writes.push({path,body:JSON.parse(String(init.body))});return json(invoice,201)}
  if(path.endsWith('/config'))return json({payment_instructions:'',rates:{standard:{amount_idr:125000,period_days:30}}})
  if(path.endsWith('/service-plans'))return json([plan])
  if(path.endsWith('/customers'))return json([customer])
  return json({items:[],total:0,page:1,page_size:20})
 }))
 render(<BillingAdmin/>)
 fireEvent.click(screen.getByRole('button',{name:'Buat Tagihan Manual'}))
 fireEvent.change(await screen.findByLabelText('Pelanggan'),{target:{value:'A'}})
 expect(screen.getByLabelText('Nominal Tagihan (Rp)')).toHaveValue(125000)
 fireEvent.change(screen.getByLabelText('Nominal Tagihan (Rp)'),{target:{value:'100000'}})
 fireEvent.change(screen.getByLabelText('Awal Periode (WIB)'),{target:{value:'2026-12-24'}})
 expect(screen.getByLabelText('Akhir Periode (Inklusif, WIB)')).toHaveValue('2027-01-22')
 fireEvent.change(screen.getByLabelText('Jatuh Tempo (WIB)'),{target:{value:'2026-12-25'}})
 fireEvent.click(screen.getByRole('button',{name:'Buat Tagihan'}))
 await waitFor(()=>expect(writes).toHaveLength(1))
 expect(writes[0].body).toMatchObject({customer_id:'A',plan_id:'standard',amount_idr:100000,period_start:'2026-12-24',period_end:'2027-01-22',due_date:'2026-12-25'})
 expect(typeof writes[0].body.id).toBe('string')
})
it('shows customer invoices and instructions read only',async()=>{
 const fetch=vi.fn(async(path:string)=>json({items:[invoice],total:1,page:1,page_size:20,payment_instructions:'Hubungi pengurus',service}))
 vi.stubGlobal('fetch',fetch)
 render(<BillingCustomer/>)
 expect(await screen.findByText('INV-TEST')).toBeInTheDocument()
 expect(screen.getByText('Hubungi pengurus')).toBeInTheDocument()
 expect(screen.getByText('Rp125.000')).toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Simpan Verifikasi Manual'})).not.toBeInTheDocument()
 expect(fetch.mock.calls[0][0]).toMatch(/^\/api\/billing\/me\?/)
})
it('copies exact commercial transfer amounts and confirms transfer without marking paid',async()=>{
 const writeText=vi.fn(async()=>{});Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}})
 const row={...invoice,plan_id:'starter',plan_name:'Starter',amount_idr:99001,base_amount_idr:99000,unique_code:1,duration_months:1,payment_status:'unpaid'}
 const settings={bank_name:'BCA',bank_account:'1234567890',bank_holder:'Uji',whatsapp:'081234567890',discount_3:10,discount_6:15,annual_free_months:2}
 const writes:unknown[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string,init?:RequestInit)=>{
  if(path.endsWith('/transfer')){writes.push(JSON.parse(String(init?.body)));return json({...row,payment_status:'verifying',revision:2})}
  return json({items:[row],total:1,page:1,page_size:20,commercial_settings:settings,customer_name:'Pelanggan Uji',service})
 }))
 render(<BillingCustomer/>)
 await screen.findByText('INV-TEST')
 expect(screen.getByText('Rp99.001')).toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Salin Nomor Rekening'}))
 fireEvent.click(screen.getByRole('button',{name:'Salin Nominal'}))
 await waitFor(()=>expect(writeText.mock.calls).toEqual([['1234567890'],['99001']]))
 const url=new URL(screen.getByRole('link',{name:'Konfirmasi via WhatsApp'}).getAttribute('href')!)
 expect(url.pathname).toBe('/6281234567890')
 expect(url.searchParams.get('text')).toContain('INV-TEST')
 expect(url.searchParams.get('text')).toContain('Rp99.001')
 fireEvent.click(screen.getByRole('button',{name:'Saya Sudah Transfer'}))
 await waitFor(()=>expect(screen.getByRole('button',{name:'Menunggu Verifikasi'})).toBeDisabled())
 expect(writes).toEqual([{revision:1}])
})

it('requires explicit VIP package confirmation and displays the configured transfer account',async()=>{
 const vip={...service,status:'vip',stored_status:'vip',plan_id:'vip'}
 const settings={bank_name:'BCA',bank_account:'1234567890',bank_holder:'Uji',whatsapp:'081234567890',discount_3:10,discount_6:15,annual_free_months:2}
 const catalog={plans:[{id:'starter',name:'Starter',modules:['orders'],staff_limit:0,monthly_idr:99000,totals:{'1':99000,'3':267300,'6':504900,'12':990000}}],trial_days:14,discount_3:10,discount_6:15,annual_free_months:2,bank_name:'BCA',whatsapp:'081234567890'}
 const writes:unknown[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string,init?:RequestInit)=>{
  if(init?.method==='POST'){writes.push(JSON.parse(String(init.body)));return json({id:'test'},201)}
  if(path.includes('/service/me'))return json(vip)
  if(path.includes('/billing/catalog'))return json(catalog)
  return json({commercial_settings:settings})
 }))
 const go=vi.fn()
 render(<Layanan user={{...customer,role:'account_admin',service:{...vip,started_at:null,trial_started_at:null,trial_ends_at:null}} as User} go={go}/>)
 fireEvent.click(await screen.findByRole('button',{name:'Pilih Paket'}))
 const dialog=screen.getByRole('dialog',{name:'Konfirmasi Pilihan Paket'})
 expect(within(dialog).getByText(/Akun VIP/)).toBeInTheDocument()
 expect(within(dialog).getByText(/BCA · 1234567890/)).toBeInTheDocument()
 expect(writes).toHaveLength(0)
 fireEvent.click(within(dialog).getByRole('button',{name:'Batal'}))
 expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Pilih Paket'}))
 fireEvent.click(screen.getByRole('button',{name:'Konfirmasi & Buat Tagihan'}))
 await waitFor(()=>expect(go).toHaveBeenCalledWith('billing'))
 expect(writes).toEqual([{plan_id:'starter',duration_months:1}])
})
it('cancels only after confirmation and removes the invoice from customer history',async()=>{
 const settings={bank_name:'BCA',bank_account:'1234567890',bank_holder:'Uji',whatsapp:'081234567890',discount_3:10,discount_6:15,annual_free_months:2}
 const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
 const writes:unknown[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string,init?:RequestInit)=>{
  if(path.endsWith('/cancel')){writes.push(JSON.parse(String(init?.body)));return json({...invoice,status:'cancelled',payment_status:'cancelled',revision:2})}
  return json({items:writes.length?[]:[invoice],total:writes.length?0:1,page:1,page_size:20,commercial_settings:settings,service})
 }))
 render(<BillingCustomer/>)
 const cancel=await screen.findByRole('button',{name:'Batalkan Tagihan'})
 fireEvent.click(cancel)
 expect(writes).toHaveLength(0)
 fireEvent.click(cancel)
 expect(await screen.findByText('Belum Ada Tagihan.')).toBeInTheDocument()
 expect(screen.queryByText('INV-TEST')).not.toBeInTheDocument()
 expect(screen.queryByText('Dibatalkan')).not.toBeInTheDocument()
 expect(screen.getByText(/0 tagihan/i)).toBeInTheDocument()
 expect(confirm).toHaveBeenCalledTimes(2)
 expect(writes).toEqual([{revision:1}])
 expect(screen.queryByRole('button',{name:'Saya Sudah Transfer'})).not.toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Batalkan Tagihan'})).not.toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Muat Ulang'}))
 expect(await screen.findByText('Belum Ada Tagihan.')).toBeInTheDocument()
})
it('refills a page after cancellation and moves back when the last page disappears',async()=>{
 vi.spyOn(window,'confirm').mockReturnValue(true)
 let rows=Array.from({length:22},(_,i)=>({...invoice,id:'test-'+i,number:'INV-'+i}))
 const reads:number[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>{
  if(path.endsWith('/cancel')){
   const id=path.split('/').at(-2)
   rows=rows.filter(r=>r.id!==id)
   return json({status:'cancelled'})
  }
  const page=Number(new URL(path,'https://example.invalid').searchParams.get('page'))
  reads.push(page)
  return json({items:rows.slice((page-1)*20,page*20),total:rows.length,page,page_size:20,service})
 }))
 render(<BillingCustomer/>)
 await screen.findByText('INV-0')
 fireEvent.click(screen.getAllByRole('button',{name:'Batalkan Tagihan'})[0])
 await screen.findByText('INV-20')
 expect(screen.queryByText('INV-0')).not.toBeInTheDocument()
 expect(screen.getByText(/21 tagihan/i)).toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Berikutnya'}))
 await screen.findByText('INV-21')
 fireEvent.click(screen.getByRole('button',{name:'Batalkan Tagihan'}))
 await screen.findByText('INV-1')
 expect(screen.queryByText('INV-21')).not.toBeInTheDocument()
 expect(screen.getByText(/Halaman 1.*20 tagihan/i)).toBeInTheDocument()
 expect(screen.getByRole('button',{name:'Berikutnya'})).toBeDisabled()
 expect(reads).toEqual([1,1,2,1])
})


it('shows only implemented modules in plan and customer editors and preserves VIP policy',async()=>{
 const active=['home','stores','orders','products','reports','collect_box','staff','activity','sync','automation']
 const legacy=['warehouse','inventory','purchases','finance','erp']
 const all=[...active,...legacy]
 const plans=['starter','bisnis','pro','vip'].map(id=>({id,name:id==='vip'?'VIP':id[0].toUpperCase()+id.slice(1),active:true,modules:all,staff_limit:id==='starter'?0:null}))
 const oldCustomer={...customer,service:{...service,plan_id:'bisnis',started_at:null,trial_started_at:null,trial_ends_at:null,modules:all,overrides:{warehouse:true,orders:true}}}
 const writes:{path:string;body:Record<string,unknown>}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string,init:RequestInit)=>{
  if(init.body){writes.push({path,body:JSON.parse(String(init.body))});return json({})}
  if(path.endsWith('/service-config'))return json({trial_days:14,core_modules:active.slice(0,-1),optional_modules:['automation',...legacy]})
  if(path.endsWith('/service-plans'))return json(plans)
  if(path.endsWith('/customers'))return json([oldCustomer])
  if(path.endsWith('/service/me'))return json(oldCustomer.service)
  if(path.endsWith('/billing/catalog'))return json({plans:[],trial_days:14})
  return json({})
 }))
 render(<Pelanggan/>)
 await screen.findByRole('option',{name:'Starter'})
 for(const id of ['starter','bisnis','pro']){
  fireEvent.change(screen.getByLabelText('Pilih Paket'),{target:{value:id}})
  const group=screen.getByRole('group',{name:'Modul'})
  expect(within(group).getAllByRole('checkbox')).toHaveLength(10)
  expect(within(group).getByRole('checkbox',{name:'Proses Otomatis Pesanan'})).toBeChecked()
  fireEvent.click(screen.getByRole('button',{name:'Simpan Paket'}))
  await waitFor(()=>expect(writes.some(w=>w.path.endsWith('/'+id))).toBe(true))
  expect(writes.find(w=>w.path.endsWith('/'+id))?.body.modules).toEqual(active)
  await screen.findByText('Perubahan disimpan.')
 }
 fireEvent.change(screen.getByLabelText('Pilih Paket'),{target:{value:'vip'}})
 expect(screen.getByText(/VIP dikelola sistem/)).toBeInTheDocument()
 expect(within(screen.getByRole('group',{name:'Modul Aktif'})).getByText('Proses Otomatis Pesanan')).toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Simpan Paket'})).not.toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Pilih Pelanggan'),{target:{value:'A'}})
 const scope=screen.getByRole('group',{name:'Akses Khusus Pelanggan'})
 expect(within(scope).getAllByRole('combobox')).toHaveLength(10)
 expect(within(scope).getByLabelText('Pesanan')).toHaveValue('true')
 expect(screen.queryByText(/Gudang|Persediaan|Pembelian|Keuangan \(rencana\)|ERP \(tidak/)).not.toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Simpan Layanan'}))
 await waitFor(()=>expect(writes.some(w=>w.path.endsWith('/customers/A'))).toBe(true))
 expect(writes.find(w=>w.path.endsWith('/customers/A'))?.body.overrides).toEqual({orders:true})
 cleanup()
 render(<Layanan user={oldCustomer as User} go={vi.fn()}/>)
 expect(screen.getByText('Proses Otomatis Pesanan')).toBeInTheDocument()
 for(const id of legacy)expect(screen.queryByText(id,{exact:true})).not.toBeInTheDocument()
})
