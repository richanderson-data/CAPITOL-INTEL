import { Component, type ReactNode } from 'react'

export class AppRecovery extends Component<{children:ReactNode},{failed:boolean}> {
  state={failed:false}
  static getDerivedStateFromError(){return {failed:true}}
  render(){
    if(this.state.failed)return <main className="app-recovery" role="alert"><p>CAPITOL INTEL</p><h1>This screen couldn’t load.</h1><p>The app may have been updated while this tab was open. Reload to load the current interface. Saved research is preserved.</p><button type="button" onClick={()=>window.location.reload()}>Reload app</button></main>
    return this.props.children
  }
}
