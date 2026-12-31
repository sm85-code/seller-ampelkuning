import {render,screen,fireEvent,within,waitFor,cleanup} from '@testing-library/react'
import {afterEach,expect,it,vi} from 'vitest'
import {Dashboard} from './Pages'
import {groupOrders,jobStatus,notSynced,SyncBadge} from './ui/ContextSync'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{orders:['read','write']}}
const orders=[{platform:'shopee',shopId:'S',platformOrderSn:'ONE',opOrderPackageId:'P1',order_status:'closed'},{platform:'shopee',shopId:'S',platformOrderSn:'TWO',opOrderPackageId:'P2',order_status:'closed'},{platform:'lazada',shopId:'L',platformOrderSn:'THREE',opOrderPackageId:'P3',order_status:'closed'}]
const json=(v:unknown,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('deduplicates order numbers within exact shop and platform, not package IDs',()=>{
 expect(groupOrders([...orders,orders[0],{shopId:'bad'}])).toEqual([{kind:'order_numbers',platform:'shopee',store_id:'S',order_numbers:['ONE','TWO']},{kind:'order_numbers',platform:'lazada',store_id:'L',order_numbers:['THREE']}])
 const state={...notSynced,kind:'order_numbers' as const,platform:'shopee',store_id:'S',order_numbers:['ONE','TWO'],synced:true}
 expect(jobStatus([state],{kind:'order_numbers',platform:'shopee',store_id:'S',order_numbers:['ONE']})).toBe(state)
 expect(jobStatus([state],{kind:'order_numbers',platform:'lazada',store_id:'S',order_numbers:['ONE']})).toBe(notSynced)
})
it('queues individual, checked and all orders with explicit confirmation',async()=>{
 const writes:unknown[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  if(input==='/api/sync/operations'){const body=JSON.parse(String(init.body));writes.push(body);return json({items:[]},202)}
  if(input.includes('/sync/operations?'))return json({items:[]})
  if(input.includes('/dashboard/stores'))return json({stores:[{shopId:'S',platform:'shopee',shopName:'Toko S'},{shopId:'L',platform:'lazada',shopName:'Toko L'}]})
  if(input.includes('/dashboard/order-counts'))return json({count:0})
  return json({orders,total:3,complete:true,source:'snapshot'})
 }))
 render(<Dashboard account={account} menu="orders" canSync/>)
 await screen.findByText('ONE')
 fireEvent.click(screen.getAllByRole('button',{name:'Sinkronkan'})[0])
 const confirm=()=>fireEvent.click(within(screen.getByRole('dialog',{name:'Konfirmasi tindakan'})).getByRole('button',{name:'Konfirmasi'}))
 expect(writes).toHaveLength(0);confirm()
 await waitFor(()=>expect(writes).toHaveLength(1))
 expect(writes[0]).toEqual({account_id:'A',targets:[{kind:'order_numbers',platform:'shopee',store_id:'S',order_numbers:['ONE']}]})
 fireEvent.click(screen.getByRole('checkbox',{name:'Pilih Pesanan ONE'}))
 fireEvent.click(screen.getByRole('checkbox',{name:'Pilih Pesanan TWO'}))
 fireEvent.click(screen.getByRole('checkbox',{name:'Pilih Pesanan THREE'}))
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan Terpilih (3)'}));confirm()
 await waitFor(()=>expect(writes).toHaveLength(2))
 expect(writes[1]).toEqual({account_id:'A',targets:groupOrders(orders)})
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan Semua'}))
 expect(screen.getByText(/30 Hari Terakhir/)).toBeInTheDocument();confirm()
 await waitFor(()=>expect(writes).toHaveLength(3))
 expect(writes[2]).toEqual({account_id:'A',targets:[{kind:'orders'}]})
})

it('uses verified store fallback but prefers an explicit order attempt',()=>{
 const base={...notSynced,kind:'order_numbers' as const,platform:'shopee',store_id:'S',order_numbers:[],baseline:true,synced:true,synced_at:'2026-12-31T00:00:00Z'}
 const t={kind:'order_numbers' as const,platform:'shopee',store_id:'S',order_numbers:['ONE']}
 const manual={...base,baseline:false,order_numbers:['ONE'],pending:true,progress_status:'running'}
 expect(jobStatus([base],t)).toBe(base)
 expect(jobStatus([base,manual],t)).toBe(manual)
 expect(jobStatus([base],{...t,store_id:'L'})).toBe(notSynced)
})

it('shows one compact marketplace timestamp and only current progress',()=>{
 const base={...notSynced,synced:true,synced_at:'2026-12-30T11:00:00Z',latest_synced_at:'2026-12-31T11:11:00Z',snapshot_at:'2026-12-31T11:13:00Z',progress_at:'2026-12-31T11:15:00Z'}
 const {rerender,container}=render(<SyncBadge compact state={{...base,pending:true,progress_status:'running',progress_done:1,progress_total:10}}/>)
 expect(screen.getByText('Tersinkron')).toBeInTheDocument()
 expect(screen.getByText('18.11 WIB')).toBeInTheDocument()
 expect(screen.getByText('· Berjalan 1/10 Tahap')).toBeInTheDocument()
 expect(container.querySelectorAll('.context-sync-compact')).toHaveLength(1)
 expect(container.textContent).not.toMatch(/Sinkron Marketplace Terakhir|Data Diperbarui|Cakupan Tertua|18:13|18:15/)
 rerender(<SyncBadge compact state={{...base,progress_status:'queued',pending:true}}/>)
 expect(screen.getByText('· Antre')).toBeInTheDocument()
 rerender(<SyncBadge compact state={{...base,progress_status:'queued',pending:true,reason:'Menunggu Sinkron Otomatis Selesai'}}/>)
 expect(screen.getByText('· Antre · Menunggu Sinkron Otomatis Selesai')).toBeInTheDocument()
 rerender(<SyncBadge compact state={{...base,progress_status:'failed',reason:'Waktu Verifikasi Habis'}}/>)
 expect(screen.getByText('· Gagal: Waktu Verifikasi Habis')).toBeInTheDocument()
 rerender(<SyncBadge compact state={{...base,progress_status:'success'}}/>)
 expect(container.querySelector('.sync-progress')).toBeNull()
 expect(screen.getByText('18.11 WIB')).toBeInTheDocument()
 rerender(<SyncBadge compact state={notSynced}/>)
 expect(screen.getByText('Belum Tersinkron')).toBeInTheDocument()
 expect(screen.getByText('—')).toBeInTheDocument()
})

it('uses the compact status in the actual order list and cards',async()=>{
 const state={...notSynced,synced:true,pending:true,baseline:true,synced_at:'2026-12-31T11:11:00Z',snapshot_at:'2026-12-31T11:13:00Z',progress_status:'running',progress_done:1,progress_total:10}
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  if(input.includes('/sync/operations?'))return json({items:[{...state,kind:'orders'},{...state,kind:'order_numbers',platform:'shopee',store_id:'S',order_numbers:[]}]})
  if(input.includes('/dashboard/stores'))return json({stores:[{shopId:'S',platform:'shopee',shopName:'Toko S'}]})
  if(input.includes('/dashboard/order-counts'))return json({count:0})
  return json({orders,total:3,complete:true,source:'snapshot',synced_at:'2026-12-31T11:13:00Z',refresh_pending:true})
 }))
 const {container}=render(<Dashboard account={account} menu="orders" canSync superAdmin/>)
 await screen.findByText('ONE')
 await waitFor(()=>expect(container.querySelector('.context-sync-strip .context-sync-compact')).toHaveTextContent('· Berjalan 1/10 Tahap'))
 expect(container.querySelector('.order-footer .context-sync-compact')).toHaveTextContent('18.11 WIB')
 expect(container.textContent).not.toMatch(/Sinkron Marketplace Terakhir:|Data Diperbarui:|Cakupan Tertua:|Pembaruan di Latar Belakang/)
})
