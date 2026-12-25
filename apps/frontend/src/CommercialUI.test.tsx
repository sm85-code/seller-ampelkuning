import {render,screen,within,fireEvent,cleanup} from '@testing-library/react'
import {afterEach,it,expect,vi} from 'vitest'
import {Records} from './ui/Records'
import {Sinkronisasi} from './pages/Sinkronisasi'
import {canTrackOrder} from './pages/Tracking'
import type {Row,Account,User} from './api'
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('uses one responsive order card with full attributes and matching action policy',()=>{
 const row:Row={platform:'shopee',platformOrderSn:'ORDER-X',shopId:'S',shopName:'Toko Uji',buyerDisplay:'Pembeli',city:'Bandung',paymentMethod:'Transfer',logisticsNo:'RESI-X',logisticsCompany:'SPX',order_status:'shipping',order_phase:'shipping',orderAmount:100000,shopeeNetIncome:90000,items:[{title:'Produk A',skuSubName:'Putih',quantity:2}],buyerMessage:'Catatan uji'}
 const {container}=render(<Records variant="orders" rows={[row,{...row,platformOrderSn:'ORDER-Y',order_phase:'to_process',logisticsNo:null}]} keys={['platformOrderSn']} selection={()=> <label><input type="checkbox" aria-label="Pilih Pesanan"/></label>} action={r=><>{canTrackOrder(r)&&<button>Lacak Pengiriman</button>}<button>Rincian</button></>}/>)
 const grid=container.querySelector('.mobile-cards.order-card-grid')!
 expect(grid).toBeTruthy()
 expect(container.querySelector('.desktop-table')).toBeNull()
 const card=within(grid.querySelectorAll('article')[0] as HTMLElement)
 for(const value of ['Produk A','Varian: Putih','Jumlah: 2','Bandung','Transfer','SPX','Toko Uji','Rp100.000','Rp90.000','Catatan uji'])expect(card.getByText(value)).toBeInTheDocument()
 const header=grid.querySelector('header')!
 expect(Array.from(header.children).map(el=>el.className)).toEqual(['order-header-meta','order-header-id','order-header-id'])
 expect(within(header).getByRole('checkbox')).toBeInTheDocument()
 expect(within(header).getByText('No. Pesanan')).toBeInTheDocument()
 expect(within(header).getByText('No. Resi')).toBeInTheDocument()
 expect(card.getByRole('button',{name:'Salin nomor resi RESI-X'})).toBeInTheDocument()
 expect(card.getByRole('button',{name:'Salin nomor pesanan ORDER-X'})).toBeInTheDocument()
 const second=within(grid.querySelectorAll('article')[1] as HTMLElement)
 expect(within(grid.querySelectorAll('article')[1].querySelectorAll('.order-header-id')[1] as HTMLElement).getByText('-', {exact:true})).toBeInTheDocument()
 expect(second.queryByRole('button',{name:/Salin nomor resi/})).not.toBeInTheDocument()
 expect(within(grid as HTMLElement).getAllByRole('button',{name:'Lacak Pengiriman'})).toHaveLength(1)
 expect(within(grid as HTMLElement).getAllByRole('button',{name:'Rincian'})).toHaveLength(2)
})
it('filters sync datasets without altering schedules or enqueuing jobs',async()=>{
 const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{}}
 const user:User={id:'U',email:'u@example.invalid',full_name:'Uji',role:'account_admin',active:true,accounts:[account]}
 const slot={status:'success',attempts:0,row_count:4,synced_at:'2026-12-23T12:00:00Z',error_code:null,interval_minutes:60,next_due_at:null}
 const calls:string[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>{calls.push(path);return new Response(JSON.stringify({datasets:[{...slot,dataset:'products:shopee:onsale'},{...slot,dataset:'tracking:normal',status:'failed'}]}),{status:200,headers:{'Content-Type':'application/json'}})}))
 render(<Sinkronisasi account={account} user={user}/>)
 await screen.findByRole('region',{name:'products:shopee:onsale'})
 fireEvent.change(screen.getByLabelText('Jenis Dataset'),{target:{value:'tracking'}})
 expect(screen.queryByRole('region',{name:'products:shopee:onsale'})).not.toBeInTheDocument()
 expect(screen.getByRole('region',{name:'tracking:normal'})).toBeInTheDocument()
 fireEvent.change(screen.getByLabelText('Status Dataset'),{target:{value:'success'}})
 expect(screen.getByText('Tidak ada dataset pada filter ini.')).toBeInTheDocument()
 expect(calls).toHaveLength(1)
})
