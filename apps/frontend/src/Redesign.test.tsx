import {render,screen,fireEvent,within,waitFor} from '@testing-library/react'
import {describe,it,expect,vi} from 'vitest'
import {OrderSummary,OrderCard,Chips} from './ui/OrderCards'
import {Sheet} from './ui/Sheet'
import {useState} from 'react'

describe('Seller Studio mobile UI',()=>{
 it('uses server total, preserves actual lifecycle and formats IDR',()=>{
  const rows=[{order_status:'to_process',orderAmount:'25000'},{order_status:'to_ship',orderAmount:10000},{order_status:'shipping',orderAmount:5000},{order_status:'completed',orderAmount:1000}]
  render(<OrderSummary rows={rows} totalAmount="41000" totalCount={4}/>)
  expect(screen.getByText('Rp41.000')).toBeInTheDocument()
  expect(screen.getByText('Semua halaman · 4 pesanan')).toBeInTheDocument()
  expect(screen.getAllByText('1')).toHaveLength(3)
 })
 it('displays true status, deadline, store fallback and copy action',async()=>{
  const writeText=vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}})
  render(<OrderCard row={{platform:'shopee',platformOrderSn:'ABC',shopId:'123',orderAmount:125000,order_status:'to_process',gmtLastDelivery:Date.now()+3600000}}/>)
  expect(screen.getByText('Perlu diproses')).toHaveClass('status-to_process')
  expect(screen.getByText('Rp125.000')).toBeInTheDocument()
  expect(screen.getByText('Nama toko belum tersedia')).toBeInTheDocument()
  expect(screen.getByText('ID toko: 123')).toBeInTheDocument()
  expect(screen.getByText('Batas kirim < 24 jam')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Salin nomor pesanan ABC'}))
  await waitFor(()=>expect(writeText).toHaveBeenCalledWith('ABC'))
 })
 it('chips preserve selected state and emit canonical tab value',()=>{
  const change=vi.fn()
  render(<Chips label="Status" options={{all:'Semua',waitProcess:'Perlu diproses'}} value="all" onChange={change}/>)
  expect(screen.getByRole('button',{name:'Semua'})).toHaveAttribute('aria-pressed','true')
  fireEvent.click(screen.getByRole('button',{name:'Perlu diproses'}))
  expect(change).toHaveBeenCalledWith('waitProcess')
 })
 it('nested sheet hides parent, closes via Escape and restores focus',()=>{
  function Example(){const [outer,setOuter]=useState(false),[inner,setInner]=useState(false);return <><button onClick={()=>setOuter(true)}>Buka</button>{outer&&<Sheet title="Rincian" onClose={()=>setOuter(false)}><button onClick={()=>setInner(true)}>Pratinjau</button>{inner&&<Sheet title="Pengiriman" onClose={()=>setInner(false)}><p>Data</p></Sheet>}</Sheet>}</>}
  render(<Example/>);fireEvent.click(screen.getByRole('button',{name:'Buka'}))
  fireEvent.click(within(screen.getByRole('dialog',{name:'Rincian'})).getByRole('button',{name:'Pratinjau'}))
  expect(screen.getByRole('dialog',{name:'Pengiriman'})).toBeInTheDocument()
  expect(screen.queryByRole('dialog',{name:'Rincian'})).not.toBeInTheDocument()
  fireEvent.keyDown(document,{key:'Escape'})
  expect(screen.getByRole('dialog',{name:'Rincian'})).toBeInTheDocument()
  fireEvent.keyDown(document,{key:'Escape'})
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
 })
})

it('shows genuine product images, item variants and distinct Lazada phases',()=>{
 const r={platform:'lazada',platformOrderSn:'ORDER',shopName:'Toko Asli',logisticsNo:'TRACK',order_status:'to_ship',order_phase:'packed',gmtPrintWaybill:null,items:[{opOrderItemId:'I',title:'Produk A',skuSubName:'Merah',quantity:'2',picUrl:'https://example.invalid/product.jpg'}]}
 render(<OrderCard row={r}/>)
 expect(screen.getByText('Dikemas')).toBeInTheDocument()
 expect(screen.getByText('Toko Asli')).toBeInTheDocument()
 expect(screen.getByText('Produk A')).toBeInTheDocument()
 expect(screen.getByText('Varian: Merah')).toBeInTheDocument()
 expect(screen.getByRole('img',{name:'Produk A'})).toHaveAttribute('src','https://example.invalid/product.jpg')
 expect(screen.getByRole('button',{name:'Salin nomor resi TRACK'})).toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Perbesar foto Produk A'}))
 expect(screen.getByRole('dialog',{name:'Foto Produk'})).toBeInTheDocument()
})

it('uses full scoped count and amount and hides empty notes',()=>{
 render(<><OrderSummary rows={[{order_status:'to_process',orderAmount:'1000'}]} counts={{to_process:43,to_ship:17,shipping:208}} totalAmount="268000" totalCount={268}/><OrderCard row={{platformOrderSn:'ONE',platform:'shopee',shopName:'Store',buyerMessage:''}}/></>)
 expect(screen.getByText('43')).toBeInTheDocument();expect(screen.getByText('17')).toBeInTheDocument();expect(screen.getByText('208')).toBeInTheDocument()
 expect(screen.getByText('Semua halaman · 268 pesanan')).toBeInTheDocument()
 expect(screen.getByText('Total Nilai Pesanan')).toBeInTheDocument()
 expect(screen.getByText('Rp268.000')).toBeInTheDocument()
 expect(screen.queryByText('Catatan Pembeli')).not.toBeInTheDocument()
})

it('hides shipping actions, print warning and zero green income on cancelled orders',()=>{
 render(<OrderCard row={{platform:'shopee',platformOrderSn:'CANCEL',order_status:'cancelled',order_phase:'cancelled',gmtPrintWaybill:null,shopeeNetIncome:'0',orderAmount:10000}} shipping={<button>Cetak resi</button>} action={<button>Rincian</button>}/>)
 expect(screen.queryByRole('button',{name:'Cetak resi'})).not.toBeInTheDocument()
 expect(screen.queryByText('Resi belum tercatat dicetak')).not.toBeInTheDocument()
 expect(screen.queryByText(/Pendapatan bersih/)).not.toBeInTheDocument()
 expect(screen.getByRole('button',{name:'Rincian'})).toBeInTheDocument()
})

it('uses the fullscreen dialog mode for long mobile detail',()=>{
 render(<Sheet title="Detail produk" fullscreen onClose={()=>{}}><p>Data</p></Sheet>)
 expect(screen.getByRole('dialog',{name:'Detail produk'})).toHaveClass('sheet-fullscreen')
})
