import {render,screen,fireEvent,waitFor} from '@testing-library/react'
import {it,expect,vi} from 'vitest'
import {CategoryEditor} from './pages/CategoryEditor'
import type {Account} from './api'
it('keeps existing values and requires category migration consent before submitting a confirmed preview',async()=>{
 const account:Account={id:'A',account_label:'Uji',state:'active',session_status:'verified',read_enabled:true,write_enabled:true,store_ids:null,permissions:{products:['read','write']}}
 const calls:Record<string,unknown>[]=[]
 const data={categories:[{id:'11',name:'First'},{id:'12',name:'Second'}],current:'11',brands:[{id:'0',name:'NoBrand'}],brand_id:'0',size_chart_supported:false}
 vi.stubGlobal('fetch',vi.fn(async(_path:string,init:RequestInit)=>{
  const body=JSON.parse(String(init.body));calls.push(body)
  const selected=body.category_lookup_id??'11'
  const result=body.include_categories?{detail:{categoryEditor:{...data,selected,attributes:[{id:'1',name:'Warna',required:true,editable:true,multiple:false,options:[{id:'1',name:'Merah'},{id:'2',name:'Biru'}],current:selected==='11'?[['1','','']]:[]},{id:'4',name:'Nomor Registrasi',required:false,editable:false,multiple:false,options:[],current:[],custom:{type:'STRING_TYPE',units:[],parent:{id:'1',value:'1',required:false}}}]}}}:body.dry_run?{intent_token:'intent',changes:[{before:{attribute:{category_id:'11',attributes:{'1':[['1','','']]}}},after:{attribute:{category_id:'12',attributes:{'1':[['2','','']]}}}}]}:{applied:true}
  return new Response(JSON.stringify(result),{status:200,headers:{'Content-Type':'application/json'}})
 }))
 const confirm=vi.spyOn(window,'confirm').mockReturnValue(true)
 const refresh=vi.fn()
 render(<CategoryEditor account={account} product={{itemId:'ITEM',shopId:'A',title:'Produk'}} platform="shopee" status="onsale" refresh={refresh}/>)
 fireEvent.click(screen.getByText('Edit Kategori, Atribut dan Merek'))
 fireEvent.click(screen.getByText('Muat kategori marketplace'))
 await screen.findByLabelText('Kategori')
 fireEvent.change(screen.getByLabelText('Nomor Registrasi'),{target:{value:'REG-EXAMPLE'}})
 expect(screen.getByRole('button',{name:'Pratinjau kategori & atribut'})).not.toBeDisabled()
 fireEvent.change(screen.getByLabelText('Kategori'),{target:{value:'12'}})
 await screen.findByText('Saya menyetujui perubahan kategori dan dampaknya.')
 fireEvent.change(screen.getByLabelText('Warna'),{target:{value:'2'}})
 const preview=screen.getByRole('button',{name:'Pratinjau kategori & atribut'})
 expect(preview).toBeDisabled()
 fireEvent.click(screen.getByRole('checkbox'))
 fireEvent.click(preview)
 const button=await screen.findByRole('button',{name:'Konfirmasi perubahan kategori'})
 fireEvent.click(button)
 await waitFor(()=>expect(refresh).toHaveBeenCalled())
 expect(calls[2]).toMatchObject({category_id:'12',category_values:{'1':['2']},confirm_category_change:true,dry_run:true})
 expect(calls[3]).toMatchObject({category_id:'12',category_values:{'1':['2']},confirm_category_change:true,dry_run:false,intent_token:'intent'})
 confirm.mockRestore()
})
