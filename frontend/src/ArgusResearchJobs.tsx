import { useEffect, useState } from 'react'
import { EvidenceCard, request, type Evidence } from './argusShared'

type JobStatus = 'queued' | 'running' | 'completed' | 'failed'
type Job = {
  id: string
  archive_month: string
  status: JobStatus
  current_archive: boolean
  queued_at: string
  started_at: string | null
  finished_at: string | null
  error: string | null
}
type MemberReview = { name: string; district: string; purchases: number; sales: number; records: Evidence[] }
type Brief = {
  indexed_filings: number
  filings_with_searchable_rows: number
  searched_rows: number
  matching_rows: number
  matching_filings: number
  members: MemberReview[]
}
type JobDetail = Job & { brief: Brief | null }

const statusLabels: Record<JobStatus, string> = {
  queued: 'Queued', running: 'Reviewing archive', completed: 'Report saved', failed: 'Review failed',
}
const jobDates = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short' })
const archiveDates = new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })

function isActive(job: Job) {
  return job.status === 'queued' || job.status === 'running'
}

function archiveLabel(month: string) {
  return /^\d{4}-\d{2}$/.test(month) ? archiveDates.format(new Date(`${month}-01T00:00:00Z`)) : month
}

function CryptoBrief({ brief, onOpen }: { brief: Brief; onOpen?: (filingId: string, row: number) => void }) {
  return <>
    <dl className="argus-brief-stats">
      <div><dt>Crypto rows</dt><dd>{brief.matching_rows}</dd></div>
      <div><dt>Reporting members</dt><dd>{brief.members.length}</dd></div>
      <div><dt>Matching filings</dt><dd>{brief.matching_filings}</dd></div>
    </dl>
    <p className="argus-brief-coverage">Reviewed {brief.searched_rows} rows from {brief.filings_with_searchable_rows} of {brief.indexed_filings} indexed filings. This brief counts rows filed with the House crypto code (CT).</p>
    {!brief.members.length && <p>No rows in this archive were filed with the House crypto code.</p>}
    {brief.members.map(member => <section className="argus-brief-member" key={`${member.name}:${member.district}`}>
      <div className="argus-brief-member-head">
        <h4>{member.name} <span>{member.district}</span></h4>
        <span>{member.purchases} {member.purchases === 1 ? 'purchase' : 'purchases'} · {member.sales} {member.sales === 1 ? 'sale' : 'sales'}</span>
      </div>
      <ul className="argus-records" aria-label={`Cited filing rows for ${member.name}`}>
        {member.records.map(row => <EvidenceCard row={row} onOpen={onOpen} key={`${row.filing_id}:${row.row_number}`} />)}
      </ul>
    </section>)}
  </>
}

export function ArgusResearchJobs({ visible, onOpen, initialJobId = '' }: {
  initialJobId?: string
  visible: boolean
  onOpen: (filingId: string, row: number) => void
}) {
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [selectedId, setSelectedId] = useState(initialJobId)
  const [detail, setDetail] = useState<JobDetail | null>(null)
  const [listError, setListError] = useState('')
  const [detailError, setDetailError] = useState('')
  const [startError, setStartError] = useState('')
  const [starting, setStarting] = useState(false)
  const [refresh, setRefresh] = useState(0)

  const current = jobs?.find(job => job.current_archive)
  const selected = selectedId ? jobs?.find(job => job.id === selectedId) ?? (detail?.id === selectedId ? detail : undefined) : current ?? jobs?.[0]
  const completedId = selected?.status === 'completed' ? selected.id : null
  const brief = detail?.id === completedId ? detail.brief : null
  const polling = jobs?.some(isActive) === true

  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const list = await request<Job[]>('/api/argus/jobs', { signal: controller.signal })
        if (!controller.signal.aborted) {
          setJobs(list)
          setListError('')
        }
      } catch (error) {
        if (!controller.signal.aborted) setListError((error as Error).message)
      }
      if (polling && !controller.signal.aborted) timer = window.setTimeout(() => void load(), 700)
    }
    void load()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [visible, polling, refresh])

  useEffect(() => {
    if (!visible || !(selectedId || completedId)) return
    const controller = new AbortController()
    setDetailError('')
    request<JobDetail>(`/api/argus/jobs/${selectedId || completedId}`, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setDetail(result)
    }).catch(error => {
      if (!controller.signal.aborted) setDetailError((error as Error).message)
    })
    return () => controller.abort()
  }, [visible, selectedId, completedId, refresh, polling])

  async function startReview() {
    setStarting(true)
    setStartError('')
    try {
      const result = await request<JobDetail>('/api/argus/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ workflow: 'crypto_review' }),
      })
      setJobs(previous => [result, ...(previous ?? []).filter(job => job.id !== result.id)])
      setSelectedId(result.id)
      window.location.hash = `#argus-review?job=${result.id}`
      setDetail(result)
      setRefresh(value => value + 1)
    } catch (error) {
      setStartError((error as Error).message)
    } finally {
      setStarting(false)
    }
  }

  return <div className="argus-jobs" hidden={!visible}>
    <section className="argus-job-launch" aria-labelledby="argus-job-title">
      <div>
        <h2 id="argus-job-title">Crypto disclosure report</h2>
        <p>Group reported crypto transactions by House member and save the exact filing rows.</p>
      </div>
      {current?.status === 'completed' ? (
        selected?.id !== current.id && <button type="button" onClick={() => {setSelectedId(current.id); window.location.hash = `#argus-review?job=${current.id}`}}>Open current report ↗</button>
      ) : (
        <button type="button" onClick={() => void startReview()} disabled={!jobs || starting || Boolean(current && isActive(current))}>
          {starting ? 'Starting…' : current && isActive(current) ? statusLabels[current.status] : current?.status === 'failed' ? 'Retry review' : 'Run crypto review'}
        </button>
      )}
    </section>
    {startError && <p className="argus-error" role="alert">{startError}</p>}
    {listError && <p className="argus-error" role="alert">{listError} <button type="button" onClick={() => setRefresh(value => value + 1)}>Refresh</button></p>}
    {!jobs && !listError && <p role="status">Loading research jobs…</p>}

    {jobs?.length===0 && !selectedId && <p>No saved crypto report yet. Run a review to create one.</p>}
    {selectedId && !selected && <p role={detailError?"alert":"status"}>{detailError ? `Saved report unavailable. ${detailError}` : "Opening saved report…"}</p>}
    {selected && <div className="argus-saved-report">
      <details className="argus-job-history"><summary>Other saved report versions</summary>
        <ul>{jobs?.map(job=><li key={job.id}><a href={`#argus-review?job=${job.id}`} aria-current={job.id===selected.id?'page':undefined}>{archiveLabel(job.archive_month)} · {statusLabels[job.status]} · {jobDates.format(new Date(job.queued_at))}{job.current_archive?'':' · Earlier archive'}</a></li>)}</ul>
      </details>

      <article className="argus-job-report" aria-labelledby="argus-job-report-title">
        <header className="argus-job-report-head">
          <h3 id="argus-job-report-title">{archiveLabel(selected.archive_month)} {selected.status === 'completed' ? 'report' : 'review'}</h3>
          <span role="status" className="argus-job-status" data-status={selected.status}>{statusLabels[selected.status]}</span>
        </header>
        {isActive(selected) && <ol className="argus-job-progress" aria-label="Review progress">
          <li data-reached="true">Queued</li>
          <li data-reached={Boolean(selected.started_at)}>Review started</li>
          <li data-reached={selected.status === 'completed'}>Report saved</li>
        </ol>}
        {selected.error && <p role="alert" className="argus-error">{selected.error}</p>}
        {completedId && !brief && (detailError
          ? <p role="alert" className="argus-error">{detailError} <button type="button" onClick={() => setRefresh(value => value + 1)}>Retry</button></p>
          : <p role="status">Opening saved report…</p>)}
        {brief && <>
          {!selected.current_archive && <p className="argus-brief-coverage">Saved from an earlier version of the archive. Open the House PDFs to verify these citations.</p>}
          <CryptoBrief brief={brief} onOpen={selected.current_archive ? onOpen : undefined} />
        </>}
      </article>
    </div>}
  </div>
}
