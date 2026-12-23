import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react'
import {afterEach,expect,it,vi} from 'vitest'
import {Dashboard} from './Pages'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:['S'],permissions:{products:['read']}}
const product={itemId:'P',platformItemId:'PL',shopId:'S',itemTitle:'Partisi putih',price:10000,skus:[{outerSkuId:'KTH-001'}]}
const json=(v:unknown,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('searches complete scoped catalogue by SKU and opens only verified live detail',async()=>{
 const calls:{path:string;body?:unknown}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  calls.push({path:input,body:init.body?JSON.parse(String(init.body)):undefined})
  if(input.startsWith('/api/dashboard/product-actions/detail'))return json({product,detail:{description:'Deskripsi live'}})
  if(input.startsWith('/api/dashboard/stores'))return json({stores:[{shopId:'S',shopName:'Toko S'}]})
  return json({products:[product],total:21,complete:false,next_page:2,source:'EasyBoss snapshot',synced_at:'2026-12-23T12:00:00Z',stale:true,scoped_total:true})
 }))
 render(<Dashboard account={account} menu="products"/>)
 await screen.findByText(/Data belum segar/)
 expect(screen.getByText(/Total sesuai toko/)).toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Cari berdasarkan'),{target:{value:'sku'}})
 fireEvent.change(screen.getByLabelText('Cari produk'),{target:{value:'KTH-001'}})
 fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>expect(calls.some(x=>x.path.includes('search_by=sku')&&x.path.includes('keyword=KTH-001'))).toBe(true))
 await screen.findByText(/Data belum segar/)
 fireEvent.click(screen.getAllByRole('button',{name:'Rincian'})[0])
 await screen.findByRole('dialog',{name:'Rincian Produk'})
 expect(calls.find(x=>x.path.includes('product-actions/detail'))?.body).toMatchObject({account_id:'A',product_id:'P',store_id:'S'})
 expect(calls.filter(x=>x.path.includes('product-actions/'))).toHaveLength(1)
})
it('uses live listing if snapshot is absent without silently falling back from SKU search',async()=>{
 const calls:string[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  calls.push(input)
  if(input.includes('product-catalog'))return json({detail:'Snapshot katalog belum tersedia'},404)
  if(input.includes('/stores'))return json({stores:[]})
  return json({products:[product],total:1,complete:true})
 }))
 render(<Dashboard account={account} menu="products"/>)
 await screen.findByText(/Data langsung EasyBoss/)
 expect(screen.getByLabelText('Sumber katalog')).toHaveValue('live')
 expect(calls.some(x=>x.startsWith('/api/dashboard/products?'))).toBe(true)
})

it('filters native status and only queues local catalogue refresh for permitted users',async()=>{
 const calls:{path:string;body?:unknown}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  calls.push({path:input,body:init.body?JSON.parse(String(init.body)):undefined})
  if(input.includes('/stores'))return json({stores:[]})
  if(input.includes('/sync/datasets'))return json({status:'queued'},202)
  return json({products:[product],total:1,complete:true,source:'EasyBoss snapshot',can_refresh:true,sync_status:'success',native_statuses:['forsale','onsale']})
 }))
 render(<Dashboard account={{...account,store_ids:null}} menu="products"/>)
 await screen.findByRole('button',{name:'Sinkronkan katalog'})
 fireEvent.change(screen.getByLabelText('Status asli produk'),{target:{value:'forsale'}})
 await waitFor(()=>expect(calls.some(x=>x.path.includes('native_status=forsale'))).toBe(true))
 fireEvent.click(await screen.findByRole('button',{name:'Sinkronkan katalog'}))
 await waitFor(()=>expect(calls.find(x=>x.path==='/api/sync/datasets')?.body).toEqual({account_id:'A',dataset:'products:shopee:onsale'}))
 expect(calls.some(x=>x.path.includes('/product-actions/'))).toBe(false)
})
