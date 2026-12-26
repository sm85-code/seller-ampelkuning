import {render,screen,fireEvent,waitFor} from '@testing-library/react'
import {it,expect,vi} from 'vitest'
import {Dashboard} from './pages/Dashboard'
import type {Account} from './api'

const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{stores:['read']}}
const json=(data:unknown)=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}})
it('shows visibility controls on both layouts and preserves marketplace tabs',async()=>{
 let hidden=false
 const writes:unknown[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  const url=new URL(input,'https://seller.example')
  if(url.pathname.endsWith('/visibility')){const body=JSON.parse(String(init.body));writes.push(body);hidden=body.hidden;return json({hidden})}
  const store={shopId:'S',platform:'shopee',shopDisplay:'Toko Uji',shopName:'Toko Uji',status:'normal',hidden,hidden_reason:hidden?'manual':null}
  const rows=hidden&&!url.searchParams.has('include_hidden')?[]:[store]
  return json({stores:rows,total:rows.length,complete:true,can_manage_visibility:true})
 }))
 render(<Dashboard account={account} menu="stores"/>)
 const hide=await screen.findAllByRole('button',{name:'Sembunyikan'})
 expect(hide.length).toBeGreaterThan(0)
 fireEvent.click(hide[0])
 await waitFor(()=>expect(screen.queryByRole('button',{name:'Sembunyikan'})).not.toBeInTheDocument())
 fireEvent.click(screen.getByLabelText('Tampilkan Toko Tersembunyi'))
 expect((await screen.findAllByText('Disembunyikan Manual')).length).toBeGreaterThan(0)
 const show=await screen.findAllByRole('button',{name:'Tampilkan'})
 fireEvent.click(show[0])
 await screen.findAllByRole('button',{name:'Sembunyikan'})
 expect(writes).toEqual([{account_id:'A',platform:'shopee',store_id:'S',hidden:true},{account_id:'A',platform:'shopee',store_id:'S',hidden:false}])
 expect(screen.getByRole('button',{name:'Shopee'})).toBeInTheDocument()
})
