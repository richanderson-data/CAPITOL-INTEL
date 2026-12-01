import { useEffect, useState } from 'react'
import { request } from './argusShared'

type Check = { name: string; status: 'passed' | 'failed' | 'unavailable'; detail: string }
type Report = { id: number; completed_at: number; checks: Check[] }
type Maintenance = {
  automatic: boolean | number
  requested: number
  claimed_until: number | null
  next_check: number
  used_bytes: number
  limit_bytes: number
  reports: Report[]
}

const dateLabel = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short' })
const timeText = (epoch: number) => dateLabel.format(new Date(epoch * 1000))
function storageSize(bytes: number) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1).replace(/\.0$/, '')} GB` : `${(bytes / 1e6).toFixed(1).replace(/\.0$/, '')} MB`
}

export function ArgusMaintenance({ visible }: { visible: boolean }) {
  const [data, setData] = useState<Maintenance | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const pending = Boolean(data?.requested || data?.claimed_until)

  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const response = await request<Maintenance>('/api/argus/maintenance', { signal: controller.signal })
        if (!controller.signal.aborted) { setData(response); setError('') }
      } catch (reason) {
        if (!controller.signal.aborted) setError((reason as Error).message)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void load(), pending ? 1100 : 12000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, refresh, pending])

  async function change(path: string, method: string, body?: object) {
    setBusy(true)
    setError('')
    try {
      await request(path, { method, ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) })
      setRefresh(value => value + 1)
    } catch (reason) {
      setError((reason as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <section className="argus-job-report argus-maintenance" aria-labelledby="argus-maintenance-title" hidden={!visible}>
    <header className="argus-job-report-head">
      <h3 id="argus-maintenance-title">Evidence &amp; storage checks</h3>
      <button type="button" disabled={!data || busy || pending} onClick={() => void change('/api/argus/maintenance/check', 'POST', {})}>Run checks</button>
    </header>
    <div className="argus-maintenance-controls">
      <label><input type="checkbox" role="switch" checked={Boolean(data?.automatic)} disabled={!data || busy}
        onChange={event => void change('/api/argus/maintenance', 'PATCH', { automatic: event.target.checked })} /> Daily watch updates &amp; weekly checks</label>
      <p>While the local server is running, ARGUS checks active watches daily and audits evidence and tests weekly.</p>
      {data && <p className="argus-maintenance-meta"><strong>{storageSize(data.used_bytes)} / {storageSize(data.limit_bytes)}</strong> data used · Saved evidence is compressed.</p>}
      {data && Boolean(data.automatic) && data.next_check > 0 && <p>Next scheduled check {timeText(data.next_check)}.</p>}
      <a href="#argus-watch">Manage keyword watches ↗</a>
    </div>
    {error && <p className="argus-error" role="alert">{error}</p>}
    {pending && <p role="status">{data?.claimed_until ? 'ARGUS is running local checks…' : 'Checks queued…'}</p>}
    {data?.reports.map((report, index) => <details className="argus-check-report" key={report.id} open={index === 0 ? true : undefined}>
      <summary>{timeText(report.completed_at)} <span>{report.checks.some(check => check.status === 'failed') ? 'Needs review'
        : report.checks.some(check => check.status === 'unavailable') ? 'Completed with unavailable checks' : 'Checks passed'}</span></summary>
      <ul>{report.checks.map(check => <li key={check.name}><strong>{check.name}</strong>
        <span data-check-status={check.status}>{check.status}</span><p>{check.detail}</p></li>)}</ul>
    </details>)}
  </section>
}
