import {render,screen,within,waitFor,fireEvent,act} from '@testing-library/react'
import {describe,it,expect,vi,beforeEach} from 'vitest'
import App from './App'
import {MENUS,type Role} from './api'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
const accounts=['a','b'].map(id=>({id,account_label:'Akun '+id.toUpperCase(),state:'active',session_status:'available',read_enabled:true,write_enabled:false,store_ids:null,permissions:Object.fromEntries(Object.keys(MENUS).map(m=>[m,['read']]))}))
let role:Role|null=null
let calls:{path:string;body?:Record<string,unknown>}[]=[]
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}})
beforeEach(()=>{location.hash='login';role=null;calls=[];vi.stubGlobal('fetch',vi.fn(async(input:string,init:RequestInit)=>{
 const body=init.body?JSON.parse(String(init.body)):undefined;calls.push({path:input,body})
 if(input==='/api/auth/me')return role?json({id:'u',email:'u@example.invalid',full_name:'Uji',role,active:true,accounts}):json({detail:'Silakan login'},401)
 if(input==='/api/auth/login'){role='account_admin';return json({role})}
 if(input==='/api/auth/signup')return json({status:'pending'},201)
 if(input==='/api/billing/catalog')return json({plans:[{id:'starter',name:'Starter',monthly_idr:99000,totals:{1:99000,3:267300,6:504900,12:990000},modules:['home','orders','products','sync'],staff_limit:0}],trial_days:7,discount_3:10,discount_6:15,annual_free_months:2,bank_name:'BCA',whatsapp:'081234567890'})
 if(input==='/api/accounts')return json(accounts)
 if(input.startsWith('/api/dashboard/overview'))return json({account:{connection:'terhubung',connection_label:'Terhubung'},totals:{active_store_count:1,orders_to_process:2},platforms:[],write_mode:{},scope_filtered:false})
 if(input.startsWith('/api/admin/requests'))return json([])
 return json([])
}))})
describe('Seller PWA',()=>{
 it('switches and persists theme',async()=>{render(<App/>);await screen.findByRole('heading',{name:'Masuk ke Seller'});fireEvent.change(screen.getByLabelText('Tema Tampilan'),{target:{value:'dark'}});expect(document.documentElement).toHaveClass('dark');expect(localStorage.getItem('seller-theme')).toBe('dark');fireEvent.change(screen.getByLabelText('Tema Tampilan'),{target:{value:'light'}});expect(document.documentElement).not.toHaveClass('dark');fireEvent.change(screen.getByLabelText('Tema Tampilan'),{target:{value:'system'}});expect(localStorage.getItem('seller-theme')).toBe('system')})
 it('logs in using cookie API and switches explicit accounts',async()=>{render(<App/>);await screen.findByRole('heading',{name:'Masuk ke Seller'});fireEvent.change(screen.getByLabelText('Email'),{target:{value:'a@example.invalid'}});fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic-only'}});fireEvent.click(screen.getByRole('button',{name:'Masuk'}));await screen.findByRole('heading',{name:'Beranda'});await waitFor(()=>expect(calls.some(c=>c.path.includes('overview?account_id=a'))).toBe(true));fireEvent.change(screen.getByLabelText('Akun Aktif'),{target:{value:'b'}});await waitFor(()=>expect(calls.some(c=>c.path.includes('overview?account_id=b'))).toBe(true));expect(calls.find(c=>c.path==='/api/auth/login')?.body?.email).toBe('a@example.invalid')})
 it('opens the workspace without a duplicate account request or waiting for marketplace data',async()=>{role='account_admin';location.hash='home';const original=vi.mocked(fetch).getMockImplementation()!;vi.mocked(fetch).mockImplementation((input,init)=>String(input).includes('/dashboard/overview')?new Promise(()=>{}):original(input,init));render(<App/>);await screen.findByRole('heading',{name:'Beranda'});expect(screen.getByRole('button',{name:'Lihat Pesanan Perlu Diproses'})).toBeEnabled();expect(screen.getByText(/Memuat ringkasan marketplace/)).toBeInTheDocument();expect(calls.some(c=>c.path==='/api/accounts')).toBe(false)})
 it('recovers the login button after an upstream gateway timeout',async()=>{
  render(<App/>);await screen.findByRole('heading',{name:'Masuk ke Seller'})
  vi.mocked(fetch).mockResolvedValueOnce(new Response('Gateway Timeout',{status:504}))
  fireEvent.change(screen.getByLabelText('Email'),{target:{value:'a@example.invalid'}})
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic-only'}})
  fireEvent.click(screen.getByRole('button',{name:'Masuk'}))
  expect(await screen.findByText(/Layanan sedang sibuk/)).toBeInTheDocument()
  expect(screen.getByRole('button',{name:'Masuk'})).toBeEnabled()
 })
 it('aborts an unanswered login and enables retry',async()=>{
  render(<App/>);await screen.findByRole('heading',{name:'Masuk ke Seller'})
  vi.useFakeTimers()
  try{
   vi.mocked(fetch).mockImplementationOnce((_input,init)=>new Promise((_resolve,reject)=>{
    init?.signal?.addEventListener('abort',()=>reject(new DOMException('aborted','AbortError')))
   }))
   fireEvent.change(screen.getByLabelText('Email'),{target:{value:'a@example.invalid'}})
   fireEvent.change(screen.getByLabelText('Password'),{target:{value:'synthetic-only'}})
   fireEvent.click(screen.getByRole('button',{name:'Masuk'}))
   expect(screen.getByRole('button',{name:'Memproses…'})).toBeDisabled()
   await act(async()=>{await vi.advanceTimersByTimeAsync(50000)})
   expect(screen.getByText(/Waktu masuk habis/)).toBeInTheDocument()
   expect(screen.getByRole('button',{name:'Masuk'})).toBeEnabled()
  }finally{vi.useRealTimers()}
 })
 it('submits signup and shows pending status',async()=>{render(<App/>);await screen.findByRole('heading',{name:'Masuk ke Seller'});fireEvent.click(screen.getByRole('button',{name:'Belum punya akun? Daftar'}));for(const [label,v] of [['Nama lengkap','Uji'],['Label usaha / akun','Toko Uji'],['Email EasyBoss','u@example.invalid'],['Password EasyBoss','synthetic-only']])fireEvent.change(screen.getByLabelText(label),{target:{value:v}});fireEvent.click(screen.getByRole('button',{name:'Kirim pendaftaran'}));expect(await screen.findByText(/Pendaftaran masuk antrean/)).toBeInTheDocument();expect(calls.find(c=>c.path==='/api/auth/signup')?.body?.account_label).toBe('Toko Uji')})
 it.each(['account_admin','staff'] as Role[])('blocks direct Super Admin route for %s',async r=>{role=r;location.hash='admin';render(<App/>);await screen.findByRole('heading',{name:'Beranda'});expect(screen.queryByText('Super Admin')).not.toBeInTheDocument();expect(calls.some(c=>c.path.startsWith('/api/admin'))).toBe(false)})
 it('exposes admin only to Super Admin',async()=>{role='super_admin';location.hash='admin';render(<App/>);await screen.findByRole('heading',{name:'Super Admin'});expect(within(screen.getByRole('navigation',{name:'Navigasi desktop'})).getByRole('button',{name:/Super Admin/})).toBeInTheDocument();await screen.findByText('Antrean Persetujuan')})
 it('manifest uses official install icons and service worker never caches API',()=>{const manifest=JSON.parse(readFileSync('public/manifest.webmanifest','utf8'));expect(manifest.display).toBe('standalone');expect(manifest.icons.map((i:{sizes:string})=>i.sizes)).toContain('192x192');expect(manifest.icons.some((i:{purpose:string})=>i.purpose==='maskable')).toBe(true);for(const i of manifest.icons)expect(readFileSync('public'+new URL(i.src,'https://seller.ampelkuning.com').pathname).length).toBeGreaterThan(1000);const handlers:Record<string,(event:unknown)=>void>={};vm.runInNewContext(readFileSync('public/sw.js','utf8'),{self:{location:{origin:'https://seller.ampelkuning.com'},addEventListener:(name:string,fn:(e:unknown)=>void)=>{handlers[name]=fn}},URL});const respondWith=vi.fn();handlers.fetch({request:{method:'GET',url:'https://seller.ampelkuning.com/api/accounts',mode:'cors'},respondWith});expect(respondWith).not.toHaveBeenCalled();expect(handlers.install).toBeDefined();expect(handlers.activate).toBeDefined()})
 it('keeps the account selector on its own full-width row on phones so the label is not truncated',()=>{const css=readFileSync('src/style.css','utf8');const base=css.match(/\.account-switch\{[^}]*\}/)![0];expect(base).toContain('flex:1 1 100%');expect(base).toContain('order:3');expect(base).not.toMatch(/min-width:1/);const desktop=css.slice(css.indexOf('@media(min-width:850px)'));expect(desktop).toContain('.account-switch{flex:1 1 0;order:0')})
})


it.each(['super_admin','account_admin','staff'] as Role[])('shows role-scoped primary navigation for %s',async r=>{
 role=r;location.hash='home';render(<App/>);await screen.findByRole('heading',{name:'Beranda'})
 const desktop=within(screen.getByRole('navigation',{name:'Navigasi desktop'}))
 expect(desktop.getByRole('button',{name:'Akun EasyBoss'})).toBeInTheDocument()
 expect(desktop.getByRole('button',{name:'Riwayat'})).toBeInTheDocument()
 expect(!!desktop.queryByRole('button',{name:'Staf'})).toBe(r!=='staff')
 expect(!!desktop.queryByRole('button',{name:'Super Admin'})).toBe(r==='super_admin')
 const mobile=within(screen.getByRole('navigation',{name:'Navigasi seluler'}))
 expect(mobile.getAllByRole('button')).toHaveLength(5)
 expect(mobile.getByRole('button',{name:/Lainnya/})).toBeInTheDocument()
})
it('focuses before sending order push and falls back on rejected focus',async()=>{
 const handlers:Record<string,(event:any)=>void>={}
 const events:string[]=[]
 const focused={postMessage:vi.fn(()=>events.push('message'))}
 const client={url:'https://seller.ampelkuning.com/#orders',focus:vi.fn(async()=>{events.push('focus');return focused})}
 const openWindow=vi.fn(async()=>null),matchAll=vi.fn(async()=>[client])
 vm.runInNewContext(readFileSync('public/sw.js','utf8'),{self:{location:{origin:'https://seller.ampelkuning.com'},clients:{matchAll,openWindow},addEventListener:(n:string,f:(e:any)=>void)=>handlers[n]=f},URL,Date})
 const click=async()=>{let pending:Promise<unknown>|undefined;handlers.notificationclick({notification:{close:vi.fn()},waitUntil:(p:Promise<unknown>)=>{pending=p}});await pending}
 await click();expect(events).toEqual(['focus','message']);expect(focused.postMessage).toHaveBeenCalledWith(expect.objectContaining({type:'SELLER_ORDER_PUSH',url:'/#orders'}));expect(openWindow).not.toHaveBeenCalled()
 client.focus.mockRejectedValueOnce(new Error('Android focus failed'));await click();expect(openWindow).toHaveBeenCalledWith('/#orders')
 matchAll.mockResolvedValueOnce([]);await click();expect(openWindow).toHaveBeenCalledTimes(2)
})
it('opens fresh orders from worker message even when already on orders',async()=>{
 const worker=new EventTarget();Object.defineProperty(navigator,'serviceWorker',{configurable:true,value:worker})
 try{
  role='account_admin';location.hash='home';render(<App/>);await screen.findByRole('heading',{name:'Beranda'})
  const push=()=>worker.dispatchEvent(new MessageEvent('message',{data:{type:'SELLER_ORDER_PUSH',url:'/#orders',ts:Date.now()}}))
  act(()=>{push()});await screen.findByRole('heading',{name:'Pesanan'});await waitFor(()=>expect(calls.filter(c=>c.path.includes('/dashboard/orders?')&&c.path.includes('refresh_snapshot=true'))).toHaveLength(1))
  act(()=>{push()});await waitFor(()=>expect(calls.filter(c=>c.path.includes('/dashboard/orders?')&&c.path.includes('refresh_snapshot=true'))).toHaveLength(2))
 }finally{Reflect.deleteProperty(navigator,'serviceWorker')}
})
it('checks Stage 3 manifest and cache protections',()=>{
 const manifest=JSON.parse(readFileSync('public/manifest.webmanifest','utf8'))
 expect(manifest.description).toBeTruthy()
 expect(manifest.shortcuts.map((s:{url:string})=>s.url)).toEqual(['/#orders','/#products','/#activity'])
 const sw=readFileSync('public/sw.js','utf8')
 expect(sw).toContain('seller-shell-push-v5')
 for(const path of ['/api','/oauth','/mcp'])expect(sw).toContain(path)
 const css=readFileSync('src/style.css','utf8')
 expect(css).toContain('44px');expect(css).toContain('safe-area-inset-bottom')
})

it.each(['logout-desktop','logout-mobile'])('logs out via %s',async className=>{
 role='account_admin';location.hash='home';render(<App/>);await screen.findByRole('heading',{name:'Beranda'})
 const button=document.querySelector<HTMLButtonElement>('.'+className)!
 expect(button).toHaveTextContent('Keluar');fireEvent.click(button)
 await screen.findByRole('heading',{name:/Kelola Semua Pesanan/})
 expect(calls.filter(c=>c.path==='/api/auth/logout')).toHaveLength(1)
})

it('shows public pricing from the catalog and starts signup from the landing page',async()=>{
 location.hash='home';render(<App/>)
 await screen.findByRole('heading',{name:/Kelola Semua Pesanan/})
 await screen.findByText('Rp99.000')
 fireEvent.click(screen.getByRole('button',{name:/Tahunan.*Gratis 2 Bulan/}))
 expect(screen.getByText('Rp82.500')).toBeInTheDocument()
 fireEvent.click(within(screen.getByRole('banner')).getByRole('button',{name:'Coba Gratis 7 Hari'}))
 await screen.findByRole('heading',{name:'Daftar akun'})
 expect(calls.some(c=>c.path==='/api/billing/catalog')).toBe(true)
})

it('uses the same Seller lockup in the signed-in desktop and mobile workspace',async()=>{
 role='account_admin';location.hash='home';render(<App/>)
 await screen.findByRole('heading',{name:'Beranda'})
 for(const selector of ['.sidebar .dashboard-brand','.topbar .dashboard-brand']){
  const brand=document.querySelector(selector)!
  expect(brand).toHaveAttribute('aria-label','Seller Ampel Kuning')
  expect(within(brand as HTMLElement).getByText('SELLER')).toBeInTheDocument()
  expect(brand.querySelector('.light-logo')).toHaveAttribute('src','/wordmark-abu-240.png')
  expect(brand.querySelector('.dark-logo')).toHaveAttribute('src','/wordmark-putih-240.png')
 }
 fireEvent.change(screen.getByLabelText('Tema Tampilan'),{target:{value:'dark'}})
 expect(document.documentElement).toHaveClass('dark')
 expect(document.querySelectorAll('.dashboard-brand')).toHaveLength(2)
})


it.each(['starter','bisnis','pro'])('hides excluded features and rejects direct hash navigation for %s',async plan=>{
 role='account_admin';location.hash='collect_box'
 const original=vi.mocked(fetch).getMockImplementation()!
 vi.mocked(fetch).mockImplementation((input,init)=>{
  if(input==='/api/auth/me'){
   const excluded=plan==='pro'?['collect_box']:['collect_box','reports']
   const perms=Object.fromEntries(Object.keys(MENUS).filter(m=>!excluded.includes(m)).map(m=>[m,['read']]))
   return Promise.resolve(json({id:'u',email:'u@example.invalid',full_name:'Uji',role,active:true,can_manage_staff:plan==='pro',accounts:accounts.map(a=>({...a,permissions:perms}))}))
  }
  return original(input,init)
 })
 render(<App/>);await screen.findByRole('heading',{name:'Beranda'})
 const nav=within(screen.getByRole('navigation',{name:'Navigasi desktop'}))
 expect(nav.queryByRole('button',{name:'Koleksi Produk'})).not.toBeInTheDocument()
 expect(!!nav.queryByRole('button',{name:'Laporan'})).toBe(plan==='pro')
 expect(!!nav.queryByRole('button',{name:'Staf'})).toBe(plan==='pro')
 expect(calls.some(c=>c.path.includes('/dashboard/collect-box'))).toBe(false)
 if(plan!=='pro'){
  act(()=>{location.hash='reports';window.dispatchEvent(new HashChangeEvent('hashchange'))})
  await waitFor(()=>expect(location.hash).toBe('#home'))
  act(()=>{location.hash='staff';window.dispatchEvent(new HashChangeEvent('hashchange'))})
  await waitFor(()=>expect(location.hash).toBe('#home'))
 }
})

it('offers a seven-day trial only for Starter and Bisnis and preselects Pro without trial',async()=>{
 location.hash='home'
 const original=vi.mocked(fetch).getMockImplementation()!
 vi.mocked(fetch).mockImplementation(async(input,init)=>{
  if(input==='/api/billing/catalog'){
   const c=await (await original(input,init)).json()
   const base=c.plans[0]
   return json({...c,plans:[{...base,trial_eligible:true},{...base,id:'bisnis',name:'Bisnis',trial_eligible:true},{...base,id:'pro',name:'Pro',trial_eligible:false}]})
  }
  return original(input,init)
 })
 render(<App/>)
 for(const name of ['Starter','Bisnis']){
  const heading=await screen.findByRole('heading',{name})
  expect(within(heading.closest('article')!).getByRole('button',{name:'Coba Gratis 7 Hari'})).toBeInTheDocument()
 }
 const pro=await screen.findByRole('heading',{name:'Pro'})
 expect(within(pro.closest('article')!).queryByRole('button',{name:/Coba Gratis/})).not.toBeInTheDocument()
 fireEvent.click(within(pro.closest('article')!).getByRole('button',{name:'Pilih Paket'}))
 await screen.findByRole('heading',{name:'Daftar akun'})
 expect(screen.getByLabelText('Paket')).toHaveValue('pro')
})
