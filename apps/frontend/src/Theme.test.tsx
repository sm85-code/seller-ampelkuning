import {render,screen,act,fireEvent} from '@testing-library/react'
import {it,expect,vi} from 'vitest'
import {useTheme} from './ui/useTheme'
import {Theme} from './App'
import {AppearanceSettings} from './ui/AppearanceSettings'
import {readFileSync} from 'node:fs'
import {runInNewContext} from 'node:vm'
function View(){const t=useTheme();return <><Theme preference={t.preference} onChange={t.setPreference}/><AppearanceSettings preference={t.preference} onChange={t.setPreference}/></>}
it('initializes the chosen theme before React loads',()=>{
 const script=readFileSync('index.html','utf8').match(/<script id="seller-appearance-init">([\s\S]*?)<\/script>/)![1]
 for(const [pref,system,dark] of [['dark',false,true],['light',true,false],['system',true,true],['system',false,false]] as const){
  const toggle=vi.fn(),setAttribute=vi.fn(),style={}
  runInNewContext(script,{localStorage:{getItem:()=>pref},matchMedia:()=>({matches:system}),document:{documentElement:{classList:{toggle},style},querySelector:()=>({setAttribute})}})
  expect(toggle).toHaveBeenCalledWith('dark',dark)
  expect(style).toHaveProperty('colorScheme',dark?'dark':'light')
 }
})
it('follows device preferences and honors explicit persisted modes',()=>{
 let changed:(e:MediaQueryListEvent)=>void=()=>{}
 const media={matches:true,addEventListener:vi.fn((_:string,cb:typeof changed)=>{changed=cb}),removeEventListener:vi.fn()}
 vi.stubGlobal('matchMedia',vi.fn(()=>media))
 const view=render(<View/>)
 expect(screen.getByLabelText('Tema Tampilan')).toHaveValue('system')
 expect(document.documentElement).toHaveClass('dark')
 act(()=>changed({matches:false} as MediaQueryListEvent))
 expect(document.documentElement).not.toHaveClass('dark')
 fireEvent.change(screen.getByLabelText('Tema Tampilan'),{target:{value:'light'}})
 act(()=>changed({matches:true} as MediaQueryListEvent))
 expect(document.documentElement).not.toHaveClass('dark')
 fireEvent.click(screen.getByRole('radio',{name:/^Gelap/}))
 expect(screen.getByLabelText('Tema Tampilan')).toHaveValue('dark')
 expect(localStorage.getItem('seller-theme')).toBe('dark')
 view.unmount();render(<View/>)
 expect(screen.getByLabelText('Tema Tampilan')).toHaveValue('dark')
 vi.unstubAllGlobals()
})
