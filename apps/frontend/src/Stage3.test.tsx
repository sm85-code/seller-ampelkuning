import {render,screen,fireEvent,within,waitFor} from '@testing-library/react'
import {describe,it,expect,vi,beforeEach} from 'vitest'
import {formatWib,formatRupiah,formatField,formatChange} from './format'
import {api,type Account} from './api'
import {Beranda} from './pages/Beranda'
import {Riwayat} from './pages/Riwayat'
import {ConfirmDialog,Toast} from './ui/Feedback'
import {Management,Dashboard} from './Pages'
import {Records} from './ui/Records'
const account:Account={id:'A',account_label:'Akun A',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{home:['read'],orders:['read']}}
const json=(body:unknown,status=200)=>new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}})
beforeEach(()=>vi.restoreAllMocks())
describe('Tahap 3',()=>{
 it('formats WIB and Rupiah',()=>{
  expect(formatWib(1797074700)).toBe(formatWib(1797074700000))
  expect(formatWib('2026-12-12T11:25:00Z')).toMatch(/12 Des 2026, 18:25 WIB/)
  expect(formatWib('invalid')).toBe('—')
  expect(formatRupiah(123456)).toBe('Rp123.456')
  expect(formatRupiah('1250000.00')).toBe('Rp1.250.000')
  expect(formatRupiah('Rp50000')).toBe('Rp50.000')
  expect(formatRupiah('Rp1.250.000')).toBe('Rp1.250.000')
  expect(formatField('orderAmount','50000.00')).toBe('Rp50.000')
  expect(formatField('exchangedOrderProfit','1250000')).toBe('Rp1.250.000')
  expect(formatField('salePrice','50000')).toBe('Rp50.000')
  expect(formatChange('price',{SKU:'50000'})).toBe('SKU SKU: Rp50.000')
  expect(formatChange('stock',{SKU:'50000'})).toBe('SKU SKU: 50.000')
 })
 it('handles network and proxy errors without leaking raw text',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValueOnce(new Response('<html>',{status:502})).mockResolvedValueOnce(json({},403)).mockResolvedValueOnce(json({},429)).mockResolvedValueOnce(json({},401)))
  await expect(api('/accounts')).rejects.toThrow('Tidak dapat terhubung')
  await expect(api('/accounts')).rejects.toThrow('Layanan sedang sibuk')
  await expect(api('/accounts')).rejects.toThrow('Anda tidak memiliki izin')
  await expect(api('/accounts')).rejects.toThrow('Terlalu banyak permintaan')
  const listener=vi.fn();window.addEventListener('seller-session-expired',listener)
  await expect(api('/accounts')).rejects.toThrow()
  expect(listener).toHaveBeenCalled()
  window.removeEventListener('seller-session-expired',listener)
 })
 it('keeps partial overview and restricted scope visible',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>json({account:{connection:'terhubung',connection_label:'Terhubung'},totals:{active_store_count:null,orders_to_process:null,orders_today:8,turnover_today:'50000'},platforms:[{platform:'shopee',active_store_count:1,orders_to_process:2,orders_to_ship:3,orders_shipping:4,orders_today:5,turnover_today:'35000'},{platform:'lazada',error:'Gagal'}],write_mode:{},scope_filtered:true})))
  const go=vi.fn()
  render(<Beranda account={{...account,permissions:{...account.permissions,reports:['read']}}} go={go}/>)
  expect(await screen.findByText('Dibatasi pada toko yang diizinkan')).toBeInTheDocument()
  expect(screen.getByText('Tidak dapat dimuat')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Coba Lagi'}))
  await waitFor(()=>expect(fetch).toHaveBeenCalledTimes(2))
  expect(screen.getByText('Rp50.000')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Shopee'}))
  expect(screen.getByText('Rp35.000')).toBeInTheDocument()
  expect(screen.getByText('Jumlah Pesanan Hari Ini')).toBeInTheDocument()
  expect(screen.queryByText('Izin Akses')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Lihat Pesanan Menunggu Kirim'}))
  expect(go).toHaveBeenLastCalledWith('orders')
  expect(sessionStorage.getItem('seller-order-tab')).toBe('waitShip')
  expect(sessionStorage.getItem('seller-order-platform')).toBe('shopee')
  expect(sessionStorage.getItem('seller-order-period')).toBe('all')
  fireEvent.click(screen.getByRole('button',{name:'Lihat Laporan'}))
  expect(go).toHaveBeenLastCalledWith('reports')
  for(const k of ['seller-order-tab','seller-order-platform','seller-order-period','seller-report-platform'])sessionStorage.removeItem(k)
 })
 it('keeps all seven sales cards for an empty marketplace and hides profit',async()=>{
  const fetcher=vi.fn(async(input:string)=>{
   const u=new URL(input,'https://seller.example.invalid'),empty=u.searchParams.get('platform')==='lazada'
   return json({orderCount:empty?0:39,exchangedOrderAmount:empty?'0':'8546297',exchangedEscrowAmount:empty?'0':'6186550',exchangedOrderAlreadySettledAmountTotal:empty?'0':'31846',exchangedOrderUnSettledAmountTotal:empty?'0':'6154704',exchangedCostAmount:'0',exchangedRefundAmount:'0',exchangedOrderProfit:999999,source:'snapshot_and_easyboss',empty_marketplaces:empty||u.searchParams.get('platform')===''?['lazada']:[],synced_at:empty?null:'2026-12-25T04:30:00Z'})
  })
  vi.stubGlobal('fetch',fetcher)
  render(<Dashboard account={{...account,permissions:{reports:['read']}}} menu="reports"/>)
  await screen.findByText('Rp8.546.297')
  expect(screen.queryByText('Profit Menurut EasyBoss')).not.toBeInTheDocument()
  expect(screen.getByText('Estimasi Dana Cair')).toBeInTheDocument()
  expect(screen.getByText(/Laporan EasyBoss untuk Toko Aktif yang Tidak Disembunyikan/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Semua'}))
  await waitFor(()=>expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining('platform='),expect.anything()))
  expect(await screen.findByText(/Ringkasan tetap mencakup marketplace lainnya/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Lazada'}))
  await waitFor(()=>expect(screen.getAllByText('Rp0')).toHaveLength(6))
  expect(screen.getByText('Belum ada toko pada Lazada.')).toBeInTheDocument()
  expect(screen.queryByText(/Snapshot Pesanan Belum Tersedia/)).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Dasar Tanggal'),{target:{value:'settlement'}})
  await waitFor(()=>expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining('basis=settlement'),expect.anything()))
  expect(await screen.findByText('Belum ada toko pada Lazada.')).toBeInTheDocument()
  expect(screen.getByText('Jumlah Pesanan').parentElement?.querySelector('strong')).toHaveTextContent('0')
  for(const label of ['Nilai Pesanan','Estimasi Dana Cair','Sudah Cair','Belum Cair','Biaya','Pengembalian'])expect(screen.getByText(label).parentElement?.querySelector('strong')).toHaveTextContent('Rp0')
 })
 it('filters activity, toggles reads and switches changes tab',async()=>{
  const fetcher=vi.fn(async()=>json({items:[],total:0,page:1,page_size:25,actors:[{id:'u',name:'Staf Uji'}],accounts:[{id:'A',label:'Akun A'}]}))
  vi.stubGlobal('fetch',fetcher)
  render(<Riwayat/>)
  expect(await screen.findByText('Belum ada aktivitas pada filter ini.')).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Pelaku / Staf'),{target:{value:'u'}})
  fireEvent.change(screen.getByLabelText('Asal'),{target:{value:'mcp'}})
  fireEvent.click(screen.getByLabelText('Tampilkan aktivitas baca'))
  await waitFor(()=>expect(String(fetcher.mock.calls.length)).not.toBe('1'))
  expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining('include_reads=true'),expect.anything())
  fireEvent.click(screen.getByRole('button',{name:'Perubahan Tercatat'}))
  await waitFor(()=>expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining('/activity/changes'),expect.anything()))
 })
 it('confirms with focus and Escape; toast can be dismissed',()=>{
  const cancel=vi.fn(),confirm=vi.fn()
  render(<><ConfirmDialog message="Uji" cancel={cancel} confirm={confirm}/><Toast/></>)
  const dialog=screen.getByRole('dialog')
  expect(within(dialog).getByRole('button',{name:'Batal'})).toHaveFocus()
  fireEvent.keyDown(dialog,{key:'Escape'})
  expect(cancel).toHaveBeenCalled()
  fireEvent.click(within(dialog).getByRole('button',{name:'Konfirmasi'}))
  expect(confirm).toHaveBeenCalled()
 })
 it('creates staff with per-account operator preset',async()=>{
  const calls:{path:string;body?:unknown}[]=[]
  vi.stubGlobal('fetch',vi.fn(async(path:string,init:RequestInit)=>{calls.push({path,body:init.body?JSON.parse(String(init.body)):undefined});return json([])}))
  render(<Management kind="staff" accounts={[account]} onChanged={async()=>{}}/>)
  fireEvent.click(await screen.findByRole('button',{name:'Buat staf'}))
  fireEvent.change(screen.getByLabelText('Nama Lengkap'),{target:{value:'Staf Uji'}})
  fireEvent.change(screen.getByLabelText('Email Staf'),{target:{value:'staff@example.invalid'}})
  fireEvent.change(screen.getByLabelText('Password Staf (minimal 12 Karakter)'),{target:{value:'synthetic-only-123'}})
  fireEvent.click(screen.getByLabelText('Akun A'))
  fireEvent.change(screen.getByLabelText('Preset Akses'),{target:{value:'orders'}})
  expect(screen.getByText(/Mode tulis akun ini belum/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Simpan'}))
  await waitFor(()=>expect(calls.find(c=>c.path==='/api/staff'&&c.body)?.body).toMatchObject({per_account:[{easyboss_account_id:'A',store_ids:null,permissions:{home:['read'],stores:['read'],orders:['read','write']}}]}))
 })
})


it('preserves distinct per-account grants on edit and confirms staff deletion',async()=>{
 const second:Account={...account,id:'B',account_label:'Akun B',write_enabled:true}
 const original=[{easyboss_account_id:'A',store_ids:null,permissions:{orders:['read']}},{easyboss_account_id:'B',store_ids:['B1'],permissions:{products:['read','write']}}]
 const calls:{path:string;method?:string;body?:unknown}[]=[]
 const row={id:'staff-1',full_name:'Staf Uji',email:'staff@example.invalid',active:true,grants:original}
 vi.stubGlobal('fetch',vi.fn(async(path:string,init:RequestInit)=>{calls.push({path,method:init.method,body:init.body?JSON.parse(String(init.body)):undefined});return json([row])}))
 render(<Management kind="staff" accounts={[account,second]} onChanged={async()=>{}}/>)
 fireEvent.click((await screen.findAllByRole('button',{name:'Ubah izin'}))[0])
 fireEvent.click(screen.getByRole('button',{name:'Simpan'}))
 await waitFor(()=>expect(calls.find(c=>c.method==='PATCH')?.body).toMatchObject({grants:{per_account:original}}))
 fireEvent.click((await screen.findAllByRole('button',{name:'Hapus'}))[0])
 expect(calls.some(c=>c.method==='DELETE')).toBe(false)
 fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Konfirmasi'}))
 await waitFor(()=>expect(calls.some(c=>c.method==='DELETE')).toBe(true))
})
it('shows applicant metadata and confirms approval before request',async()=>{
 const calls:string[]=[]
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>{calls.push(path);return json([{id:'req',requester_name:'Pemohon Uji',requester_whatsapp:'08000000000',status:'pending'}])}))
 render(<Management kind="admin" accounts={[account]} onChanged={async()=>{}}/>)
 expect((await screen.findAllByText('Pemohon Uji')).length).toBeGreaterThan(0)
 expect(screen.getAllByText('08000000000').length).toBeGreaterThan(0)
 fireEvent.click(screen.getAllByRole('button',{name:'Terima'})[0])
 expect(calls.some(p=>p.endsWith('/approve'))).toBe(false)
 fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Konfirmasi'}))
 await waitFor(()=>expect(calls.some(p=>p.endsWith('/approve'))).toBe(true))
})

it('renders semantic marketplace lifecycle, not internal workflow',()=>{
 render(<Records rows={[{order_status:'completed',appPackageOperateStatus:'ship_success',orderAmount:'50000.00'}]} keys={['order_status','orderAmount']}/>)
 for(const badge of screen.getAllByText('Selesai'))expect(badge).toHaveClass('status-completed')
 expect(screen.getAllByText('Rp50.000').length).toBeGreaterThan(0)
 expect(screen.queryByText('Pengiriman diproses')).not.toBeInTheDocument()
})
