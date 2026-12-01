import { useMemo, useEffect, useState } from 'react'
import { NexusExplorer, type NexusSelection } from './NexusExplorer'
import { Influence, type InfluenceSnapshot } from './Influence'
import type { VaultIndex } from './FilingsCoverage'
import { memberDirectory } from './memberDirectory'
import { buildNexus } from './nexusGraph'
import { request } from './argusShared'
import { subjectFromMap, subjectFromRanking, type NetworkSubject } from './networkIdentity'
import './network.css'

export function NetworkWorkspace({ index, mode, selection, onSelect, subject, onSubject, onOpen }: {
  index: VaultIndex | null; mode: 'map' | 'rankings'; selection: NexusSelection
  onSelect: (selection: NexusSelection) => void; subject: NetworkSubject | null
  onSubject: (subject: NetworkSubject | null) => void; onOpen: (filing: string, row: number) => void
}) {
  const [snapshot, setSnapshot] = useState<InfluenceSnapshot | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [visitedRankings, setVisitedRankings] = useState(mode === 'rankings')
  useEffect(() => { if (mode === 'rankings') setVisitedRankings(true) }, [mode])
  useEffect(() => {
    const controller = new AbortController()
    request<InfluenceSnapshot>('/api/influence', { signal: controller.signal }).then(value => { setSnapshot(value); setError('') })
      .catch(reason => { if (!controller.signal.aborted) setError((reason as Error).message) })
    return () => controller.abort()
  }, [retry])
  const year = selection.year ?? index?.indices.at(-1)?.year
  const graph = useMemo(() => index ? buildNexus({ ...index, records: index.records.filter(record => record.index_year === year) }, memberDirectory) : null, [index, year])
  const profiles = useMemo(() => Object.values(memberDirectory), [])
  const people = snapshot?.members ?? {}

  useEffect(() => {
    const node = subject?.mapId ? graph?.nodes.get(subject.mapId) : undefined
    if (snapshot && node && !subject?.rankingId) {
      const resolved = subjectFromMap(node, profiles, snapshot.members ?? {})
      if (resolved.rankingId) onSubject(resolved)
    }
  }, [snapshot, graph, subject, profiles, onSubject])

  // Re-resolve against the selected index year; never substitute a district's successor.
  const currentSubject = subject?.rankingId && people[subject.rankingId] && snapshot && graph
    ? subjectFromRanking(subject.rankingId, people[subject.rankingId], profiles, graph.members)
    : subject
  const unavailable = mode === 'rankings' ? Boolean(snapshot && subject && !subject.rankingId) : Boolean(subject && graph && (!currentSubject?.mapId || !graph.nodes.has(currentSubject.mapId)))

  function selectMap(next: NexusSelection) {
    onSelect(next)
    if (next.year !== undefined && next.year !== year && subject) return
    const node = graph?.nodes.get(next.focus)
    if (node?.kind === 'member') onSubject(subjectFromMap(node, profiles, people))
    else if (next.focus !== selection.focus) onSubject(null)
  }
  function selectMember(id: string) {
    if (!id) { clear(); return }
    if (!people[id]) return
    const next = subjectFromRanking(id, people[id], profiles, graph?.members ?? [])
    onSubject(next)
    onSelect({ year, focus: next.mapId ?? '', active: next.mapId ?? '', trail: next.mapId ? [next.mapId] : [] })
  }
  function clear() { onSubject(null); onSelect({ year, focus: '', active: '', trail: [] }) }
  const mapSelection = currentSubject?.mapId && subject?.rankingId
    ? { ...selection, focus: currentSubject.mapId, active: selection.focus === currentSubject.mapId ? selection.active : currentSubject.mapId }
    : selection

  return <section className="network-workspace" aria-labelledby="network-title">
    <header className="network-header"><div><p>PEOPLE · ORGANIZATIONS · DOCUMENTED CONNECTIONS</p><h1 id="network-title">Network</h1></div>
      <nav className="network-views" aria-label="Network views">
        <a href="#network?view=map" aria-current={mode === 'map' ? 'page' : undefined}>Map</a>
        <a href="#network?view=rankings" aria-current={mode === 'rankings' ? 'page' : undefined}>Rankings</a>
      </nav>
    </header>
    <p className="network-period">Map: {year ?? 'loading'} filing index · Rankings: 2023–2025 campaign records. Year filters apply separately.</p>
    {subject && <div className="network-context"><span>Member focus <strong>{currentSubject?.name ?? subject.name}</strong> · {subject.district}</span><button type="button" onClick={clear}>Clear member</button></div>}
    {unavailable && <p className="network-notice" role="status">{mode === 'map'
      ? `No verified matching disclosure-map identity is available for this member in the ${year} index. Choose another index year or clear the member to explore the full map.`
      : 'This map identity has no verified match in the covered campaign records. Clear the member to explore all rankings.'}</p>}
    {error && <p role="alert" className="network-notice">Campaign data could not be loaded. {error} <button onClick={() => setRetry(value => value + 1)}>Retry</button></p>}
    {mode === 'map' && (index ? <NexusExplorer embedded index={index} selection={mapSelection} onSelect={selectMap} onOpen={onOpen} unavailableMember={unavailable} /> : <p role="status">Loading disclosure map…</p>)}
    {(mode === 'rankings' || visitedRankings) && (!error || snapshot) && <div hidden={mode !== 'rankings'}>
      <Influence embedded suppliedSnapshot={snapshot} member={subject?.rankingId ?? ''} onMember={selectMember} unavailableMember={unavailable} />
    </div>}
  </section>
}
