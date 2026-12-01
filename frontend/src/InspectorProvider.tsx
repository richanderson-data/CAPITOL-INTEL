import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { InspectorContext } from './InspectorContext'
import { houseDocument, type InspectorTarget } from './inspectorModel'
import type { VaultIndex } from './FilingsCoverage'
import './shared-inspector.css'
const SharedInspector = lazy(() => import('./SharedInspector').then(module => ({ default:module.SharedInspector })))
export function InspectorProvider({ children, index, onNeedIndex, onOpenTrade, onOpenNetwork }: {
  children: ReactNode; index: VaultIndex | null; onNeedIndex:()=>void; onOpenTrade: (id: string, row: number) => void; onOpenNetwork: (target: InspectorTarget) => void
}) {
  const [stack, setStack] = useState<InspectorTarget[]>([])
  useEffect(() => { const close = () => setStack([]); window.addEventListener('hashchange', close); return () => window.removeEventListener('hashchange', close) }, [])
  useEffect(() => { if (!index && stack.some(target => target.type === 'source' ? houseDocument(target.source.url) : target.type === 'member' && target.member.source ? houseDocument(target.member.source) : false)) onNeedIndex() }, [stack,index,onNeedIndex])
  return <InspectorContext.Provider value={{ open: target => setStack(previous => [...previous, target]) }}>
    {children}
    {stack.length > 0 && <Suspense fallback={<div role="status" className="inspector-loading">Opening inspector…</div>}><SharedInspector target={stack.at(-1)!} depth={stack.length} index={index}
      onBack={() => setStack(previous => previous.slice(0,-1))} onClose={() => setStack([])}
      onOpenTrade={(id,row) => { setStack([]); onOpenTrade(id,row) }} onOpenNetwork={target => { setStack([]); onOpenNetwork(target) }} /></Suspense>}
  </InspectorContext.Provider>
}
