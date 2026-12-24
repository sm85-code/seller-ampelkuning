import {render,screen,fireEvent} from '@testing-library/react'
import {it,expect} from 'vitest'
import {OrderDetail} from './ui/OrderCards'
import {formatField} from './format'
it('renders operational delivery, hides empty variants and separates source identifiers',()=>{
 render(<OrderDetail row={{platform:'shopee',platformOrderSn:'SYNTHETIC',order_status:'to_ship',order_phase:'awaiting_collection',platformOrderStatus:'PROCESSED',platformPackageStatus:'LOGISTICS_REQUEST_CREATED',appPackageOperateStatus:'wait_audit',logisticsMethod:'fulfilled_by_local_seller',deliveryOption:'dropOff',logisticsChannel:80088,items:[{title:'Produk uji',skuSubName:'',platformSkuId:'0',quantity:1,weight:'0.72'}]}}/>)
 expect(screen.getByText('Menunggu penyerahan ke kurir')).toBeVisible()
 expect(screen.getByText('Dikirim oleh penjual lokal')).toBeVisible()
 expect(screen.getByText('Antar ke titik serah')).toBeVisible()
 expect(screen.queryByText('Varian: —')).not.toBeInTheDocument()
 expect(screen.queryByText('ID SKU Platform')).not.toBeInTheDocument()
 expect(screen.queryByText('PROCESSED')).not.toBeInTheDocument()
 expect(screen.queryByText('LOGISTICS_REQUEST_CREATED')).not.toBeInTheDocument()
 expect(screen.getByText('80088')).not.toBeVisible()
 fireEvent.click(screen.getByText('Referensi dan Status Sumber'))
 expect(screen.getByText('80088')).toBeVisible()
 expect(screen.getByText('Pengiriman sudah diatur')).toBeVisible()
 expect(screen.getByText('0,72 kg')).toBeInTheDocument()
 expect(screen.queryByText('Status Internal EasyBoss')).not.toBeInTheDocument()
 expect(formatField('actualShippingCost',-6500,'IDR')).toBe('Rp6.500')
 expect(formatField('sellerOrderProcessingFee','1250.00','IDR')).toBe('Rp1.250')
 expect(formatField('countryName','印度尼西亚')).toBe('Indonesia')
})
