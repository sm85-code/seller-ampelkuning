import {render,screen,within,waitFor,fireEvent} from '@testing-library/react'
import {describe,it,expect,vi,beforeEach} from 'vitest'
import {Dashboard,Management} from './Pages'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{orders:['read','write']}}
const row={platformOrderSn:'ORDER-A',shopId:'A',platform:'tiktok'}
let calls:{path:string;body?:Record<string,unknown>}[]=[]
let optionData:Record<string,unknown>
const json=(data:unknown)=>new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}})
beforeEach(()=>{
 calls=[];optionData={courier:'JNE',collection_method:'dropoff',supported_methods:['platform_default'],label_available:true};vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  const body=init.body?JSON.parse(String(init.body)):undefined;calls.push({path:input,body})
  if(input.startsWith('/api/dashboard/orders/'))return json({order:row})
  if(input.startsWith('/api/dashboard/orders?'))return json({orders:[row],complete:true,total:1})
  if(input.endsWith('/options'))return json(optionData)
  if(input.endsWith('/arrange'))return json(body?.dry_run?{dry_run:true,intent_token:'synthetic-intent'}:{arranged:true})
  if(input==='/api/admin/accounts')return json([account])
  return json([])
 }))
})
describe('Stage 2A shipping',()=>{
 it('reconciles a stale card from detail and enables label selection without arranging',async()=>{
  const old={...row,platform:'shopee',order_status:'to_process',order_phase:'to_process_easyboss',labelAvailable:false}
  const live={...old,order_status:'to_ship',order_phase:'awaiting_collection',labelAvailable:true,logisticsNo:'TEST-TRACK'}
  vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
   if(input.startsWith('/api/dashboard/orders/'))return json({order:live})
   if(input.startsWith('/api/dashboard/orders?'))return json({orders:[old],complete:true,total:1})
   calls.push({path:input});return json([])
  }))
  render(<Dashboard account={account} menu="orders"/>)
  fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
  expect(await within(await screen.findByRole('dialog',{name:'Detail Pesanan'})).findByRole('button',{name:'Cetak Resi'})).toBeInTheDocument()
  expect(screen.queryByRole('button',{name:'Proses & Atur Pengiriman'})).not.toBeInTheDocument()
  fireEvent.click(within(screen.getByRole('dialog',{name:'Detail Pesanan'})).getByRole('button',{name:'Tutup'}))
  const checkbox=await screen.findByRole('checkbox',{name:'Pilih resi ORDER-A'})
  fireEvent.click(checkbox)
  expect(screen.getByRole('button',{name:'Cetak PDF (1)'})).toBeEnabled()
  expect(screen.queryByRole('button',{name:'Atur pengiriman'})).not.toBeInTheDocument()
  expect(calls.some(c=>c.path.endsWith('/arrange')||c.path.endsWith('/options'))).toBe(false)
 })

 it('previews one order, never mutates until explicit confirmation',async()=>{
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  render(<Dashboard account={account} menu="orders"/>)
  const detail=await screen.findAllByRole('button',{name:'Rincian'})
  fireEvent.click(detail[0])
  fireEvent.click(await screen.findByRole('button',{name:'Proses & Atur Pengiriman'}))
  const modal=await screen.findByRole('dialog',{name:'Pratinjau Pengiriman'})
  expect(within(modal).getByText('Kurir: JNE')).toBeInTheDocument()
  expect(within(modal).getByRole('button',{name:'Cetak Resi'})).toBeInTheDocument()
  fireEvent.click(within(modal).getByRole('button',{name:'Konfirmasi proses'}))
  expect(calls.some(c=>c.path.endsWith('/arrange'))).toBe(false)
  fireEvent.click(within(modal).getByRole('button',{name:'Konfirmasi proses'}))
  await waitFor(()=>expect(calls.find(c=>c.path.endsWith('/arrange')&&c.body?.dry_run===false)?.body).toEqual({account_id:'A',order_id:'ORDER-A',store_id:'A',dry_run:false,confirm:true,method:'platform_default',intent_token:'synthetic-intent'}))
  confirm.mockRestore()
 })
 it('requires pickup slot and binds the same selection to dry run and confirmed mutation',async()=>{
  optionData={platform:'shopee',courier:'JNE',supported_methods:['platform_default','pickUp','dropOff'],pickup_dropoff_selection_available:true,pickup_slots:[{address_id:'ADDR',pickup_time_id:'S1',date:'2026-12-12',time_text:'09-12'}]}
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(true)
  render(<Dashboard account={account} menu="orders"/>)
  fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
  fireEvent.click(await screen.findByRole('button',{name:'Proses & Atur Pengiriman'}))
  const modal=await screen.findByRole('dialog',{name:'Pratinjau Pengiriman'})
  fireEvent.change(within(modal).getByLabelText('Metode Pengiriman'),{target:{value:'pickUp'}})
  const btn=within(modal).getByRole('button',{name:'Konfirmasi proses'})
  expect(btn).toBeDisabled()
  fireEvent.change(within(modal).getByLabelText('Jadwal Jemput'),{target:{value:JSON.stringify({pickup_time_id:'S1',address_id:'ADDR'})}})
  expect(btn).not.toBeDisabled()
  fireEvent.click(btn)
  await waitFor(()=>expect(calls.filter(c=>c.path.endsWith('/arrange')).map(c=>c.body)).toEqual([
   {account_id:'A',order_id:'ORDER-A',store_id:'A',method:'pickUp',pickup_time_id:'S1',address_id:'ADDR',dry_run:true,confirm:false},
   {account_id:'A',order_id:'ORDER-A',store_id:'A',method:'pickUp',pickup_time_id:'S1',address_id:'ADDR',dry_run:false,confirm:true,intent_token:'synthetic-intent'}
  ]))
  confirm.mockRestore()
 })
 it('keeps write disabled in read-only mode',async()=>{
  render(<Dashboard account={{...account,write_enabled:false}} menu="orders"/>)
  expect(await screen.findByText('Mode tulis belum diaktifkan Super Admin.')).toBeInTheDocument()
  fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
  expect(await screen.findByRole('button',{name:'Periksa pengiriman / resi'})).toBeInTheDocument()
  expect(screen.queryByRole('button',{name:'Proses & Atur Pengiriman'})).not.toBeInTheDocument()
 })
 it('requires confirmation before admin toggles write',async()=>{
  render(<Management kind="admin" accounts={[account]} onChanged={async()=>{}}/>)
  fireEvent.click(await screen.findByRole('button',{name:'Akun EasyBoss'}))
  const buttons=await screen.findAllByRole('button',{name:'Matikan Aksi Tulis'})
  fireEvent.click(buttons[0])
  expect(calls.some(c=>c.path==='/api/admin/accounts/A')).toBe(false)
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Batal'}))
  fireEvent.click(buttons[0])
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Konfirmasi'}))
  await waitFor(()=>expect(calls.find(c=>c.path==='/api/admin/accounts/A')?.body).toEqual({write_enabled:false}))
 })
})


it('does not expose shipping write to read-only staff even when account is writable',async()=>{
 render(<Dashboard account={{...account,permissions:{orders:['read']}}} menu="orders"/>)
 fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
 expect(await screen.findByRole('button',{name:'Periksa pengiriman / resi'})).toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Proses & Atur Pengiriman'})).not.toBeInTheDocument()
})

it('selects drop-off when available and never preselects pickup when drop-off is unavailable',async()=>{
 optionData={platform:'shopee',courier:'JNE',supported_methods:['pickUp','dropOff'],default_method:'dropOff',dropoff_slugs:['JNE']}
 render(<Dashboard account={account} menu="orders"/>)
 fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
 fireEvent.click(await screen.findByRole('button',{name:'Proses & Atur Pengiriman'}))
 let modal=await screen.findByRole('dialog',{name:'Pratinjau Pengiriman'})
 expect(within(modal).getByLabelText('Metode Pengiriman')).toHaveValue('dropOff')
 expect(within(modal).getByRole('button',{name:'Konfirmasi proses'})).toBeDisabled()
 fireEvent.click(within(modal).getByRole('button',{name:'Tutup'}))
 optionData={platform:'shopee',courier:'JNE',supported_methods:['pickUp'],default_method:null}
 fireEvent.click(await screen.findByRole('button',{name:'Proses & Atur Pengiriman'}))
 modal=await screen.findByRole('dialog',{name:'Pratinjau Pengiriman'})
 expect(within(modal).getByLabelText('Metode Pengiriman')).toHaveValue('')
 expect(within(modal).queryByRole('button',{name:'Konfirmasi proses'})).not.toBeInTheDocument()
 fireEvent.change(within(modal).getByLabelText('Metode Pengiriman'),{target:{value:'pickUp'}})
 expect(within(modal).getByRole('button',{name:'Konfirmasi proses'})).toBeEnabled()
 expect(calls.some(c=>c.path.endsWith('/arrange'))).toBe(false)
})
