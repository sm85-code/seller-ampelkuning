import {render,screen,fireEvent} from '@testing-library/react'
import {it,expect} from 'vitest'
import {ProductDetail} from './ui/CommerceDetails'
import {formatWib} from './format'
it('displays full verified product fields without rendering executable markup',()=>{
 render(<ProductDetail product={{title:'Produk',shopName:'Toko A',price:'10000',stock:'5'}} detail={{imageUrls:['https://example.invalid/a.jpg','https://example.invalid/b.jpg','javascript:alert(1)'],description:'<p>Deskripsi asli</p><img src=x onerror=alert(1)>',subAttributeValueMap:{Warna:'Merah'},dimension:{packageLength:10}}}/>)
 expect(screen.getAllByRole('button',{name:/Perbesar foto Produk/})).toHaveLength(2)
 expect(screen.getByText('Toko A', {exact:false})).toBeInTheDocument()
 fireEvent.click(screen.getByText('Deskripsi Produk'))
 expect(screen.getByText('Deskripsi asli')).toBeInTheDocument()
 expect(document.querySelector('img[src="x"]')).toBeNull()
 expect(screen.queryByRole('button',{name:'Edit harga & stok'})).not.toBeInTheDocument()
})
it('uses EasyBoss UTC+8 for space-separated timestamps',()=>{
 expect(formatWib('2026-12-19 07:10:45')).toBe('19 Des 2026, 06:10 WIB')
 expect(formatWib('2026-12-22 00:59:59')).toBe('21 Des 2026, 23:59 WIB')
})

it('renders product variations, a readable category path and concise logistics with explicit units',()=>{
 render(<ProductDetail product={{title:'Produk B',platform:'shopee',shopName:'Toko A',brandName:'Merek A',breadcrumb:'A>B>C',skus:[{itemSkuId:'A',skuSubName:'Merah',outerSkuId:'RED',salePrice:15000,stock:3}]}} detail={{weight:'1.000',dimension:{packageLength:12,packageWidth:10,packageHeight:9},logisticList:[{logisticId:8003,logisticName:'Reguler',enabled:true},{logisticId:1,logisticName:'Kargo',enabled:false}],preOrder:{isPreOrder:false,daysToShip:2}}}/>)
 expect(screen.getByText('Merah')).toBeInTheDocument()
 expect(screen.getByText('SKU: RED')).toBeInTheDocument()
 expect(screen.getByLabelText('Kategori Produk')).toHaveTextContent('ABC')
 fireEvent.click(screen.getByText('Berat, Dimensi dan Pengiriman'))
 expect(screen.getByText('1 kg')).toBeInTheDocument()
 expect(screen.getByText('12 × 10 × 9 cm')).toBeInTheDocument()
 expect(screen.getAllByText('Reguler').length).toBeGreaterThan(0)
 expect(screen.getByText('Nonaktif')).toBeInTheDocument()
})

it('keeps product details read-only even when viewing a product with multiple prices',()=>{
 const {container}=render(<ProductDetail product={{title:'Produk',salePrice:3500000,maxSkuSalePrice:4000000,stock:199,skus:[{skuSubName:'Model A',salePrice:3500000,stock:99},{skuSubName:'Model A Custom',salePrice:4000000,stock:100}]}} detail={{}}/>)
 expect(screen.getByText('Model A')).toBeInTheDocument()
 expect(screen.getByText('Model A Custom')).toBeInTheDocument()
 expect(screen.queryByText(/edit|ubah|pratinjau/i)).not.toBeInTheDocument()
 expect(container.querySelector('input, textarea, select, button.primary')).toBeNull()
})
