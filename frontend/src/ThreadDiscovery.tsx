import { shortAccount } from './threadReading'
import { useEffect, useState, type FormEvent } from 'react'
import { request } from './argusShared'
import { boardPeriod, matchesBoard, organizationKey, type BoardInfo, type BriefComparison } from './threadModel'

type CaseStatus = 'queued' | 'running' | 'completed' | 'blocked' | 'failed'
type Candidate = {
  id: string; title: string; status: CaseStatus; stage: string
  done: number; total: number; estimate_seconds: number | null
  board_id: string | null; error: string | null
}
type DiscoveryState = {
  settings: { start_year: number; end_year: number; automatic: 0 | 1; next_scan: number }
  scan: {
    status: 'queued' | 'running' | 'completed' | 'failed'; stage: string
    start_year: number; end_year: number; processed: number; error: string | null
    coverage: { years: Record<string, number>; unavailable_years: number[]; dated_documents: number } | null
  } | null
  cases: Candidate[]
  boards: BoardInfo[]
  active_research: { topic: string; stage: string } | null
  narrative_jobs?: { id: string; title: string; status: CaseStatus; stage: string; board_id: string | null; error: string | null }[]
}

type Settings = { start: string; end: string; automatic: boolean }
const statusNames = { queued: 'Queued', running: 'Testing', completed: 'Ready', blocked: 'Needs evidence', failed: 'Stopped' }
const jsonHeaders = { 'Content-Type': 'application/json' }
export const threadCaseLink = (id: string) => `#thread?case=${id}`
export const threadResearchLink = (topic = '', priorCase?: string) => {
  const params = new URLSearchParams({ topic: topic.slice(0, 420) })
  if (priorCase) params.set('prior', priorCase)
  return `#thread?${params}`
}

function remaining(seconds: number) {
  return seconds < 60 ? `about ${Math.max(5, Math.ceil(seconds / 5) * 5)} sec left`
    : `about ${Math.ceil(seconds / 60)} min left`
}

export function ThreadDiscovery({ settingsView, controlsOnly = false }: { settingsView: boolean; controlsOnly?: boolean }) {
  const [state, setState] = useState<DiscoveryState | null>(null)
  const [draft, setDraft] = useState<Settings | null>(null)
  const [busy, setBusy] = useState<'settings' | 'scan' | 'build' | ''>('')
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const [notice, setNotice] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [query, setQuery] = useState('')
  const [year, setYear] = useState('')
  const [organization, setOrganization] = useState('')
  const [order, setOrder] = useState('priority')
  const [limit, setLimit] = useState(6)
  const [kind, setKind] = useState('')
  useEffect(()=>setLimit(6),[query,year,organization,order,kind])

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const data = await request<DiscoveryState>('/api/thread/discovery', { signal: controller.signal })
        setState(data)
        setLoadError('')
        const active = data.active_research || data.scan?.status === 'queued' || data.scan?.status === 'running' ||
          data.cases.some(item => item.status === 'queued' || item.status === 'running')
        timer = setTimeout(poll, active ? 1250 : 10000)
      } catch (failure) {
        if (!controller.signal.aborted) {
          setLoadError((failure as Error).message)
          timer = setTimeout(poll, 4000)
        }
      }
    }
    void poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [refresh])

  const saved = state?.settings
  const values = draft ?? (saved ? { start: String(saved.start_year), end: String(saved.end_year), automatic: Boolean(saved.automatic) } : null)
  const scan = state?.scan
  const scanning = scan?.status === 'queued' || scan?.status === 'running'
  const cooking = state?.cases.find(item => item.status === 'running')
  const queuedCount = state?.cases.filter(item => item.status === 'queued').length ?? 0
  const narrativeJobs = state?.narrative_jobs ?? []
  const activeNarrative = narrativeJobs.find(job => job.status === 'running') ?? narrativeJobs.find(job => job.status === 'queued')
  const valid = Boolean(values && Number(values.start) >= 2000 && Number(values.end) < new Date().getFullYear() &&
    Number(values.start) < Number(values.end) && Number(values.end) - Number(values.start) < 10)
  const dirty = Boolean(saved && values && (Number(values.start) !== saved.start_year ||
    Number(values.end) !== saved.end_year || values.automatic !== Boolean(saved.automatic)))

  async function apply(options: Settings, scanNow = false) {
    if (busy) return
    setBusy(scanNow ? 'scan' : 'settings')
    setError('')
    setNotice('')
    const body = JSON.stringify({ start: Number(options.start), end: Number(options.end), automatic: options.automatic })
    try {
      if (scanNow) {
        await request('/api/thread/discovery/scan', { method: 'POST', headers: jsonHeaders, body })
        setNotice('Checking for cases…')
      } else {
        await request('/api/thread/discovery', { method: 'PATCH', headers: jsonHeaders, body })
        setState(current => current && { ...current, settings: {
          ...current.settings, start_year: Number(options.start), end_year: Number(options.end), automatic: options.automatic ? 1 : 0,
        } })
        setDraft(null)
        setNotice('Settings saved.')
      }
      setRefresh(value => value + 1)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  async function buildCase() {
    setBusy('build')
    setError('')
    try {
      const result = await request<{ board_id: string }>('/api/thread/discovery/narrative', { method: 'POST' })
      window.location.hash = threadCaseLink(result.board_id)
    } catch (failure) {
      setError((failure as Error).message)
    } finally { setBusy('') }
  }

  if (settingsView) {
    const evidenceCount = scan?.coverage && Object.values(scan.coverage.years).reduce((total, count) => total + count, 0)
    return <section className="thread-settings-panel" aria-labelledby="discovery-settings">
      <h2 id="discovery-settings">Automatic discovery</h2>
      {values && <form className="thread-settings-form" onSubmit={(event: FormEvent) => {
        event.preventDefault()
        if (valid && dirty) void apply(values)
      }}>
        <label className="thread-settings-switch">
          <input type="checkbox" checked={values.automatic}
            onChange={event => setDraft({ ...values, automatic: event.target.checked })} />
          <span><strong>Check for cases daily</strong><small>Runs while the local server is running, even with the tab closed.</small></span>
        </label>
        <fieldset className="thread-settings-years">
          <legend>Years to investigate</legend>
          <label>From year<input required type="number" min={2000} max={new Date().getFullYear() - 2} value={values.start}
            onChange={event => setDraft({ ...values, start: event.target.value })} /></label>
          <label>Through year<input required type="number" min={2001} max={new Date().getFullYear() - 1} value={values.end}
            onChange={event => setDraft({ ...values, end: event.target.value })} /></label>
          {!valid && <small>Choose two to ten completed calendar years.</small>}
        </fieldset>
        <div className="thread-settings-save">
          <button type="submit" className="thread-primary" disabled={!valid || !dirty || Boolean(busy)}>Save settings</button>
          {notice && <span role="status">{notice}</span>}
        </div>
      </form>}
      {(error || loadError) && <p role="alert" className="thread-error">{error || loadError}</p>}
      {state && !controlsOnly && <details className="thread-fold">
        <summary>Queue and data coverage</summary>
        <div className="thread-settings-activity">
          {saved?.automatic && Boolean(saved.next_scan) &&
            <p>Next daily check: {new Date(saved.next_scan * 1000).toLocaleString()}.</p>}
          {scan && <>
            <p><strong>{scan.start_year}–{scan.end_year}</strong> · {scan.stage === 'Proposals queued' ? 'Evidence scan complete' : scan.stage}</p>
            {scanning && <progress aria-label="Annual evidence scan" value={scan.processed} max={scan.end_year - scan.start_year + 1} />}
            {scan.error && <p>{scan.error}</p>}
            {scan.coverage && <>
              <p>{evidenceCount?.toLocaleString()} filing-index entries · {scan.coverage.dated_documents} dated saved sources</p>
              {scan.coverage.unavailable_years.length > 0 && <p>Indexes unavailable for {scan.coverage.unavailable_years.join(', ')}.</p>}
            </>}
          </>}
          {state.cases.length > 0 ? <ul className="thread-queue-list">{state.cases.map(item => <li key={item.id}>
            <div><strong>{item.board_id ? <a href={threadCaseLink(item.board_id)}>{item.title}</a> : item.title}</strong>
              <small>{item.error || item.stage}</small></div>
            <div><span>{statusNames[item.status]}</span>
              {item.total > 0 && <small>{item.done} of {item.total} years checked</small>}
              {item.estimate_seconds !== null && <small>{remaining(item.estimate_seconds)}</small>}</div>
          </li>)}</ul> : <p>No discovery cases in the queue.</p>}
          {narrativeJobs.length > 0 && <details className="thread-fold">
            <summary>Narrative research <span>{narrativeJobs.length}</span></summary>
            <ul className="thread-queue-list">{narrativeJobs.map(job => <li key={job.id}>
              <div><strong>{job.board_id ? <a href={threadCaseLink(job.board_id)}>{job.title}</a> : job.title}</strong>
                <small>{job.error || job.stage}</small></div>
              <span>{statusNames[job.status]}</span>
            </li>)}</ul>
          </details>}
        </div>
      </details>}
    </section>
  }

  const cases = state?.boards ?? []
  const years = [...new Set(cases.flatMap(item => {
    const period = boardPeriod(item)
    return period ? Array.from({ length: period[1] - period[0] + 1 }, (_, i) => period[0] + i) : []
  }))].sort((a, b) => b - a)
  const organizations = [...new Map(cases.flatMap(item => (item.organizations ?? []).map(name => [organizationKey(name), name] as const))).values()]
    .sort((a, b) => a.localeCompare(b))
  const filtering = Boolean(query.trim() || year || organization || kind)
  const matching = cases.filter(item => matchesBoard(item, query, year, organization) && (!kind || (item.brief?.kind === 'backtest' ? 'test' : item.brief ? 'case' : 'board') === kind))
  const finished = matching.slice().sort((a, b) => order === 'recent'
    ? b.updated_at.localeCompare(a.updated_at)
    : Number(Boolean(b.brief?.narrative)) - Number(Boolean(a.brief?.narrative)) ||
      Number(b.score != null) - Number(a.score != null) || (b.score ?? 0) - (a.score ?? 0))
  const fresh = finished.slice(0, limit)
  const needsAttention = state?.cases.filter(item => item.status === 'blocked' || item.status === 'failed').length ?? 0
  const status = scanning ? 'Checking the archive for patterns'
    : activeNarrative ? `Building case · ${activeNarrative.title}`
    : cooking ? `Testing · ${cooking.title}`
    : state?.active_research ? `Researching · ${state.active_research.topic}`
    : queuedCount ? `${queuedCount} ${queuedCount === 1 ? 'case' : 'cases'} queued for testing`
    : scan?.error ? 'The last check stopped'
    : scan?.stage === 'No new evidence in this window' ? 'No new evidence since the last check'
    : notice && !scan ? notice : saved?.automatic ? 'Daily discovery on' : 'Manual discovery'

  return <section className="thread-inbox" aria-labelledby="thread-inbox-title">
    <div className="thread-inbox-header">
      <h2 id="thread-inbox-title">Cases</h2>
      <div className="thread-actions">
        <button type="button" className="thread-primary" disabled={!saved || Boolean(busy) || scanning} onClick={() => {
          if (saved) void apply({ start: String(saved.start_year), end: String(saved.end_year), automatic: Boolean(saved.automatic) }, true)
        }}>{scanning || busy === 'scan' ? 'Checking…' : 'Find leads'}</button>
        <button type="button" disabled={Boolean(busy)} onClick={() => void buildCase()}>
          {busy === 'build' ? 'Building…' : 'Build a trading case'}
        </button>
      </div>
    </div>
    <div className="thread-inbox-status" role="status" data-active={Boolean(scanning || cooking || queuedCount || state?.active_research)}>
      <span>{saved ? status : 'Connecting to discovery…'}</span>
      {activeNarrative && !scanning && <small>{activeNarrative.stage}</small>}
      {!activeNarrative && cooking && <small>{cooking.done} of {cooking.total} years checked
        {cooking.estimate_seconds !== null && ` · ${remaining(cooking.estimate_seconds)}`}</small>}
      {!scanning && !cooking && !queuedCount && !state?.active_research && saved && <small>{saved.start_year}–{saved.end_year}</small>}
    </div>
    {(error || loadError) && <p role="alert" className="thread-error">{error || loadError}</p>}
    {!error && !loadError && (scan?.error || needsAttention > 0) &&
      <p className="thread-inbox-note"><a href="#activity">
        {scan?.error ? 'See what stopped in Activity' : `${needsAttention} ${needsAttention === 1 ? 'case needs' : 'cases need'} attention`}
      </a></p>}
    {cases.length > 0 && <div className="thread-case-filters">
      <label>Person or topic<input type="search" value={query} placeholder="Search cases" onChange={event => setQuery(event.target.value)} /></label>
      <label>Organization<select value={organization} onChange={event => setOrganization(event.target.value)}>
        <option value="">All organizations</option>
        {organizations.map(name => <option value={name} key={name}>{name}</option>)}
      </select></label>
      <label>Period<select value={year} onChange={event => setYear(event.target.value)}>
        <option value="">Any year</option>
        {years.map(item => <option key={item}>{item}</option>)}
      </select></label>
      <label>Type<select value={kind} onChange={event=>setKind(event.target.value)}><option value="">All saved cases</option><option value="case">Investigations</option><option value="test">Historical tests</option><option value="board">Evidence boards</option></select></label>
      <label>Sort by<select value={order} onChange={event => setOrder(event.target.value)}>
        <option value="priority">Discovery priority</option><option value="recent">Newest case</option>
      </select></label>
      {filtering && <button type="button" onClick={() => { setQuery(''); setYear(''); setOrganization(''); setKind('') }}>Clear filters</button>}
    </div>}
    {filtering && <p className="thread-inbox-note" role="status">{matching.length} matching {matching.length === 1 ? 'case' : 'cases'}</p>}
    {fresh.length ? <ul className="thread-narratives">
      {fresh.map(item => <NarrativeCard item={item} key={item.id} />)}
    </ul> : !error && !filtering && <p className="thread-inbox-note">{state ? 'Find leads to scan this period and test the patterns that emerge.' : 'Loading investigations…'}</p>}
    {filtering && matching.length===0 && <p>No saved cases match these filters. Try a broader topic or clear the filters.</p>}
    {state && <p className="thread-inbox-note" role="status">Showing {fresh.length} of {matching.length} saved cases</p>}
    {finished.length>limit && <button type="button" onClick={()=>setLimit(value=>value+6)}>Show more cases</button>}
    <a className="thread-question-link" href={threadResearchLink()}>Research a specific question →</a>
  </section>
}

function NarrativeCard({ item }: { item: BoardInfo }) {
  const brief = item.brief
  if (!brief) return <li className="thread-narrative-card"><a className="thread-narrative" href={threadCaseLink(item.id)}><span className="thread-narrative-type">Evidence board</span><h3>{item.title}</h3><p>Saved evidence and documented connections.</p><span className="thread-narrative-open">Open board →</span></a></li>
  const period = boardPeriod(item)
  return <li className="thread-narrative-card">
    <a className="thread-narrative" href={threadCaseLink(item.id)}>
      <span className="thread-narrative-type">{brief.kind === 'backtest' ? 'Historical test' : 'Investigation'}
        {period && ` · ${[...new Set(period)].join('–')}`}</span>
      <h3>{brief.narrative?.claims.length === 0 ? 'The available evidence leaves this case open' :
        brief.narrative?.title ?? brief.comparison?.headline ?? item.title}</h3>
      {brief.narrative?.claims.length === 0 && <p className="thread-narrative-next">{item.title}</p>}
      {brief.comparison ? <ThreadComparison comparison={brief.comparison} /> : <p>{shortAccount(brief.takeaway)}</p>}
      {brief.evidence_preview && <div className="thread-narrative-source">
        <p className="thread-narrative-lead">Source · {brief.evidence_preview.title}</p>
        {brief.evidence_preview.snippet && <p>{brief.evidence_preview.snippet}</p>}
      </div>}
      {brief.next_check && <p className="thread-narrative-next">Next check · {brief.next_check.question}</p>}
      {brief.narrative?.claims.length ? <p className="thread-narrative-next">
        {brief.narrative.claims.length} cited {brief.narrative.claims.length === 1 ? 'finding' : 'findings'}
      </p> : null}
      <span className="thread-narrative-open">Read case <span aria-hidden="true">→</span></span>
    </a>
    <ThreadRankingDetails item={item} />
  </li>
}

export function ThreadRankingDetails({ item }: { item: Pick<BoardInfo, 'reason' | 'score_parts'> }) {
  if (!item.reason && !item.score_parts?.length) return null
  return <details className="thread-rank-details">
      <summary>Why this case surfaced</summary>
      {item.reason && <p>{item.reason}</p>}
      {Boolean(item.score_parts?.length) && <dl>
        {item.score_parts?.map(part => <div key={part.label}>
          <dt>{part.label}{part.detail && <small>{part.detail}</small>}</dt>
          <dd>{part.maximum > 0 ? `${part.points} / ${part.maximum}` : `${part.points} points`}</dd>
        </div>)}
      </dl>}
    </details>
}

export function ThreadComparison({ comparison, detail = false }: { comparison: BriefComparison; detail?: boolean }) {
  return <div className="thread-comparison">
    <p>{comparison.measure}</p>
    <dl aria-label={comparison.measure}>
      {[comparison.selected, comparison.reference].map(group => <div key={group.label}>
        <dt>{group.label}</dt>
        <dd>{group.rate === null ? '—' : `${group.rate}%`}</dd>
        {detail && <dd className="thread-comparison-count">{group.checks
          ? `${group.matches.toLocaleString()} of ${group.checks.toLocaleString()} checks` : 'No eligible checks'}</dd>}
      </div>)}
    </dl>
    {detail && <p className="thread-comparison-interpretation">{comparison.interpretation}</p>}
  </div>
}

