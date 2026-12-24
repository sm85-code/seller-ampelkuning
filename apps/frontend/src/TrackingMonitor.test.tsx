import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react'
import {afterEach,expect,it,vi} from 'vitest'
import {TrackingMonitor} from './pages/TrackingMonitor'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:['S'],permissions:{orders:['read']}}
const base={items:[{platform:'shopee',platformOrderSn:'ORDER-A',shopId:'S',logisticsNo:'RESI-A',logisticsStatus:'inTransit'}],total:21,page_size:20,partial:false,stale:true,can_refresh:false,counts:{shipping:21,delivered:0,failed:0,returned:0,exception:0,waiting:0},stores:[{id:'S',name:'Toko S'}],couriers:['JNE'],datasets:[{dataset:'tracking:normal',status:'success',synced_at:'2026-12-23T12:00:00Z',stale:true,error_code:null}]}
const json=(v:unknown)=>new Response(JSON.stringify(v),{status:200,headers:{'Content-Type':'application/json'}})
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('shows scoped monitoring, stale notice, filters and pagination without exposing queue to staff',async()=>{
 const paths:string[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{paths.push(input);return json(base)}))
 render(<TrackingMonitor account={account}/>)
 expect(await screen.findByText('ORDER-A')).toBeInTheDocument()
 expect(screen.getByText(/Data pelacakan belum lengkap/)).toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Sinkronkan pelacakan'})).not.toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Status'),{target:{value:'shipping'}})
 await waitFor(()=>expect(paths.at(-1)).toContain('status=shipping'))
 await screen.findByText('ORDER-A')
 fireEvent.change(screen.getByLabelText('Toko'),{target:{value:'S'}})
 await waitFor(()=>expect(paths.at(-1)).toContain('store_id=S'))
 await screen.findByText('ORDER-A')
 fireEvent.change(screen.getByLabelText('Nomor Pesanan / Resi / Paket'),{target:{value:'RESI-A'}})
 fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>expect(paths.at(-1)).toContain('keyword=RESI-A'))
 await screen.findByText('ORDER-A')
 fireEvent.click(screen.getByRole('button',{name:'Berikutnya'}))
 await waitFor(()=>expect(paths.at(-1)).toContain('page=2'))
})
it('queues only a local refresh for authorized account administrator',async()=>{
 const requests:{path:string;method?:string;body?:unknown}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  requests.push({path:input,method:init.method,body:init.body?JSON.parse(String(init.body)):undefined})
  return json(input.endsWith('/refresh')?{queued:true}:{...base,can_refresh:true})
 }))
 render(<TrackingMonitor account={account}/>)
 fireEvent.click(await screen.findByRole('button',{name:'Sinkronkan pelacakan'}))
 await screen.findByText(/Pembaruan pelacakan dijadwalkan/)
 expect(requests.find(x=>x.path.endsWith('/refresh'))).toEqual({path:'/api/dashboard/tracking-monitor/refresh',method:'POST',body:{account_id:'A'}})
})
