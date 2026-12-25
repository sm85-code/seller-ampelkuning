import React from 'react'
import {createRoot} from 'react-dom/client'
import App from './App'
import '@fontsource-variable/inter'
import '@fontsource-variable/plus-jakarta-sans'
import '@fontsource-variable/dm-sans'
import './style.css'
import './commercial.css'
import './appearance.css'
import './spacious.css'
import './typography.css'
import './commerce-plans.css'
import './landing.css'
createRoot(document.getElementById('root')!).render(<App/>)
if(import.meta.env.PROD && 'serviceWorker' in navigator){
 let previous=navigator.serviceWorker.controller
 navigator.serviceWorker.addEventListener('controllerchange',()=>{if(previous)window.dispatchEvent(new CustomEvent('seller-toast',{detail:{message:'Versi baru tersedia',reload:true}}));previous=navigator.serviceWorker.controller})
 window.addEventListener('load',()=>navigator.serviceWorker.register('/sw.js').catch(()=>{}))
}