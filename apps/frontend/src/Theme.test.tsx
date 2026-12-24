import {render,screen,act,fireEvent} from '@testing-library/react'
import {it,expect,vi} from 'vitest'
import {useTheme} from './ui/useTheme'
import {Theme} from './App'
function View(){const t=useTheme();return <Theme preference={t.preference} onChange={t.setPreference}/>}
it('follows device preferences and honors explicit persisted modes',()=>{
 let changed:(e:MediaQueryListEvent)=>void=()=>{}
 const media={matches:true,addEventListener:vi.fn((_:string,cb:typeof changed)=>{changed=cb}),removeEventListener:vi.fn()}
 vi.stubGlobal('matchMedia',vi.fn(()=>media))
 const view=render(<View/>)
 expect(screen.getByLabelText('Tema tampilan')).toHaveValue('system')
 expect(document.documentElement).toHaveClass('dark')
 act(()=>changed({matches:false} as MediaQueryListEvent))
 expect(document.documentElement).not.toHaveClass('dark')
 fireEvent.change(screen.getByLabelText('Tema tampilan'),{target:{value:'light'}})
 act(()=>changed({matches:true} as MediaQueryListEvent))
 expect(document.documentElement).not.toHaveClass('dark')
 fireEvent.change(screen.getByLabelText('Tema tampilan'),{target:{value:'dark'}})
 expect(localStorage.getItem('seller-theme')).toBe('dark')
 view.unmount();render(<View/>)
 expect(screen.getByLabelText('Tema tampilan')).toHaveValue('dark')
 vi.unstubAllGlobals()
})
