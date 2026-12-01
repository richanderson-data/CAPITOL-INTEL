import { useEffect, useState, type FormEvent } from 'react'
import { SourceCard, type PublicSource } from './ArgusAnswer'
import { request } from './argusShared'

type Watch = { id: string; terms: string[]; enabled: number; next_run: number; checked_at: number | null; claimed_until: number | null; warning: string | null; requested: number }
type HistoryYear = { watch_id: string; year: number; pending: number; finished_at: number | null; warning: string | null; source_count: number }
type WatchState = {
  watches: Watch[]
  leads: { key: string; watch_id: string; terms: string[]; source: PublicSource }[]
  activity: [string, number][]
  automatic: boolean
  history: HistoryYear[]
}

const dateLabel = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short' })
const formatTime = (epoch: number) => dateLabel.format(new Date(epoch * 1000))

function HistoricalYear({ entry }: { entry: HistoryYear }) {
  const [open, setOpen] = useState(false)
  const [sources, setSources] = useState<PublicSource[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!open || !entry.finished_at) return
    const controller = new AbortController()
    request<PublicSource[]>(`/api/argus/watches/${entry.watch_id}/history/${entry.year}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) { setSources(value); setError('') } })
      .catch(reason => { if (!controller.signal.aborted) setError((reason as Error).message) })
    return () => controller.abort()
  }, [open, entry.watch_id, entry.year, entry.finished_at])
  return <details className="argus-history-year" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{entry.year} <span>{entry.pending ? 'Queued or searching' : `${entry.source_count} ${entry.source_count === 1 ? 'source' : 'sources'}`}</span></summary>
    {entry.warning && <p className="argus-error">{entry.warning}</p>}
    {error && <p className="argus-error" role="alert">{error}</p>}
    {sources?.length === 0 && <p>No matching sources were available in this search.</p>}
    {sources && <div className="argus-public-sources">{sources.map((source, index) =>
      <SourceCard key={`${source.url}:${index}`} source={source} />)}</div>}
  </details>
}

export function ArgusWatch({ visible }: { visible: boolean }) {
  const [data, setData] = useState<WatchState | null>(null)
  const [terms, setTerms] = useState('')
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const [loading, setLoading] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const pending = data?.watches.some(watch => watch.enabled && (
    watch.requested || watch.claimed_until || (data.automatic && watch.next_run <= Date.now() / 1000)
    || data.history.some(year => year.watch_id === watch.id && year.pending)
  ))

  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    let timer: number | undefined
    const load = async () => {
      try {
        const result = await request<WatchState>('/api/argus/watches', { signal: controller.signal })
        if (!controller.signal.aborted) { setData(result); setLoadError('') }
      } catch (reason) {
        if (!controller.signal.aborted) setLoadError((reason as Error).message)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void load(), pending ? 1800 : 12000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, refresh, pending])

  async function update(url: string, method: string, body: object) {
    setLoading(true)
    setError('')
    try {
      await request(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      setRefresh(value => value + 1)
      return true
    } catch (reason) {
      setError((reason as Error).message)
      return false
    } finally {
      setLoading(false)
    }
  }

  async function create(event: FormEvent) {
    event.preventDefault()
    if (await update('/api/argus/watches', 'POST', { terms: terms.split(',').map(term => term.trim()).filter(Boolean) })) setTerms('')
  }

  const leads = data?.leads.filter(lead => !filter || lead.terms.includes(filter))
  return <section className="argus-intel" aria-labelledby="argus-watch-title" hidden={!visible}>
    <header className="argus-job-report-head">
      <h2 id="argus-watch-title">Keyword watch</h2>
      <button type="button" className="argus-intel-button" disabled={loading || !data?.watches.some(watch => watch.enabled)}
        onClick={() => void update('/api/argus/watches/refresh', 'POST', {})}>Update info</button>
    </header>
    <form className="argus-watch-form" onSubmit={create}>
      <label htmlFor="argus-watch-terms">Keywords or exact phrases</label>
      <div><input id="argus-watch-terms" value={terms} onChange={event => setTerms(event.target.value)} maxLength={210}
        placeholder="Congress, stock trading" /><button type="submit" disabled={loading || terms.trim().length < 3}>Start watch</button></div>
      <p>Use commas to require multiple terms. Update info runs active watches once.</p>
    </form>
    {data && <p className="argus-web-query">Automatic updates {data.automatic ? 'on' : 'off'} · <a href="#activity?tab=automation">Automation settings ↗</a></p>}
    {(error || loadError) && <p className="argus-error" role="alert">{error || loadError}</p>}
    {data?.watches.length ? <ul className="argus-watches">{data.watches.map(watch => <li key={watch.id}>
      <div><strong>{watch.terms.join(' + ')}</strong><p>{watch.enabled
        ? watch.requested || watch.claimed_until || (data.automatic && watch.next_run <= Date.now() / 1000)
          ? 'Checking public sources…' : data.automatic ? `Next check ${formatTime(watch.next_run)}` : 'Ready for manual update'
        : 'Paused'}{watch.checked_at ? ` · Last checked ${formatTime(watch.checked_at)}` : ''}</p>
        {watch.warning && <p className="argus-error">{watch.warning}</p>}</div>
      <div className="argus-watch-actions">
        <button type="button" disabled={loading || !watch.enabled || data.history.some(year => year.watch_id === watch.id && year.pending)}
          onClick={() => void update(`/api/argus/watches/${watch.id}/backfill`, 'POST', {})}>Search past 5 years</button>
        <button type="button" disabled={loading} onClick={() => void update(`/api/argus/watches/${watch.id}`, 'PATCH', { enabled: !watch.enabled })}>
          {watch.enabled ? 'Pause' : 'Resume'}
        </button>
      </div>
    </li>)}</ul> : null}
    <section className="argus-web" aria-label="Watch leads">
      <header><h3>Watch leads</h3><span>{leads?.length ?? 0} saved</span></header>
      {data && !data.leads.length && <p className="argus-web-query" role="status">{pending ? 'Checking for matching publications…' : 'New matches will appear here as leads with their original sources.'}</p>}
      {Boolean(data?.activity.length) && <div className="argus-keywords" aria-label="Filter by watched keyword">
        {data?.activity.map(([term, count]) => <button key={term} type="button" aria-pressed={filter === term}
          onClick={() => setFilter(filter === term ? '' : term)}>{term} <span>{count}</span></button>)}
      </div>}
      {Boolean(leads?.length) && <div className="argus-public-sources">
        {leads?.map(lead => <SourceCard key={`${lead.watch_id}:${lead.key}`} source={lead.source} />)}
      </div>}
    </section>
    {Boolean(data?.history.length) && <section className="argus-web" aria-label="Historical source coverage">
      <header><h3>Historical source coverage</h3></header>
      <p className="argus-web-query">Search results by publication year. Open a year to review news leads and official sources.</p>
      {data?.watches.filter(watch => data.history.some(year => year.watch_id === watch.id)).map(watch => <section key={watch.id} className="argus-watch-history">
        <h4>{watch.terms.join(' + ')}</h4>
        {data.history.filter(year => year.watch_id === watch.id).map(year => <HistoricalYear key={year.year} entry={year} />)}
      </section>)}
    </section>}
  </section>
}
