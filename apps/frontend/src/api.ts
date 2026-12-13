export const MENUS={home:'Beranda',orders:'Pesanan & Kirim',products:'Produk, Harga & Stok',stores:'Toko',reports:'Laporan',collect_box:'Collect Box'} as const
export type Menu=keyof typeof MENUS
export type Role='super_admin'|'account_admin'|'staff'
export type Row=Record<string,unknown>
export interface Account {id:string;account_label:string;state:string;session_status:string;read_enabled:boolean;write_enabled:boolean;permissions:Partial<Record<Menu,string[]>>;store_ids:string[]|null}
export interface User {id:string;email:string;full_name:string;role:Role;active:boolean;accounts:Account[]}
export class ApiError extends Error {constructor(public status:number,message:string){super(message)}}
export async function api<T>(path:string,method='GET',body?:unknown,signal?:AbortSignal):Promise<T>{
 let res:Response
 try{res=await fetch('/api'+path,{method,credentials:'same-origin',cache:'no-store',signal,headers:body===undefined?undefined:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)})}catch(e){if(signal?.aborted)throw e;throw new ApiError(0,'Tidak dapat terhubung. Periksa koneksi internet Anda lalu coba lagi.')}
 const data=await res.json().catch(()=>null)
 if(!res.ok){
  if(res.status===401&&!path.startsWith('/auth/login')&&!path.startsWith('/auth/change-password'))window.dispatchEvent(new Event('seller-session-expired'))
  const fallback=path==='/auth/login'&&res.status===504?'Waktu permintaan habis. Silakan coba kembali.':res.status>=500?'Layanan sedang sibuk atau dalam pemeliharaan. Coba lagi sebentar.':res.status===403?'Anda tidak memiliki izin untuk aksi ini.':res.status===429?'Terlalu banyak permintaan. Tunggu sebentar.':'Data permintaan tidak valid.'
  // Login's own sanitized 503 details explain upstream unavailability and cooldown.
  const loginDetail=path==='/auth/login'&&res.status===503&&[
   'EasyBoss sementara tidak dapat dihubungi.',
   'EasyBoss membatasi permintaan. Jangan coba ulang selama 60 menit.',
   'Formulir login EasyBoss berubah.',
   'Akun sedang digunakan. Silakan coba kembali.'
  ].includes(data?.detail)
  throw new ApiError(res.status,loginDetail?data.detail:res.status>=500||res.status===429?fallback:typeof data?.detail==='string'?data.detail:fallback)
 }
 if(data===null)throw new ApiError(res.status,'Layanan sedang sibuk atau dalam pemeliharaan. Coba lagi sebentar.')
 return data as T
}
export const query=(args:Record<string,string|number>)=>'?'+new URLSearchParams(Object.entries(args).map(([k,v])=>[k,String(v)])).toString()
export const err=(e:unknown)=>e instanceof Error?e.message:'Terjadi kesalahan.'
export const value=(x:unknown)=>x==null?'—':typeof x==='boolean'?(x?'Ya':'Tidak'):typeof x==='object'?JSON.stringify(x):String(x)
