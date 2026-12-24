import {render,screen,fireEvent,waitFor} from '@testing-library/react'
import {describe,it,expect,vi,beforeEach} from 'vitest'
import {ProductActions} from './Pages'
import {ProductTitleActions,ProductAttributeActions} from './pages/Produk'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{products:['read','write']}}
const product={itemId:'ITEM',shopId:'A',title:'Product',skus:[{platformSkuId:'SKU',itemSkuId:'LOCAL',originalPrice:100,stock:8}]}
let calls:Record<string,unknown>[]=[]
beforeEach(()=>{
 calls=[]
 vi.stubGlobal('fetch',vi.fn(async(_input:string,init:RequestInit)=>{
  const body=JSON.parse(String(init.body));calls.push(body)
  return new Response(JSON.stringify(body.dry_run?{intent_token:'synthetic-intent',changes:[{kind:'price',before:{SKU:100},after:{SKU:200}}]}:{applied:true}),{status:200,headers:{'Content-Type':'application/json'}})
 }))
})
describe('Product price and stock',()=>{
 it('requires preview and explicit confirmation with identical SKU and values',async()=>{
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  const refresh=vi.fn()
  render(<ProductActions account={account} product={product} platform="shopee" status="onsale" refresh={refresh}/>)
  fireEvent.change(screen.getByLabelText('Harga Baru (Rp)'),{target:{value:'200'}})
  fireEvent.click(screen.getByRole('button',{name:'Pratinjau harga / stok'}))
  expect(await screen.findByText('Sebelum / Sesudah')).toBeInTheDocument()
  const button=screen.getByRole('button',{name:'Konfirmasi perubahan nyata'})
  fireEvent.click(button);expect(calls.length).toBe(1)
  fireEvent.click(button)
  await waitFor(()=>expect(refresh).toHaveBeenCalled())
  expect(calls[0]).toMatchObject({account_id:'A',store_id:'A',product_id:'ITEM',platform_sku_id:'SKU',price:200,dry_run:true,confirm:false})
  expect(calls[1]).toMatchObject({account_id:'A',store_id:'A',product_id:'ITEM',platform_sku_id:'SKU',price:200,dry_run:false,confirm:true,intent_token:'synthetic-intent'})
  confirm.mockRestore()
 })
 it('does not expose execution when account writing is disabled',()=>{
  render(<ProductActions account={{...account,write_enabled:false}} product={product} platform="shopee" status="onsale" refresh={()=>{}}/>)
  expect(screen.getByText('Aksi tulis produk tidak diizinkan untuk akun atau status ini.')).toBeInTheDocument()
  expect(screen.queryByRole('button',{name:'Konfirmasi perubahan nyata'})).not.toBeInTheDocument()
 })
})


it('does not expose product writes to read-only staff even when account is writable',()=>{
 render(<ProductActions account={{...account,permissions:{products:['read']}}} product={product} platform="shopee" status="onsale" refresh={()=>{}}/>)
 expect(screen.queryByRole('button',{name:'Pratinjau harga / stok'})).not.toBeInTheDocument()
 expect(screen.getByText('Aksi tulis produk tidak diizinkan untuk akun atau status ini.')).toBeInTheDocument()
})

it('formats price input and preview without changing the numeric API payload',async()=>{
 render(<ProductActions account={account} product={product} platform="shopee" status="onsale" refresh={()=>{}}/>)
 const price=screen.getByLabelText('Harga Baru (Rp)')
 fireEvent.change(price,{target:{value:'1250000'}});expect(price).toHaveValue('1.250.000')
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau harga / stok'}))
 expect(await screen.findByText('Sebelum: SKU SKU: Rp100')).toBeInTheDocument()
 expect(calls[0].price).toBe(1250000)
})

it('edits title only after preview and explicit confirmation',async()=>{
 const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
 const refresh=vi.fn()
 render(<ProductTitleActions account={account} product={product} platform="lazada" status="onsale" refresh={refresh}/>)
 fireEvent.click(screen.getByText('Edit Nama Produk'))
 fireEvent.change(screen.getByLabelText('Nama Baru'),{target:{value:'New product name'}})
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau nama produk'}))
 const button=await screen.findByRole('button',{name:'Konfirmasi nama baru'})
 fireEvent.click(button);expect(calls).toHaveLength(1)
 fireEvent.click(button)
 await waitFor(()=>expect(refresh).toHaveBeenCalled())
 expect(calls[0]).toMatchObject({product_id:'ITEM',new_title:'New product name',dry_run:true,confirm:false})
 expect(calls[1]).toMatchObject({product_id:'ITEM',new_title:'New product name',dry_run:false,confirm:true,intent_token:'synthetic-intent'})
 confirm.mockRestore()
})

it('previews attributes with identical payload and explicit confirmation',async()=>{
 const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
 const refresh=vi.fn()
 render(<ProductAttributeActions account={account} product={product} detail={{}} platform="lazada" status="onsale" refresh={refresh}/>)
 fireEvent.click(screen.getByText('Edit Atribut Produk'))
 fireEvent.change(screen.getByLabelText('Atribut'),{target:{value:'weight'}})
 fireEvent.change(screen.getByLabelText('Berat Baru (kg)'),{target:{value:'2.5'}})
 expect(screen.getByRole('button',{name:'Pratinjau atribut'})).toBeDisabled()
 fireEvent.click(screen.getByRole('checkbox'))
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau atribut'}))
 const button=await screen.findByRole('button',{name:'Konfirmasi atribut baru'})
 fireEvent.click(button);expect(calls).toHaveLength(1)
 fireEvent.click(button)
 await waitFor(()=>expect(refresh).toHaveBeenCalled())
 expect(calls[0]).toMatchObject({attribute:'weight',weight_kg:'2.5',all_variants:true,dry_run:true,confirm:false})
 expect(calls[1]).toMatchObject({attribute:'weight',weight_kg:'2.5',all_variants:true,dry_run:false,confirm:true,intent_token:'synthetic-intent'})
 confirm.mockRestore()
})

it('moves an existing gallery image without replacing or deleting another image',async()=>{
 render(<ProductAttributeActions account={account} product={product} detail={{imageUrls:['https://example.invalid/a.jpg','https://example.invalid/b.jpg']}} platform="shopee" status="onsale" refresh={()=>{}}/>)
 fireEvent.click(screen.getByText('Edit Atribut Produk'))
 fireEvent.change(screen.getByLabelText('Atribut'),{target:{value:'gallery'}})
 expect(screen.getByRole('button',{name:'Pratinjau atribut'})).toBeDisabled()
 fireEvent.click(screen.getByRole('button',{name:'Turunkan foto 1'}))
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau atribut'}))
 await screen.findByRole('button',{name:'Konfirmasi atribut baru'})
 expect(calls[0]).toMatchObject({attribute:'gallery',image_order:[2,1],dry_run:true,confirm:false})
})
it('offers only the server-supplied authorised brand choices',async()=>{
 render(<ProductAttributeActions account={account} product={product} detail={{brandOptions:[{brandId:'0',brandName:'No Brand'}]}} platform="tiktok" status="onsale" refresh={()=>{}}/>)
 fireEvent.click(screen.getByText('Edit Atribut Produk'))
 fireEvent.change(screen.getByLabelText('Atribut'),{target:{value:'brand'}})
 expect(screen.getByRole('option',{name:'No Brand'})).toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Merek yang Diotorisasi'),{target:{value:'0'}})
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau atribut'}))
 await screen.findByRole('button',{name:'Konfirmasi atribut baru'})
 expect(calls[0]).toMatchObject({attribute:'brand',brand_id:'0',dry_run:true})
})
it('selects one variant explicitly for SKU edits',async()=>{
 render(<ProductAttributeActions account={account} product={product} detail={{}} platform="tiktok" status="onsale" refresh={()=>{}}/>)
 fireEvent.click(screen.getByText('Edit Atribut Produk'))
 fireEvent.change(screen.getByLabelText('Atribut'),{target:{value:'sku_code'}})
 expect(screen.getByRole('button',{name:'Pratinjau atribut'})).toBeDisabled()
 fireEvent.change(screen.getByLabelText('Varian'),{target:{value:'SKU'}})
 fireEvent.change(screen.getByLabelText('Kode SKU Baru'),{target:{value:'NEW'}})
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau atribut'}))
 await screen.findByRole('button',{name:'Konfirmasi atribut baru'})
 expect(calls[0]).toMatchObject({attribute:'sku_code',platform_sku_id:'SKU',text:'NEW',dry_run:true})
})

it('edits the gallery including replacing and adding a CDN photo',async()=>{
 render(<ProductAttributeActions account={account} product={product} detail={{imageUrls:['https://cf.shopee.co.id/file/a']}} platform="shopee" status="onsale" refresh={()=>{}}/>)
 fireEvent.click(screen.getByText('Edit Atribut Produk'))
 fireEvent.change(screen.getByLabelText('Atribut'),{target:{value:'gallery'}})
 fireEvent.change(screen.getByLabelText('Mode Foto'),{target:{value:'edit'}})
 fireEvent.change(screen.getByLabelText('URL Foto Tambahan'),{target:{value:'https://cf.shopee.co.id/file/b'}})
 fireEvent.click(screen.getByRole('button',{name:'Tambahkan foto'}))
 fireEvent.click(screen.getByRole('button',{name:'Pratinjau atribut'}))
 await screen.findByRole('button',{name:'Konfirmasi atribut baru'})
 expect(calls[0]).toMatchObject({attribute:'gallery',image_urls:['https://cf.shopee.co.id/file/a','https://cf.shopee.co.id/file/b'],dry_run:true})
})
