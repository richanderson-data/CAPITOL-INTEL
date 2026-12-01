import { useEffect, useRef, useState } from 'react'
import { MemberDossier } from './MemberDossier'
import { memberDirectory } from './memberDirectory'
import { OrganizationDossier } from './OrganizationDossier'
import { SourceLink } from './InspectorContext'
import { cachedDocument, houseDocument, resolveProfile, safeSourceUrl, type InspectorTarget, type SourceDocument } from './inspectorModel'
import type { VaultIndex } from './FilingsCoverage'

function DocumentInspector({ source, index, onOpenTrade }: { source: SourceDocument; index: VaultIndex | null; onOpenTrade:(id:string,row:number)=>void }) {
  const [preview, setPreview] = useState(false)
  useEffect(() => setPreview(false), [source.url])
  const house = houseDocument(source.url)
  const id = house && (!source.filingId || source.filingId === house.id) ? house.id : undefined
  const record = id ? index?.records.find(item => item.filing_id === id && item.source_url === source.url) : undefined
  const cached = cachedDocument(source,record)
  const row = record?.transactions.find(item => item.row_number === source.row)
  return <div className="document-inspector">
    <p>{source.kind ?? (house ? 'House disclosure' : 'Public source')}{source.publisher && ` · ${source.publisher}`}</p>
    {/headline|search result/i.test(source.kind ?? '') && <p className="inspector-warning">Discovery lead: the original article has not been established as read by this saved record.</p>}
    {source.contentStatus === 'metadata_only' && <p className="inspector-warning">Metadata only: the original document text was unavailable in this saved evidence.</p>}
    {source.sha256 && record?.sha256 && source.sha256 !== record.sha256 && <p className="inspector-warning">The saved evidence fingerprint differs from the current archive metadata. The cached preview is disabled; inspect the original source and case version before relying on this copy.</p>}
    <dl className="inspector-facts">
      {source.published && <div><dt>{source.dateBasis ?? 'Publication date'}</dt><dd>{source.published}</dd></div>}
      {source.eventDate && <div><dt>Event date</dt><dd>{source.eventDate}</dd></div>}
      {id && <div><dt>Filing / index year</dt><dd>#{id} · {house?.year}{source.row && ` · row ${source.row}`}</dd></div>}
      {record && <><div><dt>Reported by</dt><dd>{record.name} · {record.district}</dd></div><div><dt>Filed</dt><dd>{record.filed}</dd></div><div><dt>Import status</dt><dd>{record.status}</dd></div></>}
    </dl>
    {source.excerpt ? <><h3>Saved excerpt / record summary</h3><blockquote>{source.excerpt}</blockquote><p className="inspector-note">Shown as saved with this evidence. Opening this panel does not re-verify the source.</p></> : <p>No excerpt was saved for this source. Open the original document to inspect its contents.</p>}
    <div className="inspector-actions">
      {safeSourceUrl(source.url) && <a href={safeSourceUrl(source.url)} target="_blank" rel="noreferrer">Open original source ↗</a>}
      {cached && <button type="button" onClick={() => setPreview(!preview)}>{preview ? 'Hide PDF preview' : 'Preview saved PDF'}</button>}
      {id && row && <button type="button" onClick={() => onOpenTrade(id,row.row_number)}>Inspect transaction row {row.row_number} →</button>}
    </div>
    {preview && cached && <><iframe className="inspector-pdf" src={cached} title={`Saved House filing ${id}`} /><a href={cached} target="_blank" rel="noreferrer">Open saved PDF in a separate tab ↗</a></>}
    {(record?.sha256 || source.sha256) && <details><summary>Document fingerprint (SHA-256)</summary><code>{source.sha256 ?? record?.sha256}</code></details>}
    <p className="inspector-url">{source.url}</p>
  </div>
}

export function SharedInspector({ target, depth, index, onBack, onClose, onOpenTrade, onOpenNetwork }: {
  target: InspectorTarget; depth:number; index: VaultIndex | null; onBack:()=>void; onClose:()=>void
  onOpenTrade:(id:string,row:number)=>void; onOpenNetwork:(target:InspectorTarget)=>void
}) {
  const [sections, setSections] = useState<Record<string,Record<string,boolean>>>({})
  const [organizationLimits,setOrganizationLimits] = useState<Record<string,number>>({})
  const scrolls = useRef(new WeakMap<object,number>())
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialog.current?.showModal()
    const old = document.body.style.overflow; document.body.style.overflow='hidden'
    return () => { document.body.style.overflow=old; if (previous?.isConnected) previous.focus({preventScroll:true}) }
  }, [])
  useEffect(() => {
    heading.current?.focus({preventScroll:true})
    if (dialog.current) dialog.current.scrollTop=scrolls.current.get(target) ?? 0
  }, [target])
  const organizationKey = target.type === 'organization' ? `${target.organization.id ?? target.organization.name}:${target.organization.year ?? ''}` : ''
  const title = target.type === 'member' ? target.member.name : target.type === 'organization' ? target.organization.name : target.source.title
  const identityRecord = target.type === 'member' && target.member.source ? index?.records.find(record => record.source_url === target.member.source && record.name.replace(/^Hon\. /,'').toLowerCase() === target.member.name.replace(/^Hon\. /,'').toLowerCase()) : undefined
  const identity = target.type === 'member' ? {...target.member,district:target.member.district ?? identityRecord?.district} : null
  const profile = identity ? resolveProfile(identity,Object.values(memberDirectory)) : undefined
  return <dialog ref={dialog} className="shared-inspector" aria-labelledby="shared-inspector-title" onScroll={event=>scrolls.current.set(target,event.currentTarget.scrollTop)} onCancel={event=>{event.preventDefault();onClose()}}>
    <div className="inspector-toolbar">{depth > 1 && <button type="button" onClick={onBack}>← Back</button>}<button type="button" className="inspector-close" onClick={onClose}>Close inspector ×</button></div>
    <p className="inspector-eyebrow">{target.type === 'source' ? 'Evidence source' : `${target.type} profile`}</p>
    <h2 id="shared-inspector-title" ref={heading} tabIndex={-1}>{profile?.name ?? title}</h2>
    {target.type === 'member' && <>
      {profile ? <MemberDossier person={profile} sections={sections[profile.bioguide]} onSection={(section,open)=>setSections(previous => previous[profile.bioguide]?.[section] === open ? previous : {...previous,[profile.bioguide]:{...previous[profile.bioguide],[section]:open}})} /> : <><p>{identity?.district ? `Reported district: ${identity.district}` : 'District not supplied by this evidence.'}</p><p className="inspector-warning">No unique verified profile match. This panel preserves the reported identity without assigning another officeholder’s portrait, party or affiliations.</p></>}
      {target.member.source && <SourceLink source={{title:`Identity source for ${title}`,url:target.member.source}}>Inspect identity source ↗</SourceLink>}
      <p className="inspector-note">Profile sources have their own dates. They do not necessarily establish a role or affiliation on a transaction’s historical date.</p>
      {profile && <button type="button" className="inspector-primary" onClick={()=>onOpenNetwork({type:'member',member:{name:profile.name,district:profile.district,bioguide:profile.bioguide}})}>Explore member in Network →</button>}
    </>}
    {target.type === 'organization' && <OrganizationDossier organization={target.organization} limit={organizationLimits[organizationKey] ?? 20} onShowMore={()=>setOrganizationLimits(previous=>({...previous,[organizationKey]:(previous[organizationKey] ?? 20)+20}))} />}
    {target.type === 'source' && <DocumentInspector source={target.source} index={index} onOpenTrade={onOpenTrade} />}
  </dialog>
}
