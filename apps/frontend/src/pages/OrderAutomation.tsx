import {useEffect,useState} from 'react'
import {api,err,query,type Account,type Row} from '../api'
import {Alert,Panel} from '../App'
import {display,formatWib} from '../format'
import {notify,ConfirmDialog} from '../ui/Feedback'
import {shopName} from '../ui/CommerceDetails'
import {MarketplaceTabs,marketplaceIds} from '../ui/ResponsiveFilters'

type AutoOrder={order_id:string;attempts:number;state:string;reason:string;updated_at:string}
type Rule={store_id:string;platform:string;enabled:boolean;start_hour:number;end_hour:number;courier:string;last_run_at?:string;last_result?:Row;orders?:AutoOrder[]}
const outcomeLabels:Record<string,string>={waiting_tracking:'Menunggu Resi',failed:'Gagal Diproses',review:'Perlu Pemeriksaan',verified:'Berhasil Terverifikasi',cancelled:'Dibatalkan / Retur'}
const reasons:Record<string,string>={interrupted:'Percobaan Terputus Sebelum Hasil Terverifikasi',unconfirmed:'EasyBoss Belum Memberikan Bukti Keberhasilan',tracking_pending:'EasyBoss Sedang Membuat Resi',tracking_unconfirmed:'Pembuatan Resi Belum Terverifikasi; Jangan Proses Ulang',rejected:'EasyBoss Menolak Permintaan Pengiriman',not_ready:'Status Pesanan Belum Memenuhi Syarat',status_unavailable:'Status Langsung EasyBoss Belum Dapat Diverifikasi',queue_unavailable:'Pesanan Belum Tersedia Pada Antrean Terverifikasi',upstream_unavailable:'Koneksi Atau Batas Permintaan EasyBoss',attempt_limit:'Batas Percobaan Otomatis Tercapai',confirmed:'Status Pengiriman Terverifikasi',cancelled:'Pesanan Dibatalkan',returned:'Pesanan Diretur'}
const problematic=(o:AutoOrder)=>o.state!=='verified'&&o.state!=='cancelled'
const states:Record<string,string>={ok:'Pemeriksaan Selesai',outside_hours:'Di Luar Jam Operasi',native_rule_conflict:'Aturan EasyBoss Aktif',blocked:'Pemeriksaan Tertahan',rate_limited:'Dijeda Karena Batas Permintaan EasyBoss'}
const blockedReasons:Record<string,string>={account_access:'Izin akun atau aturan tidak aktif',store_verification:'Toko belum terverifikasi aktif di EasyBoss',native_rule_check:'Aturan EasyBoss belum dapat diverifikasi',order_scan:'Antrean pesanan belum dapat diverifikasi',upstream_unavailable:'Data EasyBoss belum dapat diakses'}
export function OrderAutomation({account}:{account:Account}){
 const [rules,setRules]=useState<Rule[]>([]),[platform,setPlatform]=useState(''),[storeResult,setStoreResult]=useState<{scope:string;byPlatform:Record<string,Row[]>}>({scope:'',byPlatform:{}}),[store,setStore]=useState(''),[start,setStart]=useState(0),[end,setEnd]=useState(24),[courier,setCourier]=useState(''),[result,setResult]=useState<Row|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[confirm,setConfirm]=useState(false)
 const writable=account.write_enabled&&account.permissions.orders?.includes('write')
 const path='/dashboard/order-automation'
 const load=()=>api<{rules:Rule[]}>(path+query({account_id:account.id})).then(r=>setRules(r.rules)).catch(e=>setError(err(e)))
 useEffect(()=>{void load()},[account.id])
 const storeScope=account.id+'|'+platform
 const storesByPlatform=storeResult.scope===storeScope?storeResult.byPlatform:{}
 const stores=storesByPlatform[platform]??[]
 const ruleStoreName=(rule:Rule)=>{
  const match=storesByPlatform[rule.platform]?.find(s=>String(s.shopId)===rule.store_id)
  const name=match?shopName(match):'Nama toko belum tersedia'
  return name==='Nama toko belum tersedia'?rule.store_id:name
 }
 useEffect(()=>{
  const c=new AbortController();setStoreResult({scope:storeScope,byPlatform:{}});setStore('');setResult(null)
  const readStores=async()=>{
   for(const p of platform?[platform]:marketplaceIds){
    if(c.signal.aborted)return
    try{
     const r=await api<Row>('/dashboard/stores'+query({account_id:account.id,platform:p,for_menu:'orders',prefer_snapshot:'true'}),'GET',undefined,c.signal)
     if(!c.signal.aborted)setStoreResult(v=>({scope:storeScope,byPlatform:{...v.byPlatform,[p]:Array.isArray(r.stores)?r.stores as Row[]:[]}}))
    }catch(e){if(!c.signal.aborted)setError(err(e))}
   }
  }
  void readStores();return()=>c.abort()
 },[account.id,platform])
 const visibleRules=rules.filter(r=>!platform||r.platform===platform)
 const tracked=visibleRules.flatMap(r=>r.orders??[])
 const problems=tracked.filter(problematic)
 const active=rules.find(r=>r.store_id===store&&r.platform===platform)
 useEffect(()=>{setStart(active?.start_hour??0);setEnd(active?.end_hour??24);setCourier(active?.courier??'');setResult(null)},[store,active])
 const body={account_id:account.id,store_id:store,platform,start_hour:start,end_hour:end,courier}
 const valid=!!platform&&!!store&&Number.isInteger(start)&&Number.isInteger(end)&&start>=0&&end<=24&&start<end
 async function preview(){setBusy(true);setError('');setResult(null);try{setResult(await api<Row>(path+'/preview','POST',body))}catch(e){setError(err(e))}finally{setBusy(false)}}
 async function save(enabled:boolean){setBusy(true);setError('');setConfirm(false);try{await api(path,'POST',{...body,enabled,confirm:enabled});await load();notify(enabled?'Otomasi pesanan diaktifkan.':'Otomasi pesanan dinonaktifkan.')}catch(e){setError(err(e))}finally{setBusy(false)}}
 return <><MarketplaceTabs value={platform} onChange={v=>{setConfirm(false);setResult(null);setStore('');setPlatform(v)}}/><Panel title="Pengaturan Otomatisasi"><p className="muted">Aturan Seller dijadwalkan setiap tiga menit dalam jam operasi WIB. Seluruh antrean diperiksa dan semua pesanan yang memenuhi syarat diproses selama pengaman terpenuhi. Untuk Shopee dan TikTok, paket menggunakan Drop-off; Lazada mengikuti metode bawaan marketplace. Tidak ada pembatalan otomatis.</p><Alert message={error}/>{!platform?<p className="notice">Pilih marketplace untuk mengatur atau menyimulasikan satu toko. Semua menampilkan aturan tersimpan tanpa menjalankan aksi.</p>:<><div className="filters automation-form"><label>Toko<select value={store} onChange={e=>setStore(e.target.value)}><option value="">Pilih toko</option>{stores.map(r=><option key={String(r.shopId)} value={String(r.shopId)}>{shopName(r)==='Nama toko belum tersedia'?String(r.shopId):shopName(r)}</option>)}</select></label><label>Mulai (jam WIB)<input type="number" min={0} max={23} value={start} onChange={e=>{setStart(Number(e.target.value));setResult(null)}}/></label><label>Selesai (jam WIB)<input type="number" min={1} max={24} value={end} onChange={e=>{setEnd(Number(e.target.value));setResult(null)}}/></label><label>Kurir (opsional, Nama Persis)<input value={courier} maxLength={100} onChange={e=>{setCourier(e.target.value);setResult(null)}} placeholder="Semua kurir"/></label></div><p className="notice">{active?.enabled?'Aturan toko aktif.':'Aturan belum aktif.'} {writable?'Aktivasi memerlukan konfirmasi.':'Aksi tulis akun belum tersedia.'}</p><div className="actions"><button className="quiet" disabled={!valid||busy} onClick={()=>void preview()}>Simulasikan</button><button className="primary" disabled={!valid||busy||!writable||result?.native_rule_conflict===true} onClick={()=>setConfirm(true)}>{active?.enabled?'Simpan perubahan & aktifkan':'Aktifkan aturan'}</button>{active&&<button className="quiet" disabled={busy} onClick={()=>void save(false)}>Nonaktifkan</button>}</div>{result&&<div role="status" className="notice">{result.native_rule_conflict===true?'Aturan EasyBoss aktif mencakup toko ini. Otomasi Seller tidak boleh berjalan bersamaan.':display(result.eligible)+' pesanan memenuhi syarat awal'+(result.scan_complete===false?' (pemeriksaan belum lengkap)':'')+'. Tidak ada pengiriman dijalankan.'}</div>}</>}</Panel><Panel title="Ringkasan Hasil Otomatisasi"><p><strong>{problems.length} Pesanan Unik Masih Bermasalah</strong></p><p>{tracked.filter(o=>o.state==='waiting_tracking').length} Menunggu Resi · {tracked.filter(o=>o.state==='failed').length} Gagal Diproses · {tracked.filter(o=>o.state==='review').length} Perlu Pemeriksaan</p><p className="muted">{tracked.filter(o=>o.state==='verified').length} Berhasil Terverifikasi · {tracked.filter(o=>o.state==='cancelled').length} Dibatalkan / Retur (Riwayat Terlacak)</p><button className="quiet" onClick={()=>void load()}>Muat Ulang</button></Panel><Panel title="Aturan Tersimpan">{visibleRules.length===0?<p className="muted">Belum ada aturan otomatis Seller pada pilihan ini.</p>:visibleRules.map(r=><article className="record" key={r.platform+':'+r.store_id}><strong>{display(r.platform)} · {ruleStoreName(r)}</strong><p>{r.enabled?'Aktif':'Nonaktif'} · {String(r.start_hour).padStart(2,'0')}:00–{String(r.end_hour).padStart(2,'0')}:00 WIB</p><p className="muted">Terakhir Diperiksa: {formatWib(r.last_run_at)}</p>{r.last_result&&<p>{display(r.last_result.processed)} Diproses Pada Siklus Terakhir · {display(r.last_result.skipped)} Dilewati · {states[String(r.last_result.state)]??'Status belum diketahui'}{r.last_result.state==='blocked'&&blockedReasons[String(r.last_result.blocked_reason)]?' · '+blockedReasons[String(r.last_result.blocked_reason)]:''}</p>}{(r.orders??[]).filter(problematic).length>0&&<div><p><strong>{(r.orders??[]).filter(problematic).length} Pesanan Masih Bermasalah</strong></p>{(r.orders??[]).filter(problematic).map(o=><div key={o.order_id} className="notice" style={{overflowWrap:'anywhere'}}><strong>{o.order_id} · {outcomeLabels[o.state]??'Perlu Pemeriksaan'}</strong><p>{reasons[o.reason]??'Hasil Belum Terverifikasi'} · {o.attempts} Percobaan</p><p className="muted">Diperbarui: {formatWib(o.updated_at)}</p></div>)}</div>}<button className="quiet" onClick={()=>{if(platform===r.platform)setStore(r.store_id);else{setPlatform(r.platform);setError('Pilih kembali toko untuk mengubah aturan.')}}}>Pilih aturan</button></article>)}</Panel>{confirm&&<ConfirmDialog message="Aktifkan proses otomatis? Pesanan nyata pada toko yang dipilih akan diproses jika memenuhi syarat. Tidak ada pembatalan otomatis. Aturan EasyBoss yang bertumpang tindih akan memblokir eksekusi." cancel={()=>setConfirm(false)} confirm={()=>void save(true)}/>}</>
}
