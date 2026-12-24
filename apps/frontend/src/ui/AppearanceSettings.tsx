import type {ThemePreference} from './useTheme'
const modes:{id:ThemePreference;title:string;description:string}[]=[
 {id:'light',title:'Terang',description:'Latar terang dengan teks gelap.'},
 {id:'dark',title:'Gelap',description:'Latar gelap dengan teks terang.'},
 {id:'system',title:'Ikuti perangkat',description:'Berubah otomatis mengikuti pengaturan sistem.'},
]
export function AppearanceSettings({preference,onChange}:{preference:ThemePreference;onChange:(v:ThemePreference)=>void}){
 return <><p className="muted">Pilihan tema berlaku di seluruh Seller dan tersimpan pada browser atau perangkat ini.</p><fieldset className="appearance-fieldset"><legend>Preferensi tema</legend>{modes.map(m=><label className="appearance-option" key={m.id}><input type="radio" name="seller-appearance" value={m.id} checked={preference===m.id} onChange={()=>onChange(m.id)}/><span><strong>{m.title}</strong><small>{m.description}</small></span></label>)}</fieldset></>
}
