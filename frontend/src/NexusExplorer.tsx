import { MemberLink, OrganizationLink, SourceLink } from './InspectorContext'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { VaultIndex } from './FilingsCoverage'
import { buildNexus, focusNexus, nodeKinds, overviewNexus, summarizeNexusNode, type GraphNode } from './nexusGraph'
import { MemberRoster, memberProfile } from './MemberDossier'
import { memberDirectory } from './memberDirectory'
import { NexusMap } from './NexusMap'
import { request } from './argusShared'
import './nexus.css'

export type NexusSelection = { focus: string; active: string; trail?: string[]; year?: number }
const OVERVIEW_SIZE = 6
const ANALYSIS_PAGE = 3

type PairMember = { id: string; name: string; district: string; filing_id: string; security_count: number; identity_sources: string[] }
type PairSummary = { members: PairMember[]; overlap: number; expected: number; p_value: number; adjusted_p: number }
type AnalyzedPair = PairSummary & { shared_assets: { id: string; name: string; ticker: string; evidence: { filing_id: string; row: number; trade_date: string; url: string }[] }[] }
type AnalysisPage = {
  status: 'evaluated' | 'insufficient-data' | 'too-many-identities'; member_count: number; security_count: number;
  rows_scanned: number; eligible_rows: number; ambiguous_identity_rows: number; pair_count: number; below_threshold: number; threshold: number;
  method: string; limitations: string; strongest: PairSummary | null; pairs: AnalyzedPair[]; offset: number;
}

const count = new Intl.NumberFormat('en-US')
const decimals = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })
const probability = (value: number) => value === 0 ? '< 1e−308' : value < .001 ? value.toExponential(2) : value.toPrecision(3)

function NetworkAnalysis({ year, onFocus }: { year: number; onFocus: (filingId: string) => void }) {
  const [page, setPage] = useState<AnalysisPage | null>(null)
  const [offset, setOffset] = useState(0)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    request<AnalysisPage>(`/api/nexus/analysis?year=${year}&offset=${offset}&limit=${ANALYSIS_PAGE}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) { setError(''); setPage(result) } })
      .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Analysis unavailable.') })
    return () => controller.abort()
  }, [year, offset])
  const strongest = page?.strongest

  return <details className="nexus-analysis">
    <summary><strong>Network analysis</strong><span>
      {page?.status === 'evaluated' ? `${count.format(page.pair_count)} pairs tested · ${count.format(page.below_threshold)} below ${Math.round(100 * page.threshold)}% adjusted p`
        : page ? 'Analysis unavailable for this sample' : error ? 'Analysis unavailable' : 'Testing overlap in reported securities…'}
      {strongest && <> · {strongest.members.map(member => member.name).join(' and ')} shared {strongest.overlap}</>}
    </span></summary>
    <div className="nexus-analysis-body">
      {error && <p role="alert">{error}</p>}
      {!page && !error && <p role="status">Preparing the selected filing index year…</p>}
      {page && <>
        <p>{year} filing index · {count.format(page.member_count)} reporting identities · {count.format(page.security_count)} reconciled securities · {count.format(page.eligible_rows)} usable of {count.format(page.rows_scanned)} imported rows.</p>
        {page.ambiguous_identity_rows > 0 && <p>{page.ambiguous_identity_rows} rows have unresolved names and were excluded.</p>}
        {page.status === 'insufficient-data' && <p>At least two reporting identities with usable listed securities are required.</p>}
        {page.status === 'too-many-identities' && <p>This index year exceeds the analysis capacity of 300 reporting identities.</p>}
        {page.pair_count > 0 && <>
          {page.offset !== offset && !error && <p role="status">Loading pairs…</p>}
          {page.pairs.map(pair => <details className="nexus-analysis-pair" key={pair.members.map(member => member.id).join('|')}>
            <summary><strong>{pair.members.map(member => member.name).join(' and ')}</strong>
              <span>{pair.overlap} shared · {decimals.format(pair.expected)} expected · Adjusted p {probability(pair.adjusted_p)}</span></summary>
            <div className="nexus-analysis-detail">
              <p>Raw p {probability(pair.p_value)}. The expected overlap uses each member’s number of distinct reported securities.</p>
              <div className="nexus-analysis-members">
                {pair.members.map(member => <button type="button" key={member.id} onClick={() => onFocus(member.filing_id)}>
                  {member.name} · {member.district} · {member.security_count} securities <span aria-hidden="true">↗</span>
                </button>)}
              </div>
              {pair.members.some(member => member.identity_sources.length > 0) && <p className="nexus-analysis-identity">
                {pair.members.flatMap(member => member.identity_sources.map((url, index) =>
                  <a href={url} key={url} target="_blank" rel="noreferrer">{member.name} · Name source {index + 1} ↗</a>))}
              </p>}
              <ul aria-label="Shared securities and filings">
                {pair.shared_assets.map(asset => <li key={asset.id}>
                  <strong>{asset.ticker} · {asset.name}</strong>
                  <div>{asset.evidence.map((record, i) => <a key={record.filing_id + ':' + record.row} href={record.url} target="_blank" rel="noreferrer"
                    aria-label={`Original House filing ${record.filing_id}, row ${record.row} for ${pair.members[i].name}`}>
                    {pair.members[i].name} · #{record.filing_id} row {record.row} ↗
                  </a>)}</div>
                </li>)}
              </ul>
              {!pair.shared_assets.length && <p>These reporting identities share no reconciled securities in this index year.</p>}
            </div>
          </details>)}
          {page.pair_count > ANALYSIS_PAGE && <div className="nexus-analysis-pages" aria-label="Pair results pages">
            <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - ANALYSIS_PAGE))}>Previous pairs</button>
            <button type="button" disabled={offset + ANALYSIS_PAGE >= page.pair_count} onClick={() => setOffset(offset + ANALYSIS_PAGE)}>Next pairs</button>
          </div>}
        </>}
        <p><strong>{page.method}</strong> {page.limitations}</p>
      </>}
    </div>
  </details>
}

function NexusSearch({ nodes, onOpen }: { nodes: GraphNode[]; onOpen: (id: string) => void }) {
  const [query, setQuery] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const term = query.toLowerCase().trim().replace(/^#(?=\d)/, '')
  const matches = useMemo(() => {
    if (!term) return []
    const words = term.split(/\s+/)
    return nodes.flatMap(node => {
      const label = node.label.toLowerCase().replace(/^#(?=\d)/, '')
      const detail = node.detail.toLowerCase()
      const target = `${label} ${detail} ${nodeKinds[node.kind].toLowerCase()}`
      if (!words.every(word => target.includes(word))) return []
      return [{ node, rank: label === term || detail === term ? 0 : label.startsWith(term) || detail.startsWith(term) ? 1 : 2 }]
    }).sort((a, b) => a.rank - b.rank || a.node.label.localeCompare(b.node.label)).slice(0, 10)
  }, [nodes, term])

  function open(id: string) {
    setQuery('')
    onOpen(id)
  }

  return <form role="search" className="nexus-picker nexus-search" aria-label="Search the network"
    onSubmit={event => { event.preventDefault(); if (matches[0]) open(matches[0].node.id) }}
    onKeyDown={event => { if (event.key === 'Escape') { setQuery(''); input.current?.focus() } }}>
    <label htmlFor="nexus-search-field">Find on the map</label>
    <input id="nexus-search-field" type="search" placeholder="Member, ticker, filing ID…" autoComplete="off"
      value={query} ref={input} onChange={event => setQuery(event.target.value)} />
    {term && <div className="nexus-search-results">
      {matches.length ? matches.map(({ node }) => <button type="button" key={node.id} onClick={() => open(node.id)}>
        <strong>{node.label}</strong>
        <small>{nodeKinds[node.kind]}{node.detail && ` · ${node.detail}`}</small>
      </button>) : <p role="status">No matching entities in this index year.</p>}
    </div>}
  </form>
}

export function NexusExplorer({ index, selection, onSelect: updateSelection, onOpen, embedded = false, unavailableMember = false }: {
  index: VaultIndex
  embedded?: boolean
  unavailableMember?: boolean
  selection: NexusSelection
  onSelect: (selection: NexusSelection) => void
  onOpen: (filingId: string, row: number) => void
}) {
  const year = selection.year ?? index.indices.at(-1)?.year
  const onSelect = useCallback((next: NexusSelection) => updateSelection({ ...next, year }), [updateSelection, year])
  const records = useMemo(() => index.records.filter(record => record.index_year === year), [index, year])
  const graph = useMemo(() => buildNexus({ ...index, records }, memberDirectory), [index, records])
  const focus = graph.nodes.get(selection.focus)
  const trail = selection.trail ?? (focus ? [focus.id] : [])
  const selectedId = selection.active || focus?.id || ''
  const [sharedLimit, setSharedLimit] = useState(OVERVIEW_SIZE)
  const [expandedFocus, setExpandedFocus] = useState('')
  const [expandedFiling, setExpandedFiling] = useState('')
  const [wide, setWide] = useState(false)
  const showRelated = Boolean(focus && expandedFocus === focus.id)
  const memberFilings = useMemo(() => focus?.kind === 'member'
    ? (graph.connected.get(focus.id) ?? []).flatMap(edge => edge.to.kind === 'filing' ? [edge.to] : [])
      .sort((a, b) => b.detail.localeCompare(a.detail) || b.label.localeCompare(a.label)) : [], [graph, focus])
  const filingToExpand = showRelated ? memberFilings.find(filing => filing.id === expandedFiling) ?? memberFilings[0] : undefined
  const filingConnections = useMemo(() => filingToExpand
    ? (graph.connected.get(filingToExpand.id) ?? []).filter(edge => edge.from.id === filingToExpand.id && edge.to.kind === 'asset')
    : [], [graph, filingToExpand])
  const view = useMemo(() => {
    if (!focus) return overviewNexus(graph, sharedLimit)
    const direct = focusNexus(graph, focus, showRelated && focus.kind !== 'member')
    if (!filingConnections.length) return direct
    return { ...direct, nodes: [...direct.nodes, ...filingConnections.map(edge => edge.to)],
             edges: new Map([...direct.edges, ...filingConnections.map(edge => [edge.id, edge] as const)]) }
  }, [graph, focus, showRelated, sharedLimit, filingConnections])
  const searchableNodes = useMemo(() => [...graph.nodes.values()], [graph.nodes])
  const { edges, rows } = view
  const [touring, setTouring] = useState(false)
  const returnToGraph = useRef(false)
  const previousProfile = useRef(selection.active)

  const nextProfile = useCallback(() => {
    const options = graph.members.filter(candidate => candidate.id !== (previousProfile.current || focus?.id))
    const next = options[Math.floor(Math.random() * options.length)]
    if (!next) return
    previousProfile.current = next.id
    onSelect({ focus: next.id, active: next.id, trail: [next.id] })
  }, [graph, focus, onSelect])

  useEffect(() => {
    if (!touring) return
    const timer = window.setInterval(nextProfile, 7500)
    return () => window.clearInterval(timer)
  }, [touring, nextProfile])

  useEffect(() => {
    if (returnToGraph.current) {
      returnToGraph.current = false
      document.getElementById('nexus-graph')?.focus({ preventScroll: true })
    }
  }, [focus])

  const edge = edges.get(selectedId)
  const node = view.nodes.find(item => item.id === selectedId)
  const active = edge?.id ?? node?.id ?? ''
  const profile = useMemo(() => node ? summarizeNexusNode(node, graph) : undefined, [node, graph])
  const person = memberProfile(node)
  const shownRows = edge?.rows ?? rows
  const nearby = focus ? view.nodes.filter(item => item.id !== focus.id) : []
  const sourceEdges = edge ? [edge] : focus ? (graph.connected.get(focus.id) ?? []) : []
  const references = sourceEdges.flatMap(link => link.sources.map(source => ({ ...source, edgeId: link.id })))
  const filingsInReview = records.filter(record => record.status === 'Needs review').length
  const importedFilings = records.filter(record => record.status === 'Imported').length
  const listedAssets = graph.sharedAssets.slice(0, sharedLimit)
  const tradePeriod = year ? ` with trade dates in ${year}` : ''
  const argusQuestion = node?.kind === 'member' ? `Which transactions did ${node.label} report${tradePeriod}?`
    : node?.kind === 'asset' ? `Which members reported trading ${node.detail ? node.detail : node.label}${tradePeriod}?` : ''

  function follow(id: string, restoreGraphFocus = false) {
    setTouring(false)
    previousProfile.current = id
    if (id !== focus?.id) { setExpandedFocus(''); setExpandedFiling('') }
    if (!graph.nodes.has(id)) {
      onSelect({ focus: '', active: '', trail: [] })
      return
    }
    if (id === focus?.id) {
      onSelect({ focus: id, active: id, trail })
      return
    }
    returnToGraph.current = restoreGraphFocus
    const previous = trail.indexOf(id)
    const nextTrail = previous >= 0 ? trail.slice(0, previous + 1) : [...trail, id]
    onSelect({ focus: id, active: id, trail: nextTrail })
  }

  function choose(id: string) {
    if (graph.nodes.has(id)) {
      follow(id, Boolean(document.activeElement?.closest('#nexus-graph')))
      return
    }
    setTouring(false)
    onSelect({ focus: focus?.id ?? '', active: edge?.id === id ? focus?.id ?? '' : id, trail })
  }

  function toggleTour() {
    if (!touring) nextProfile()
    setTouring(!touring)
  }

  if (unavailableMember) return <section className="nexus network-missing-map" aria-label="Map index selection">
    <label className="nexus-picker nexus-year">Index year<select value={year} onChange={event => updateSelection({ year: Number(event.target.value), focus: '', active: '', trail: [] })}>
      {index.indices.map(item => <option key={item.year} value={item.year}>{item.year}</option>)}
    </select></label>
  </section>
  return <section className="nexus" aria-labelledby="nexus-title">
    <header className="nexus-header">
      <div>
        <div className="nexus-section-label">HOUSE DISCLOSURE NETWORK</div>
        {embedded ? <h2 id="nexus-title">NEXUS <em>map</em></h2> : <h1 id="nexus-title">NEXUS <em>Explorer</em></h1>}
      </div>
      <div className="nexus-search-controls">
        <label className="nexus-picker nexus-year">
          Index year
          <select value={year} onChange={event => {
            setTouring(false)
            setSharedLimit(OVERVIEW_SIZE)
            setExpandedFocus('')
            setExpandedFiling('')
            updateSelection({ year: Number(event.target.value), focus: '', active: '', trail: [] })
          }}>
            {index.indices.map(item => <option key={item.year}>{item.year}</option>)}
          </select>
        </label>
        <NexusSearch key={year} nodes={searchableNodes} onOpen={id => follow(id, true)} />
      </div>
    </header>

    {graph.members.length > 0 && <MemberRoster members={graph.members} active={focus?.kind === 'member' ? focus.id : undefined} onOpen={follow} />}

    {year && <NetworkAnalysis key={year} year={year} onFocus={filingId => {
      const member = graph.rows.find(row => row.record.filing_id === filingId)?.member
      if (member) {
        follow(member.id, true)
        document.getElementById('nexus-graph')?.scrollIntoView({ block: 'start' })
      }
    }} />}

    <nav className="nexus-breadcrumbs" aria-label="Network view history">
      {focus ? <button type="button" onClick={() => follow('')}>Network overview</button> : <strong>Network overview</strong>}
      {trail.map(id => <span key={id}>
        <span aria-hidden="true">›</span>
        {id === focus?.id
          ? <strong aria-current="location">{focus.label}</strong>
          : <button type="button" onClick={() => follow(id)}>{graph.nodes.get(id)?.label}</button>}
      </span>)}
      {focus && <button className="nexus-back" type="button" onClick={() => follow(trail.at(-2) ?? '')}>← Back one view</button>}
    </nav>

    {filingToExpand && <div className="nexus-filing-expansion">
      <label>Filing to expand <select value={filingToExpand.id} onChange={event => {
        setExpandedFiling(event.target.value)
        onSelect({ focus: focus?.id ?? '', active: focus?.id ?? '', trail })
      }}>
        {memberFilings.map(filing => <option value={filing.id} key={filing.id}>{filing.label} · {filing.detail}</option>)}
      </select></label>
      <span role="status">{filingConnections.length} reported {filingConnections.length === 1 ? 'asset' : 'assets'} from this filing. Direct links remain visible.</span>
    </div>}

    <div className={`nexus-workspace${wide ? ' nexus-workspace-wide' : ''}`}>
      <NexusMap key={focus?.id ?? year} view={view} focus={focus} active={active} evidence={edge?.rows}
        profile={profile} member={person} touring={touring} onSelect={choose} onInteract={() => setTouring(false)}
        onTour={toggleTour} onNextProfile={nextProfile} wide={wide} onToggleWide={() => setWide(!wide)}
        canShowRelated={focus?.kind === 'member' || focus?.kind === 'asset'} showRelated={showRelated}
        onToggleRelated={() => { setExpandedFocus(showRelated ? '' : focus?.id ?? ''); onSelect({ focus: focus?.id ?? '', active: focus?.id ?? '', trail }) }} />

      <aside id="nexus-evidence" className={person ? 'nexus-evidence has-member' : 'nexus-evidence'} aria-labelledby="nexus-evidence-title"
        onFocusCapture={() => setTouring(false)} onPointerDown={() => setTouring(false)}>
        <div className="nexus-evidence-heading">
          <h2 id="nexus-evidence-title" tabIndex={-1}>{person ? 'Member profile' : edge ? 'Connection evidence' : focus ? 'Connections' : 'Shared assets'}</h2>
          <p role="status">{edge ? `${edge.rows.length + edge.sources.length} evidence records` : focus
            ? `${view.edges.size} links on the map · ${rows.length} transaction rows` : `${graph.members.length} members · ${importedFilings} imported filings`}</p>
        </div>
        {profile && node && <section className="nexus-profile" aria-label="Selected profile">
          {person ? <div className="network-profile-summary"><h3>{person.name}</h3><p>{person.party} · {person.district}</p><MemberLink member={{name:person.name,district:person.district,bioguide:person.bioguide}}>Open member profile ↗</MemberLink></div> : <>
            <div className="nexus-profile-kind">{profile.kind} · Archive</div>
            <h3>{node.label}</h3>
            <p>{profile.summary}</p>
            {node.kind === 'member' && <MemberLink member={{name:node.label,district:node.detail}}>Inspect reported identity ↗</MemberLink>}
            {node.kind === 'group' && <OrganizationLink organization={{name:node.label,sources:references.map(source=>({title:source.type,url:source.url,excerpt:source.detail,kind:source.type}))}}>Open organization profile ↗</OrganizationLink>}
          </>}
          <dl className="nexus-profile-stats">
            {profile.stats.map(stat => <div key={stat.label}><dt>{stat.label}</dt><dd>{stat.value}</dd></div>)}
          </dl>
          {argusQuestion && <a className="nexus-ask-argus" href={`#argus?q=${encodeURIComponent(argusQuestion)}`}>Ask ARGUS about these trades ↗</a>}
        </section>}
        {edge && <div className="nexus-selection">
          <strong>{edge.from.label}</strong><span aria-hidden="true">↓</span><strong>{edge.to.label}</strong>
        </div>}
        {edge && <button className="nexus-clear" onClick={() => choose(edge.id)}>Clear selected link</button>}
        {nearby.length > 0 && (
          <details className="nexus-related" open={!person && !edge}>
            <summary>Explore related entities <span>{nearby.length}</span></summary>
            <div className="nexus-related-list">
              {nearby.map(item => <button type="button" key={item.id} onClick={() => follow(item.id)}>
                <small>{nodeKinds[item.kind]}</small>{item.label} <span aria-hidden="true">↗</span>
              </button>)}
            </div>
          </details>
        )}
        {references.length > 0 && (
          <details className="nexus-related" open={Boolean(edge) || focus?.kind === 'official' || focus?.kind === 'group'}>
            <summary>Connection sources <span>{references.length}</span></summary>
            <div className="nexus-source-links">
              {references.map((source, i) => <div key={source.edgeId + i}>
                <strong>{source.type}</strong>
                <p>{source.detail}</p>
                <SourceLink source={{title:source.type,url:source.url,excerpt:source.detail,kind:source.type}}>Inspect source ↗</SourceLink>
              </div>)}
            </div>
          </details>
        )}
        {!focus && !edge && <>
          <p className="nexus-network-guide">{listedAssets.length ? 'Ranked by distinct House members who reported the same asset. Select a ticker to see the filings.' : 'No shared assets were found in the imported filings for this index year.'}</p>
          {listedAssets.length > 0 && <ol className="nexus-shared-assets" aria-label="Most widely reported assets">
            {listedAssets.map(({ asset, memberCount }) => <li key={asset.id}>
              <button type="button" onClick={() => follow(asset.id)}>
                <span><strong>{asset.detail}</strong><small>{asset.label}</small></span>
                <span>{memberCount} members</span>
              </button>
            </li>)}
          </ol>}
          {graph.sharedAssets.length > OVERVIEW_SIZE && <button className="nexus-refocus" type="button"
            onClick={() => setSharedLimit(sharedLimit === OVERVIEW_SIZE ? OVERVIEW_SIZE * 2 : OVERVIEW_SIZE)}>
            {sharedLimit === OVERVIEW_SIZE ? 'Show more shared assets' : 'Show fewer shared assets'}
          </button>}
        </>}
        {shownRows.length > 0 && (focus || edge) && <h3 className="dossier-evidence-label">Transaction rows</h3>}
        {(focus || edge) && shownRows.length > 0 && <ul key={active}>
          {shownRows.map(({ record, transaction }) => <li key={record.filing_id + ':' + transaction.row_number}>
            <span className="nexus-row-ref">#{record.filing_id} · Row {transaction.row_number}</span>
            <button className="nexus-row" aria-label={`Open row ${transaction.row_number} of filing ${record.filing_id}: ${transaction.asset_name}`} onClick={() => onOpen(record.filing_id, transaction.row_number)}>
              {transaction.asset_name} <span aria-hidden="true">↗</span>
            </button>
            <div className="nexus-source">{record.name} · <SourceLink source={{title:`House filing ${record.filing_id}`,url:record.source_url,filingId:record.filing_id,row:transaction.row_number,sha256:record.sha256}}>Inspect source</SourceLink> · {' '}
              <a href={`#thread?filing=${record.filing_id}&row=${transaction.row_number}`}>Investigate in THREAD</a></div>
          </li>)}
        </ul>}
      </aside>
    </div>

    <p className="nexus-coverage">{year} filing index · {graph.rows.length.toLocaleString()} imported rows across {graph.members.length} members.
      {' '}{filingsInReview} filings still need review. <a href="#filings">Check archive coverage</a>.</p>
  </section>
}
