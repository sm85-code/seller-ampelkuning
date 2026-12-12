import {render,screen,within,waitFor,fireEvent} from '@testing-library/react'
import {describe,it,expect,vi,beforeEach} from 'vitest'
import {Dashboard,Management} from './Pages'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{orders:['read','write']}}
const row={platformOrderSn:'ORDER-A',shopId:'A',platform:'tiktok'}
let calls:{path:string;body?:Record<string,unknown>}[]=[]
const json=(data:unknown)=>new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}})
beforeEach(()=>{
 calls=[];vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  const body=init.body?JSON.parse(String(init.body)):undefined;calls.push({path:input,body})
  if(input.startsWith('/api/dashboard/orders/'))return json({order:row})
  if(input.startsWith('/api/dashboard/orders?'))return json({orders:[row],complete:true,total:1})
  if(input.endsWith('/options'))return json({courier:'JNE',collection_method:'dropoff',supported_methods:['platform_default'],label_available:true})
  if(input.endsWith('/arrange'))return json(body?.dry_run?{dry_run:true,intent_token:'synthetic-intent'}:{arranged:true})
  if(input==='/api/admin/accounts')return json([account])
  return json([])
 }))
})
describe('Stage 2A shipping',()=>{
 it('previews one order, never mutates until explicit confirmation',async()=>{
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  render(<Dashboard account={account} menu="orders"/>)
  const detail=await screen.findAllByRole('button',{name:'Rincian'})
  fireEvent.click(detail[0])
  fireEvent.click(await screen.findByRole('button',{name:'Proses & Atur Pengiriman'}))
  const modal=await screen.findByRole('dialog',{name:'Pratinjau pengiriman'})
  expect(within(modal).getByText('Kurir: JNE')).toBeInTheDocument()
  expect(within(modal).getByRole('button',{name:'Cetak Resi'})).toBeInTheDocument()
  fireEvent.click(within(modal).getByRole('button',{name:'Konfirmasi proses'}))
  expect(calls.some(c=>c.path.endsWith('/arrange'))).toBe(false)
  fireEvent.click(within(modal).getByRole('button',{name:'Konfirmasi proses'}))
  await waitFor(()=>expect(calls.find(c=>c.path.endsWith('/arrange')&&c.body?.dry_run===false)?.body).toEqual({account_id:'A',order_id:'ORDER-A',store_id:'A',dry_run:false,confirm:true,method:'platform_default',intent_token:'synthetic-intent'}))
  confirm.mockRestore()
 })
 it('keeps write disabled in read-only mode',async()=>{
  render(<Dashboard account={{...account,write_enabled:false}} menu="orders"/>)
  expect(await screen.findByText('Mode tulis belum diaktifkan Super Admin.')).toBeInTheDocument()
  fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
  expect(await screen.findByRole('button',{name:'Periksa pengiriman / resi'})).toBeInTheDocument()
  expect(screen.queryByRole('button',{name:'Proses & Atur Pengiriman'})).not.toBeInTheDocument()
 })
 it('requires confirmation before admin toggles write',async()=>{
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  render(<Management kind="admin" accounts={[account]} onChanged={async()=>{}}/>)
  fireEvent.click(await screen.findByRole('button',{name:'Akun EasyBoss'}))
  const buttons=await screen.findAllByRole('button',{name:'Matikan Aksi Tulis'})
  fireEvent.click(buttons[0])
  expect(calls.some(c=>c.path==='/api/admin/accounts/A')).toBe(false)
  fireEvent.click(buttons[0])
  await waitFor(()=>expect(calls.find(c=>c.path==='/api/admin/accounts/A')?.body).toEqual({write_enabled:false}))
  confirm.mockRestore()
 })
})
