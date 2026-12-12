import {render,screen,fireEvent,within} from '@testing-library/react'
import {it,expect,vi,beforeEach} from 'vitest'
import {Dashboard} from './Pages'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{products:['read','write']}}
const row={itemId:'A',shopId:'A',title:'Produk',price:100,stock:5}
let bodies:Record<string,unknown>[]=[]
beforeEach(()=>{
 bodies=[];vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
  const body=init.body?JSON.parse(String(init.body)):undefined
  if(body)bodies.push(body)
  const result=input.includes('/price-stock')?{proposed:{price:200,stock:0},applied:false}:input.includes('/products/')?{product:row}:{products:[row],complete:true,total:1}
  return new Response(JSON.stringify(result),{status:200,headers:{'Content-Type':'application/json'}})
 }))
})
it('previews changes but never offers unverified mutation',async()=>{
 render(<Dashboard account={account} menu="products"/>)
 fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
 fireEvent.change(await screen.findByLabelText('Harga usulan (Rp)'),{target:{value:'200'}})
 fireEvent.change(screen.getByLabelText('Stok usulan'),{target:{value:'0'}})
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau edit harga/stok'}))
 const modal=await screen.findByRole('dialog',{name:'Pratinjau produk'})
 expect(within(modal).getByText('Harga usulan: 200')).toBeInTheDocument()
 expect(bodies[0]).toMatchObject({account_id:'A',store_id:'A',product_id:'A',price:200,stock:0,dry_run:true,confirm:false})
 expect(within(modal).queryByRole('button',{name:/konfirmasi/i})).not.toBeInTheDocument()
 fireEvent.click(within(modal).getByRole('button',{name:'Tutup'}))
})
it('hides edit preview for read-only account',async()=>{
 render(<Dashboard account={{...account,write_enabled:false}} menu="products"/>)
 expect(await screen.findByText('Mode tulis belum diaktifkan Super Admin.')).toBeInTheDocument()
 fireEvent.click((await screen.findAllByRole('button',{name:'Rincian'}))[0])
 expect(await screen.findByText(/Rincian SKU/)).toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Pratinjau edit harga/stok'})).not.toBeInTheDocument()
})
