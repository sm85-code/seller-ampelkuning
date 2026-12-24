import {useEffect,useState} from 'react'
export type ThemePreference='light'|'dark'|'system'
const key='seller-theme'
function valid(value:unknown):ThemePreference{return value==='light'||value==='dark'||value==='system'?value:'system'}
function read():ThemePreference{try{return valid(localStorage.getItem(key))}catch{return 'system'}}
function media(){return typeof window.matchMedia==='function'?window.matchMedia('(prefers-color-scheme: dark)'):null}
export function useTheme(){
 const [preference,setPreference]=useState<ThemePreference>(read)
 const [systemDark,setSystemDark]=useState(()=>media()?.matches??false)
 useEffect(()=>{const m=media();if(!m)return;setSystemDark(m.matches);const change=(e:MediaQueryListEvent)=>setSystemDark(e.matches);m.addEventListener('change',change);return()=>m.removeEventListener('change',change)},[])
 useEffect(()=>{const change=(e:StorageEvent)=>{if(e.key===key||e.key===null)setPreference(valid(e.newValue))};window.addEventListener('storage',change);return()=>window.removeEventListener('storage',change)},[])
 const dark=preference==='dark'||(preference==='system'&&systemDark)
 useEffect(()=>{document.documentElement.classList.toggle('dark',dark);document.documentElement.style.colorScheme=dark?'dark':'light';document.documentElement.style.backgroundColor=dark?'#101722':'#f4f6fa';document.querySelector('meta[name="theme-color"]')?.setAttribute('content',dark?'#101722':'#f4f6fa')},[dark])
 useEffect(()=>{try{localStorage.setItem(key,preference)}catch{/* Device storage can be unavailable. */}},[preference])
 return {preference,setPreference,dark}
}
