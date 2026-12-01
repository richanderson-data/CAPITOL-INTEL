import { MemberLink, SourceLink } from './InspectorContext'
import type { OrganizationIdentity } from './inspectorModel'
const dollars = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2})
export function OrganizationDossier({ organization, limit = 20, onShowMore }: { organization: OrganizationIdentity; limit?:number; onShowMore?:()=>void }) {
  const records = organization.records ?? []
  const investigate = organization.id ? new URLSearchParams({group:organization.id,topic:`What do the public records show about ${organization.name}?`,...(organization.year ? {year:organization.year}: {})}) : null
  return <div className="organization-dossier">
    <p>{organization.category ?? 'Organization named in the selected evidence'}</p>
    {organization.connectedOrganization && <p>FEC connected organization: <strong>{organization.connectedOrganization}</strong></p>}
    {organization.coverage && <p className="inspector-note">{organization.coverage}</p>}
    {records.length > 0 && <><h3>Documented links · {records.length}</h3><p>These are individual source entries. Relationships retain their reported type.</p>
      <p>Showing {Math.min(limit,records.length)} of {records.length} source entries.</p>
      <ul className="inspector-records">{records.slice(0,limit).map((record,index) => <li key={`${record.url}:${index}`}>
        <MemberLink member={record.member} /><p>{record.relation} · {record.date}{record.amount !== undefined && ` · ${dollars.format(record.amount)}`}</p>
        <SourceLink source={{title:`${organization.name} · ${record.relation}`,url:record.url,kind:'Campaign or lobbying filing',eventDate:record.date,excerpt:`${organization.name} · ${record.member.name} · ${record.relation}${record.amount !== undefined ? ` · ${dollars.format(record.amount)}` : ''} · ${record.date}`}}>Inspect filing ↗</SourceLink>
      </li>)}</ul>{limit < records.length && <button type="button" className="inspector-primary" onClick={onShowMore}>Show more records</button>}</>}
    {organization.sources?.length ? <><h3>Supporting sources</h3><ul className="inspector-records">{organization.sources.map((source,index) => <li key={index}><SourceLink source={source} />{source.excerpt && <p>{source.excerpt}</p>}</li>)}</ul></> : !records.length && <p>No additional organization records were supplied by this view.</p>}
    {investigate && <p><a href={`#thread?${investigate}`}>Investigate in THREAD →</a></p>}
    <p className="inspector-note">A documented payment, role or connection does not by itself establish influence over a particular decision or wrongdoing.</p>
  </div>
}
