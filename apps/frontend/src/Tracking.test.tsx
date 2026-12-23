import {render,screen,within,fireEvent,waitFor,cleanup} from '@testing-library/react'
import {afterEach,beforeEach,expect,it,vi} from 'vitest'
import {Dashboard} from './Pages'
import {canTrackOrder} from './pages/Tracking'
import type {Account,Row} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{orders:['read','write']}}
const statuses=['shipping','partially_shipping','to_process','to_ship','awaiting_collection','awaiting_receipt','delivered','completed','return','cancelled','unpaid','hold']
const rows:Row[]=statuses.map((s,i)=>({platform:'shopee',platformOrderSn:'ORDER-'+i,shopId:'S',order_status:i<2||s==='awaiting_receipt'||s==='delivered'?'shipping':s,order_phase:s,logisticsNo:'R-'+i}))
let calls:string[]=[]
let response:unknown
let failure=false
beforeEach(()=>{
 calls=[];failure=false
 response={tracking:[{opOrderPackageLogisticsTraceId:'T',logisticsNo:'R-0',logisticsCompany:'JNE',timeline_available:true,events:[{updateTime:1798020000,description:'Paket dalam perjalanan'}]}]}
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  calls.push(input)
  if(input.startsWith('/api/dashboard/tracking/'))return new Response(JSON.stringify(response),{status:failure?503:200,headers:{'Content-Type':'application/json'}})
  if(input.startsWith('/api/dashboard/orders?'))return new Response(JSON.stringify({orders:rows,total:rows.length,complete:true}),{status:200,headers:{'Content-Type':'application/json'}})
  return new Response(JSON.stringify({stores:[],count:0}),{status:200,headers:{'Content-Type':'application/json'}})
 }))
})
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('exposes tracking in transit or awaiting buyer receipt with exact account, store and order; never prefetches or writes',async()=>{
 expect(rows.filter(canTrackOrder).map(r=>r.platformOrderSn)).toEqual(['ORDER-0','ORDER-1','ORDER-5'])
 const {container}=render(<Dashboard account={account} menu="orders"/>)
 await screen.findAllByRole('button',{name:'Lacak Pengiriman'})
 const mobile=container.querySelector('.mobile-cards')!
 const buttons=within(mobile as HTMLElement).getAllByRole('button',{name:'Lacak Pengiriman'})
 expect(buttons).toHaveLength(3)
 expect(calls.some(x=>x.includes('/tracking/'))).toBe(false)
 fireEvent.click(buttons[2])
 const modal=await screen.findByRole('dialog',{name:'Lacak Pengiriman'})
 expect(await within(modal).findByText('Paket dalam perjalanan')).toBeInTheDocument()
 expect(calls.filter(x=>x.includes('/tracking/'))).toEqual(['/api/dashboard/tracking/ORDER-5?account_id=A&store_id=S'])
 expect(calls.some(x=>x.includes('/order-actions/'))).toBe(false)
 fireEvent.click(within(modal).getByRole('button',{name:'Tutup'}))
 expect(screen.queryByRole('dialog',{name:'Lacak Pengiriman'})).not.toBeInTheDocument()
})
it('shows an empty history, and retries a failed read only when requested',async()=>{
 response={tracking:[{logisticsNo:'R-0',timeline_available:false,events:[]}]}
 failure=true
 render(<Dashboard account={account} menu="orders"/>)
 fireEvent.click((await screen.findAllByRole('button',{name:'Lacak Pengiriman'}))[0])
 const modal=await screen.findByRole('dialog',{name:'Lacak Pengiriman'})
 const retry=await within(modal).findByRole('button',{name:'Coba lagi'})
 failure=false;fireEvent.click(retry)
 expect(await within(modal).findByText(/Riwayat perjalanan belum tersedia/)).toBeInTheDocument()
 expect(calls.filter(x=>x.includes('/tracking/'))).toHaveLength(2)
})
