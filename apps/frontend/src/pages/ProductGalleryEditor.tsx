import {useState} from 'react'
import {imageSource} from '../ui/ProductPhoto'

function Thumbnail({src,index}:{src:string;index:number}){
 const [failed,setFailed]=useState(false)
 return !failed&&imageSource(src)?<img src={src} alt={'Foto '+(index+1)} referrerPolicy="no-referrer" onError={()=>setFailed(true)}/>:
  <span>Foto {index+1}</span>
}
export function ProductGalleryEditor({urls,onChange,upload,busy}:{urls:string[];onChange:(urls:string[])=>void;upload:(file:File,replaceIndex?:number)=>void;busy:boolean}){
 const [selected,setSelected]=useState(0)
 const [url,setUrl]=useState('')
 const index=Math.min(selected,Math.max(0,urls.length-1))
 function move(delta:number){
  const next=index+delta
  if(next<0||next>=urls.length)return
  const result=[...urls];[result[index],result[next]]=[result[next],result[index]]
  onChange(result);setSelected(next)
 }
 function fileInput(label:string,replace=false){
  return <label className="editor-gallery-upload">{label}<input type="file" aria-label={label} accept="image/jpeg,image/png" disabled={busy}
   onChange={e=>{const f=e.target.files?.[0];if(f)upload(f,replace?index:undefined);e.target.value=''}}/></label>
 }
 return <div className="editor-gallery">
  <div className="editor-gallery-grid">
   {urls.map((src,i)=><button type="button" className="editor-gallery-thumb" key={src+'-'+i} aria-label={'Pilih foto '+(i+1)}
    aria-pressed={index===i} onClick={()=>{setSelected(i);setUrl('')}}><Thumbnail key={src} src={src} index={i}/><small>{i===0?'Utama':i+1}</small></button>)}
  </div>
  {urls.length===0&&<p className="muted">Foto produk belum tersedia dari marketplace.</p>}
  <div className="editor-gallery-tools">
   {urls.length>0&&<strong>Foto {index+1} dipilih</strong>}
   {urls.length>0&&fileInput('Ganti foto',true)}
   {urls.length<9&&fileInput('Tambah foto')}
  </div>
  {urls.length>0&&<details><summary>Atur foto terpilih</summary><div className="editor-gallery-tools">
   <button type="button" className="quiet" disabled={busy||index===0} onClick={()=>move(-1)}>Geser ke kiri</button>
   <button type="button" className="quiet" disabled={busy||index===urls.length-1} onClick={()=>move(1)}>Geser ke kanan</button>
   <button type="button" className="quiet" disabled={busy||urls.length<=1} onClick={()=>{onChange(urls.filter((_,i)=>i!==index));setSelected(Math.max(0,index-1))}}>Hapus foto</button>
  </div></details>}
  <details><summary>Gunakan URL foto</summary><label>URL foto HTTPS<input type="url" value={url} onChange={e=>setUrl(e.target.value)}/></label>
   <div className="editor-gallery-tools"><button type="button" className="quiet" disabled={busy||!url.startsWith('https://')||!urls.length} onClick={()=>{onChange(urls.map((v,i)=>i===index?url:v));setUrl('')}}>Ganti foto terpilih</button>
    <button type="button" className="quiet" disabled={busy||!url.startsWith('https://')||urls.length>=9||urls.includes(url)} onClick={()=>{onChange([...urls,url]);setUrl('')}}>Tambah URL</button></div>
  </details>
  <small className="muted">Foto pertama menjadi foto utama. JPG/PNG maksimal 3 MB.</small>
 </div>
}
