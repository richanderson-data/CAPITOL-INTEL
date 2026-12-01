import { savedAnswerLink } from './savedResearch'
import { shortAccount, storyEvidence, storyChronology, reviewFindings } from './threadReading'
import { MemberLink, OrganizationLink, SourceLink } from './InspectorContext'
import { researchSourceDocument as sourceDocument } from './inspectorModel'
import { useEffect, useMemo, useRef, useState } from 'react'
import { request } from './argusShared'
import type { VaultIndex } from './FilingsCoverage'
import { ThreadTimeline, ThreadWall } from './ThreadWall'
import { ThreadComparison, ThreadDiscovery, ThreadRankingDetails, threadCaseLink, threadResearchLink } from './ThreadDiscovery'
import { ThreadResearch, type Transfer } from './ThreadResearch'
import { canOpenTrade, confidences, connectionKindLabel, pinDate, pinKinds, relationships, traceEvidence,
  type Board, type BoardInfo, type CaseVersion, type ExecutiveBrief, type NarrativeClaim } from './threadModel'
import './thread.css'

type CaseSource = { id: number; pin_id: string; kind: string; title: string; publisher: string; excerpt: string; url: string; published: string | null; prior_case?: string; content_status?: string; document_url?: string; reporting_member?: string; district?: string; event_date?: string | null; date_basis?: string; filing?: {filing_id:string;row:number;sha256:string|null} }
type CheckQuote = { source_id: number; quote?: string; value?: string }
type EvidenceCheck = {
  finding: string; status: 'supported' | 'conflicting' | 'unresolved' | 'superseded'; sources: number[]
  title?: string; method: string; caveats?: string[] | string; evidence?: CheckQuote[]; pin_id?: string
}
type ReviewIssue = string | {
  text?: string; finding?: string; sources?: number[]; method?: string; evidence?: CheckQuote[]
  current_sources?: number[]; superseded_sources?: number[]; pin_id?: string
}
type CaseVerification = {
  evidence_checks: EvidenceCheck[]; contradictions?: ReviewIssue[]; corrections?: ReviewIssue[]; issues?: ReviewIssue[]
}
type ReplayCounts = { signal_n: number; signal_hits: number; comparison_n: number; comparison_hits: number }
type Backtest = {
  rule: string; comparison: string; outcome: string; caveat: string; totals: ReplayCounts
  folds: (ReplayCounts & { prior_year: number; test_year: number; threshold: number; examples?: (string | { label: string; members: string[] })[] })[]
}
type CaseReport = {
  narrative?: ExecutiveBrief['narrative']
  summary: string; coverage: string; method: string; completed_at: string; unavailable: string[]
  passes: { query: string; returned: number; retrieved_at: string }[]
  sources: CaseSource[]
  companies: { name: string; quote: string; source_id: number; source_title: string }[]
  hypotheses: { question: string; test: string }[]
  backtest?: Backtest
  brief?: ExecutiveBrief
  event_context?:{event_id:string;as_of:string;revision:string}
  prior_case?: string | null
  alternatives?: { question: string; test: string; sources?: number[] }[]
  changes?: { added_sources: number; removed_sources: number; changed_sources?: number; changed_summary: boolean }
  verification?: CaseVerification
  context_coverage?: { family: string; status: string; retrieved: number; query?: string; unavailable?: string[]; start?: string; end?: string; documents_read?: number; incomplete?: boolean; note?: string }[]
  candidate?: Pick<BoardInfo, 'reason' | 'score_parts'> | null
}
type VersionHistory = { versions: CaseVersion[]; latest_id: string | null; can_refresh?: boolean }

export function ThreadDesk({ index, transfer, caseId, settings, onOpen }: {
  index: VaultIndex | null; transfer: Transfer; caseId: string; settings: boolean
  onOpen: (filingId: string, row: number) => void
}) {
  const fromSource = Boolean(transfer.eventId || transfer.filing || transfer.note || transfer.group || transfer.topic !== undefined)
  useEffect(() => { window.scrollTo({ top: 0 }) }, [])
  if (caseId) return <ThreadCase id={caseId} index={index} onOpen={onOpen} />

  return <section className="thread thread-landing" aria-labelledby="thread-title">
    {settings || fromSource ? <a className="thread-back" href="#thread">← Investigations</a> : null}
    <header className="thread-heading">
      <h1 id="thread-title">THREAD <em>{settings ? 'Settings' : fromSource ? 'Research' : 'Investigations'}</em></h1>
      {!settings && !fromSource && <a className="thread-settings-link" href="#activity?tab=automation">Automation</a>}
    </header>
    {fromSource ? <section className="thread-settings-panel" aria-label="Research from evidence"><ThreadResearch transfer={transfer} /></section> :
      <>
        <ThreadDiscovery settingsView={settings} />
        {settings && <details className="thread-settings-panel thread-manual-research">
          <summary>Research a specific question</summary>
          <ThreadResearch transfer={transfer} />
        </details>}
      </>}
  </section>
}

function ThreadCase({ id, index, onOpen }: {
  id: string; index: VaultIndex | null; onOpen: (filingId: string, row: number) => void
}) {
  const [board, setBoard] = useState<Board | null>(null)
  const [report, setReport] = useState<CaseReport | null | undefined>()
  const [error, setError] = useState('')
  const [reportError, setReportError] = useState('')
  const [progress, setProgress] = useState<{status:string;stage:string;topic:string}|null>(null)
  const [retry, setRetry] = useState(0)
  const [origins, setOrigins] = useState<{id:string;question:string}[]>([])
  const [mode, setMode] = useState<'brief' | 'wall' | 'timeline'>('brief')
  const [active, setActive] = useState('')
  const [traceThrough, setTraceThrough] = useState('')
  const [selectedLink, setSelectedLink] = useState('')
  const title = useRef<HTMLHeadingElement>(null)
  const inspector = useRef<HTMLElement>(null)
  const focusInspector = useRef(false)
  const view = mode === 'brief' && report === null ? 'wall' : mode

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    let timer: ReturnType<typeof setTimeout> | undefined
    setError(''); setReportError(''); setProgress(null); setBoard(null); setReport(undefined)
    async function openBoard(key:string) {
      const value=await request<Board>(`/api/thread/${key}`,options)
      if(!controller.signal.aborted)setBoard(value)
    }
    async function load() {
      try {
        const response=await fetch(`/api/thread/research/${id}`,options)
        if(controller.signal.aborted)return
        if(response.status===404){setReport(null);await openBoard(id);return}
        if(!response.ok){
          setReportError('The case brief could not be loaded. The saved evidence wall is shown if available.')
          setReport(null);await openBoard(id);return
        }
        const run:{status:string;stage:string;topic:string;error?:string;board_id:string|null;report:CaseReport|null;answer_origins?:{id:string;question:string}[]}=await response.json()
        if(controller.signal.aborted)return
        setOrigins(run.answer_origins ?? [])
        if(run.status==='queued' || run.status==='running'){
          setProgress(run);timer=setTimeout(load,1500);return
        }
        setProgress(null)
        if(run.status==='failed'){setReport(null);setError(`Research stopped. ${run.error ?? 'This run did not produce a case.'}`);return}
        setReport(run.report)
        await openBoard(run.board_id ?? id)
      }catch(failure){if(!controller.signal.aborted){setProgress(null);setError((failure as Error).message)}}
    }
    void load()
    return ()=>{controller.abort();clearTimeout(timer)}
  }, [id,retry])

  useEffect(() => {
    if (!board || report === undefined) return
    title.current?.focus({ preventScroll: true })
  }, [board, report])

  useEffect(() => {
    if (view !== 'wall' || !focusInspector.current) return
    focusInspector.current = false
    inspector.current?.focus({ preventScroll: true })
    if (window.matchMedia('(max-width: 990px)').matches) inspector.current?.scrollIntoView({ block: 'nearest' })
  }, [view, active, selectedLink])

  function inspectPin(pinId: string) {
    setActive(pinId)
    setTraceThrough('')
    setSelectedLink('')
    if (window.matchMedia('(max-width: 990px)').matches) requestAnimationFrame(() => inspector.current?.scrollIntoView({ block: 'nearest' }))
  }

  function inspectConnection(connectionId: string) {
    setSelectedLink(connectionId)
    if (window.matchMedia('(max-width: 990px)').matches) requestAnimationFrame(() => inspector.current?.scrollIntoView({ block: 'nearest' }))
  }

  function locateCitation(pinId: string, claimPin?: string) {
    focusInspector.current = true
    setMode('wall')
    setActive(pinId)
    setTraceThrough(claimPin ?? '')
    setSelectedLink('')
  }

  const readingBoard = useMemo(() => board ? {...board,pins:board.pins.map(item=>{
    const source = report?.sources.find(source=>source.pin_id===item.id)
    return source?.kind==='Filed public record' && !source.date_basis && /publication date/i.test(item.source)
      ? {...item,source:item.source.replace(/publication date/i,'Source record date')} : item
  })} : null,[board,report])
  const pin = readingBoard?.pins.find(item => item.id === active)
  const link = board?.connections.find(item => item.id === selectedLink)
  const label = (pinId: string) => board?.pins.find(item => item.id === pinId)?.title ?? 'Source'
  const related = board?.connections.filter(item => pin ? item.source === pin.id || item.target === pin.id : !link) ?? []
  const trail = useMemo(() => board && !link ? traceEvidence(board, active, traceThrough) : [], [board, active, link, traceThrough])
  const sources = useMemo(() => new Map(report?.sources.map(source => [source.id, source]) ?? []), [report])
  const headline = report?.narrative?.claims.length === 0 ? 'The available evidence leaves this case open' :
    report?.narrative?.title ?? report?.brief?.comparison?.headline

  return <section className="thread thread-case" aria-labelledby="thread-case-title">
    <a className="thread-back" href="#thread">← Investigations</a>
    <header className="thread-case-heading">
      <h1 id="thread-case-title" ref={title} tabIndex={-1}>{headline ?? board?.title ?? progress?.topic ?? 'Investigation'}</h1>
    </header>
    {error && <div role="alert" className="thread-error"><p>{error}</p><button type="button" onClick={()=>setRetry(value=>value+1)}>Reload case</button></div>}
    {reportError && <p role="alert" className="thread-error">{reportError}</p>}
    {progress && <section className="thread-settings-panel" role="status"><h2>{progress.status==='queued'?'Case queued':'Building the case'}</h2><p>{progress.stage}</p><p>This page opens the case when research completes. Work continues if you leave.</p><a href="#activity">View background activity →</a></section>}
    {!error && !progress && (!board || report === undefined) && <p role="status">Loading case…</p>}
    {board && report !== undefined && <>
      {report?.event_context && <p>Disclosure cutoff {report.event_context.as_of} · <a href={`#transactions?records=events&event=${encodeURIComponent(report.event_context.event_id)}&asof=${report.event_context.as_of}`}>Open the reconciled event and its versions →</a></p>}
      {origins.map(origin=><p key={origin.id}>Developed from <a href={savedAnswerLink(origin.id)}>{origin.question} ↗</a></p>)}
      <div className="thread-case-tools">
        <nav className="thread-toolbar" aria-label="Investigation views">
          {report && <button type="button" aria-pressed={view === 'brief'} onClick={() => setMode('brief')}>Story</button>}
          <button type="button" aria-pressed={view === 'wall'} onClick={() => setMode('wall')}>Evidence wall</button>
          <button type="button" aria-pressed={view === 'timeline'} onClick={() => setMode('timeline')}>Full timeline</button>
        </nav>
        {report && <ThreadCaseVersions id={id} />}
      </div>
      {report && <details className="thread-case-profiles"><summary>People &amp; organizations</summary><div className="thread-entities" aria-label="Case profiles">
        {[...new Map(report.sources.filter(source=>source.reporting_member).map(source=>[`${source.reporting_member}:${source.district}`,source])).values()].map(source=><MemberLink key={`${source.reporting_member}:${source.district}`} member={{name:source.reporting_member!,district:source.district,source:source.url}} />)}
        {report.companies.map(company=><OrganizationLink key={company.name} organization={{name:company.name,sources:report.sources.filter(source=>source.id===company.source_id || source.title.includes(company.name)).map(sourceDocument)}} />)}
      </div></details>}
      {view === 'brief' && report ? <CaseBrief report={report} board={board} onLocate={locateCitation} /> :
        <div className="thread-workspace">
          {view === 'timeline' ? <ThreadTimeline pins={readingBoard?.pins ?? board.pins} selected={active} onSelect={inspectPin} /> :
            <ThreadWall board={readingBoard ?? board} active={active} activeConnection={selectedLink} generated={Boolean(report)}
              rootLabel={report?.narrative ? 'Case account' : undefined} trail={trail}
              onSelect={inspectPin} onConnection={inspectConnection} />}
          <aside className="thread-inspector" ref={inspector} aria-label="Evidence inspector" tabIndex={-1}>
            {link ? <>
              <div className="thread-inspector-meta">{[connectionKindLabel(link.type), relationships[link.relationship]].filter(Boolean).join(' · ')}</div>
              <h2>Why these are linked</h2><p className="thread-endpoints"><strong>{label(link.source)}</strong>
                <span aria-hidden="true">↓</span><strong>{label(link.target)}</strong></p>
              {link.note && <p>{link.note}</p>}
              {link.confidence !== 'unrated' && <p>Assessment: {confidences[link.confidence]}</p>}
              <VerificationSources refs={link.sources ?? []} sources={sources} onLocate={locateCitation} />
              <div className="thread-actions">
                <button type="button" onClick={() => inspectPin(link.source)}>First item</button>
                <button type="button" onClick={() => inspectPin(link.target)}>Second item</button>
              </div>
            </> : pin ? <>
              <div className="thread-inspector-meta">{pinKinds[pin.kind]}{pin.date && <> · {pinDate(pin.date)}</>}</div>
              <h2>{pin.title}</h2>
              {pin.image && <img className="thread-inspector-photo" src={pin.image} alt={pin.title} />}
              {pin.body && <p className="thread-pre">{pin.body}</p>}
              {(pin.source || pin.filing) && <p className="thread-source-label">{pin.source}{pin.filing && <> · #{pin.filing.filing_id} / row {pin.filing.row}</>}</p>}
              <div className="thread-actions">
                {pin.url && <SourceLink source={{title:pin.title,url:pin.url,excerpt:pin.body,publisher:pin.source,filingId:pin.filing?.filing_id,row:pin.filing?.row,sha256:pin.filing?.sha256,eventDate:pin.date}}>Inspect source ↗</SourceLink>}
                {pin.filing && canOpenTrade(pin, index) && <button type="button" onClick={() => {
                  if (pin.filing) onOpen(pin.filing.filing_id, pin.filing.row)
                }}>Inspect trade ↗</button>}
                {pin.argus_note && <a href={savedAnswerLink(pin.argus_note)}>Saved ARGUS answer ↗</a>}
              </div>
            </> : <><h2>Evidence inspector</h2><p>Select a pin or string to inspect its source.</p></>}
            {trail.length > 0 && <section className="thread-evidence-trail" aria-label="Evidence trail">
              <h3>How it connects</h3>
              <ol><li>{label(trail[0].from)}</li>{trail.map(step => <li key={step.connection.id}>
                <button type="button" onClick={() => inspectConnection(step.connection.id)}>
                  <strong>{label(step.to)}</strong><small>{connectionKindLabel(step.connection.type)}
                    {step.connection.type && step.connection.note && ' · '}{step.connection.note || (!step.connection.type && relationships[step.connection.relationship])}</small>
                </button>
              </li>)}</ol>
            </section>}
            {(pin || link) && <button type="button" onClick={() => { setActive(''); setSelectedLink(''); setTraceThrough('') }}>Clear focus</button>}
            {related.length > 0 && <details className="thread-connection-list" key={pin?.id ?? 'all'}>
              <summary>{pin && !link ? 'Related connections' : 'Connections'}</summary>
              <ul>{related.map(item => <li key={item.id}><button type="button" aria-pressed={item.id === selectedLink}
                onClick={() => inspectConnection(item.id)}>
                <strong>{connectionKindLabel(item.type) || relationships[item.relationship]}</strong>
                <span>{label(item.source)} → {label(item.target)}</span>
                {item.note && <span>{item.note}</span>}
              </button></li>)}</ul>
            </details>}
          </aside>
        </div>}
    </>}
  </section>
}

function ThreadCaseVersions({ id }: { id: string }) {
  const [history, setHistory] = useState<VersionHistory | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function load() {
      try {
        const response = await fetch(`/api/thread/research/${id}/versions`, { signal: controller.signal })
        if (response.status === 404) return
        if (!response.ok) throw new Error('Version history could not be loaded.')
        const data: VersionHistory = await response.json()
        if (controller.signal.aborted) return
        setHistory(data)
        setError('')
        if (data.versions.some(version => version.status === 'queued' || version.status === 'running')) {
          timer = setTimeout(load, 1500)
        }
      } catch (failure) {
        if (controller.signal.aborted) return
        setError((failure as Error).message)
        timer = setTimeout(load, 5000)
      }
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [id, reload])

  async function check() {
    setBusy(true)
    setError('')
    try {
      const version = await request<CaseVersion>(`/api/thread/research/${id}/refresh`, { method: 'POST' })
      setHistory(current => current && { ...current, latest_id: version.id,
        versions: [version, ...current.versions.filter(item => item.id !== version.id)] })
      setReload(value => value + 1)
    } catch (failure) { setError((failure as Error).message) } finally { setBusy(false) }
  }

  const active = history?.versions.find(version => version.status === 'queued' || version.status === 'running')
  const ready = history?.versions.find(version => version.status === 'completed' && version.board_id)
  const latest = history?.versions.find(version => version.id === history.latest_id)
  return <div className="thread-version-tools">
    {history && history.can_refresh !== false && <button type="button" disabled={busy || Boolean(active)} onClick={() => void check()}>
      {busy || active ? 'Checking for updates…' : 'Check for updates'}
    </button>}
    {history && history.versions.length > 1 && <details className="thread-versions">
      <summary>Versions <span>{history.versions.length}</span></summary>
      <ol>{history.versions.map(version => <li key={version.id}>
        {version.board_id && version.board_id !== id
          ? <a href={threadCaseLink(version.board_id)}>{versionDate(version.created_at)}</a>
          : <span>{versionDate(version.created_at)}</span>}
        <small>{version.id === id ? 'Viewing now' : version.stage ?? version.status}</small>
      </li>)}</ol>
    </details>}
    {active && <p role="status">{active.stage ?? 'Checking for new evidence'}. You can keep reading.</p>}
    {!active && ready?.board_id && ready.board_id !== id && <a className="thread-latest-version" href={threadCaseLink(ready.board_id)}>
      Read updated case →
    </a>}
    {!active && latest?.status === 'failed' && <p role="status">{latest.error || 'The last update stopped.'}</p>}
    {error && <p role="alert">{error}</p>}
  </div>
}

function versionDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? 'Saved case' : date.toLocaleString(undefined,
    { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

type LocateCitation = (id: string, claimPin?: string) => void

function CaseBrief({ report, board, onLocate }: { report: CaseReport; board: Board; onLocate: LocateCitation }) {
  const [auditOpen,setAuditOpen] = useState(false)
  const brief = report.brief
  const narrative = report.narrative ?? brief?.narrative
  const claims = narrative?.claims ?? []
  const sources = new Map(report.sources.map(source=>[source.id,source]))
  const findings = storyEvidence(claims,report.sources)
  const chronology = storyChronology(claims,report.sources)
  const remaining = claims.filter(claim=>!findings.includes(claim))
  const alternatives = narrative?.alternatives ?? report.alternatives ?? report.hypotheses
  const next = brief?.next_check ?? alternatives[0]
  const primary = brief ? brief.evidence_ids.flatMap(id=>sources.get(id) ?? []) : report.sources.slice(0,3)
  const primaryAreLeads = primary.length > 0 && primary.every(source=>!source.excerpt || ['news headline','search result','background'].includes(source.kind.toLowerCase()))
  const uncited = report.sources.filter(source=>['news headline','search result','background'].includes(source.kind.toLowerCase()))
  const excerptCount = report.sources.filter(source=>source.excerpt?.trim()).length
  const metadataCount = report.sources.filter(source=>source.content_status === 'metadata_only').length
  const checks = report.verification?.evidence_checks ?? []
  const { critical, unresolved, supportedCount } = reviewFindings(report.verification)
  const followup = `Investigate ${board.title}. ${next?.question ?? ''} ${next?.test ?? narrative?.gap ?? ''}`
  function review() {
    setAuditOpen(true)
    requestAnimationFrame(()=>document.getElementById('thread-audit-title')?.focus())
  }
  return <article className="thread-case-file thread-reading" aria-label="Case story">
    <section className="thread-takeaway" aria-labelledby="thread-takeaway-title">
      <span className="thread-reading-label">01 / THE TAKEAWAY</span><h2 id="thread-takeaway-title">What the records show</h2>
      {brief?.comparison ? <ThreadComparison comparison={brief.comparison} detail /> : <p className="thread-story-takeaway">{shortAccount(brief?.takeaway ?? report.summary)}</p>}
      {narrative?.why && <div className="thread-story-why"><strong>Why it matters</strong><p>{shortAccount(narrative.why)}</p></div>}
      <div className="thread-reading-status"><span>{report.sources.length} retained sources · {excerptCount} saved excerpts{metadataCount > 0 && ` · ${metadataCount} metadata-only`}</span>
        <button type="button" onClick={review}>{checks.length ? `${supportedCount} supported checks · ${unresolved.length} unresolved${critical.length ? ` · ${critical.length} corrected/conflicting` : ''}` : 'Inspect research details'} →</button>
      </div>
    </section>
    {critical.length > 0 && <section className="thread-material-flags" aria-label="Conflicting or corrected evidence"><h3>Read this before drawing a conclusion</h3><ul>{critical.map(text=><li key={text}>{text}</li>)}</ul><button type="button" onClick={review}>Review evidence checks →</button></section>}
    <section className="thread-chronology-preview" aria-labelledby="thread-short-chronology">
      <header><div><span className="thread-reading-label">02 / THE SEQUENCE</span><h3 id="thread-short-chronology">Short chronology</h3></div><span>{chronology.events.length} of {chronology.total} dated findings</span></header>
      {chronology.events.length ? <ol>{chronology.events.map((claim,index)=>{
        const source = claim.sources.flatMap(id=>sources.get(id) ?? [])[0]
        return <li key={`${claim.date}:${index}`}><time dateTime={claim.date!}>{pinDate(claim.date!)}</time><div><p>{shortAccount(claim.text,1)}</p>
          {source && <SourceLink source={sourceDocument(source)} label={`Inspect chronology evidence for ${claim.date}`}>Inspect evidence ↗</SourceLink>}</div></li>
      })}</ol> : <p>No dated, source-backed findings are saved for this case. The full timeline still shows the board’s dated items.</p>}
      {chronology.events.length > 0 && <p className="thread-reading-note">Selected sourced findings; the full transaction history may contain additional events.</p>}
    </section>
    <div className="thread-story-columns">
      <section className="thread-story-evidence" aria-labelledby="thread-findings"><span className="thread-reading-label">03 / THE EVIDENCE</span><h3 id="thread-findings">{!findings.length && primaryAreLeads ? 'Leads to verify' : 'Strongest supporting records'}</h3>
        {findings.length ? <ol className="thread-story-events">{findings.map((claim,index)=><ClaimEvidence compact claim={claim} sources={sources} onLocate={onLocate} key={claim.pin_id ?? index} />)}</ol>
          : primary.length ? <ul className="thread-story-sources">{primary.map(source=><li key={source.id}><SourceLink source={sourceDocument(source)}>{source.title} ↗</SourceLink><p>{source.publisher} · {source.kind}</p>{source.excerpt && <p>{shortAccount(source.excerpt,1)}</p>}</li>)}</ul>
          : <p>No linked source evidence is saved yet.</p>}
        <p className="thread-reading-note">Selected to show sourced context and a dated trade. Additional findings remain below.</p>
      </section>
      <section className="thread-story-open" aria-labelledby="thread-next-check"><span className="thread-reading-label">04 / THE LIMITS</span><h3 id="thread-next-check">What remains unresolved</h3>
        {unresolved.length ? <><ul>{unresolved.slice(0,3).map(text=><li key={text}>{text}</li>)}</ul>{unresolved.length>3 && <button onClick={review}>{unresolved.length-3} more unresolved points →</button>}</>
          : <p>{narrative?.gap ?? next?.test ?? 'No specific unresolved point is recorded. That does not establish a complete investigation or wrongdoing.'}</p>}
        {(narrative?.gap || next) && <details className="thread-resolution"><summary>How to investigate further</summary><p>{narrative?.gap ?? next?.test}</p>{next?.test && next.test!==narrative?.gap && <p>{next.test}</p>}</details>}
        {(next || narrative?.gap) && <a href={threadResearchLink(followup,board.id)}>Research unresolved points →</a>}
      </section>
    </div>
    <details className="thread-research-details" open={auditOpen} onToggle={event=>setAuditOpen(event.currentTarget.open)}>
      <summary id="thread-audit-title">Research details &amp; complete evidence <span>{report.sources.length} sources · {checks.length} checks</span></summary>
      <section><h3>Full saved account</h3><p>{brief?.takeaway ?? report.summary}</p>{narrative?.why && <p>{narrative.why}</p>}
        {report.changes && <p>{report.changes.added_sources} sources added · {report.changes.removed_sources} removed{report.changes.changed_sources ? ` · ${report.changes.changed_sources} revised` : ''} · {report.changes.changed_summary ? 'Summary updated' : 'Same summary'}</p>}
        {report.prior_case && <p><a href={threadCaseLink(report.prior_case)}>Previous case ↗</a></p>}
      </section>
      {remaining.length > 0 && <details className="thread-fold"><summary>Additional findings <span>{remaining.length}</span></summary><ol className="thread-story-events">{remaining.map((claim,index)=><ClaimEvidence claim={claim} sources={sources} onLocate={onLocate} key={claim.pin_id ?? index} />)}</ol></details>}
      {report.verification && <CaseEvidenceReview verification={report.verification} sources={sources} onLocate={onLocate} />}
    <div className="thread-case-coverage" aria-label="Source coverage">
      <p>{report.coverage}</p>
      {brief && <p>{brief.readable_count} of {brief.source_count} retained sources have readable evidence.</p>}
      {report.sources.some(source => source.content_status === 'metadata_only') && <p>
        {report.sources.filter(source => source.content_status === 'metadata_only').length} sources contain verified filing details only. Original document text remains unchecked.
      </p>}
      {report.unavailable.length > 0 && <p><strong>Unavailable:</strong> {report.unavailable.join(', ')}.</p>}
      {Boolean(report.context_coverage?.length) && <dl className="thread-context-coverage">
        {report.context_coverage?.map(item => <div key={`${item.family}:${item.query ?? ''}`}>
          <dt>{coverageFamily(item.family)}</dt>
          <dd>{coverageStatus(item.status, item.retrieved)}
            {item.documents_read != null && <small>{item.documents_read} document excerpts read</small>}
            {item.incomplete && <small>Some historical index segments remain unchecked</small>}
            {item.note && <small>{item.note}</small>}
            {item.start && item.end && <small>{item.start} to {item.end}</small>}
            {Boolean(item.unavailable?.length) && <small>Unavailable: {item.unavailable?.join(', ')}</small>}</dd>
        </div>)}
      </dl>}
    </div>
    {report.candidate && <ThreadRankingDetails item={report.candidate} />}
    {uncited.length > 0 && <details className="thread-fold">
      <summary>Unverified leads <span>{uncited.length}</span></summary>
      <ul>{uncited.map(source => <li key={source.id}>
        <SourceLink source={sourceDocument(source)}>{source.title} ↗</SourceLink> · {source.publisher}
      </li>)}</ul>
    </details>}
    {report.backtest && <BacktestResults result={report.backtest} />}
    {!report.backtest && <details className="thread-fold">
      <summary>Research method</summary>
      {report.passes.length ? <ol>{report.passes.map((pass, i) => <li key={i}>
        <strong>{pass.query}</strong> · {pass.returned} results · {new Date(pass.retrieved_at).toLocaleDateString()}
      </li>)}</ol> : <p>This run searched the local archive and any attached ARGUS citations.</p>}
      <p>Drafting method: {report.method}</p>
      {report.companies.length > 0 && <ul>{report.companies.map(item => <li key={item.name}>
        <strong>{item.name}</strong><blockquote>{item.quote}</blockquote>
        <button type="button" onClick={() => {
          const source = report.sources.find(source => source.id === item.source_id)
          if (source) onLocate(source.pin_id)
        }}>Locate source on wall</button>
      </li>)}</ul>}
    </details>}
    <details className="thread-fold">
      <summary>All sources and excerpts <span>{report.sources.length}</span></summary>
      {report.sources.length ? <ol>{report.sources.map(item => <li key={item.id}>
        <strong><SourceLink source={sourceDocument(item)}>{item.title} ↗</SourceLink></strong>
        <p>{item.kind} · {item.publisher}{item.published && ` · ${item.published.slice(0, 10)}`}
          {item.prior_case && ' · retrieved in an earlier THREAD case'}</p>
        {item.excerpt && <blockquote>{item.excerpt}</blockquote>}
        {item.content_status === 'metadata_only' && <p>Filing details verified · document text unavailable</p>}
        {item.document_url && <a href={item.document_url} target="_blank" rel="noreferrer">Original filing ↗</a>}
        <button type="button" onClick={() => onLocate(item.pin_id)}>Locate on wall</button>
      </li>)}</ol> : <p>No relevant sources were found for this case.</p>}
    </details>
    {alternatives.length > 1 && <details className="thread-fold">
      <summary>Other checks <span>{alternatives.length - 1}</span></summary>
      <ul>{alternatives.slice(1).map(item => <li key={item.question}><strong>{item.question}</strong><p>{item.test}</p></li>)}</ul>
    </details>}
    </details>
  </article>
}

const reviewStatus = {
  supported: 'Supported', conflicting: 'Conflicting records', unresolved: 'Unresolved', superseded: 'Superseded',
}

function coverageFamily(family: string) {
  return ({ legislation: 'Legislation', committee: 'Committee records', company: 'SEC filings',
    announcements: 'Company updates', financials: 'Reported financials', news: 'Reporting', contract: 'Federal contracts' } as Record<string, string>)[family]
    ?? connectionKindLabel(family)
}

function coverageStatus(status: string, retrieved: number) {
  if (status === 'retrieved') return `${retrieved.toLocaleString()} ${retrieved === 1 ? 'record' : 'records'} retrieved`
  if (status === 'metadata_only') return `${retrieved.toLocaleString()} filing records verified · document text unavailable`
  if (status === 'structured_data') return `${retrieved.toLocaleString()} financial records verified against original filing identifiers`
  if (status === 'leads_only') return `${retrieved.toLocaleString()} attributed headlines · original article text unchecked`
  return ({ unavailable: 'Source unavailable', no_match: 'No matching record found',
    ambiguous_issuer: 'Multiple issuer identities need review', issuer_mismatch: 'Issuer identity could not be confirmed',
    partial: 'Some historical records remain unchecked',
    no_exact_recipient_match: 'No exact recipient match', needs_named_subject: 'Needs a named person or organization',
    needs_named_issuer: 'Needs a named issuer', offline: 'Public lookup is off' } as Record<string, string>)[status]
    ?? status.replace(/_/g, ' ')
}

function CaseEvidenceReview({ verification, sources, onLocate }: {
  verification: CaseVerification; sources: Map<number, CaseSource>; onLocate: LocateCitation
}) {
  const checks = verification.evidence_checks ?? []
  const prioritize = { conflicting: 0, superseded: 1, unresolved: 2, supported: 3 }
  const ordered = [...checks].sort((a, b) => (prioritize[a.status] ?? 4) - (prioritize[b.status] ?? 4))
  const shown = new Set(checks.map(item => item.finding))
  const issues = [
    ...reviewIssues(verification.contradictions, 'Conflicting records'),
    ...reviewIssues(verification.corrections, 'Correction'),
    ...reviewIssues(verification.issues, 'Source limitation'),
  ].filter(issue => issue.text)
  const standalone = issues.filter(issue => !shown.has(issue.text || ''))
  if (!checks.length && !standalone.length) return null
  const visible = ordered.slice(0, 3)
  const supporting = ordered.find(check => check.status === 'supported')
  if (supporting && !visible.some(check => check.status === 'supported')) visible[2] = supporting
  const other = ordered.filter(check => !visible.includes(check))
  const counts = (Object.keys(reviewStatus) as (keyof typeof reviewStatus)[]).flatMap(status => {
    const count = ordered.filter(item => item.status === status).length
    return count ? [`${count} ${reviewStatus[status].toLowerCase()}`] : []
  })

  function renderCheck(check: EvidenceCheck, key: number) {
    const caveats = typeof check.caveats === 'string' ? [check.caveats] : check.caveats ?? []
    const revision = issues.find(issue => issue.text === check.finding)
    return <li key={key} className="thread-review-item" data-status={check.status}>
      <span className="thread-review-status">{reviewStatus[check.status] ?? check.status}</span>
      <p><strong>{check.finding}</strong></p>
      {check.method && <p className="thread-review-method">{check.method}</p>}
      {caveats.filter(Boolean).map(caveat => <p className="thread-review-method" key={caveat}>{caveat}</p>)}
      <VerificationSources refs={check.sources} evidence={check.evidence} revision={revision}
        through={check.pin_id ?? revision?.pin_id} sources={sources} onLocate={onLocate} />
    </li>
  }

  function renderIssue(issue: typeof standalone[number], key: number) {
    return <li key={key} className="thread-review-item" data-status="conflicting">
      <span className="thread-review-status">{issue.label}</span>
      <p><strong>{issue.text}</strong></p>
      {issue.method && <p className="thread-review-method">{issue.method}</p>}
      <VerificationSources refs={issue.sources} evidence={issue.evidence} revision={issue} through={issue.pin_id}
        sources={sources} onLocate={onLocate} />
    </li>
  }

  return <section aria-labelledby="thread-verified-evidence">
    <h3 id="thread-verified-evidence">Evidence checks</h3>
    {counts.length > 0 && <p className="thread-review-method">{counts.join(' · ')}</p>}
    {standalone.length > 0 && <ul className="thread-checks">{standalone.slice(0, 3).map(renderIssue)}</ul>}
    {visible.length > 0 && <ul className="thread-checks">{visible.map(renderCheck)}</ul>}
    {other.length > 0 && <details className="thread-fold thread-stories-more">
      <summary>More checks <span>{other.length}</span></summary>
      <ul className="thread-checks">{other.map(renderCheck)}</ul>
    </details>}
    {standalone.length > 3 && <details className="thread-fold thread-stories-more">
      <summary>More source issues <span>{standalone.length - 3}</span></summary>
      <ul className="thread-checks">{standalone.slice(3).map(renderIssue)}</ul>
    </details>}
  </section>
}

function reviewIssues(issues: ReviewIssue[] | undefined, label: string) {
  return (issues ?? []).map(issue => typeof issue === 'string' ? { label, text: issue, sources: [], method: '' } :
    { ...issue, label, text: issue.text ?? issue.finding, sources: issue.sources ?? [] })
}

function VerificationSources({ refs, evidence, revision, through, sources, onLocate }: {
  refs: number[]; evidence?: CheckQuote[]; revision?: { current_sources?: number[]; superseded_sources?: number[] }
  through?: string; sources: Map<number, CaseSource>; onLocate: LocateCitation
}) {
  const linked = [...new Set(refs ?? [])].flatMap(ref => sources.get(ref) ?? [])
  if (!linked.length) return null
  return <ul className="thread-review-citations">{linked.map(source => <li key={source.id}>
    <SourceLink source={sourceDocument(source)}>{source.title} ↗</SourceLink>
    {revision?.current_sources?.includes(source.id) && <small>Current record</small>}
    {revision?.superseded_sources?.includes(source.id) && <small>Earlier version</small>}
    {evidence?.filter(item => item.source_id === source.id && item.quote).map((item, i) =>
      <blockquote key={i}>{item.quote}</blockquote>)}
    {source.pin_id && <button type="button" aria-label={`Trace check source ${source.title}`}
      onClick={() => onLocate(source.pin_id, through)}>Trace source</button>}
  </li>)}</ul>
}

function ClaimEvidence({ claim, sources, onLocate, compact = false }: { claim: NarrativeClaim; sources: Map<number, CaseSource>; onLocate: LocateCitation; compact?:boolean }) {
  const entries = claim.sources.flatMap(id => sources.get(id) ?? [])
  const render = (source: CaseSource) => {
    const evidence = claim.evidence?.find(item => item.source_id === source.id)
    return <li key={source.id}>
      <SourceLink source={sourceDocument(source)}>{compact ? source.filing ? `House #${source.filing.filing_id} · row ${source.filing.row}` : `${source.publisher} · source ${source.id}` : source.title} ↗</SourceLink>
      {source.content_status === 'metadata_only' && <small>Filing details · document text unavailable</small>}
      {evidence?.quote && !claim.text.includes(evidence.quote) && (compact ? <details><summary>Supporting excerpt</summary><blockquote>{evidence.quote}</blockquote></details> : <blockquote>{evidence.quote}</blockquote>)}
      {source.pin_id && <button type="button" aria-label={`Trace citation for ${source.title}`}
        onClick={() => onLocate(source.pin_id, claim.pin_id)}>Trace citation →</button>}
    </li>
  }
  const day = claim.date && /^\d{4}-\d{2}-\d{2}$/.test(claim.date) && !Number.isNaN(Date.parse(claim.date)) ? claim.date : null

  return <li>
    <div className="thread-claim-meta">
      <span>{claim.kind === 'inference' ? 'Inference' : 'Sourced finding'}</span>
      {day && <time dateTime={day}>{pinDate(day)}</time>}
    </div>
    <p>{claim.text}</p>
    {entries.length > 0 && <ul className="thread-claim-sources">{entries.slice(0, 2).map(render)}</ul>}
    {entries.length > 2 && <details className="thread-claim-extra">
      <summary>{entries.length - 2} more {entries.length - 2 === 1 ? 'citation' : 'citations'}</summary>
      <ul className="thread-claim-sources">{entries.slice(2).map(render)}</ul>
    </details>}
  </li>
}

function BacktestResults({ result }: { result: Backtest }) {
  const leads = result.folds.flatMap(fold => (fold.examples ?? []).flatMap(item => typeof item === 'string' ? [] :
    [{ ...item, priorYear: fold.prior_year, testYear: fold.test_year }]))
  function rate(hits: number, count: number) {
    return count ? `${(100 * hits / count).toFixed(1)}% (${hits}/${count})` : 'No observations'
  }
  return <details className="thread-fold">
    <summary>Backtest methods and results <span>{result.folds.length} test years</span></summary>
    <dl className="thread-backtest-metrics">
      <div><dt>Flagged by the rule</dt><dd>{rate(result.totals.signal_hits, result.totals.signal_n)}</dd></div>
      <div><dt>Comparison group</dt><dd>{rate(result.totals.comparison_hits, result.totals.comparison_n)}</dd></div>
    </dl>
    <p><strong>What counted as a match</strong> · {result.outcome}.</p>
      <p>{result.rule} Each rule sees only the earlier period when making its selection.</p>
      <p><strong>Comparison</strong> · {result.comparison}.</p>
      <div className="thread-backtest-scroll">
        <table><thead><tr><th>Rule cutoff</th><th>Test year</th><th>Threshold</th><th>Flagged</th><th>Comparison</th></tr></thead>
          <tbody>{result.folds.map(fold => <tr key={fold.test_year}><td>{fold.prior_year}</td><td>{fold.test_year}</td>
            <td>{fold.threshold}</td><td>{rate(fold.signal_hits, fold.signal_n)}</td><td>{rate(fold.comparison_hits, fold.comparison_n)}</td></tr>)}</tbody>
        </table>
      </div>
      {leads.length > 0 && <ul>
        {leads.map(item => <li key={`${item.testYear}:${item.label}`}>
          <strong>{item.label}</strong> · {item.members.length} recurring shared campaigns in {item.testYear}
        </li>)}
      </ul>}
      <p>{result.caveat}</p>
  </details>
}
