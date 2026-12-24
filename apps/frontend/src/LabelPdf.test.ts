import {afterEach,it,expect,vi} from 'vitest'
import {PDFDocument} from 'pdf-lib'
import {loadLabels,labelTarget} from './ui/LabelPdf'

afterEach(()=>vi.unstubAllGlobals())
it('merges official pages and reports failed orders without requesting shipping mutation',async()=>{
 const source=await PDFDocument.create();source.addPage([288,432]);const data=await source.saveAsBase64()
 const targets=['A','B','C'].map(order_id=>labelTarget('account',{platformOrderSn:order_id,shopId:'store'}))
 const fetcher=vi.fn(async(path:string,init:RequestInit)=>{const body=JSON.parse(String(init.body));expect(path).toBe('/api/dashboard/order-actions/label');expect(body.account_id).toBe('account');expect(body.store_id).toBe('store');return new Response(JSON.stringify(body.order_id==='B'?{detail:'Unavailable'}:{pdf_base64:data}),{status:body.order_id==='B'?403:200,headers:{'Content-Type':'application/json'}})})
 vi.stubGlobal('fetch',fetcher)
 const result=await loadLabels(targets)
 expect(result.count).toBe(2);expect(result.failed).toEqual(['B']);expect(fetcher).toHaveBeenCalledTimes(3)
 const combined=await PDFDocument.load(result.bytes!)
 expect(combined.getPageCount()).toBe(2);expect(combined.getPage(0).getSize()).toEqual({width:288,height:432})
})
it('uses original PDF bytes for one label without recombining',async()=>{
 const source=await PDFDocument.create();source.addPage([288,432]);const original=await source.save();const data=await source.saveAsBase64()
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({pdf_base64:data}),{status:200,headers:{'Content-Type':'application/json'}})))
 const result=await loadLabels([{account_id:'account',store_id:'store',order_id:'A'}])
 expect(result.bytes).toEqual(original)
 expect(result.count).toBe(1)
})
it('rejects empty selection and malformed or unavailable PDFs',async()=>{
 await expect(loadLabels([])).rejects.toThrow('Pilih')
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({pdf_base64:'not a PDF'}),{status:200,headers:{'Content-Type':'application/json'}})))
 const result=await loadLabels([{account_id:'account',store_id:'store',order_id:'A'}])
 expect(result.bytes).toBeNull();expect(result.failed).toEqual(['A'])
})
