import { SourceLink, useInspector } from './InspectorContext'
import { groupOrganizationRecords, type OrganizationIdentity } from './inspectorModel'
import { useEffect, useState } from 'react'
import { request } from './argusShared'
import { memberDirectory } from './memberDirectory'
import './influence.css'

type Kind = 'pac' | 'super-pac' | 'lda'
type Record = { member: string; date: string; relation: string; url: string; amount: number }
type Group = { id: string; name: string; kind: Kind; organization: string; records: Record[] }
export type InfluenceSnapshot = { covered_members: number; members?: { [id: string]: { name: string; district: string; source: string; candidate_id?: string } }; coverage?: string; groups: Group[] }
type Ranked = Group & { reach: number; rank: number }

const labels = { pac: 'PAC', 'super-pac': 'Super PAC', lda: 'Lobbying registrant' }
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })

export function Influence({ embedded = false, suppliedSnapshot = null, member = '', onMember = () => {}, unavailableMember = false }: {
  embedded?: boolean; suppliedSnapshot?: InfluenceSnapshot | null; member?: string; onMember?: (id: string) => void; unavailableMember?: boolean
}) {
  const [loadedSnapshot, setSnapshot] = useState<InfluenceSnapshot | null>(null)
  const snapshot = embedded ? suppliedSnapshot : loadedSnapshot
  const [year, setYear] = useState('')
  const [kind, setKind] = useState<Kind | ''>('')
  const [query, setQuery] = useState('')
  const { open } = useInspector()
  const [limit, setLimit] = useState(15)
  const [error, setError] = useState('')

  useEffect(() => {
    if (embedded) return
    const controller = new AbortController()
    request<InfluenceSnapshot>('/api/influence', { signal: controller.signal }).then(setSnapshot)
      .catch(failure => { if (!controller.signal.aborted) setError((failure as Error).message) })
    return () => controller.abort()
  }, [embedded])

  useEffect(() => { setLimit(15) }, [member])

  const years = [...new Set(snapshot?.groups.flatMap(group => group.records.map(row => row.date.slice(0, 4))) ?? [])].sort().reverse()
  const results = (snapshot?.groups ?? [])
    .filter(group => !unavailableMember && (!kind || group.kind === kind) && `${group.name} ${group.organization}`.toLowerCase().includes(query.trim().toLowerCase()))
    .map(group => {
      const records = group.records.filter(row => (!year || row.date.startsWith(year)) && (!member || row.member === member))
      return { ...group, records, reach: new Set(records.map(row => row.member)).size }
    })
    .filter(group => group.reach > 0)
    .sort((a, b) => b.reach - a.reach || a.name.localeCompare(b.name))
  let rank = 0
  const ranked: Ranked[] = results.map((group, i) => {
    if (group.reach !== results[i - 1]?.reach) rank = i + 1
    return { ...group, rank }
  })

  function resetSelection() { setLimit(15) }

  function organization(group: Ranked): OrganizationIdentity {
    return {name:group.name,id:group.id,category:labels[group.kind],connectedOrganization:group.organization,year,coverage:snapshot?.coverage,
      records:group.records.map(row=>({member:{name:snapshot?.members?.[row.member]?.name ?? memberDirectory[row.member]?.name ?? row.member,
        district:snapshot?.members?.[row.member]?.district ?? row.member,source:snapshot?.members?.[row.member]?.source,
        candidateId:snapshot?.members?.[row.member]?.candidate_id},date:row.date,relation:row.relation,url:row.url,amount:row.amount}))}
  }

  return <section className={`influence${embedded ? ' influence-embedded' : ''}`} aria-labelledby="influence-title">
    <header className="influence-heading">
      {embedded ? <h2 id="influence-title">Influence <em>rankings</em></h2> : <h1 id="influence-title">Political <em>Influence</em></h1>}
      <p>Ranked by documented reach across {snapshot?.covered_members ?? 'the'} covered House candidates.</p>
      {snapshot?.coverage && <p className="influence-note">{snapshot.coverage}</p>}
    </header>
    <section className="influence-index" aria-labelledby="influence-leaderboard">
      <div className="influence-index-head">
        <h2 id="influence-leaderboard">Leaderboard</h2>
        <details>
          <summary>How it’s scored</summary>
          <p>One point per distinct covered candidate with a matching record in the selected year and category. Ties share a rank.</p>
          <p>Direct contributions, independent spending for or against candidates, and named honorees in LD-203 are separate record types. The score measures documented reach in this sample. FEC records cover 2023–2024 and sampled LD-203 reports cover 2025.</p>
        </details>
      </div>
      <div className="influence-filters">
        <label>Member<select disabled={!snapshot} value={unavailableMember ? '__unmatched' : member} onChange={event => { onMember(event.target.value); resetSelection() }}>
          {unavailableMember && <option value="__unmatched" disabled>Map member has no verified campaign match</option>}
          <option value="">All covered candidates</option>
          {Object.entries(snapshot?.members ?? {}).sort((a, b) => a[1].name.localeCompare(b[1].name)).map(([id, person]) =>
            <option key={id} value={id}>{person.name} · {person.district}</option>)}
        </select></label>
        <label>Find a group<input type="search" value={query} placeholder="Group or connected organization"
          onChange={event => { setQuery(event.target.value); resetSelection() }} /></label>
        <label>Year<select value={year} onChange={event => { setYear(event.target.value); resetSelection() }}>
          <option value="">All years</option>{years.map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>Record type<select value={kind} onChange={event => { setKind(event.target.value as Kind | ''); resetSelection() }}>
          <option value="">All types</option><option value="pac">PACs</option>
          <option value="super-pac">Super PACs</option><option value="lda">Lobbying registrants</option>
        </select></label>
      </div>
      {error && <p className="influence-note" role="alert">{error}</p>}
      {!error && !snapshot && <p className="influence-note" role="status">Loading public records…</p>}
      {snapshot && !unavailableMember && ranked.length === 0 && <p className="influence-note" role="status">No groups match these filters.</p>}
      {ranked[0] && <section className="influence-takeaway" aria-label="Takeaway">
        <h2>{ranked[0].name}</h2>
        <p>Appears in records for <strong>{ranked[0].reach} covered {ranked[0].reach === 1 ? 'candidate' : 'candidates'}</strong>{year && ` in ${year}`}.
          {' '}{member ? 'Groups below are linked to the selected member.' : 'This is the highest documented reach under these filters.'}</p>
        <p>{ranked.filter(group => group.rank === 1).length > 1 && `${ranked.filter(group => group.rank === 1).length} groups share this rank. `}
          {ranked.length.toLocaleString()} groups have matching records. Open any group for names, dates, amounts, and original filings.</p>
        <ul>{groupOrganizationRecords(organization(ranked[0]).records??[]).slice(0,3).map(person=><li key={person.key}>
          <strong>{person.member.name}</strong>{' · '}{person.records.length} selected source {person.records.length===1?'entry':'entries'}
          <details><summary>View dated records</summary>{person.records.map((row,index)=><p key={`${row.url}:${index}`}>
            {row.relation}{' · '}{row.amount===undefined?'Amount not supplied':currency.format(row.amount)}{' · '}{row.date}{' · '}
            <SourceLink source={{title:`${ranked[0].name} · ${row.relation}`,url:row.url,kind:labels[ranked[0].kind],eventDate:row.date}}>Inspect filing ↗</SourceLink>
          </p>)}</details>
        </li>)}</ul>
        <p>Amounts shown are individual reported entries. Reach counts candidates with source records.</p>
      </section>}
      {ranked.length > 0 && <div className="influence-table-scroll">
        <table>
          <thead><tr><th scope="col">Rank</th><th scope="col">Group</th><th scope="col">Reach</th></tr></thead>
          {ranked.slice(0, limit).map(group => <tbody key={group.id}>
            <tr>
              <td>{group.rank}</td>
              <td><button type="button" aria-haspopup="dialog"
                onClick={() => open({type:'organization',organization:organization(group)})}>
                <strong>{group.name}</strong><small>{labels[group.kind]}</small>
              </button></td>
              <td><strong>{group.reach}</strong><span className="influence-meter" aria-hidden="true">
                <span style={{ width: `${100 * group.reach / (snapshot?.covered_members ?? 1)}%` }} /></span></td>
            </tr>

          </tbody>)}
        </table>
      </div>}
      {limit < ranked.length && <button className="influence-more" type="button" onClick={() => setLimit(limit + 15)}>Show more groups</button>}
    </section>
  </section>
}

