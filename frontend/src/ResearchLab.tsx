import { MemberLink, SourceLink } from './InspectorContext'
import { useEffect, useState } from 'react'
import { request } from './argusShared'
import './research-lab.css'

type StudyEvent = { member: string; ticker: string; filed: string; entry: string; exit: string; return_pct: number; benchmark_pct: number; excess_pct: number; filing_id: string; rows: number[]; event_id?: string; event_version?: number; source_row_index?: number; decision_at?: string; source_url: string }
type Fold = { year: number; train: number; test: number; last_training_exit: string; first_test_entry: string; model_brier: number; baseline_brier: number; accuracy: number; auc: number | null }
type Study = { id: string; status: string; stage: string; created_at: string; error?: string; report?: {
  summary: { events: number; member_clusters: number; mean_return: number; mean_benchmark: number; mean_excess: number; win_rate: number }
  coverage: { eligible_rows: number; distinct_filing_ticker_events: number; sampled_events: number; selection: string; universe_cutoff: string; unavailable_symbols: { symbol: string; reason: string }[]; omitted: Record<string, number> }
  model: { status: string; method: string; target: string; baseline: string; folds: Fold[]; confidence_interval: number[] | null; coefficients: { feature: string; weight: number }[] }
  settings?: {start:number;end:number;horizon:number;data_source?:string}
  risk?: {round_trip_bps:number;mean_net_return:number;mean_net_benchmark:number;event_standard_deviation:number|null;event_5th_percentile:number;worst_event:number;loss_rate:number;meaning:string}
  event_provenance?: {revision:string;snapshot_sha256:string}
  events: StudyEvent[]; method: string; limits: string[]; archive_sha256: string
  market_sources: { symbol: string; source_url: string; sha256: string; retrieved_at: string; adjustment: string }[]
} }
const value = (n: number) => `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`

export function ResearchLab({ runId, onOpen }: { runId?: string; onOpen: (filing: string, row: number) => void }) {
  const [runs, setRuns] = useState<Study[]>([])
  const [study, setStudy] = useState<Study | null>(null)
  const [id, setId] = useState(runId ?? '')
  const [error, setError] = useState('')
  const [start, setStart] = useState(2021)
  const [end, setEnd] = useState(2025)
  const [horizon, setHorizon] = useState(20)
  const [maxEvents, setMaxEvents] = useState(200)
  const [maxSymbols, setMaxSymbols] = useState(20)
  const [online, setOnline] = useState(true)
  const [dataSource,setDataSource]=useState("events")
  const [cost,setCost]=useState(20)
  const [submitting, setSubmitting] = useState(false)
  const [page, setPage] = useState(0)
  useEffect(() => { if (runId) { setId(runId); setPage(0) } }, [runId])
  useEffect(() => {
    const controller = new AbortController()
    request<Study[]>('/api/lab/runs', { signal: controller.signal }).then(items => {
      setRuns(items)
      if (!id && items.length) setId(items[0].id)
    }).catch(failure => { if (!controller.signal.aborted) setError((failure as Error).message) })
    return () => controller.abort()
  }, [id])
  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const item = await request<Study>(`/api/lab/runs/${id}`, { signal: controller.signal })
        setStudy(item)
        if (item.status === 'queued' || item.status === 'running') timer = setTimeout(poll, 2000)
      } catch (failure) { if (!controller.signal.aborted) setError((failure as Error).message) }
    }
    setStudy(null); poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [id])
  async function run(event: React.FormEvent) {
    event.preventDefault(); setError(''); setSubmitting(true)
    try {
      const item = await request<{ id: string }>('/api/lab/runs', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: crypto.randomUUID(), start, end, horizon, max_events: maxEvents, max_symbols: maxSymbols, online, data_source:dataSource,round_trip_bps:cost }) })
      window.location.hash = `#lab?run=${item.id}`
      setId(item.id); setPage(0)
    } catch (failure) { setError((failure as Error).message) } finally { setSubmitting(false) }
  }
  const report = study?.report
  const busy = submitting || study?.status === 'running' || study?.status === 'queued'
  return <section className="research-lab" aria-labelledby="lab-title">
    <header className="lab-heading"><span>06 / QUANTITATIVE RESEARCH</span><h1 id="lab-title">Research <em>Laboratory</em></h1>
      <p>Do disclosed purchases outperform the market after the filing becomes observable?</p></header>
    <form onSubmit={run} className="lab-controls">
      <label>From<input type="number" min={2000} max={new Date().getFullYear()} value={start} onChange={e => setStart(Number(e.target.value))} required /></label>
      <label>Through<input type="number" min={start} max={new Date().getFullYear()} value={end} onChange={e => setEnd(Number(e.target.value))} required /></label>
      <label>Holding window<select value={horizon} onChange={e => setHorizon(Number(e.target.value))}><option value={20}>20 trading sessions</option><option value={60}>60 trading sessions</option></select></label>
      <button disabled={Boolean(busy)}>{busy ? 'Study in progress' : 'Run historical study ↗'}</button>
      <details><summary>Study settings</summary><div className="lab-settings">
        <label>Disclosure source<select value={dataSource} onChange={e=>setDataSource(e.target.value)}><option value="events">Reconciled events · historical versions</option><option value="legacy">Original archive · retrospective comparison</option></select></label>
        <label>Round-trip cost (basis points)<input type="number" min={0} max={500} step={1} value={cost} onChange={e=>setCost(Number(e.target.value))}/></label>
        <label>Maximum events<input type="number" min={20} max={500} value={maxEvents} onChange={e => setMaxEvents(Number(e.target.value))} /></label>
        <label>Maximum stocks<input type="number" min={3} max={30} value={maxSymbols} onChange={e => setMaxSymbols(Number(e.target.value))} /></label>
        <label><input type="checkbox" checked={online} onChange={e => setOnline(e.target.checked)} /> Fetch missing prices</label>
        <p>The first year forms the stock cohort; reconciled-event studies evaluate only subsequent years, using earliest arrivals under fixed annual quotas. Cost is an assumption applied equally to stock and benchmark. Existing studies remain saved.</p>
      </div></details>
    </form>
    {error && <p role="alert" className="lab-error">{error}</p>}
    {busy && <p role="status" className="lab-progress">{study?.stage ?? 'Submitting study…'} · this continues while you explore the app.</p>}
    {study?.status === 'failed' && <p role="alert" className="lab-error">{study.error}</p>}
    {report ? <>
      <p className="lab-progress">Saved result · {report.event_provenance ? "Reconciled events · historical versions" : "Original archive · retrospective sampling"}{report.settings && ` · ${report.settings.start}–${report.settings.end} · ${report.settings.horizon} sessions`}. Controls above create a new study.</p>
      <article className="lab-takeaway"><span>OBSERVED RESULT / EQUAL-WEIGHT EVENTS</span>
        <h2>{value(report.summary.mean_excess)} average excess return</h2>
        <p>{report.summary.events} sampled disclosure events across {report.summary.member_clusters} reporting identities, compared with SPY over matching entry and exit dates.</p>
        <p>Stock average {value(report.summary.mean_return)} · SPY average {value(report.summary.mean_benchmark)} · {(100 * report.summary.win_rate).toFixed(1)}% of events beat SPY.</p>
        {report.model.confidence_interval && <p>95% member-cluster bootstrap interval: {value(report.model.confidence_interval[0])} to {value(report.model.confidence_interval[1])}. Overlapping market exposures remain dependent.</p>}
        <strong>These are event-study averages, not a portfolio return or proof of a repeatable edge.</strong>
      </article>
      {report.risk && <article className="lab-panel"><h2>Costs and event-level risk</h2><p>At {report.risk.round_trip_bps} basis points assumed round-trip cost: stock average {value(report.risk.mean_net_return)} · SPY average {value(report.risk.mean_net_benchmark)}.</p><p>Loss rate {(100*report.risk.loss_rate).toFixed(1)}% · 5th percentile {value(report.risk.event_5th_percentile)} · worst event {value(report.risk.worst_event)} · event standard deviation {report.risk.event_standard_deviation?.toFixed(2) ?? 'Unavailable'} percentage points.</p><p>{report.risk.meaning}</p></article>}
      <div className="lab-grid"><article className="lab-panel"><h2>Across historical entry years</h2><StudyChart events={report.events} /></article>
        <article className="lab-panel"><h2>Does the model improve on a baseline?</h2>
          <p>{report.model.target}</p>
          {report.model.folds.length ? <div className="lab-scroll"><table><thead><tr><th>Test year</th><th>Train / test</th><th>Model Brier</th><th>Baseline</th><th>AUC</th></tr></thead><tbody>
            {report.model.folds.map(f => <tr key={f.year}><th>{f.year}</th><td>{f.train} / {f.test}</td><td>{f.model_brier.toFixed(3)}</td><td>{f.baseline_brier.toFixed(3)}</td><td>{f.auc?.toFixed(3) ?? 'One class'}</td></tr>)}
          </tbody></table></div> : <p>Insufficient observations for a trained two-class model and a later-year holdout. The descriptive event study is still available.</p>}
          <p>Brier measures probability error; lower is better. AUC measures ranking, with 0.5 as the chance reference. A model can perform worse than its baseline.</p>
          <details><summary>Model and historical cutoffs</summary><p>{report.model.method}</p><p>{report.model.baseline}</p>
            {report.model.folds.map(f => <p key={f.year}>{f.year}: last training exit {f.last_training_exit}; first test entry {f.first_test_entry}.</p>)}
            <ul>{report.model.coefficients.map(c => <li key={c.feature}>{c.feature}: {c.weight.toFixed(3)} standardized log-odds coefficient in the last fold</li>)}</ul>
          </details>
        </article></div>
      <article className="lab-panel"><h2>Trace each observation</h2><div className="lab-scroll"><table><thead><tr><th>Reporting member</th><th>Stock</th><th>Filed</th><th>Entry → exit</th><th>Stock</th><th>SPY</th><th>Excess</th><th>Evidence</th></tr></thead><tbody>
        {report.events.slice(page * 20, page * 20 + 20).map((e, i) => <tr key={`${e.filing_id}:${e.ticker}:${i}`}><td><MemberLink member={{name:e.member,source:e.source_url}} /></td><td>{e.ticker}</td><td>{e.filed}</td><td>{e.entry} → {e.exit}</td><td>{value(e.return_pct)}</td><td>{value(e.benchmark_pct)}</td><td>{value(e.excess_pct)}</td><td>
          {e.event_id ? <a href={`#transactions?records=events&event=${encodeURIComponent(e.event_id)}&asof=${e.entry}`}>Event v{e.event_version} · source index {e.source_row_index} ↗</a> : <button type="button" onClick={() => onOpen(e.filing_id, e.rows[0])}>Inspect rows {e.rows.join(', ')} ↗</button>} <SourceLink source={{title:`House filing ${e.filing_id}`,url:e.source_url,filingId:e.event_id?undefined:e.filing_id,row:e.rows[0]}}>Inspect source ↗</SourceLink>
        </td></tr>)}
      </tbody></table></div><div className="lab-pagination"><button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button><span>Page {page + 1} / {Math.ceil(report.events.length / 20)}</span><button disabled={(page + 1) * 20 >= report.events.length} onClick={() => setPage(page + 1)}>Next</button></div></article>
      <details className="lab-panel"><summary>Method, coverage and reproducible evidence</summary><p>{report.method}</p>
        <p>{report.coverage.selection}. Universe fixed using filings through {report.coverage.universe_cutoff}.</p>
        <p>{report.coverage.eligible_rows} eligible rows → {report.coverage.distinct_filing_ticker_events} filing/stock events → {report.coverage.sampled_events} sampled → {report.summary.events} complete outcomes.</p>
        <ul>{Object.entries(report.coverage.omitted).map(([reason, n]) => <li key={reason}>{reason}: {n}</li>)}</ul>
        {report.coverage.unavailable_symbols.length > 0 && <p>Unavailable stocks: {report.coverage.unavailable_symbols.map(s => s.symbol).join(', ')}</p>}
        <ul>{report.limits.map(item => <li key={item}>{item}</li>)}</ul>
        {report.event_provenance && <p>Event snapshot revision: <code>{report.event_provenance.revision}</code> · manifest SHA-256: <code>{report.event_provenance.snapshot_sha256}</code>. Event links show the entry date; study JSON retains the exact entry decision time and version.</p>}
        <p>Archive fingerprint: <code>{report.archive_sha256}</code></p>
        <ul>{report.market_sources.map(s => <li key={s.symbol}><a href={s.source_url} target="_blank" rel="noreferrer">{s.symbol} price source ↗</a> · retrieved {s.retrieved_at.slice(0, 10)} · {s.adjustment}<small>{s.sha256}</small></li>)}</ul>
        <a href={`/api/lab/runs/${study.id}/export`}>Download complete study JSON ↗</a>
      </details>
    </> : !busy && !error && <article className="lab-panel"><h2>Start with a real historical experiment.</h2><p>Run a publication-aware event study, compare each stock with SPY and evaluate a small predictive model on later years. Every event retains its filing rows and market-data fingerprint.</p></article>}
    {runs.length > 0 && <details className="lab-panel"><summary>Saved studies · {runs.length}</summary><ul>{runs.map(item => <li key={item.id}><a href={`#lab?run=${item.id}`}>{item.created_at.slice(0, 16).replace('T', ' ')} · {item.status}</a> — {item.stage}</li>)}</ul></details>}
  </section>
}

function StudyChart({ events }: { events: StudyEvent[] }) {
  const years = [...new Set(events.map(e => e.entry.slice(0, 4)))].sort()
  const points = years.map(year => { const group = events.filter(e => e.entry.startsWith(year)); return { year, n: group.length, value: group.reduce((n, e) => n + e.excess_pct, 0) / group.length } })
  const low = Math.min(0, ...points.map(p => p.value)) - 1, high = Math.max(0, ...points.map(p => p.value)) + 1
  const x = (i: number) => 55 + i * 500 / Math.max(1, points.length - 1), y = (n: number) => 175 - (n - low) / (high - low) * 140
  return <svg viewBox="0 0 620 230" role="img" aria-label="Mean excess return by historical entry year, in percentage points">
    <line x1="40" y1={y(0)} x2="580" y2={y(0)} stroke="#a3aba9" strokeDasharray="5 5" /><text x="5" y={y(0) - 6}>0 pp</text>
    <polyline points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(' ')} stroke="#315950" fill="none" strokeWidth="3" />
    {points.map((p, i) => <g key={p.year}><circle cx={x(i)} cy={y(p.value)} r="5" fill="#315950"><title>{p.year}: {value(p.value)}, {p.n} events</title></circle><text x={x(i)} y={y(p.value) - 12} textAnchor="middle">{value(p.value)}</text><text x={x(i)} y="210" textAnchor="middle">{p.year} · n={p.n}</text></g>)}
  </svg>
}
