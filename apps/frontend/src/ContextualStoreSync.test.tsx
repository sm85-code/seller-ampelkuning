import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react'
import {afterEach,expect,it,vi} from 'vitest'
import {StoreSync} from './ui/StoreSync'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{stores:['read']}}
const json=(v:unknown)=>new Response(JSON.stringify(v),{status:200,headers:{'Content-Type':'application/json'}})
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('shows simple status and queues only the selected marketplace',async()=>{
 const writes:unknown[]=[]
 const fetcher=vi.fn(async(_url:string,init:RequestInit)=>{
  if(init.method==='POST'){writes.push(JSON.parse(String(init.body)));return json({synced:false,synced_at:null,pending:true,reason:null})}
  return json({synced:true,synced_at:'2026-12-30T12:00:00Z',pending:false,reason:null})
 })
 vi.stubGlobal('fetch',fetcher)
 render(<StoreSync account={account} platform="shopee" onSynced={()=>{}}/>)
 expect(await screen.findByText('Tersinkron')).toBeInTheDocument()
 expect(screen.getByText(/Terakhir:/)).toHaveTextContent('19:00 WIB')
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan'}))
 await waitFor(()=>expect(writes).toEqual([{account_id:'A',platform:'shopee'}]))
 expect(fetcher).toHaveBeenCalledWith('/api/sync/stores?account_id=A&platform=shopee',expect.anything())
})
