import {render,screen,within,fireEvent,waitFor} from '@testing-library/react'
import {it,expect,vi} from 'vitest'
import {Dashboard} from './Pages'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{orders:['read','write']}}
const booked={platformOrderSn:'BOOKED',shopId:'A',platform:'shopee',order_status:'to_ship',order_phase:'awaiting_collection',labelAvailable:true,logisticsNo:'SYN-TRACK'}
const pending={...booked,order_status:'to_process',order_phase:'to_process_easyboss',labelAvailable:false,logisticsNo:null}
const json=(data:unknown)=>new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}})
function count(label:string){return within(screen.getByLabelText('Ringkasan Pesanan')).getByText(label,{exact:true}).parentElement?.querySelector('strong')?.textContent}
it('uses totals from the exact reconciled list, even if an earlier count differs',async()=>{
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const u=new URL(input,'https://seller.example.invalid'),tab=u.searchParams.get('tab')
  if(u.pathname==='/api/dashboard/order-counts')return json({count:6,status_counts:{to_process:6,to_ship:1}})
  if(u.pathname==='/api/dashboard/orders')return json({orders:tab==='waitShip'?[booked]:[],total:tab==='waitShip'?7:0,complete:true,status_counts:{to_process:0,to_ship:7}})
  return json({stores:[]})
 }))
 render(<Dashboard account={account} menu="orders"/>)
 fireEvent.click(screen.getByRole('button',{name:'Shopee'}))
 fireEvent.change(screen.getByLabelText('Status'),{target:{value:'waitProcess'}})
 await waitFor(()=>expect(count('Perlu Diproses')).toBe('0'))
 expect(count('Menunggu Kirim')).toBe('7')
 expect(screen.queryByText('BOOKED')).not.toBeInTheDocument()
 expect(screen.getByText('Tidak ada pesanan yang perlu diproses.')).toBeInTheDocument()
 expect(screen.getByRole('checkbox',{name:/Pilih semua resi tersedia/})).toBeDisabled()
 fireEvent.click(screen.getByRole('button',{name:'Filter pesanan: Menunggu Kirim'}))
 await screen.findByText('BOOKED')
 expect(screen.getByLabelText('Status')).toHaveValue('waitShip')
 expect(screen.getByRole('button',{name:'Filter pesanan: Menunggu Kirim'})).toHaveAttribute('aria-pressed','true')
 expect(screen.getByRole('checkbox',{name:'Pilih resi BOOKED'})).toBeEnabled()
 expect(count('Menunggu Kirim')).toBe('7')
})
it('refreshes the active filter when detail reveals the package moved',async()=>{
 let changed=false
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const u=new URL(input,'https://seller.example.invalid')
  if(u.pathname==='/api/dashboard/orders/BOOKED'){changed=true;return json({order:booked})}
  if(u.pathname==='/api/dashboard/orders')return json({orders:changed?[]:[pending],total:changed?0:1,complete:true,status_counts:{to_process:changed?0:1,to_ship:changed?1:0}})
  if(u.pathname==='/api/dashboard/order-counts')return json({count:changed?0:1,status_counts:{to_process:changed?0:1,to_ship:changed?1:0}})
  return json({stores:[]})
 }))
 sessionStorage.setItem('seller-order-tab','waitProcess')
 render(<Dashboard account={account} menu="orders"/>)
 fireEvent.click(screen.getByRole('button',{name:'Shopee'}))
 fireEvent.click(await screen.findByRole('button',{name:'Rincian'}))
 const dialog=await screen.findByRole('dialog',{name:'Detail Pesanan'})
 expect(within(dialog).getByText('Menunggu penyerahan ke kurir')).toBeInTheDocument()
 fireEvent.click(within(dialog).getByRole('button',{name:'Tutup'}))
 await waitFor(()=>expect(count('Perlu Diproses')).toBe('0'))
 expect(count('Menunggu Kirim')).toBe('1')
 expect(screen.queryByText('BOOKED')).not.toBeInTheDocument()
})

it('applies period and custom dates to list and counts while marketplace and status stay independent',async()=>{
 const seen:URL[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const u=new URL(input,'https://seller.example.invalid')
  seen.push(u)
  if(u.pathname==='/api/dashboard/order-counts')return json({count:0,status_counts:{to_process:0,to_ship:0}})
  if(u.pathname==='/api/dashboard/orders')return json({orders:[],total:0,complete:true,status_counts:{to_process:0,to_ship:0}})
  return json({stores:[]})
 }))
 render(<Dashboard account={account} menu="orders"/>)
 fireEvent.click(screen.getByRole('button',{name:'Shopee'}))
 fireEvent.click(screen.getByRole('button',{name:'Filter'}))
 let dialog=screen.getByRole('dialog',{name:'Filter'})
 expect(within(dialog).queryByLabelText('Status')).not.toBeInTheDocument()
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'last7'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/order-counts'&&u.searchParams.get('period')==='last7')).toBe(true))
 expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('period')==='last7')).toBe(true)
 fireEvent.click(screen.getByRole('button',{name:/^Filter(?:\s+\d+ filter aktif)?$/}))
 dialog=screen.getByRole('dialog',{name:'Filter'})
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'custom'}})
 fireEvent.change(within(dialog).getByLabelText('Dari Tanggal'),{target:{value:'2026-12-24'}})
 fireEvent.change(within(dialog).getByLabelText('Sampai Tanggal'),{target:{value:'2026-12-23'}})
 expect(within(dialog).getByRole('button',{name:'Tampilkan Hasil'})).toBeDisabled()
 fireEvent.change(within(dialog).getByLabelText('Sampai Tanggal'),{target:{value:'2026-12-25'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 fireEvent.click(screen.getByRole('button',{name:'TikTok'}))
 fireEvent.change(screen.getByLabelText('Status'),{target:{value:'closed'}})
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('platform')==='tiktok'&&u.searchParams.get('tab')==='closed'&&u.searchParams.get('date_from')==='2026-12-24'&&u.searchParams.get('date_to')==='2026-12-25')).toBe(true))
 fireEvent.click(screen.getByRole('button',{name:/^Filter(?:\s+\d+ filter aktif)?$/}))
 dialog=screen.getByRole('dialog',{name:'Filter'})
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'all'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('platform')==='tiktok'&&u.searchParams.get('tab')==='closed'&&!u.searchParams.has('period'))).toBe(true))
})
