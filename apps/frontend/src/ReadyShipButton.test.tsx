import {render,screen,fireEvent,waitFor} from '@testing-library/react'
import {afterEach,describe,expect,it,vi} from 'vitest'
import {ReadyShipButton} from './ui/ReadyShipButton'
import type {Account,Row} from './api'
import {Dashboard} from './Pages'

const account:Account={id:'A',account_label:'Akun',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{orders:['read','write']}}
const packed:Row={platform:'lazada',platformOrderSn:'ORDER-A',shopId:'A',opOrderPackageId:'PKG-A',order_phase:'packed',order_status:'to_ship',labelAvailable:true,logisticsNo:'TRACK'}
const json=(value:unknown,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>{vi.unstubAllGlobals();sessionStorage.clear()})

describe('manual Lazada ready ship',()=>{
 it('only shows for packed Lazada with explicit order write permission',()=>{
  const refresh=vi.fn()
  const {rerender}=render(<ReadyShipButton account={account} order={packed} refresh={refresh}/>)
  expect(screen.getByRole('button',{name:'Siap Kirim'})).toBeInTheDocument()
  for(const order of [{...packed,platform:'shopee'},{...packed,order_phase:'ready_to_ship'},{...packed,order_phase:'pending'},{...packed,order_status:'cancelled'},{...packed,opOrderPackageId:null},{...packed,operational_status:'inactive'}]){
   rerender(<ReadyShipButton account={account} order={order} refresh={refresh}/>)
   expect(screen.queryByRole('button',{name:'Siap Kirim'})).not.toBeInTheDocument()
  }
  rerender(<ReadyShipButton account={{...account,write_enabled:false}} order={packed} refresh={refresh}/>)
  expect(screen.queryByRole('button',{name:'Siap Kirim'})).not.toBeInTheDocument()
  rerender(<ReadyShipButton account={{...account,permissions:{orders:['read']}}} order={packed} refresh={refresh}/>)
  expect(screen.queryByRole('button',{name:'Siap Kirim'})).not.toBeInTheDocument()
 })
 it('requires a physical-packing confirmation, then uses an exact bound preview and one send',async()=>{
  const refresh=vi.fn(),fetcher=vi.fn(async(_:string,init?:RequestInit)=>json(JSON.parse(String(init?.body)).dry_run?{intent_token:'synthetic-preview'}:{ready_to_ship:true}))
  vi.stubGlobal('fetch',fetcher)
  render(<ReadyShipButton account={account} order={packed} refresh={refresh}/>)
  fireEvent.click(screen.getByRole('button',{name:'Siap Kirim'}))
  expect(screen.getByRole('dialog',{name:'Konfirmasi tindakan'})).toBeInTheDocument()
  expect(fetcher).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button',{name:'Batal'}))
  expect(fetcher).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button',{name:'Siap Kirim'}))
  fireEvent.click(screen.getByRole('button',{name:'Konfirmasi'}))
  await waitFor(()=>expect(refresh).toHaveBeenCalledTimes(1))
  expect(fetcher).toHaveBeenCalledTimes(2)
  const target={account_id:'A',store_id:'A',order_id:'ORDER-A',package_id:'PKG-A'}
  expect(fetcher.mock.calls.map(([url,init])=>[url,JSON.parse(String(init?.body))])).toEqual([
   ['/api/dashboard/order-actions/ready-ship',{...target,dry_run:true,confirm:false}],
   ['/api/dashboard/order-actions/ready-ship',{...target,dry_run:false,confirm:true,intent_token:'synthetic-preview'}]
  ])
 })
 it('does not send if the preview fails',async()=>{
  const refresh=vi.fn(),fetcher=vi.fn(async()=>json({detail:'Izin ditolak'},403))
  vi.stubGlobal('fetch',fetcher)
  render(<ReadyShipButton account={account} order={packed} refresh={refresh}/>)
  fireEvent.click(screen.getByRole('button',{name:'Siap Kirim'}))
  fireEvent.click(screen.getByRole('button',{name:'Konfirmasi'}))
  await waitFor(()=>expect(screen.getByRole('button',{name:'Siap Kirim'})).toBeEnabled())
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(refresh).not.toHaveBeenCalled()
 })
 it('does not replay an uncertain send',async()=>{
  const refresh=vi.fn()
  const fetcher=vi.fn(async(_:string,init?:RequestInit)=>json(JSON.parse(String(init?.body)).dry_run?{intent_token:'synthetic-preview'}:{detail:'unknown'},JSON.parse(String(init?.body)).dry_run?200:503))
  vi.stubGlobal('fetch',fetcher)
  render(<ReadyShipButton account={account} order={packed} refresh={refresh}/>)
  fireEvent.click(screen.getByRole('button',{name:'Siap Kirim'}))
  fireEvent.click(screen.getByRole('button',{name:'Konfirmasi'}))
  await waitFor(()=>expect(refresh).toHaveBeenCalledTimes(1))
  expect(fetcher).toHaveBeenCalledTimes(2)
 })
 it('renders the new action in the order list without replacing label or details',async()=>{
  vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
   const u=new URL(input,'https://seller.example.invalid')
   if(u.pathname==='/api/dashboard/orders')return json({orders:[packed],total:1,complete:true,status_counts:{to_ship:1}})
   if(u.pathname==='/api/dashboard/order-counts')return json({count:1,status_counts:{to_ship:1}})
   return json({stores:[]})
  }))
  render(<Dashboard account={account} menu="orders"/>)
  await screen.findByRole('button',{name:'Siap Kirim'})
  expect(screen.getByRole('button',{name:'Cetak Resi'})).toBeInTheDocument()
  expect(screen.getByRole('button',{name:'Rincian'})).toBeInTheDocument()
 })
})
