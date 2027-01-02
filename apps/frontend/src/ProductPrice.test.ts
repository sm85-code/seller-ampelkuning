import {describe,it,expect} from 'vitest'
import {productPriceRange} from './productPrice'

describe('Rentang harga katalog',()=>{
 it('menampilkan harga varian terendah dan tertinggi dari katalog',()=>{
  expect(productPriceRange({salePrice:'3500000.00',maxSkuSalePrice:'4000000.00',currency:'IDR'})).toBe('Rp3.500.000 – Rp4.000.000')
 })
 it('menampilkan satu harga jika sama atau maksimum tidak tersedia',()=>{
  expect(productPriceRange({salePrice:'100.00',maxSkuSalePrice:100})).toBe('Rp100')
  expect(productPriceRange({originalPrice:'250.00'})).toBe('Rp250')
 })
 it('mengabaikan maksimum tidak valid atau lebih rendah',()=>{
  for(const maxSkuSalePrice of ['',null,'invalid',50])expect(productPriceRange({salePrice:100,maxSkuSalePrice})).toBe('Rp100')
  expect(productPriceRange({maxSkuSalePrice:100})).toBe('—')
 })
})
