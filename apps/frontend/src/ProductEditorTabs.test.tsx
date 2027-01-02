import {useState} from 'react'
import {render,screen,fireEvent} from '@testing-library/react'
import {describe,it,expect} from 'vitest'
import {ProductEditorTabs,sectionKinds} from './pages/ProductEditorTabs'
function Draft(){const [value,setValue]=useState('');return <input aria-label="Draf" value={value} onChange={e=>setValue(e.target.value)}/>}
describe('Editor produk',()=>{
 it('menampilkan satu bagian dan mempertahankan draf saat berpindah',()=>{
  render(<ProductEditorTabs render={s=>s==='info'?<Draft/>:<p>{s}</p>}/>)
  expect(screen.getByRole('button',{name:'Foto Produk'})).toHaveAttribute('aria-current','page')
  fireEvent.click(screen.getByRole('button',{name:'Nama Produk'}))
  fireEvent.change(screen.getByLabelText('Draf'),{target:{value:'Nama baru'}})
  fireEvent.click(screen.getByRole('button',{name:'Harga dan Stok'}))
  expect(screen.queryByLabelText('Draf')).not.toBeVisible()
  fireEvent.click(screen.getByRole('button',{name:'Nama Produk'}))
  expect(screen.getByLabelText('Draf')).toHaveValue('Nama baru')
 })
 it('membuka harga langsung dan mempertahankan bagian saat kembali ke daftar',()=>{
  render(<ProductEditorTabs initialSection="price" render={s=><p>{s}</p>}/>)
  expect(screen.getByRole('button',{name:'Harga dan Stok'})).toHaveAttribute('aria-current','page')
  fireEvent.click(screen.getByRole('button',{name:/Semua bagian/}))
  expect(document.querySelector('.product-editor-sections')).toHaveClass('is-mobile-overview')
  fireEvent.click(screen.getByRole('button',{name:'Pengiriman'}))
  expect(screen.getByRole('button',{name:'Pengiriman'})).toHaveAttribute('aria-current','page')
 })
 it('membatasi pilihan sesuai kontrak platform',()=>{
  expect(sectionKinds('variants',['sku_code','parent_sku','variants'])).toEqual(['variants','parent_sku','sku_code'])
  expect(sectionKinds('photos',['notes','preorder'])).toEqual([])
  expect(sectionKinds('shipping',['notes','preorder','weight'])).toEqual(['weight'])
 })
})
