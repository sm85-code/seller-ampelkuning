export const MENUS={home:'Beranda',stores:'Toko',orders:'Pesanan',products:'Produk & Stok',collect_box:'Collect Box',reports:'Laporan'} as const
export type Menu=keyof typeof MENUS
export type Role='super_admin'|'account_admin'|'staff'
export type Row=Record<string,unknown>
export interface Account {id:string;account_label:string;state:string;session_status:string;read_enabled:boolean;write_enabled:boolean;permissions:Partial<Record<Menu,string[]>>;store_ids:string[]|null}
export interface User {id:string;email:string;full_name:string;role:Role;active:boolean;accounts:Account[]}
export class ApiError extends Error {constructor(public status:number,message:string){super(message)}}
export async function api<T>(path:string,method='GET',body?:unknown,signal?:AbortSignal):Promise<T>{
 const res=await fetch('/api'+path,{method,credentials:'same-origin',cache:'no-store',signal,headers:body===undefined?undefined:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)})
 const data=await res.json().catch(()=>null)
 if(!res.ok)throw new ApiError(res.status,typeof data?.detail==='string'?data.detail:'Layanan tidak tersedia.')
 return data as T
}
export const query=(args:Record<string,string|number>)=>'?'+new URLSearchParams(Object.entries(args).map(([k,v])=>[k,String(v)])).toString()
export const err=(e:unknown)=>e instanceof Error?e.message:'Terjadi kesalahan.'
export const value=(x:unknown)=>x==null?'—':typeof x==='boolean'?(x?'Ya':'Tidak'):typeof x==='object'?JSON.stringify(x):String(x)
