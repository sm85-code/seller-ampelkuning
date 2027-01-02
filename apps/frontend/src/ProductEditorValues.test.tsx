import {render,screen,fireEvent,within} from '@testing-library/react'
import {describe,it,expect,vi} from 'vitest'
import {ProductEditorWorkspace} from './pages/ProductEditorWorkspace'
import {editorImages,editorPackage,editorSkus,skuValues} from './pages/productEditorValues'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{products:['read','write']}}
const product={itemId:'I',shopId:'S',title:'Partisi',skus:[{platformSkuId:'12',skuSubName:'Putih',outerSkuId:'P'}]}
const detail={description:'Deskripsi lama',descriptionType:'normal',weight:'1.250',dimension:{packageLength:120,packageWidth:10,packageHeight:200},preOrder:{isPreOrder:true,daysToShip:5},imageUrls:['https://example.invalid/1.jpg','https://example.invalid/2.jpg'],hasModel:true,modelList:[{modelId:'12',modelSku:'P',priceInfo:{originalPrice:'150000.00'},stockInfo:{currentStock:0}}]}
function workspace(section:'photos'|'description'|'shipping'|'preorder'|'price'){
 return render(<ProductEditorWorkspace account={account} product={product} detail={detail} platform="shopee" status="onsale" refresh={vi.fn()} initialSection={section}/>)
}
describe('Nilai editor produk',()=>{
 it('membaca nilai paket dan mempertahankan nol sebagai stok yang sah',()=>{
  expect(editorPackage(detail,'shopee')).toMatchObject({weight:'1.250',dims:['120','10','200'],enabled:true,days:'5'})
  expect(skuValues(editorSkus(product,detail,'shopee')[0])).toEqual({price:'150000',stock:'0'})
  expect(editorPackage({},'shopee').enabled).toBeNull()
 })
 it('menampilkan nilai aktual dan menonaktifkan pratinjau tanpa perubahan',()=>{
  workspace('shipping')
  expect(screen.getByLabelText('Berat Baru (kg)')).toHaveValue('1.250')
  expect(screen.getByRole('button',{name:'Pratinjau atribut'})).toBeDisabled()
  fireEvent.click(screen.getByRole('button',{name:/Dimensi paket/}))
  expect(screen.getByLabelText('Panjang (cm)')).toHaveValue('120')
  expect(screen.getByLabelText('Lebar (cm)')).toHaveValue('10')
  expect(screen.getByLabelText('Tinggi (cm)')).toHaveValue('200')
 })
 it('menampilkan deskripsi dan preorder yang sudah aktif',()=>{
  workspace('description')
  expect(screen.getByLabelText('Teks Deskripsi')).toHaveValue('Deskripsi lama')
  fireEvent.click(screen.getByRole('button',{name:'Preorder'}))
  expect(screen.getByLabelText('Status')).toHaveValue('true')
  expect(screen.getByLabelText('Hari Persiapan')).toHaveValue('5')
 })
 it('menampilkan harga dan stok SKU yang terverifikasi',()=>{
  workspace('price')
  expect(screen.getByLabelText('Harga Baru (Rp)')).toHaveValue('150.000')
  expect(screen.getByLabelText('Stok Baru')).toHaveValue('0')
  expect(screen.getByRole('button',{name:'Pratinjau harga / stok'})).toBeDisabled()
 })
 it('memusatkan kontrol foto pada pilihan aktif',()=>{
  workspace('photos')
  fireEvent.click(screen.getByRole('button',{name:'Pilih foto 2'}))
  expect(screen.getByText('Foto 2 dipilih')).toBeInTheDocument()
  const controls=screen.getByText('Atur foto terpilih').closest('details')!
  fireEvent.click(within(controls).getByText('Atur foto terpilih'))
  fireEvent.click(within(controls).getByRole('button',{name:'Geser ke kiri'}))
  expect(screen.getByText('Foto 1 dipilih')).toBeInTheDocument()
 })
 it('menjelaskan COD Shopee yang tidak didukung dan menampilkan kontrol TikTok',()=>{
  const view=workspace('preorder')
  fireEvent.click(screen.getByRole('button',{name:'COD'}))
  expect(screen.getByText('COD belum dapat diatur di Seller')).toBeInTheDocument()
  view.unmount()
  render(<ProductEditorWorkspace account={account} product={product} detail={{isCodOpen:'1'}} platform="tiktok" status="onsale" refresh={vi.fn()}/>)
  fireEvent.click(screen.getByRole('button',{name:'COD'}))
  expect(screen.getByLabelText('Status')).toHaveValue('true')
  fireEvent.change(screen.getByLabelText('Status'),{target:{value:'false'}})
  expect(screen.getByRole('button',{name:'Pratinjau atribut'})).toBeEnabled()
 })
 it('menampilkan seluruh galeri Lazada dari images dan memilih foto',()=>{
  const images=['https://example.invalid/1.jpg','https://example.invalid/2.jpg']
  expect(editorImages({images},'lazada')).toEqual(images)
  expect(editorImages({images:['javascript:bad']},'lazada',{picUrl:images[0]})).toEqual([images[0]])
  render(<ProductEditorWorkspace account={account} product={product} detail={{images}} platform="lazada" status="onsale" refresh={vi.fn()}/>)
  expect(screen.getByRole('button',{name:'Foto Produk'})).toHaveTextContent('2 foto')
  fireEvent.click(screen.getByRole('button',{name:'Pilih foto 2'}))
  expect(screen.getByRole('button',{name:'Pilih foto 2'})).toHaveAttribute('aria-pressed','true')
 })
})
