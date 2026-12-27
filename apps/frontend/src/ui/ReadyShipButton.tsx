import {useRef,useState} from 'react'
import {api,err,type Account,type Row} from '../api'
import {ConfirmDialog,notify,useOnline} from './Feedback'

export function ReadyShipButton({account,order,refresh}:{account:Account;order:Row;refresh:()=>void}){
 const [confirm,setConfirm]=useState(false),[busy,setBusy]=useState(false)
 const pending=useRef(false)
 const online=useOnline()
 if(order.platform!=='lazada'||order.order_phase!=='packed'||order.order_status!=='to_ship'||!account.write_enabled||account.state!=='active'||!account.permissions.orders?.includes('write')||!order.platformOrderSn||!order.shopId||!order.opOrderPackageId||['inactive','unknown'].includes(String(order.operational_status)))return null
 async function send(){
  if(pending.current||!online)return
  pending.current=true;setConfirm(false);setBusy(true)
  const target={account_id:account.id,store_id:String(order.shopId),order_id:String(order.platformOrderSn),package_id:String(order.opOrderPackageId)}
  let sent=false
  try{
   const dry=await api<Row>('/dashboard/order-actions/ready-ship','POST',{...target,dry_run:true,confirm:false})
   if(typeof dry.intent_token!=='string')throw new Error('Token konfirmasi Siap Kirim tidak tersedia.')
   sent=true
   const result=await api<Row>('/dashboard/order-actions/ready-ship','POST',{...target,dry_run:false,confirm:true,intent_token:dry.intent_token})
   if(result.ready_to_ship!==true)throw new Error('Status belum terverifikasi.')
   notify('Pesanan Lazada berhasil dikonfirmasi Siap Kirim.')
   refresh()
  }catch(e){
   notify(sent?'Konfirmasi Siap Kirim belum terverifikasi. Periksa status di EasyBoss sebelum mencoba tindakan lain.':err(e),true)
   if(sent)refresh()
  }finally{pending.current=false;setBusy(false)}
 }
 return <><button type="button" className="primary" disabled={busy||!online} onClick={()=>setConfirm(true)}>{busy?'Memeriksa…':'Siap Kirim'}</button>{confirm&&<ConfirmDialog message={'Pastikan pesanan Lazada '+String(order.platformOrderSn)+' sudah dikemas secara fisik dan siap diserahkan kepada kurir. Konfirmasi ini akan dikirim ke EasyBoss/Lazada.'} cancel={()=>setConfirm(false)} confirm={()=>void send()}/>}</>
}
