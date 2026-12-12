import {useEffect,useState} from 'react'
type InstallPrompt=Event & {prompt:()=>Promise<void>}
let available:InstallPrompt|null=null
const update=()=>window.dispatchEvent(new Event('seller-install-available'))
window.addEventListener('beforeinstallprompt',event=>{event.preventDefault();available=event as InstallPrompt;update()})
window.addEventListener('appinstalled',()=>{available=null;update()})
export function useInstall(){
 const [prompt,setPrompt]=useState(available)
 useEffect(()=>{const receive=()=>setPrompt(available);window.addEventListener('seller-install-available',receive);receive();return()=>window.removeEventListener('seller-install-available',receive)},[])
 return {available:!!prompt,install:async()=>{if(!prompt)return;available=null;update();await prompt.prompt()}}
}
