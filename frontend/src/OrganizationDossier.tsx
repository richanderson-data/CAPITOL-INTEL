import { MemberLink, SourceLink } from './InspectorContext'
import { groupOrganizationRecords, type OrganizationIdentity } from './inspectorModel'
const dollars = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2})
export function OrganizationDossier({ organization, limit = 20, onShowMore }: { organization: OrganizationIdentity; limit?:number; onShowMore?:()=>void }) {
  const records = organization.records ?? []
  const people = groupOrganizationRecords(records)
  const investigate = organization.id ? new URLSearchParams({group:organization.id,topic:`What do the public records show about ${organization.name}?`,...(organization.year ? {year:organization.year}: {})}) : null
  return <div className="organization-dossier">
    <p>{organization.category ?? 'Organization named in the selected evidence'}</p>
    {organization.connectedOrganization && <p>FEC connected organization: <strong>{organization.connectedOrganization}</strong></p>}
    {organization.coverage && <p className="inspector-note">{organization.coverage}</p>}
    {records.length > 0 && <><h3>Documented links · {people.length} people</h3><p>{records.length} selected source entries. Amounts are individual reported entries, not total contributions.</p>
      <p>Showing {Math.min(limit,people.length)} of {people.length} people.</p>
      <ul className="inspector-records">{people.slice(0,limit).map(person => <li key={person.key}>
        <MemberLink member={person.member} />
        <details><summary>{person.records.length} saved source {person.records.length===1?'entry':'entries'}</summary>
          {person.records.map((record,index) => <div className="organization-source-entry" key={`${record.url}:${index}`}>
            <p>{record.relation} · {record.date}{record.amount !== undefined && ` · ${dollars.format(record.amount)}`}</p>
            <SourceLink source={{title:`${organization.name} · ${record.relation}`,url:record.url,kind:'Campaign or lobbying filing',eventDate:record.date,excerpt:`${organization.name} · ${record.member.name} · ${record.relation}${record.amount !== undefined ? ` · ${dollars.format(record.amount)}` : ''} · ${record.date}`}}>Inspect filing ↗</SourceLink>
          </div>)}
        </details>
      </li>)}</ul>{limit < people.length && <button type="button" className="inspector-primary" onClick={onShowMore}>Show more people</button>}</>}

    {organization.sources?.length ? <><h3>Supporting sources</h3><ul className="inspector-records">{organization.sources.map((source,index) => <li key={index}><SourceLink source={source} />{source.excerpt && <p>{source.excerpt}</p>}</li>)}</ul></> : !records.length && <p>No additional organization records were supplied by this view.</p>}
    {investigate && <p><a href={`#thread?${investigate}`}>Investigate in THREAD →</a></p>}
    <p className="inspector-note">A documented payment, role or connection does not by itself establish influence over a particular decision or wrongdoing.</p>
  </div>
}
