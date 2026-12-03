export type MemberIdentity = { name: string; district?: string; bioguide?: string; candidateId?: string; source?: string }
export type SourceDocument = {
  title: string; url: string; publisher?: string; excerpt?: string; kind?: string; published?: string | null; eventDate?: string | null
  filingId?: string; row?: number; sha256?: string | null; contentStatus?: string; dateBasis?: string
}
export type OrganizationRecord = { member: MemberIdentity; date: string; relation: string; url: string; amount?: number }
export type OrganizationIdentity = { name: string; id?: string; category?: string; connectedOrganization?: string; records?: OrganizationRecord[]; sources?: SourceDocument[]; coverage?: string; year?: string }
export type InspectorTarget = { type: 'member'; member: MemberIdentity } | { type: 'organization'; organization: OrganizationIdentity } | { type: 'source'; source: SourceDocument }
export function safeSourceUrl(value: string) {
  try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : '' } catch { return '' }
}
export function houseDocument(url: string) {
  try { const u = new URL(url); const match = /^\/public_disc\/ptr-pdfs\/(20\d{2})\/(\d{1,16})\.pdf$/.exec(u.pathname)
    return u.protocol === 'https:' && u.hostname === 'disclosures-clerk.house.gov' && !u.username && !u.password && match ? { year: Number(match[1]), id: match[2] } : null
  } catch { return null }
}
export function resolveProfile<T extends { name: string; district: string; bioguide: string; fec_source: string }>(identity: MemberIdentity, profiles: T[]) {
  const key = (name: string) => {
    const [last, ...given] = name.split(',')
    return (given.length ? `${given.join(' ')} ${last}` : name).toLowerCase().match(/[a-z]+/g)?.filter(word => !['hon', 'honorable', 'dr', 'mr', 'mrs', 'jr', 'sr', 'ii', 'iii', 'iv'].includes(word)).join(' ')
  }
  const named = (profile: T) => Boolean(identity.district && key(identity.name)) && profile.district === identity.district && key(profile.name) === key(identity.name)
  const matches = profiles.filter(profile => identity.bioguide ? profile.bioguide === identity.bioguide
    : identity.candidateId ? (/\/candidate\/([^/?]+)/.exec(profile.fec_source)?.[1] ? /\/candidate\/([^/?]+)/.exec(profile.fec_source)?.[1] === identity.candidateId : named(profile))
    : named(profile))
  return matches.length === 1 ? matches[0] : undefined
}

export function cachedDocument(source: SourceDocument, record?: {filing_id:string;source_url:string;cached_pdf_url:string|null;sha256?:string|null}) {
  const house = houseDocument(source.url)
  if (!house || !record || (source.filingId && source.filingId !== house.id) || record.filing_id !== house.id || record.source_url !== source.url) return undefined
  if (!/^[a-f0-9]{64}$/i.test(record.sha256 ?? '') || (source.sha256 && source.sha256 !== record.sha256)) return undefined
  return record.cached_pdf_url === `/api/filings/${house.id}/pdf` ? record.cached_pdf_url : undefined
}

export function researchSourceDocument(source: {
  title:string; url:string; kind:string; publisher?:string; excerpt?:string; published?:string|null
  event_date?:string|null; date_basis?:string; content_status?:string
  filing?:{filing_id:string;row:number;sha256:string|null}
}): SourceDocument {
  return {title:source.title,url:source.url,kind:source.kind,publisher:source.publisher,excerpt:source.excerpt,
    published:source.kind==='House transaction' ? null : source.published,
    eventDate:source.event_date ?? (source.kind==='House transaction' ? source.published : undefined),
    dateBasis:source.date_basis ?? (source.kind==='Filed public record' ? 'Source record date' : undefined),
    filingId:source.filing?.filing_id,row:source.filing?.row,sha256:source.filing?.sha256,contentStatus:source.content_status}
}

/** Group only verified identifiers, or an exact reported name plus district.
 * Never merge people on surname or district alone. Keep every source entry.
 */
export function groupOrganizationRecords(records: OrganizationRecord[]) {
  const groups = new Map<string, {key:string; member:MemberIdentity; records:OrganizationRecord[]}>()
  records.forEach((record,index) => {
    const member=record.member
    const key=member.candidateId ? `fec:${member.candidateId}` : member.bioguide ? `bio:${member.bioguide}`
      : member.district ? `reported:${member.name}:${member.district}` : `unresolved:${index}`
    const group=groups.get(key)
    if(group) group.records.push(record)
    else groups.set(key,{key,member,records:[record]})
  })
  return [...groups.values()]
}
