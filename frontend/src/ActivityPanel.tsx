import { useEffect, useRef, useState } from 'react'
import { AgentControl } from './AgentControl'
import { request } from './argusShared'
import './activity-panel.css'

type Snapshot = { paused: boolean; counts: { running: number; queued: number; failed: number; needs_review: number } }

export function isActivityRoute(hash: string) {
  return /^#activity(?:\?|$)/.test(hash) || ['#agent-control', '#control', '#thread?settings'].includes(hash)
}

export function ActivityButton() {
  const [data, setData] = useState<Snapshot | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const reload = () => setRefresh(value => value + 1)
    window.addEventListener('capitol:activity-updated', reload)
    return () => window.removeEventListener('capitol:activity-updated', reload)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      try {
        const result = await request<Snapshot>('/api/agent-control', { signal: controller.signal })
        if (!controller.signal.aborted) { setData(result); setUnavailable(false) }
      } catch { if (!controller.signal.aborted) setUnavailable(true) }
      if (!controller.signal.aborted) timer = setTimeout(load, 10000)
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [refresh])
  const active = (data?.counts.running ?? 0) + (data?.counts.queued ?? 0)
  const issues = (data?.counts.failed ?? 0) + (data?.counts.needs_review ?? 0)
  const label = unavailable ? 'Status unavailable' : !data ? 'Checking' : data.paused ? 'Paused' : active ? `${active} active` : issues ? `${issues} ${issues===1?'needs':'need'} attention` : 'Idle'
  return <a className="activity-launcher" href="#activity" aria-label={`Activity · ${label}`} aria-haspopup="dialog">
    <span className="activity-light" data-state={unavailable ? 'unknown' : data?.paused ? 'paused' : issues ? 'issue' : active ? 'active' : 'idle'} />
    <strong>Activity</strong><span>{label}</span>
  </a>
}

export function ActivityPanel({ initialTab, onClose }: { initialTab: 'overview' | 'automation'; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const close = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialog.current?.showModal()
    close.current?.focus()
    const oldOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = oldOverflow; previous?.focus() }
  }, [])
  return <dialog ref={dialog} className="activity-dialog" aria-labelledby="agent-control-title"
    onCancel={event => { event.preventDefault(); onClose() }}>
    <button ref={close} type="button" className="activity-close" onClick={onClose} aria-label="Close Activity">Close ×</button>
    <AgentControl initialTab={initialTab} />
  </dialog>
}
