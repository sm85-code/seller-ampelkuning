import {useEffect,useLayoutEffect,useState} from 'react'
export type ThemePreference='light'|'dark'|'system'
export type Palette='blue'|'emerald'|'mono'|'orange'
export type FontChoice='jakarta'|'inter'|'dm'|'system'
export type TextSize='compact'|'normal'|'comfortable'
export type AppearanceControls={palette:Palette;setPalette:(v:Palette)=>void;font:FontChoice;setFont:(v:FontChoice)=>void;textSize:TextSize;setTextSize:(v:TextSize)=>void}
const key='seller-theme'
const modes=['light','dark','system'] as const
const palettes=['blue','emerald','mono','orange'] as const
const fonts=['jakarta','inter','dm','system'] as const
const sizes=['compact','normal','comfortable'] as const
function valid<T extends string>(value:unknown,allowed:readonly T[],fallback:T):T{return allowed.includes(value as T)?value as T:fallback}
function read<T extends string>(key:string,allowed:readonly T[],fallback:T):T{try{return valid(localStorage.getItem(key),allowed,fallback)}catch{return fallback}}
function useStored<T extends string>(key:string,allowed:readonly T[],fallback:T){
 const [value,setValue]=useState(()=>read(key,allowed,fallback))
 useEffect(()=>{const change=(e:StorageEvent)=>{if(e.key===key||e.key===null)setValue(valid(e.key===null?null:e.newValue,allowed,fallback))};window.addEventListener('storage',change);return()=>window.removeEventListener('storage',change)},[key,allowed,fallback])
 useEffect(()=>{try{localStorage.setItem(key,value)}catch{/* Device storage can be unavailable. */}},[key,value])
 return [value,setValue] as const
}
function media(){return typeof window.matchMedia==='function'?window.matchMedia('(prefers-color-scheme: dark)'):null}
export function useTheme(){
 const [preference,setPreference]=useStored<ThemePreference>(key,modes,'system')
 const [palette,setPalette]=useStored<Palette>('seller-palette',palettes,'blue')
 const [font,setFont]=useStored<FontChoice>('seller-font',fonts,'inter')
 const [textSize,setTextSize]=useStored<TextSize>('seller-text-size',sizes,'normal')
 const [systemDark,setSystemDark]=useState(()=>media()?.matches??false)
 useEffect(()=>{const m=media();if(!m)return;setSystemDark(m.matches);const change=(e:MediaQueryListEvent)=>setSystemDark(e.matches);m.addEventListener('change',change);return()=>m.removeEventListener('change',change)},[])
 const dark=preference==='dark'||(preference==='system'&&systemDark)
 useLayoutEffect(()=>{const root=document.documentElement;root.classList.toggle('dark',dark);root.dataset.palette=palette;root.dataset.font=font;root.dataset.textSize=textSize;root.style.colorScheme=dark?'dark':'light';root.style.backgroundColor=dark?'#0f1115':'#f8f9fa';document.querySelector('meta[name="theme-color"]')?.setAttribute('content',dark?'#0f1115':'#f8f9fa')},[dark,palette,font,textSize])
 return {preference,setPreference,dark,palette,setPalette,font,setFont,textSize,setTextSize}
}
