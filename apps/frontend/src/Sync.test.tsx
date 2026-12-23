import {render,screen,fireEvent,waitFor,within} from '@testing-library/react'
import {it,expect,vi} from 'vitest'
import {Sinkronisasi} from './pages/Sinkronisasi'
import type {Account,User} from './api'
const account:Account={id:'A',account_label:'Akun A',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{orders:['read']}}
const user:User={id:'U',email:'u@example.invalid',full_name:'Uji',role:'super_admin',active:true,accounts:[account]}
const slot={dataset:'orders:shopee',status:'not_synced',attempts:0,row_count:null,synced_at:null,error_code:null,interval_minutes:null,next_due_at:null}
const json=(x:unknown,status=200)=>new Response(JSON.stringify(x),{status,headers:{'Content-Type':'application/json'}})

it('queues read-only account-specific refresh and offers SA scheduling',async()=>{
 const requests:Record<string,unknown>[]=[]
 let current={...slot}
 vi.stubGlobal('fetch',vi.fn(async(_url:string,init:RequestInit)=>{
  if(init.method==='POST'){
   const body=JSON.parse(String(init.body));requests.push(body)
   current={...current,status:'queued',interval_minutes:body.interval_minutes??null}
   return json(current,202)
  }
  return json({datasets:[current]})
 }))
 render(<Sinkronisasi account={account} user={user}/>)
 const row=await screen.findByRole('region',{name:'orders:shopee'})
 fireEvent.change(within(row).getByLabelText(/Interval otomatis/),{target:{value:'15'}})
 fireEvent.click(within(row).getByRole('button',{name:'Simpan jadwal'}))
 await waitFor(()=>expect(requests).toEqual([{account_id:'A',dataset:'orders:shopee',interval_minutes:15}]))
 expect(await within(row).findByText('Dalam antrean')).toBeInTheDocument()
 expect(within(row).getByRole('button',{name:'Sinkronkan data'})).toBeDisabled()
})

it('shows stale snapshot on failure and excludes schedule editing for account admins',async()=>{
 const current={...slot,status:'failed',row_count:4,synced_at:'2026-12-23T12:00:00Z',error_code:'upstream_unavailable'}
 const fetcher=vi.fn(async(_url:string,init:RequestInit)=>init.method==='POST'?json({...current,status:'queued'},202):json({datasets:[current]}))
 vi.stubGlobal('fetch',fetcher)
 render(<Sinkronisasi account={account} user={{...user,role:'account_admin'}}/>)
 expect(await screen.findByText(/Data sebelumnya tetap tersimpan/)).toBeInTheDocument()
 expect(screen.queryByLabelText(/Interval otomatis/)).not.toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan data'}))
 await waitFor(()=>expect(fetcher).toHaveBeenCalledWith('/api/sync/datasets',expect.objectContaining({body:JSON.stringify({account_id:'A',dataset:'orders:shopee'})})))
})
