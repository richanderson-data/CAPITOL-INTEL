import {EventResearch} from './EventResearch'
import { ReviewRadar } from './ReviewRadar'
import { researchRouteIssue } from './researchRoutes'
import { savedOffset } from './savedResearch'
import { assetClasses, assetTypeLabel, classifyAsset, houseAssetCodes, type AssetClass } from './assetClassification'
import './asset-classification.css'
import { ArgusAssistant } from './ArgusAssistant'
import type { NetworkSubject } from './networkIdentity'
import type { NexusSelection } from './NexusExplorer'
import { FilingsCoverage, type VaultIndex } from './FilingsCoverage'
import { ThreadDesk } from './ThreadDesk'
import { ResearchLab } from './ResearchLab'
import { InspectorProvider } from './InspectorProvider'
import { MemberLink, SourceLink } from './InspectorContext'
import { ActivityButton, ActivityPanel, isActivityRoute } from './ActivityPanel'
import { CommandCenter } from './CommandCenter'
import './source-trace.css'
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'

const NetworkWorkspace = lazy(() => import('./NetworkWorkspace').then(module => ({ default: module.NetworkWorkspace })))

const viewHashes = { lab: '#lab', transactions: '#transactions', sources: '#filings', network: '#network', thread: '#thread', argus: '#argus', argusJobs: '#argus-jobs', argusLog: '#argus-saved', argusWatch: '#argus-watch' } as const
type View = keyof typeof viewHashes

function viewFromHash(hash: string): View {
  if (!hash || hash === '#command') return 'transactions'
  if (hash === '#lab' || hash.startsWith('#lab?')) return 'lab'
  if (hash === '#nexus' || hash === '#influence' || hash === '#network' || hash.startsWith('#network?')) return 'network'
  if (hash === viewHashes.thread || hash.startsWith('#thread?')) return 'thread'
  if (hash === viewHashes.sources || hash === '#vault') return 'sources'
  if (hash === viewHashes.argus || hash.startsWith('#argus?')) return 'argus'
  if (hash === viewHashes.argusJobs || hash.startsWith('#argus-review')) return 'argusJobs'
  if (hash === viewHashes.argusLog || hash.startsWith('#argus-saved?') || hash === '#argus-log' || hash.startsWith('#argus-log?')) return 'argusLog'
  if (hash === viewHashes.argusWatch) return 'argusWatch'
  return 'transactions'
}

type Overview = {
  purchase_brief: { year: string; ticker: string; asset: string; purchases: number; filings: {
    filing_id: string; row: number; member: string; date: string
  }[] } | null
  filing_count: number
  transaction_count: number
  member_count: number
  latest_trade_date: string | null
  archive_label: string
  indexed_filings: number
  trade_years: string[]
  coverage_note: string
}

type Filing = {
  filing_id: string
  member_name: string
  state_district: string
  signed_date: string | null
  source_url: string
  source_sha256: string
  raw_filename: string
  transaction_count: number
  cached_pdf_url: string | null
}

type Transaction = {
  id: number
  filing_id: string
  row_number: number
  owner_code: string | null
  asset_name: string
  asset_type_code: string
  ticker: string | null
  action: 'Purchase' | 'Sale' | 'Exchange'
  trade_date: string
  notification_date: string
  amount_min_usd: number
  amount_max_usd: number
  description: string | null
  comments: string | null
  member_name: string
  state_district: string
  source_url: string
  source_sha256: string
  raw_filename: string
  signed_date: string | null
}

const money = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
})
const pageSize = 50

function formatDate(value: string | null): string {
  if (!value) return '—'
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${value}T00:00:00Z`))
}

function Icon({ name, size = 18 }: { name: 'grid' | 'file' | 'arrow' | 'search' | 'shield' | 'filter'; size?: number }) {
  const paths = {
    grid: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
    file: <><path d="M6 2.5h8l4 4V21H6a2 2 0 0 1-2-2V4.5a2 2 0 0 1 2-2Z" /><path d="M14 2.5V7h4M8 12h8M8 16h6" /></>,
    arrow: <><path d="M5 12h14M13 6l6 6-6 6" /></>,
    search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 5 5" /></>,
    shield: <><path d="M12 2.5 20 6v6c0 5-3.3 8-8 9.5C7.3 20 4 17 4 12V6l8-3.5Z" /><path d="m8.5 12 2.3 2.3 4.7-4.7" /></>,
    filter: <><path d="M3 5h18M6 12h12M9 19h6" /></>,
  }
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

async function readJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal })
  if (!response.ok) throw new Error(`Request failed (${response.status})`)
  return response.json() as Promise<T>
}

export default function App() {
  const [hash, setHash] = useState(() => window.location.hash)
  const [lastWorkspace, setLastWorkspace] = useState('#transactions')
  const activityOpen = isActivityRoute(hash)
  const displayHash = activityOpen ? lastWorkspace : hash
  useEffect(() => { if (!isActivityRoute(hash)) setLastWorkspace(hash || '#transactions') }, [hash])
  const focusedFiling = /^#filings\/(\d+)$/.exec(displayHash)?.[1]
  const view = focusedFiling ? 'sources' : viewFromHash(displayHash)
  const routeQuery = new URLSearchParams(displayHash.split('?', 2)[1])
  const eventsView=view==='transactions' && routeQuery.get('records')==='events'
  const routeIssue = researchRouteIssue(view,routeQuery)
  const threadRow = Number(routeQuery.get('row'))
  const threadFiling = routeQuery.get('filing')?.match(/^\d{1,16}$/)?.[0] ?? ''
  const threadCase = routeQuery.get('case')?.match(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i)?.[0] ?? ''
  const threadGroup = routeQuery.get('group')?.match(/^(?:C[0-9]{8}|lda-[a-f0-9]{16})$/)?.[0] ?? ''
  const threadYear = routeQuery.get('year')?.match(/^20[0-9]{2}$/)?.[0]
  const researchNote = routeQuery.get('note')?.match(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i)?.[0] ?? ''
  const networkMode = displayHash === '#influence' || routeQuery.get('view') === 'rankings' ? 'rankings' : 'map'
  const [networkSubject, setNetworkSubject] = useState<NetworkSubject | null>(null)
  const [nexusSelection, setNexusSelection] = useState<NexusSelection>({ focus: '', active: '' })
  const [vault, setVault] = useState<VaultIndex | null>(null)
  const [jumpTo, setJumpTo] = useState('')
  const [overview, setOverview] = useState<Overview | null>(null)
  const [filings, setFilings] = useState<Filing[]>([])
  const [transactions, setTransactions] = useState<Transaction[]>([])
  const [search, setSearch] = useState('')
  const [member, setMember] = useState('')
  const [action, setAction] = useState('')
  const [tradeYear, setTradeYear] = useState('')
  const [page, setPage] = useState(0)
  const [assetClass, setAssetClass] = useState<AssetClass | ''>('')
  const [selectedKey, setSelectedKey] = useState('')
  const [loading, setLoading] = useState(true)
  const [metaError, setMetaError] = useState('')
  const [rowError, setRowError] = useState('')
  const [reviewScores,setReviewScores]=useState<Record<string,number|null>|null>(null)
  const [reviewOrder,setReviewOrder]=useState('newest')
  const [reviewError,setReviewError]=useState('')
  useEffect(()=>{
    if(view!=='transactions' || reviewScores)return
    const controller=new AbortController()
    readJson<{scores:Record<string,number|null>}>('/api/review-priority',controller.signal).then(data=>{setReviewScores(data.scores);setReviewError('')}).catch(error=>{if(!controller.signal.aborted)setReviewError((error as Error).message)})
    return ()=>controller.abort()
  },[view,reviewScores])

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      readJson<Overview>('/api/overview', controller.signal).then(setOverview),
      readJson<Filing[]>('/api/filings', controller.signal).then(setFilings),
    ]).catch((reason: unknown) => {
      if (!controller.signal.aborted) setMetaError(reason instanceof Error ? reason.message : 'Could not load the archive.')
    })
    return () => controller.abort()
  }, [])

  const [inspectorNeedsIndex, setInspectorNeedsIndex] = useState(false)
  const needsVault = inspectorNeedsIndex || view === 'network' || view === 'sources' || (view === 'thread' && Boolean(threadCase))
  const [vaultError, setVaultError] = useState('')
  useEffect(() => {
    if (!needsVault || vault) return
    const controller = new AbortController()
    setVaultError('')
    readJson<VaultIndex>('/api/vault', controller.signal).then(setVault).catch((reason: unknown) => {
      if (!controller.signal.aborted) setVaultError(reason instanceof Error ? reason.message : 'Could not load the filing index.')
    })
    return () => controller.abort()
  }, [needsVault, vault])

  useEffect(() => {
    if (view !== 'transactions' || eventsView) return
    const controller = new AbortController()
    const params = new URLSearchParams()
    if (search) params.set('search', search)
    if (member) params.set('member', member)
    if (action) params.set('action', action)
    if (tradeYear) params.set('trade_year', tradeYear)
    setLoading(true)
    readJson<Transaction[]>(`/api/transactions?${params.toString()}`, controller.signal)
      .then((rows) => {
        setTransactions(rows)
        setLoading(false)
        setRowError('')
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setLoading(false)
          setRowError(reason instanceof Error ? reason.message : 'Could not load transactions.')
        }
      })
    return () => controller.abort()
  }, [view,eventsView, search, member, action, tradeYear])

  const visibleTransactions = useMemo(()=>{
    const rows=assetClass ? transactions.filter(row=>classifyAsset(row).id===assetClass) : transactions
    return reviewOrder==='priority' && reviewScores ? rows.slice().sort((a,b)=>(reviewScores[`${b.filing_id}:${b.row_number}`] ?? -1)-(reviewScores[`${a.filing_id}:${a.row_number}`] ?? -1) || b.trade_date.localeCompare(a.trade_date) || a.filing_id.localeCompare(b.filing_id) || a.row_number-b.row_number) : rows
  },[transactions,assetClass,reviewOrder,reviewScores])
  const pageCount = Math.ceil(visibleTransactions.length / pageSize)
  const selectedIndex = visibleTransactions.findIndex(row => `${row.filing_id}-${row.row_number}` === selectedKey)
  const currentPage = selectedIndex >= 0 ? Math.floor(selectedIndex / pageSize) : Math.min(page, Math.max(0, pageCount - 1))
  const pageStart = currentPage * pageSize
  const selected = visibleTransactions[selectedIndex >= 0 ? selectedIndex : pageStart]
  const selectedAsset = selected ? classifyAsset(selected) : undefined
  const selectedFiling = filings.find((filing) => filing.filing_id === selected?.filing_id)
  useEffect(() => {
    if (view === 'transactions' && jumpTo && !loading && selected && jumpTo === `${selected.filing_id}-${selected.row_number}`) {
      const heading = document.getElementById('selected-record')
      heading?.focus()
      heading?.scrollIntoView({ block: 'center' })
      setJumpTo('')
    }
  }, [view, jumpTo, loading, selected])

  useEffect(() => {
    const syncView = () => setHash(window.location.hash)
    window.addEventListener('hashchange', syncView)
    return () => window.removeEventListener('hashchange', syncView)
  }, [])

  function navigate(next: View) {
    window.location.hash = viewHashes[next]
    setHash(viewHashes[next])
  }

  function openSourceRow(filingId: string, row: number) {
    const key = `${filingId}-${row}`
    setSearch(filingId)
    setMember('')
    setAction('')
    setTradeYear('')
    setAssetClass('')
    setPage(0)
    setSelectedKey(key)
    setJumpTo(key)
    navigate('transactions')
  }

  function clearTransactionFilters() {
    setReviewOrder('newest')
    setSearch('')
    setMember('')
    setAction('')
    setTradeYear('')
    setAssetClass('')
    resetPage()
  }

  function resetPage() {
    setPage(0)
    setSelectedKey('')
  }

  function changePage(next: number) {
    setPage(next)
    setSelectedKey('')
    document.getElementById('transactions-heading')?.focus()
  }

  const activeFilters = Boolean(search || member || action || assetClass || tradeYear)
  const inDisclosures = view === 'transactions' || view === 'sources'
  const error = metaError || (needsVault && vaultError) || (view === 'transactions' && rowError)
  const argusMode = view === 'argus' ? 'ask' : view === 'argusJobs' ? 'jobs' : view === 'argusLog' ? 'log' : view === 'argusWatch' ? 'watch' : null
  const workspace = argusMode ? 'argus' : view === 'sources' ? 'vault' : view === 'network' ? networkMode === 'rankings' ? 'influence' : 'nexus' : view

  return (
    <InspectorProvider index={vault} onNeedIndex={() => setInspectorNeedsIndex(true)} onOpenTrade={openSourceRow} onOpenNetwork={target => {
      if (target.type === 'member' && target.member.bioguide) {
        const id = `member:${target.member.bioguide}`
        setNexusSelection(previous => ({ year:previous.year, focus:id,active:id,trail:[id] }))
        setNetworkSubject({name:target.member.name,district:target.member.district ?? '',mapId:id})
        navigate('network')
      }
    }}>
    <div className={`app-shell ${workspace}-shell`}>
      <header className="sidebar">
        <div className="brand">
          <img className="brand-mark" src="/brand/capitol-handshake-photo.png" width={54} height={54} alt="" />
          <div><div className="brand-name">CAPITOL <strong>INTEL</strong></div><div className="brand-subtitle">PUBLIC RECORDS TERMINAL</div></div>
        </div>

        <nav className="main-nav" aria-label="Primary navigation">
          <button className={inDisclosures ? 'nav-item active' : 'nav-item'} aria-current={inDisclosures ? 'true' : undefined} onClick={() => navigate('transactions')}>
            <Icon name="grid" /> <span>Disclosures</span>
          </button>
          <button className={view === 'network' ? 'nav-item active' : 'nav-item'} aria-current={view === 'network' ? 'page' : undefined} onClick={() => navigate('network')}>
            Network
          </button>
          <button className={view === 'thread' ? 'nav-item active' : 'nav-item'} aria-current={view === 'thread' ? 'page' : undefined} onClick={() => navigate('thread')}>
            THREAD Board
          </button>
          <button className={view === 'lab' ? 'nav-item active' : 'nav-item'} aria-current={view === 'lab' ? 'page' : undefined} onClick={() => navigate('lab')}>Research Lab</button>
          <button className={argusMode ? 'nav-item active' : 'nav-item'} aria-current={argusMode ? 'page' : undefined} onClick={() => navigate('argus')}>
            ARGUS Assistant
          </button>
        </nav>

        <ActivityButton />
        <div className="sidebar-status">
          <div className="status-top"><span className="status-dot" /> HISTORICAL ARCHIVE</div>
          <p>Official House transaction reports, saved for local review.</p>
          <div className="status-rule" />
          <div className="status-source"><Icon name="shield" size={16} /> Source links on every record</div>
        </div>
      </header>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumbs">RESEARCH DESK <span>/</span> {argusMode ? 'LOCAL ASSISTANT' : view === 'thread' ? 'INVESTIGATIONS' : view === 'lab' ? 'QUANTITATIVE RESEARCH' : view === 'network' ? 'RELATIONSHIP MAP' : 'HOUSE DISCLOSURES'}</div>
          <div className="topbar-right"><span className="live-indicator" /> LOCAL DATA <span className="topbar-separator" /> {view === 'network' && networkMode === 'rankings' ? '2023–2025' : overview?.archive_label.toUpperCase() ?? 'ARCHIVE'}</div>
        </header>

        <div className="content-wrap">
          {inDisclosures && <nav className="disclosures-nav" aria-label="Disclosures views">
            <a href={viewHashes.transactions} aria-current={view === 'transactions' ? 'page' : undefined}>Trades</a>
            <a href={viewHashes.sources} aria-current={view === 'sources' ? 'page' : undefined}>Filings &amp; Coverage</a>
          </nav>}
          {view === 'transactions' && <>
          <TransactionsHero brief={eventsView?undefined:overview?.purchase_brief} onOpen={openSourceRow} />

          <nav className="disclosures-record-mode" aria-label="Disclosure records"><a href="#transactions" aria-current={!eventsView?'page':undefined}>Original source archive</a><a href="#transactions?records=events" aria-current={eventsView?'page':undefined}>Reconciled events · Hugging Face</a></nav>
          {!eventsView && <>
          <section className="metric-grid" aria-label="Archive overview">
            <Metric label="TRANSACTIONS" value={overview?.transaction_count ?? '—'} note="Preserved filing rows" />
            <Metric label="IMPORTED FILINGS" value={overview?.filing_count ?? '—'} note="Official House PTRs" />
            <Metric label="REPORTING MEMBERS" value={overview?.member_count ?? '—'} note="With imported rows" />
            <Metric label="LATEST TRADE" value={formatDate(overview?.latest_trade_date ?? null)} note="Transaction date" compact />
          </section>

          <CommandCenter compact />

          <div className="coverage-note"><span className="coverage-line" /><span>{overview?.coverage_note ?? 'Loading archive coverage…'} Amounts are reported ranges.</span><span className="coverage-end">ARCHIVE / NOT LIVE</span></div>

          </>}
          </>}

          {error && <div className="error-banner" role="alert">{error}. Check that the local service is running.</div>}

          {eventsView && <EventResearch key={displayHash} initialEvent={routeQuery.get('event')??''} initialAsOf={routeQuery.get('asof')??'2025-12-31'}/>}
          <ArgusAssistant mode={argusMode} onOpen={openSourceRow} initialQuestion={argusMode === 'ask' ? routeQuery.get('q')?.slice(0, 2000) ?? '' : ''}
            reviewId={argusMode === 'jobs' ? routeQuery.get('job') ?? '' : ''} focusNote={argusMode === 'log' ? (routeQuery.get('answer') ?? routeQuery.get('note') ?? '').slice(0,100) : ''} savedQuery={(routeQuery.get('q') ?? '').slice(0,200)} savedPage={savedOffset(routeQuery.get('offset'))} coverage={overview ? {
            rows: overview.transaction_count, imported: overview.filing_count, indexed: overview.indexed_filings,
          } : null} />
          {routeIssue ? <section className="error-banner" role="alert"><p>{routeIssue.message}</p><a href={routeIssue.href}>{routeIssue.label}</a></section> : argusMode ? null : eventsView ? null : view === 'lab' ? (
            <ResearchLab key={routeQuery.get('run') ?? 'latest'} runId={routeQuery.get('run')?.match(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i)?.[0]} onOpen={openSourceRow} />
          ) : view === 'thread' ? (
            <ThreadDesk key={displayHash} index={vault} caseId={threadCase} settings={routeQuery.has('settings')} onOpen={openSourceRow} transfer={{eventId:routeQuery.get('event')?.slice(0,120),asOf:routeQuery.get('asof')??undefined, note: researchNote,
              filing: Number.isSafeInteger(threadRow) && threadRow > 0 ? threadFiling : '', row: threadRow,
              group: threadGroup, year: threadYear ? Number(threadYear) : undefined,
              priorCase: routeQuery.get('prior')?.match(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i)?.[0],
              topic: routeQuery.get('topic')?.slice(0, 420) }} />
          ) : view === 'network' ? (
            <Suspense fallback={<p role="status">Loading Network…</p>}><NetworkWorkspace index={vault} mode={networkMode} selection={nexusSelection} onSelect={setNexusSelection}
              subject={networkSubject} onSubject={setNetworkSubject} onOpen={openSourceRow} /></Suspense>
          ) : view === 'transactions' ? (
            <div className="workspace-grid">
              <section className="panel table-panel" aria-labelledby="transactions-heading">
                <div className="panel-heading">
                  <div><div className="section-eyebrow">RECORD EXPLORER</div><h2 id="transactions-heading" tabIndex={-1}>Disclosed transactions</h2></div>
                  <span className="result-count">{visibleTransactions.length.toLocaleString()} RECORD{visibleTransactions.length === 1 ? '' : 'S'}</span>
                </div>
                <div className="filter-bar">
                  <label className="search-field"><Icon name="search" size={17} /><span className="sr-only">Search transactions</span><input value={search} onChange={(event) => { setSearch(event.target.value); resetPage() }} placeholder="Asset, ticker, member, or filing ID" /></label>
                  <div className="filter-controls">
                    <Icon name="filter" size={16} />
                    <label className="sr-only" htmlFor="review-order">Sort transactions</label>
                    <select id="review-order" value={reviewOrder} onChange={event=>{setReviewOrder(event.target.value);resetPage()}}><option value="newest">Newest trades</option><option value="priority" disabled={!reviewScores}>Highest Suspicious Factor</option></select>
                    <label className="sr-only" htmlFor="asset-class-filter">Asset class</label>
                    <select id="asset-class-filter" value={assetClass} onChange={event => { setAssetClass(event.target.value as AssetClass | ''); resetPage() }}>
                      <option value="">All asset classes</option>
                      {assetClasses.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
                    </select>
                    <label className="sr-only" htmlFor="member-filter">Member</label>
                    <select id="member-filter" value={member} onChange={event => { setMember(event.target.value); resetPage() }}>
                      <option value="">All members</option>
                      {[...new Set(filings.map(filing => filing.member_name))].sort().map(name => (
                        <option key={name} value={name}>{name.replace('Hon. ', '')}</option>
                      ))}
                    </select>
                    <label className="sr-only" htmlFor="action-filter">Action</label>
                    <select id="action-filter" value={action} onChange={event => { setAction(event.target.value); resetPage() }}>
                      <option value="">All activity</option>
                      <option value="Purchase">Purchases</option>
                      <option value="Sale">Sales</option>
                      <option value="Exchange">Exchanges</option>
                    </select>
                    <label className="sr-only" htmlFor="trade-year-filter">Trade year</label>
                    <select id="trade-year-filter" value={tradeYear} onChange={event => { setTradeYear(event.target.value); resetPage() }}>
                      <option value="">All trade years</option>
                      {overview?.trade_years.map(year => <option key={year}>{year}</option>)}
                    </select>
                  </div>
                </div>
                {(reviewOrder==='priority' || reviewError) && <p className="review-score-status" role="status">{reviewError?'Review scores unavailable. Other archive views remain available.':'Sorted by an unvalidated research heuristic. Scores are not probabilities or findings of misconduct; unscored rows appear last.'}</p>}
                <div className="table-scroll-hint">← SCROLL TO EXPLORE RECORDS →</div>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>ASSET / SECURITY</th><th>REPORTING MEMBER</th><th>ACTIVITY</th><th>TRADE DATE</th><th>DISCLOSED RANGE</th><th><span className="sr-only">Source</span></th></tr></thead>
                    <tbody>
                      {visibleTransactions.slice(pageStart, pageStart + pageSize).map((row) => {
                        const asset = classifyAsset(row)
                        const key = `${row.filing_id}-${row.row_number}`
                        return <tr key={key} className={selected && `${selected.filing_id}-${selected.row_number}` === key ? 'selected-row' : ''}>
                          <td>
                            <button className="asset-button" onClick={() => setSelectedKey(key)}>
                              <span className="asset-symbol">{row.ticker ?? row.asset_type_code}</span>
                              <span className="asset-text">
                                <strong>{row.asset_name}</strong>
                                {reviewOrder==='priority' && <small className="review-score-pill">Suspicious Factor {reviewScores?.[`${row.filing_id}:${row.row_number}`] ?? '—'}{reviewScores?.[`${row.filing_id}:${row.row_number}`]!=null?'/100':''}</small>}
                                <small className="asset-row-class">
                                  {asset.label}{asset.annotation && <> · {asset.annotation.subtype}</>}
                                </small>
                                <small>{row.asset_type_code} · Filing {row.filing_id} / row {row.row_number}</small>
                              </span>
                            </button>
                          </td>
                          <td><div className="member-name"><MemberLink member={{name:row.member_name.replace('Hon. ', ''),district:row.state_district,source:row.source_url}} /></div><div className="member-district">{row.state_district}</div></td>
                          <td><span className={`action-badge ${row.action.toLowerCase()}`}><span />{row.action}</span></td>
                          <td className="date-cell">{formatDate(row.trade_date)}</td>
                          <td className="amount-cell">{money.format(row.amount_min_usd)} <span>–</span> {money.format(row.amount_max_usd)}</td>
                          <td><a className="row-source" href={row.source_url} target="_blank" rel="noreferrer" aria-label={`Open original filing ${row.filing_id}`}><Icon name="arrow" size={15} /></a></td>
                        </tr>
                      })}
                      {!loading && visibleTransactions.length === 0 && <tr><td colSpan={6}><div className="empty-state">No matching transactions.{activeFilters && <button onClick={clearTransactionFilters}>Clear filters</button>}</div></td></tr>}
                    </tbody>
                  </table>
                </div>
                <div className="panel-footer"><span>Rows are shown as filed. Repeated transactions remain separate.</span></div>
                {pageCount > 0 && <nav className="archive-pagination" aria-label="Transaction pages">
                  <button type="button" disabled={loading || currentPage === 0} onClick={() => changePage(currentPage - 1)}>Previous</button>
                  <span role="status">{loading ? 'Updating…' : `Page ${currentPage + 1} of ${pageCount}`}</span>
                  <button type="button" disabled={loading || currentPage >= pageCount - 1} onClick={() => changePage(currentPage + 1)}>Next</button>
                </nav>}
              </section>

              <aside className="panel detail-panel" aria-label="Selected transaction details">
                <div className="detail-heading"><div className="section-eyebrow">RECORD DETAIL</div><span className="detail-index">{selected ? `#${selected.filing_id}.${String(selected.row_number).padStart(2, '0')}` : '—'}</span></div>
                {selected ? <>
                  <div className="detail-symbol">{selected.ticker ?? selected.asset_type_code}</div>
                  <h2 id="selected-record" tabIndex={-1}>{selected.asset_name}</h2>
                  <div className="detail-member">Reported by <MemberLink member={{name:selected.member_name.replace('Hon. ', ''),district:selected.state_district,source:selected.source_url}} /> <span>·</span> {selected.state_district}</div>
                  <ReviewRadar key={`${selected.filing_id}:${selected.row_number}`} filing={selected.filing_id} row={selected.row_number} />
                  <div className="detail-divider" />
                  <dl className="detail-list">
                    <div><dt>Transaction</dt><dd>{selected.action}</dd></div>
                    <div><dt>Trade date</dt><dd>{formatDate(selected.trade_date)}</dd></div>
                    <div><dt>Notification date</dt><dd>{formatDate(selected.notification_date)}</dd></div>
                    <div><dt>Reported amount</dt><dd>{money.format(selected.amount_min_usd)} – {money.format(selected.amount_max_usd)}</dd></div>
                    <div><dt>Owner code</dt><dd>{selected.owner_code ?? 'Not stated'}</dd></div>
                    <div><dt>Asset class</dt><dd>{selectedAsset?.label}</dd></div>
                    {selectedAsset?.annotation && <div><dt>Subtype</dt><dd>
                      {selectedAsset.annotation.subtype}
                      {selectedAsset.annotation.source && <> · <a className="asset-code-link" href={selectedAsset.annotation.source} target="_blank" rel="noreferrer">Label source ↗</a></>}
                    </dd></div>}
                    <div><dt>House code (as filed)</dt><dd>
                      <a className="asset-code-link" href={houseAssetCodes} target="_blank" rel="noreferrer">{assetTypeLabel(selected.asset_type_code)} ↗</a>
                    </dd></div>
                  </dl>
                  {(selected.description || selected.comments) && <div className="filing-notes"><div className="section-eyebrow">FILING NOTES</div>{selected.description && <p>{selected.description}</p>}{selected.comments && <p>{selected.comments}</p>}</div>}
                  <div className="detail-divider" />
                  <SourceTrace
                    selected={selected}
                    filing={selectedFiling}
                    rows={visibleTransactions.filter(row => row.filing_id === selected.filing_id)}
                    onSelect={row => setSelectedKey(`${row.filing_id}-${row.row_number}`)}
                  />
                  <p className="detail-disclaimer">A reported transaction alone does not establish intent, profit, or misconduct.</p>
                </> : <p className="detail-placeholder">Select a transaction to inspect its source record.</p>}
              </aside>
            </div>
          ) : (
            <FilingsCoverage key={focusedFiling} index={vault} filingId={focusedFiling} onOpen={openSourceRow} />
          )}
          <footer className="page-footer"><span>CAPITOL INTEL <b>·</b> PUBLIC RECORDS RESEARCH</span><span>{overview?.archive_label ?? 'House'} filing archive <b>·</b> No live market feed</span></footer>
        </div>
      </main>
      {activityOpen && <ActivityPanel initialTab={hash.includes('automation') || hash === '#thread?settings' ? 'automation' : 'overview'} onClose={() => { window.location.hash = lastWorkspace; setHash(lastWorkspace) }} />}
    </div>
    </InspectorProvider>
  )
}

function SourceTrace({ selected, filing, rows, onSelect }: {
  selected: Transaction
  filing?: Filing
  rows: Transaction[]
  onSelect: (row: Transaction) => void
}) {
  const orderedRows = [...rows].sort((a, b) => a.row_number - b.row_number)
  const totalRows = filing?.transaction_count

  return (
    <section className="trace" aria-label="Filing trace">
      <div className="trace-sheet">
        <header className="trace-heading">
          <Icon name="file" size={21} />
          <h3>House filing <span>{selected.filing_id}</span></h3>
        </header>
        <p className="trace-caption">
          Transaction rows
          {totalRows !== undefined && rows.length < totalRows && <span>{rows.length} of {totalRows} visible</span>}
        </p>
        <div className="trace-rows" role="group" aria-label="Select a filing row">
          {orderedRows.map(row => (
            <button
              key={row.row_number}
              aria-label={`Row ${row.row_number}, ${row.asset_name}`}
              aria-pressed={selected.row_number === row.row_number}
              onClick={() => onSelect(row)}
            >
              {String(row.row_number).padStart(2, '0')}
            </button>
          ))}
        </div>
        <ul className="trace-outputs" aria-label="Filing links">
          <li><SourceLink source={{title:`House filing ${selected.filing_id}`,url:selected.source_url,filingId:selected.filing_id,row:selected.row_number,sha256:selected.source_sha256}}>Inspect source document ↗</SourceLink></li>
          {filing?.cached_pdf_url && <li><a href={filing.cached_pdf_url} target="_blank" rel="noreferrer">Local PDF <span aria-hidden="true">↗</span></a></li>}
          <li><a href={`${viewHashes.sources}/${selected.filing_id}`}>View in filing index <span aria-hidden="true">→</span></a></li>
          <li><a href={`#thread?filing=${selected.filing_id}&row=${selected.row_number}`}>Investigate in THREAD <span aria-hidden="true">→</span></a></li>
        </ul>
      </div>
      <details className="trace-hash">
        <summary>File fingerprint (SHA-256)</summary>
        <code>{selected.source_sha256}</code>
      </details>
    </section>
  )
}

function Metric({ label, value, note, compact = false }: { label: string; value: string | number; note: string; compact?: boolean }) {
  return <div className="metric-card"><div className="metric-label">{label}<span className="metric-corner" /></div><div className={compact ? 'metric-value compact' : 'metric-value'}>{value}</div><div className="metric-note">{note}</div></div>
}

function TransactionsHero({ brief, onOpen }: {
  brief?: Overview['purchase_brief']; onOpen: (filing: string, row: number) => void
}) {
  return <section className="transactions-hero" aria-labelledby="page-title">
    <div className="transactions-hero-copy">
      <p className="transactions-hero-label">House trade disclosures</p>
      <h1 id="page-title">Power moves.<br /><em>Paper trails.</em></h1>
    </div>
    {brief ? <aside className="transactions-trade-brief">
        <p className="transactions-hero-label">{brief.year} trade brief</p>
        <p className="transactions-hero-intro"><strong>{brief.ticker}</strong> appeared in {brief.filings.length} filings reporting {brief.purchases} purchases. That was the highest filing count among stock tickers bought in {brief.year} in the searchable House archive.</p>
        <details className="brief-filings"><summary>Inspect the {brief.filings.length} filings</summary>
          <ul>{brief.filings.map(filing => <li key={filing.filing_id}>
            <button onClick={() => onOpen(filing.filing_id, filing.row)}>{filing.member.replace(/^Hon\. /, '')} · {formatDate(filing.date)} <small>#{filing.filing_id} ↗</small></button>
          </li>)}</ul>
        </details>
        <a className="transactions-hero-link" href={`#argus?q=${encodeURIComponent(`Which members reported buying ${brief.ticker} in ${brief.year}?`)}`}>Ask ARGUS about {brief.ticker} ↗</a>
      </aside> : null}
    <span className="transactions-art-caption">Fictional editorial artwork</span>
  </section>
}
