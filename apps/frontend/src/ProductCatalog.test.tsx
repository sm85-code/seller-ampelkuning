import {render,screen,fireEvent,waitFor,cleanup,within} from '@testing-library/react'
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
 await screen.findAllByText(/Data Belum Terbaru/)
 expect(screen.getByText(/Total Sesuai Toko/)).toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Cari Berdasarkan'),{target:{value:'sku'}})
 fireEvent.change(screen.getByLabelText('Cari Produk'),{target:{value:'KTH-001'}})
 fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>expect(calls.some(x=>x.path.includes('search_by=sku')&&x.path.includes('keyword=KTH-001'))).toBe(true))
 await screen.findAllByText(/Data Belum Terbaru/)
 fireEvent.click(screen.getAllByRole('button',{name:'Rincian'})[0])
 await screen.findByRole('dialog',{name:'Detail Produk'})
 expect(calls.find(x=>x.path.includes('product-actions/detail'))?.body).toMatchObject({account_id:'A',product_id:'P',store_id:'S'})
 expect(calls.filter(x=>x.path.includes('product-actions/'))).toHaveLength(1)
})
it('automatically uses the catalog endpoint fallback and keeps filters',async()=>{
 const calls:string[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  calls.push(input)
  if(input.includes('/stores'))return json({stores:[]})
  return json({products:[product],total:1,complete:true,source:'live',synced_at:'2026-12-25T12:00:00Z',native_statuses:['onsale'],can_refresh:false})
 }))
 render(<Dashboard account={account} menu="products"/>)
 expect(await screen.findByText('Belum Tersinkron')).toBeInTheDocument()
 expect(document.querySelector('.context-sync-compact .sync-time')).toHaveTextContent('—')
 expect(screen.getByText('Belum Tersinkron')).toBeInTheDocument()
 expect(screen.queryByText('Diperbarui di EasyBoss · Belum Terverifikasi')).not.toBeInTheDocument()
 expect(screen.queryByLabelText('Sumber Katalog')).not.toBeInTheDocument()
 expect(screen.queryByText('EasyBoss live')).not.toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Cari Berdasarkan'),{target:{value:'sku'}})
 fireEvent.change(screen.getByLabelText('Cari Produk'),{target:{value:'KTH-001'}})
 fireEvent.click(screen.getByRole('button',{name:'Cari'}))
 await waitFor(()=>expect(calls.some(x=>x.includes('product-catalog')&&x.includes('fallback_live=true')&&x.includes('search_by=sku')&&x.includes('keyword=KTH-001'))).toBe(true))
 expect(calls.some(x=>x.startsWith('/api/dashboard/products?'))).toBe(false)
})

it('filters native status and queues only the explicitly selected store',async()=>{
 const calls:{path:string;body?:unknown}[]=[]
 vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  calls.push({path:input,body:init.body?JSON.parse(String(init.body)):undefined})
  if(input.includes('/stores'))return json({stores:[{shopId:'S',shopName:'Toko S',platform:'shopee',operational_status:'active'}]})
  if(input.includes('/sync/operations'))return json({items:[]},init.method==='POST'?202:200)
  return json({products:[product],total:1,complete:true,source:'EasyBoss snapshot',can_refresh:true,sync_status:'success',native_statuses:['forsale','onsale']})
 }))
 render(<Dashboard account={{...account,store_ids:null,write_enabled:true,permissions:{products:['read','write']}}} menu="products" canSync/>)
 const button=await screen.findByRole('button',{name:'Sinkronkan'})
 expect(button).toBeDisabled()
 fireEvent.change(screen.getByLabelText('Status Asli Produk'),{target:{value:'forsale'}})
 await waitFor(()=>expect(calls.some(x=>x.path.includes('native_status=forsale'))).toBe(true))
 fireEvent.change(await screen.findByLabelText('Toko'),{target:{value:'S'}})
 await waitFor(()=>expect(screen.getByRole('button',{name:'Sinkronkan'})).toBeEnabled())
 fireEvent.click(screen.getByRole('button',{name:'Sinkronkan'}))
 expect(calls.some(x=>x.path==='/api/sync/operations'&&x.body)).toBe(false)
 fireEvent.click(within(screen.getByRole('dialog',{name:'Konfirmasi tindakan'})).getByRole('button',{name:'Konfirmasi'}))
 await waitFor(()=>expect(calls.find(x=>x.path==='/api/sync/operations'&&x.body)?.body).toEqual({account_id:'A',targets:[{kind:'products',platform:'shopee',store_id:'S'}]}))
 expect(calls.some(x=>x.path.includes('/product-actions/')||x.path.includes('/sync/datasets'))).toBe(false)
})
