import {useState} from 'react'
import {render,screen,fireEvent} from '@testing-library/react'
import {describe,it,expect} from 'vitest'
import {ProductEditorTabs,sectionKinds} from './pages/ProductEditorTabs'
function Draft(){const [value,setValue]=useState('');return <input aria-label="Draf" value={value} onChange={e=>setValue(e.target.value)}/>}
describe('Editor produk',()=>{
 it('membuka foto dahulu dan menjaga draf saat berpindah bagian',()=>{
  render(<ProductEditorTabs render={s=>s==='info'?<Draft/>:<p>{s}</p>}/>)
  expect(screen.getByRole('button',{name:/Foto Produk/})).toHaveAttribute('aria-expanded','true')
  fireEvent.click(screen.getByRole('button',{name:/Nama Produk/}))
  fireEvent.change(screen.getByLabelText('Draf'),{target:{value:'Nama baru'}})
  fireEvent.click(screen.getByRole('button',{name:/Harga dan Stok/}))
  fireEvent.click(screen.getByRole('button',{name:/Nama Produk/}))
  expect(screen.getByLabelText('Draf')).toHaveValue('Nama baru')
 })
 it('membuka bagian harga secara langsung dan dapat menutup bagian',()=>{
  render(<ProductEditorTabs initialSection="price" render={s=><p>{s}</p>}/>)
  const button=screen.getByRole('button',{name:/Harga dan Stok/})
  expect(button).toHaveAttribute('aria-expanded','true')
  fireEvent.click(button)
  expect(button).toHaveAttribute('aria-expanded','false')
 })
 it('membatasi pilihan sesuai kontrak platform',()=>{
  expect(sectionKinds('variants',['sku_code','parent_sku','variants'])).toEqual(['variants','parent_sku','sku_code'])
  expect(sectionKinds('photos',['notes','preorder'])).toEqual([])
  expect(sectionKinds('shipping',['notes','preorder','weight'])).toEqual(['weight'])
  expect(sectionKinds('preorder',['notes','preorder','weight'])).toEqual(['preorder'])
 })
})
