import {render,screen,fireEvent} from '@testing-library/react'
import {it,expect} from 'vitest'
import {ProductDetail} from './ui/CommerceDetails'
import {formatWib} from './format'
it('displays full verified product fields without rendering executable markup',()=>{
 render(<ProductDetail canWrite={false} product={{title:'Produk',shopName:'Toko A',price:'10000',stock:'5'}} detail={{imageUrls:['https://example.invalid/a.jpg','https://example.invalid/b.jpg','javascript:alert(1)'],description:'<p>Deskripsi asli</p><img src=x onerror=alert(1)>',subAttributeValueMap:{Warna:'Merah'},dimension:{packageLength:10}}}/>)
 expect(screen.getAllByRole('button',{name:/Perbesar foto Produk/})).toHaveLength(2)
 expect(screen.getByText('Toko A', {exact:false})).toBeInTheDocument()
 fireEvent.click(screen.getByText('Deskripsi produk'))
 expect(screen.getByText('Deskripsi asli')).toBeInTheDocument()
 expect(document.querySelector('img[src="x"]')).toBeNull()
 expect(screen.queryByRole('button',{name:'Edit harga & stok'})).not.toBeInTheDocument()
})
it('uses EasyBoss UTC+8 for space-separated timestamps',()=>{
 expect(formatWib('2026-12-19 07:10:45')).toBe('19 Des 2026, 06:10 WIB')
 expect(formatWib('2026-12-22 00:59:59')).toBe('21 Des 2026, 23:59 WIB')
})
