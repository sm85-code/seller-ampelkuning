import {useState} from 'react'
import {render,screen,fireEvent} from '@testing-library/react'
import {describe,it,expect} from 'vitest'
import {ProductEditorTabs,sectionKinds} from './pages/ProductEditorTabs'

function Draft(){const [value,setValue]=useState('');return <input aria-label="Draf" value={value} onChange={e=>setValue(e.target.value)}/>}
describe('Editor produk',()=>{
 it('menjaga isian ketika berpindah bagian',()=>{
  render(<ProductEditorTabs render={s=>s==='info'?<Draft/>:<p>{s}</p>}/>)
  fireEvent.change(screen.getByLabelText('Draf'),{target:{value:'Nama baru'}})
  fireEvent.click(screen.getByRole('tab',{name:'Foto'}))
  expect(screen.getByRole('tab',{name:'Foto'})).toHaveAttribute('aria-selected','true')
  fireEvent.click(screen.getByRole('tab',{name:'Informasi Produk'}))
  expect(screen.getByLabelText('Draf')).toHaveValue('Nama baru')
 })
 it('membatasi pilihan sesuai kontrak platform',()=>{
  expect(sectionKinds('variants',['sku_code','parent_sku','variants'])).toEqual(['variants','parent_sku','sku_code'])
  expect(sectionKinds('photos',['notes','preorder'])).toEqual([])
  expect(sectionKinds('shipping',['notes','preorder','weight'])).toEqual(['preorder','weight'])
 })
})
