import {render,screen,fireEvent,waitFor} from '@testing-library/react'
import {it,expect,vi,afterEach} from 'vitest'
import {OrderAutomation} from './pages/OrderAutomation'
import type {Account} from './api'

const account:Account={id:'A',account_label:'Akun A',state:'active',session_status:'verified',read_enabled:true,write_enabled:false,store_ids:null,permissions:{orders:['read']}}
afterEach(()=>vi.unstubAllGlobals())
it('resolves saved rules per marketplace on Semua, retains missing-store fallback and individual tabs',async()=>{
 const rules=[['shopee','123'],['tiktok','123'],['lazada','456'],['shopee','999']].map(([platform,store_id])=>({platform,store_id,enabled:true,start_hour:0,end_hour:24,courier:''}))
 const stores:Record<string,unknown[]>={shopee:[{shopId:123,shopDisplay:'Toko Shopee'}],tiktok:[{shopId:'123',platformShopName:'Toko TikTok'}],lazada:[{shopId:456,shopName:'Toko Lazada'}]}
 const fetcher=vi.fn(async(input:string,init?:RequestInit)=>{
  const url=new URL(input,'https://seller.example.invalid')
  expect(init?.method).toBe('GET')
  expect(url.searchParams.get('account_id')).toBe('A')
  if(url.pathname.endsWith('/stores'))expect(url.searchParams.get('prefer_snapshot')).toBe('true')
  const data=url.pathname.endsWith('/order-automation')?{rules}:{stores:stores[url.searchParams.get('platform')||'']??[]}
  return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}})
 })
 vi.stubGlobal('fetch',fetcher)
 render(<OrderAutomation account={account}/>)
 for(const name of ['Shopee · Toko Shopee','TikTok · Toko TikTok','Lazada · Toko Lazada','Shopee · 999'])expect(await screen.findByText(name)).toBeInTheDocument()
 expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
 for(const [tab,name] of [['Shopee','Toko Shopee'],['TikTok','Toko TikTok'],['Lazada','Toko Lazada']]){
  fireEvent.click(screen.getByRole('button',{name:tab}))
  expect(await screen.findByText(tab+' · '+name)).toBeInTheDocument()
  expect(await screen.findByRole('option',{name})).toBeInTheDocument()
 }
 fireEvent.click(screen.getByRole('button',{name:'Semua'}))
 await waitFor(()=>expect(screen.getByText('Lazada · Toko Lazada')).toBeInTheDocument())
 expect(screen.getByText('TikTok · Toko TikTok')).toBeInTheDocument()
 expect(screen.getByText('Shopee · Toko Shopee')).toBeInTheDocument()
})

it('shows unique outstanding orders, distinct states and reasons without mixing marketplace filters',async()=>{
 const rows=[{order_id:'ORDER-1',state:'waiting_tracking',reason:'tracking_pending',attempts:1,updated_at:'2026-12-30T15:00:00Z'},{order_id:'ORDER-2',state:'review',reason:'attempt_limit',attempts:4,updated_at:'2026-12-30T15:00:00Z'},{order_id:'ORDER-3',state:'verified',reason:'confirmed',attempts:1,updated_at:'2026-12-30T15:00:00Z'}]
 const rules=[{platform:'tiktok',store_id:'123',enabled:true,start_hour:0,end_hour:24,courier:'',orders:rows}]
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const url=new URL(input,'https://seller.example.invalid')
  return new Response(JSON.stringify(url.pathname.endsWith('/order-automation')?{rules}:{stores:[]}),{headers:{'Content-Type':'application/json'}})
 }))
 render(<OrderAutomation account={account}/>)
 expect(await screen.findByText('2 Pesanan Unik Masih Bermasalah')).toBeInTheDocument()
 expect(screen.getByText('ORDER-1 · Menunggu Resi')).toBeInTheDocument()
 expect(screen.getByText('ORDER-2 · Perlu Pemeriksaan')).toBeInTheDocument()
 expect(screen.getByText('Batas Percobaan Otomatis Tercapai · 4 Percobaan')).toBeInTheDocument()
 expect(screen.queryByText(/ORDER-3/)).not.toBeInTheDocument()
 fireEvent.click(screen.getByRole('button',{name:'Shopee'}))
 expect(await screen.findByText('0 Pesanan Unik Masih Bermasalah')).toBeInTheDocument()
 expect(screen.queryByText(/ORDER-1/)).not.toBeInTheDocument()
})

