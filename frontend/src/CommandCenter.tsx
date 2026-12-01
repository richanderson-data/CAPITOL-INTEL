import { SourceLink } from './InspectorContext'
import { useEffect, useState } from 'react'
import { request } from './argusShared'
import './command-center.css'

type Archive = {
  label: string; start_year: number | null; end_year: number | null; indexed_filings: number; imported_filings: number;
  review_filings: number; unavailable_filings: number; transaction_rows: number; first_trade: string | null; last_trade: string | null;
}
type Finding = {
  id: string; title: string; finding: string; completed_at: string; cited_finding: boolean;
  evidence_from: string | null; evidence_through: string | null;
  citations: { id: number; title: string; publisher: string; url: string }[];
}
type Influence = {
  covered_candidates: number; coverage: string;
  leaders: { group_id: string; name: string; label: string; reach: number; ties: number; period: string[] }[];
}
type Service = { label: string; href: string; queued: number; running: number; failed: number }
type Workers = Pick<Service, 'queued' | 'running' | 'failed'> & {
  paused: boolean;
  services: Service[];
  failures: { label: string; title: string; message: string; href: string; at: string | null }[];
}
type Lab = {
  id: string; completed_at: string; previous_release: boolean; events: number; mean_excess: number;
  horizon: number; start_year: number; end_year: number;
}
type CommandData = { archive: Archive; cases: Finding[]; influence: Influence | null; workers: Workers; lab: Lab | null; checked_at: string }

const number = new Intl.NumberFormat('en-US')
const historicalDate = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' })
const checkedTime = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit' })
const difference = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2, signDisplay: 'exceptZero' })

function dateRange(first: string | null, last: string | null) {
  if (!first || !last) return ''
  if (first === last) return historicalDate.format(new Date(last))
  return historicalDate.formatRange(new Date(first), new Date(last))
}

function period(years: string[]) {
  return years.length < 2 ? years[0] : `${years[0]}–${years.at(-1)}`
}

function ArchiveCoverage({ archive }: { archive: Archive }) {
  const share = (count: number) => `${archive.indexed_filings ? count / archive.indexed_filings * 100 : 0}%`
  return <section className="command-panel command-archive" aria-labelledby="command-archive-title">
    <PanelHeading id="command-archive-title" title="Archive coverage" href="#filings" link="Filings & coverage" />
    <p className="command-overline">House filing indexes · {archive.label}</p>
    <strong className="command-number">{number.format(archive.transaction_rows)}</strong>
    <p className="command-archive-caption">Searchable transaction rows</p>
    <div className="command-coverage-bar" aria-hidden="true">
      <span style={{ width: share(archive.imported_filings) }} /><span style={{ width: share(archive.review_filings) }} />
    </div>
    <dl className="command-coverage-counts">
      <div><dt>Indexed</dt><dd>{number.format(archive.indexed_filings)}</dd></div>
      <div><dt>Searchable filings</dt><dd>{number.format(archive.imported_filings)}</dd></div>
      <div><dt>Need review</dt><dd>{number.format(archive.review_filings)}</dd></div>
      {archive.unavailable_filings > 0 && <div><dt>Source unavailable</dt><dd>{number.format(archive.unavailable_filings)}</dd></div>}
    </dl>
    {archive.last_trade && <p className="command-small">Latest reported trade date <time dateTime={archive.last_trade}>{historicalDate.format(new Date(archive.last_trade))}</time></p>}
  </section>
}

function PanelHeading({ id, title, href, link }: { id: string; title: string; href: string; link: string }) {
  return <header className="command-panel-heading">
    <h2 id={id}>{title}</h2><a href={href}>{link} <span aria-hidden="true">→</span></a>
  </header>
}

function CaseFindings({ cases }: { cases: Finding[] }) {
  return <section className="command-panel command-cases" aria-labelledby="command-cases-title">
    <PanelHeading id="command-cases-title" title="Recent findings" href="#thread" link="Open THREAD" />
    {cases.length === 0 ? <p className="command-empty">Completed cases with readable evidence appear here.</p> : <div className="command-finding-list">
      {cases.map(item => <article className="command-finding" key={item.id}>
        <p className="command-overline">{item.cited_finding ? 'Sourced finding' : 'Source excerpt'}
          {item.evidence_from && item.evidence_through && ` · Evidence ${dateRange(item.evidence_from, item.evidence_through)}`}</p>
        <h3><a href={`#thread?case=${encodeURIComponent(item.id)}`}>{item.title} <span aria-hidden="true">↗</span></a></h3>
        <p>{item.finding}</p>
        <ul aria-label="Sources for this finding">
          {item.citations.filter((source, index, sources) => sources.findIndex(other => other.url === source.url) === index).map(source => <li key={source.id}>
            <SourceLink source={source} label={`${source.publisher || 'Source'} · ${source.title}`}>{source.publisher || source.title} ↗</SourceLink>
          </li>)}
        </ul>
      </article>)}
    </div>}
  </section>
}

function InfluenceReach({ influence }: { influence: Influence | null }) {
  return <section className="command-panel command-reach" aria-labelledby="command-reach-title">
    <PanelHeading id="command-reach-title" title="Documented political reach" href="#influence" link="Open Influence" />
    {!influence?.leaders.length ? <p className="command-empty">Documented group records are unavailable.</p> : <>
      <p className="command-small">Each category ranks groups by distinct covered House candidates with a matching record.</p>
      <ul>{influence.leaders.map(group => <li key={group.group_id}>
        <div>
          <small>{group.label} · {period(group.period)}</small>
          <strong>{group.name}</strong>
          {group.ties > 1 && <small>{group.ties} groups share the top rank</small>}
        </div>
        <span><b>{number.format(group.reach)}</b> candidates</span>
      </li>)}</ul>
      <p className="command-small">Coverage includes {number.format(influence.covered_candidates)} candidates. {influence.coverage}</p>
    </>}
  </section>
}

function Activity({ workers, lab }: { workers: Workers; lab: Lab | null }) {
  return <div className="command-operations">
    <section className="command-panel" aria-labelledby="command-activity-title">
      <PanelHeading id="command-activity-title" title="Worker activity" href="#activity" link="Activity" />
      {workers.services.length ? <>
        <dl className="command-work-counts">
          <div><dt>Running</dt><dd>{number.format(workers.running)}</dd></div>
          <div><dt>Queued</dt><dd>{number.format(workers.queued)}</dd></div>
          <div><dt>Failed runs</dt><dd>{number.format(workers.failed)}</dd></div>
        </dl>
        {workers.paused && <p className="command-small">New work is paused.</p>}
        {workers.failures[0] && <p className="command-worker-error">
          <a href={workers.failures[0].href}>{workers.failures[0].label} · {workers.failures[0].title}</a>
          {workers.failures[0].message && <span>{workers.failures[0].message}</span>}
        </p>}
      </> : <p className="command-empty">Worker activity is unavailable.</p>}
    </section>
    <section className="command-panel" aria-labelledby="command-lab-title">
      <PanelHeading id="command-lab-title" title="Latest lab result" href={lab ? `#lab?run=${encodeURIComponent(lab.id)}` : '#lab'} link="Open laboratory" />
      {lab ? <>
        <p className="command-overline">{lab.start_year === lab.end_year ? lab.start_year : `${lab.start_year}–${lab.end_year}`}
          {' · '}{lab.horizon} trading sessions{lab.previous_release && ' · Previous archive release'}</p>
        <strong className="command-number">{difference.format(lab.mean_excess)} pp</strong>
        <p className="command-small">Mean return relative to SPY for {number.format(lab.events)} sampled disclosure events.</p>
      </> : <p className="command-empty">Completed studies appear here with their sample size and benchmark result.</p>}
    </section>
  </div>
}

export function CommandCenter({ compact = false }: { compact?: boolean }) {
  const [data, setData] = useState<CommandData | null>(null)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let pending = false
    function load() {
      if (pending || controller.signal.aborted) return
      pending = true
      request<CommandData>('/api/command', { signal: controller.signal }).then(result => {
        if (!controller.signal.aborted) { setData(result); setError('') }
      }).catch(failure => {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'The briefing could not be loaded.')
      }).finally(() => { pending = false })
    }
    load()
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') load() }, 20_000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [refresh])

  return <section className={`command-center${compact ? ' command-embedded' : ''}`} aria-labelledby="command-title">
    <header className="command-masthead">
      {compact ? <h2 id="command-title">The briefing.</h2> : <h1 id="command-title">Command <em>Center</em></h1>}
      <div>
        {data && <p>House archive · {data.archive.label}</p>}
        <button type="button" onClick={() => setRefresh(value => value + 1)}>Refresh briefing</button>
      </div>
    </header>
    {error && <p className="command-error" role="alert">{data ? 'Showing the previous briefing. ' : 'Briefing unavailable. '}{error}</p>}
    {!data && !error && <p className="command-empty" role="status">Loading the executive briefing…</p>}
    {data && <>
      <div className="command-layout">
        <CaseFindings cases={data.cases} />
        {!compact && <div className="command-sidebar"><ArchiveCoverage archive={data.archive} /><InfluenceReach influence={data.influence} /></div>}
      </div>
      {compact ? <>
        <div className="briefing-status"><a href="#activity">{data.workers.running} running · {data.workers.queued} queued{data.workers.failed > 0 && ` · ${data.workers.failed} failed`}{data.workers.paused && ' · Paused'} ↗</a>
          {data.lab && <a href={`#lab?run=${data.lab.id}`}>Latest study: {difference.format(data.lab.mean_excess)} pp vs SPY · {number.format(data.lab.events)} events ↗</a>}
        </div>
        <details className="briefing-context"><summary>Political reach &amp; archive context</summary><div className="command-layout"><ArchiveCoverage archive={data.archive} /><InfluenceReach influence={data.influence} /></div></details>
      </> : <Activity workers={data.workers} lab={data.lab} />}
      <p className="command-as-of">Local snapshot checked at <time dateTime={data.checked_at}>{checkedTime.format(new Date(data.checked_at))}</time></p>
    </>}
  </section>
}
