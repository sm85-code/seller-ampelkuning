import type {ThemePreference,AppearanceControls,Palette,FontChoice,TextSize} from './useTheme'
const modes:{id:ThemePreference;title:string;description:string}[]=[
 {id:'light',title:'Terang',description:'Latar terang dengan teks gelap.'},
 {id:'dark',title:'Gelap',description:'Latar gelap dengan teks terang.'},
 {id:'system',title:'Ikuti Perangkat',description:'Otomatis sesuai perangkat.'},
]
const themes:{id:Palette;title:string;description:string}[]=[
 {id:'blue',title:'Biru Modern',description:'Biru bersih dan profesional'},
 {id:'emerald',title:'Hijau Zamrud',description:'Hijau segar dan tenang'},
 {id:'mono',title:'Monokrom Minimalis',description:'Hitam-putih yang tegas'},
 {id:'orange',title:'Oranye E-commerce',description:'Oranye cerah dan energik'},
]
export function AppearanceSettings({preference,onChange,appearance}:{preference:ThemePreference;onChange:(v:ThemePreference)=>void;appearance?:AppearanceControls}){
 return <div className="appearance-settings"><p className="muted">Perubahan langsung berlaku di semua halaman dan tersimpan otomatis pada browser ini.</p>
 <fieldset className="appearance-fieldset"><legend>Mode Tampilan</legend>{modes.map(m=><label className="appearance-option" key={m.id}><input type="radio" name="seller-appearance" value={m.id} checked={preference===m.id} onChange={()=>onChange(m.id)}/><span><strong>{m.title}</strong><small>{m.description}</small></span></label>)}</fieldset>
 {appearance&&<><fieldset className="appearance-fieldset palette-fieldset"><legend>Tema Warna</legend>{themes.map(t=><label className="appearance-option palette-option" key={t.id}><input type="radio" name="seller-palette" value={t.id} checked={appearance.palette===t.id} onChange={()=>appearance.setPalette(t.id)}/><span><strong>{t.title}</strong><small>{t.description}</small><span className={'palette-swatch palette-'+t.id} aria-hidden="true"><i/><i/><i/><i/></span></span></label>)}</fieldset>
 <div className="appearance-selects"><label>Jenis Font<select value={appearance.font} onChange={e=>appearance.setFont(e.target.value as FontChoice)}><option value="jakarta">Plus Jakarta Sans</option><option value="inter">Inter</option><option value="dm">DM Sans</option><option value="system">Font Sistem</option></select></label><label>Ukuran Font<select value={appearance.textSize} onChange={e=>appearance.setTextSize(e.target.value as TextSize)}><option value="compact">Kecil / Kompak</option><option value="normal">Normal</option><option value="comfortable">Besar / Nyaman</option></select></label></div>
 <section className="appearance-preview" aria-label="Pratinjau tampilan"><small className="muted">PRATINJAU LANGSUNG</small><div className="appearance-preview-content"><div><h2>Ringkasan Pesanan</h2><p className="muted">Pantau kegiatan toko dengan nyaman.</p></div><span className="appearance-preview-chip">Aktif</span></div><div className="appearance-preview-metric"><small>Jumlah Pesanan</small><strong>128</strong></div><div className="appearance-preview-actions" aria-hidden="true"><span className="primary">Tindakan Utama</span><span className="quiet">Tindakan Lain</span></div></section></>}
 </div>
}
