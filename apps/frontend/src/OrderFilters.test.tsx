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
 expect(screen.getByRole('checkbox',{name:'Pilih Semua (0)'})).toBeDisabled()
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

it('applies manual custom dates and retains them across marketplace changes',async()=>{
 const seen:URL[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const u=new URL(input,'https://seller.example.invalid')
  seen.push(u)
  if(u.pathname==='/api/dashboard/order-counts')return json({count:0,status_counts:{to_process:0,to_ship:0}})
  if(u.pathname==='/api/dashboard/orders')return json({orders:[],total:0,complete:true,source:'snapshot',status_counts:{to_process:0,to_ship:0,shipping:0}})
  return json({stores:[]})
 }))
 render(<Dashboard account={account} menu="orders"/>)
 fireEvent.click(screen.getByRole('button',{name:'Shopee'}))
 fireEvent.click(screen.getByRole('button',{name:/^Filter(?:\s+\d+ filter aktif)?$/}))
 let dialog=screen.getByRole('dialog',{name:'Filter'})
 expect(within(dialog).getByLabelText('Periode')).toHaveValue('last7')
 expect(within(dialog).queryByLabelText('Status')).not.toBeInTheDocument()
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'last7'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('period')==='last7')).toBe(true))
 expect(seen.some(u=>u.pathname==='/api/dashboard/order-counts')).toBe(false)
 expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('period')==='last7')).toBe(true)
 fireEvent.change(screen.getByLabelText('Status'),{target:{value:'closed'}})
 fireEvent.click(screen.getByRole('button',{name:/^Filter(?:\s+\d+ filter aktif)?$/}))
 dialog=screen.getByRole('dialog',{name:'Filter'})
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'custom'}})
 fireEvent.change(within(dialog).getByLabelText('Dari Tanggal'),{target:{value:'2026-12-24'}})
 fireEvent.change(within(dialog).getByLabelText('Sampai Tanggal'),{target:{value:'2026-12-23'}})
 expect(within(dialog).getByRole('button',{name:'Tampilkan Hasil'})).toBeDisabled()
 fireEvent.change(within(dialog).getByLabelText('Sampai Tanggal'),{target:{value:'2026-12-25'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 fireEvent.click(screen.getByRole('button',{name:'TikTok'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('platform')==='tiktok'&&u.searchParams.get('tab')==='closed'&&u.searchParams.get('date_from')==='2026-12-24'&&u.searchParams.get('date_to')==='2026-12-25')).toBe(true))
 fireEvent.click(screen.getByRole('button',{name:/^Filter(?:\s+\d+ filter aktif)?$/}))
 dialog=screen.getByRole('dialog',{name:'Filter'})
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'all'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('platform')==='tiktok'&&u.searchParams.get('tab')==='closed'&&!u.searchParams.has('period'))).toBe(true))
})

it('keeps backend total across pages and searches exact order number across all periods and restores the previous period',async()=>{
 const seen:URL[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const u=new URL(input,'https://seller.example.invalid');seen.push(u)
  if(u.pathname==='/api/dashboard/orders'){
   const searched=u.searchParams.has('order_number')
   return json({orders:[{...booked,orderAmount:1000}],total:searched?1:43,total_order_amount:searched?'1000':'43000',amount_missing_count:0,complete:searched,next_page:searched?null:2,source:searched?'order_number_live':'snapshot',status_counts:{to_process:0,to_ship:1,shipping:0}})
  }
  if(u.pathname==='/api/dashboard/order-counts')return json({count:1})
  return json({stores:[]})
 }))
 render(<Dashboard account={account} menu="orders"/>)
 await screen.findByText('Rp43.000')
 fireEvent.click(screen.getByRole('button',{name:'Berikutnya'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('page')==='2')).toBe(true))
 await screen.findByText('Rp43.000')
 fireEvent.change(screen.getByLabelText('Nomor pesanan (semua halaman)'),{target:{value:'BOOKED'}})
 fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>expect(seen.some(u=>u.pathname==='/api/dashboard/orders'&&u.searchParams.get('order_number')==='BOOKED'&&u.searchParams.get('page')==='1'&&!u.searchParams.has('period')&&!u.searchParams.has('date_from')&&!u.searchParams.has('date_to'))).toBe(true))
 await waitFor(()=>expect(within(screen.getByLabelText('Ringkasan Pesanan')).getByText('Rp1.000')).toBeInTheDocument())
 expect(seen.some(u=>u.pathname==='/api/dashboard/orders/BOOKED')).toBe(false)
 expect(screen.queryByText('Hasil Pencarian Langsung EasyBoss · Semua Waktu')).not.toBeInTheDocument()
 expect(count('Menunggu Kirim')).toBe('1')
 expect(seen.some(u=>u.pathname==='/api/dashboard/order-counts')).toBe(false)
 fireEvent.change(screen.getByLabelText('Nomor pesanan (semua halaman)'),{target:{value:''}})
 fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await screen.findByText('Rp43.000')
 expect(seen.filter(u=>u.pathname==='/api/dashboard/orders').at(-1)?.searchParams.get('period')).toBe('last7')
})


it('resets the period to the status default, synchronizes chips and totals, and preserves manual period through exact search',async()=>{
 const seen:URL[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const u=new URL(input,'https://seller.example.invalid');seen.push(u)
  if(u.pathname==='/api/dashboard/orders'){
   const all=!u.searchParams.has('period'),searched=u.searchParams.has('order_number')
   const n=searched?1:all?8:2
   const badges=u.searchParams.get('badge_all_time')==='true'?8:n
   return json({orders:[{...booked,orderAmount:1000}],total:n,total_order_amount:String(n*1000),complete:true,source:'snapshot',status_counts:{to_process:badges,to_ship:badges,shipping:badges,submit_platform:badges}})
  }
  return json({stores:[]})
 }))
 render(<Dashboard account={account} menu="orders"/>)
 const filter=()=>screen.getByRole('button',{name:/^Filter(?:\s+\d+ filter aktif)?$/})
 const latest=()=>seen.filter(u=>u.pathname==='/api/dashboard/orders').at(-1)!
 const summary=()=>within(screen.getByLabelText('Ringkasan Pesanan'))
 await screen.findByText('Rp2.000')
 expect(count('Menunggu Kirim')).toBe('8')
 expect(count('Menunggu Konfirmasi Platform')).toBe('8')
 expect(screen.getByText('Antrean Aktif · Semua Waktu')).toBeInTheDocument()
 for(const [tab,all] of [['waitProcess',true],['waitShip',true],['waitReceiverConfirm',true],['submitPlatform',true],['finished',false],['closed',false],['all',false]] as const){
  fireEvent.change(screen.getByLabelText('Status'),{target:{value:tab}})
  await waitFor(()=>{expect(latest().searchParams.get('tab')).toBe(tab);expect(latest().searchParams.get('period')).toBe(all?null:'last7');expect(latest().searchParams.get('badge_all_time')).toBe('true');expect(count('Menunggu Kirim')).toBe('8');expect(count('Sedang Dikirim')).toBe('8');expect(count('Menunggu Konfirmasi Platform')).toBe('8');expect(summary().getByText(all?'Rp8.000':'Rp2.000')).toBeInTheDocument();expect(summary().getByText('Semua halaman · '+(all?8:2)+' pesanan')).toBeInTheDocument()})
  expect(within(screen.getByLabelText('Filter aktif')).getByText(all?'Semua Waktu':'7 Hari Terakhir')).toBeInTheDocument()
  fireEvent.click(filter());const dialog=screen.getByRole('dialog',{name:'Filter'})
  expect(within(dialog).getByLabelText('Periode')).toHaveValue(all?'all':'last7')
  fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 }
 fireEvent.change(screen.getByLabelText('Status'),{target:{value:'waitShip'}})
 await waitFor(()=>expect(latest().searchParams.get('tab')).toBe('waitShip'))
 fireEvent.click(filter());const dialog=screen.getByRole('dialog',{name:'Filter'})
 fireEvent.change(within(dialog).getByLabelText('Periode'),{target:{value:'today'}})
 fireEvent.click(within(dialog).getByRole('button',{name:'Tampilkan Hasil'}))
 await waitFor(()=>{expect(latest().searchParams.get('period')).toBe('today');expect(latest().searchParams.has('badge_all_time')).toBe(false);expect(count('Menunggu Kirim')).toBe('2')})
 const input=screen.getByLabelText('Nomor pesanan (semua halaman)')
 fireEvent.change(input,{target:{value:'BOOKED'}});fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>{expect(latest().searchParams.get('order_number')).toBe('BOOKED');expect(latest().searchParams.has('period')).toBe(false);expect(summary().getByText('Rp1.000')).toBeInTheDocument();expect(count('Menunggu Kirim')).toBe('1')})
 expect(within(screen.getByLabelText('Filter aktif')).getByText('Semua Waktu (Pencarian)')).toBeInTheDocument()
 fireEvent.change(input,{target:{value:''}});fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>{expect(latest().searchParams.get('period')).toBe('today');expect(summary().getByText('Rp2.000')).toBeInTheDocument();expect(count('Menunggu Kirim')).toBe('2')})
 expect(within(screen.getByLabelText('Filter aktif')).getByText('Hari Ini')).toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Filter pesanan: Menunggu Kirim'}))
 expect(latest().searchParams.get('period')).toBe('today')
 expect(seen.some(u=>u.pathname==='/api/dashboard/order-counts')).toBe(false)
})
