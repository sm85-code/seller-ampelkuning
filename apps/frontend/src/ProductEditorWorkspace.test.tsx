import {render,screen,fireEvent} from '@testing-library/react'
import {describe,it,expect,vi} from 'vitest'
import {ProductEditorWorkspace} from './pages/ProductEditorWorkspace'
import type {Account} from './api'
const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{products:['read','write']}}
const product={itemId:'I',shopId:'S',title:'Produk'}
const detail={salePropType:'multiple',imageUrls:['https://example.invalid/1.jpg','https://example.invalid/2.jpg'],standardiseTierVariation:[{variationName:'Warna',variationOptionList:[{variationOptionName:'Putih'},{variationOptionName:'Hitam'}]}]}
describe('Ruang kerja editor produk',()=>{
 it('menampilkan foto dan variasi yang ada saat bagian dibuka langsung',()=>{
  render(<ProductEditorWorkspace account={account} product={product} detail={detail} platform="shopee" status="onsale" refresh={vi.fn()}/>)
  fireEvent.click(screen.getByRole('tab',{name:'Foto'}))
  expect(screen.getByRole('img',{name:'Foto 1'})).toHaveAttribute('src',detail.imageUrls[0])
  fireEvent.click(screen.getByRole('tab',{name:'Variasi dan SKU'}))
  expect(screen.getByLabelText('Nama Variasi 1')).toHaveValue('Warna')
  expect(screen.getByLabelText('Pilihan 1')).toHaveValue('Putih')
 })
 it('menutup akses tulis untuk akun baca saja',()=>{
  render(<ProductEditorWorkspace account={{...account,write_enabled:false}} product={product} detail={detail} platform="shopee" status="onsale" refresh={vi.fn()}/>)
  expect(screen.getByRole('alert')).toBeInTheDocument()
  expect(screen.queryByRole('tab')).not.toBeInTheDocument()
 })
})
