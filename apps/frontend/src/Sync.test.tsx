import {render,screen,fireEvent,waitFor,within} from '@testing-library/react'
import {it,expect,vi,afterEach} from 'vitest'
import userEvent from '@testing-library/user-event'
import {Sinkronisasi} from './pages/Sinkronisasi'
import type {Account,User} from './api'
const account:Account={id:'A',account_label:'Akun A',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{orders:['read']}}
const user:User={id:'U',email:'u@example.invalid',full_name:'Uji',role:'super_admin',active:true,accounts:[account]}
const slot={dataset:'orders:shopee',status:'not_synced',priority:0,attempts:0,row_count:null,synced_at:null,error_code:null,interval_minutes:null,next_due_at:null}
const json=(x:unknown,status=200)=>new Response(JSON.stringify(x),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>vi.unstubAllGlobals())

it('queues read-only account-specific refresh and offers SA scheduling',async()=>{
 const interaction=userEvent.setup()
 const requests:Record<string,unknown>[]=[]
 let current={...slot}
 vi.stubGlobal('fetch',vi.fn(async(_url:string,init:RequestInit)=>{
  if(init.method==='POST'){
   const body=JSON.parse(String(init.body));requests.push(body)
   current={...current,status:'queued',priority:2,interval_minutes:body.interval_minutes??null}
   return json(current,202)
  }
  return json({datasets:[current]})
 }))
 render(<Sinkronisasi account={account} user={user}/>)
 const row=await screen.findByRole('region',{name:'orders:shopee'})
 const input=within(row).getByRole('spinbutton',{name:/Interval Otomatis/})
 expect(input).toHaveValue(null)
 await interaction.type(input,'15')
 expect(input).toHaveValue(15)
 await interaction.click(within(row).getByRole('button',{name:'Simpan Jadwal'}))
 await waitFor(()=>expect(requests).toEqual([{account_id:'A',dataset:'orders:shopee',interval_minutes:15}]))
 expect(await within(row).findByText('Dalam Antrean')).toBeInTheDocument()
 expect(within(row).getByRole('button',{name:'Sinkronkan Data'})).toBeDisabled()
 expect(input).toHaveValue(15)
 // Explicitly clearing the field must still submit null, not omit the schedule.
 await interaction.clear(input)
 expect(input).toHaveValue(null)
 await interaction.click(within(row).getByRole('button',{name:'Simpan Jadwal'}))
 await waitFor(()=>expect(requests).toEqual([
  {account_id:'A',dataset:'orders:shopee',interval_minutes:15},
  {account_id:'A',dataset:'orders:shopee',interval_minutes:null},
 ]))
})

it('shows stale snapshot on failure and excludes schedule editing for account admins',async()=>{
 const current={...slot,status:'failed',row_count:4,synced_at:'2026-12-23T12:00:00Z',error_code:'upstream_unavailable'}
 const fetcher=vi.fn(async(_url:string,init:RequestInit)=>init.method==='POST'?json({...current,status:'queued'},202):json({datasets:[current]}))
 vi.stubGlobal('fetch',fetcher)
 render(<Sinkronisasi account={account} user={{...user,role:'account_admin'}}/>)
 expect(await screen.findByText(/Data sebelumnya tetap tersimpan/)).toBeInTheDocument()
 expect(screen.queryByLabelText(/Interval Otomatis/)).not.toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan Data'}))
 await waitFor(()=>expect(fetcher).toHaveBeenCalledWith('/api/sync/datasets',expect.objectContaining({body:JSON.stringify({account_id:'A',dataset:'orders:shopee'})})))
})


it('promotes automatic queued work and queues all eligible datasets for the active account',async()=>{
 const auto={...slot,status:'queued',priority:0,error_code:'snapshot_limit' as string|null,attempts:2}
 const running={...slot,dataset:'tracking:normal',status:'running',priority:1}
 let rows=[auto,running]
 const writes:{url:string;body:unknown}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(url:string,init:RequestInit)=>{
  if(init.method==='POST'){
   writes.push({url,body:JSON.parse(String(init.body))})
   rows=[{...auto,priority:2,error_code:null,attempts:0},running]
   return json(url.endsWith('/all')?{datasets:rows}:rows[0],202)
  }
  return json({datasets:rows})
 }))
 render(<Sinkronisasi account={account} user={{...user,role:'account_admin'}}/>)
 expect(await screen.findByText(/kapasitas snapshot yang aman/)).toBeInTheDocument()
 const order=screen.getByRole('region',{name:'orders:shopee'})
 expect(within(order).getByRole('button',{name:'Sinkronkan Data'})).toBeEnabled()
 expect(within(screen.getByRole('region',{name:'tracking:normal'})).getByRole('button',{name:'Sedang Berjalan...'})).toBeDisabled()
 fireEvent.click(within(order).getByRole('button',{name:'Sinkronkan Data'}))
 await waitFor(()=>expect(writes[0]).toEqual({url:'/api/sync/datasets',body:{account_id:'A',dataset:'orders:shopee'}}))
 expect(await within(order).findByText(/Prioritas Manual/)).toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan Semua'}))
 await waitFor(()=>expect(writes[1]).toEqual({url:'/api/sync/datasets/all',body:{account_id:'A'}}))
 expect(await screen.findByText(/Semua dataset akun aktif diprioritaskan/)).toBeInTheDocument()
})

it('shows verified empty marketplace without hiding dataset controls',async()=>{
 const slots=[{...slot,dataset:'stores:lazada',status:'success',row_count:0},{...slot,dataset:'orders:lazada',status:'success',row_count:0}]
 vi.stubGlobal('fetch',vi.fn(async()=>json({datasets:slots})))
 render(<Sinkronisasi account={account} user={{...user,role:'account_admin'}}/>)
 await screen.findByRole('region',{name:'stores:lazada'})
 fireEvent.click(screen.getByRole('button',{name:'Lazada'}))
 expect(screen.getByText(/Belum ada toko pada marketplace ini/)).toBeInTheDocument()
 expect(screen.getByRole('button',{name:'Sinkronkan Semua'})).toBeEnabled()
 expect(screen.getAllByText(/0 data/)).toHaveLength(2)
})

it('labels inactive products and separates verified marketplace and Seller timestamps',async()=>{
 const current={...slot,dataset:'products:shopee:offline',status:'success',row_count:674,marketplace_synced_at:'2026-12-26T11:36:00Z',synced_at:'2026-12-26T11:37:00Z'}
 vi.stubGlobal('fetch',vi.fn(async()=>json({datasets:[current]})))
 render(<Sinkronisasi account={account} user={{...user,role:'account_admin'}}/>)
 const row=await screen.findByRole('region',{name:current.dataset})
 expect(within(row).getByRole('heading',{name:'Produk · Shopee · Tidak Aktif'})).toBeInTheDocument()
 expect(within(row).getByText('674 data')).toBeInTheDocument()
 expect(within(row).getByText('Diperbaharui di EasyBoss')).toBeInTheDocument()
 expect(within(row).getByText('26 Des, 18:36 WIB')).toBeInTheDocument()
 expect(within(row).getByText('Diperbaharui di Seller')).toBeInTheDocument()
 expect(within(row).getByText('26 Des, 18:37 WIB')).toBeInTheDocument()
 expect(within(row).getByText('—')).toBeInTheDocument()
 expect(screen.queryByText(/· dataset/)).not.toBeInTheDocument()
})
