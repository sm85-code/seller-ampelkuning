import {useState} from 'react'
import {ProductPhoto} from '../ui/ProductPhoto'

export function ProductGalleryViewer({urls}:{urls:string[]}){
 const [selected,setSelected]=useState(0)
 const index=Math.min(selected,Math.max(0,urls.length-1))
 if(!urls.length)return <p className="muted">Foto produk belum tersedia dari marketplace.</p>
 return <div className="editor-gallery">
  <ProductPhoto key={urls[index]} src={urls[index]} title={'Foto produk '+(index+1)} large/>
  <div className="editor-gallery-grid">
   {urls.map((url,i)=><button type="button" key={url} className="editor-gallery-thumb"
    aria-label={'Pilih foto '+(i+1)} aria-pressed={index===i} onClick={()=>setSelected(i)}>
    <img src={url} alt="" referrerPolicy="no-referrer" loading="lazy"/><small>{i===0?'Utama':i+1}</small>
   </button>)}
  </div>
  <small className="muted">Foto dari Lazada · {urls.length} foto. Pengubahan galeri belum didukung di Seller.</small>
 </div>
}
