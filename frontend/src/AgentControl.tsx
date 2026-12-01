import { useEffect, useState } from 'react'
import { request } from './argusShared'
import './agent-control.css'
import { ThreadDiscovery } from './ThreadDiscovery'
import { ArgusMaintenance } from './ArgusMaintenance'

type Status = 'running' | 'queued' | 'completed' | 'failed' | 'needs_review' | 'paused'
type Counts = Partial<Record<Status, number>>
type QueueState = { paused: boolean; changed_at: string | null }
type Job = {
  id: string; kind: string; title: string; status: Status; stage: string | null; error: string | null
  occurred_at: string | null; href: string
}
type Schedule = { id: string; label: string; automatic: boolean; detail: string; next_at: string | null; href: string }
type Workflow = { kind: string; label: string; href: string; counts: Counts }
type Overview = QueueState & { as_of: string; counts: Counts; jobs: Job[]; workflows: Workflow[]; schedules: Schedule[] }

const endpoint = '/api/agent-control'
const readableTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const statusLabel: Record<Status, string> = {
  running: 'Running', queued: 'Queued', completed: 'Completed', failed: 'Failed', needs_review: 'Needs review', paused: 'Paused',
}

function timeLabel(value: string) {
  const timestamp = new Date(value)
  return Number.isNaN(timestamp.valueOf()) ? value : readableTime.format(timestamp)
}

function Activity({ jobs }: { jobs: Job[] }) {
  return <ul className="agent-activity">
    {jobs.map(job => <li key={`${job.kind}:${job.id}`}>
      <div className="agent-job-copy">
        <a href={job.href}>{job.title} <span aria-hidden="true">↗</span></a>
        {job.stage && <p>{job.stage}</p>}
        {job.error && <p className="agent-job-issue">{job.error}</p>}
      </div>
      <span className="agent-status" data-status={job.status}>{statusLabel[job.status] ?? job.status}</span>
      {job.occurred_at && <time dateTime={job.occurred_at}>{timeLabel(job.occurred_at)}</time>}
    </li>)}
  </ul>
}

export function AgentControl({ initialTab = 'overview' }: { initialTab?: 'overview' | 'automation' }) {
  const [tab, setTab] = useState(initialTab)
  useEffect(() => setTab(initialTab), [initialTab])
  const [data, setData] = useState<Overview | null>(null)
  const [updating, setUpdating] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    if (updating) return
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const snapshot = await request<Overview>(endpoint, { signal: controller.signal })
        if (!controller.signal.aborted) {
          setData(snapshot)
          setLoadError('')
        }
      } catch (reason) {
        if (!controller.signal.aborted) setLoadError(reason instanceof Error ? reason.message : 'Could not load activity.')
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(load, 3500)
      }
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [reload, updating])

  async function toggle(paused: boolean) {
    setUpdating(true)
    setActionError('')
    try {
      const state = await request<QueueState>(endpoint, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ paused }),
      })
      setData(previous => previous && { ...previous, ...state })
      window.dispatchEvent(new Event('capitol:activity-updated'))
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : 'Could not update the queue.')
    } finally {
      setUpdating(false)
    }
  }

  const active = data?.jobs.filter(job => ['running', 'queued'].includes(job.status)) ?? []
  const recent = data?.jobs.filter(job => !['running', 'queued'].includes(job.status)) ?? []
  const issues = recent.filter(job => ['failed', 'needs_review'].includes(job.status)).slice(0, 3)
  const history = recent.filter(job => !issues.includes(job))
  const activeCount = (data?.counts.running ?? 0) + (data?.counts.queued ?? 0)
  const activePreview = active.slice(0, 4)

  return <section className="agent-control" data-view={tab} aria-labelledby="agent-control-title">
    <header className="agent-heading">
      <div><h2 id="agent-control-title">Activity</h2><p>See what’s running, what’s waiting, and what needs attention.</p></div>
      {data && <p className="agent-asof"><span>Local workers</span><time dateTime={data.as_of}>{timeLabel(data.as_of)}</time></p>}
    </header>

    <nav className="activity-tabs" aria-label="Activity views">
      <button type="button" aria-pressed={tab === 'overview'} onClick={() => setTab('overview')}>Work &amp; history</button>
      <button type="button" aria-pressed={tab === 'automation'} onClick={() => setTab('automation')}>Automation &amp; checks</button>
    </nav>
    <section className="agent-queue" aria-labelledby="agent-queue-title">
      <div className="agent-queue-head">
        <div>
          <h2 id="agent-queue-title">Background queue</h2>
          <p className="agent-queue-state" data-paused={Boolean(data?.paused)} role="status"><span aria-hidden="true" />
            {data ? data.paused ? 'Paused' : 'Accepting work' : loadError ? 'Unavailable' : 'Checking status…'}</p>
          <p className="agent-queue-detail">{data?.paused
            ? 'Jobs already running can finish. Queued jobs wait until you resume.'
            : 'Pause to hold new background jobs. Current work can finish.'}</p>
        </div>
        <button type="button" className="agent-primary" disabled={!data || updating || Boolean(loadError)}
          onClick={() => void toggle(!data?.paused)}>
          {updating ? 'Updating…' : data?.paused ? 'Resume queue' : 'Pause queue'}
        </button>
      </div>
      {data && <dl className="agent-counts">
        <div><dt>Running</dt><dd>{data.counts.running ?? 0}</dd></div>
        <div><dt>Queued</dt><dd>{data.counts.queued ?? 0}</dd></div>
        <div><dt>Recorded failures</dt><dd>{data.counts.failed ?? 0}</dd></div>
      </dl>}
      {actionError && <p className="agent-error" role="alert">{actionError}</p>}
      {loadError && <div className="agent-error" role="alert">
        <p>{data ? 'Showing the last available status. Connection lost.' : loadError}</p>
        <button type="button" onClick={() => setReload(value => value + 1)}>Retry</button>
      </div>}
    </section>

    {tab === 'overview' && data && <div className="agent-sections">
      <section className="agent-activity-panel" aria-labelledby="agent-active-title">
        <div className="agent-panel-head"><h2 id="agent-active-title">Active work</h2><span>{activeCount} {activeCount===1?'job':'jobs'}</span></div>
        {activePreview.length ? <Activity jobs={activePreview} /> : <p className="agent-empty">No background jobs are running or queued.</p>}
        {active.length > activePreview.length && <details className="agent-fold"><summary>More active jobs <span>{active.length - activePreview.length}</span></summary>
          <Activity jobs={active.slice(activePreview.length)} />
        </details>}
        {activeCount > active.length && <p className="agent-empty">Showing {active.length} of {activeCount} active jobs. Open a workflow below for details.</p>}
        {issues.length > 0 && <><div className="agent-panel-head agent-issue-head"><h3>Recent issues</h3></div><Activity jobs={issues} /></>}
      </section>

      <aside className="agent-workflows" aria-label="Background activity options">
        <section aria-labelledby="agent-schedules-title">
          <div className="agent-panel-head"><h2 id="agent-schedules-title">Schedules</h2></div>
          <ul className="agent-schedules">{data.schedules.map(schedule => <li key={schedule.id}>
            <div><button type="button" className="activity-text-link" onClick={() => setTab('automation')}>{schedule.label} <span aria-hidden="true">↗</span></button><p>{schedule.detail}</p>
              {schedule.automatic && schedule.next_at && <p>Next scheduled <time dateTime={schedule.next_at}>{timeLabel(schedule.next_at)}</time></p>}
            </div>
            <span className="agent-status" data-status={schedule.automatic ? 'running' : 'paused'}>{schedule.automatic ? 'Automatic' : 'Manual'}</span>
          </li>)}</ul>
        </section>
        <details className="agent-fold"><summary>Workflow details</summary>
          <ul className="agent-schedules">{data.workflows.map(workflow => <li key={workflow.kind}>
            <div><a href={workflow.href}>{workflow.label} <span aria-hidden="true">↗</span></a>
              <p>{(workflow.counts.running ?? 0) + (workflow.counts.queued ?? 0)} active · {workflow.counts.completed ?? 0} completed</p></div>
          </li>)}</ul>
        </details>
      </aside>

      <details className="agent-fold agent-history"><summary>Run history <span>{history.length}</span></summary>
        {history.length ? <Activity jobs={history} /> : <p className="agent-empty">No additional jobs are recorded.</p>}
      </details>
    </div>}
    {tab === 'automation' && <div className="activity-automation">
      <p className="activity-explainer">These settings apply while the app is running. Pausing holds new work without changing your schedules.</p>
      <ThreadDiscovery settingsView controlsOnly />
      <ArgusMaintenance visible />
    </div>}
  </section>
}
