import { useEffect, useRef } from 'react'
import { memberDirectory, type MemberProfile, type Reference } from './memberDirectory'
import type { GraphNode } from './nexusGraph'
import './member-dossier.css'
import { OrganizationLink, SourceLink } from './InspectorContext'

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 })
const districtLabel = (district: string) => district.slice(0, 2) + '–' + district.slice(2)

export function memberProfile(node: GraphNode | undefined) {
  const person = node?.kind === 'member' ? memberDirectory[node.detail] : undefined
  return person && node?.id === `member:${person.bioguide}` ? person : undefined
}

export function MemberRoster({ members, active, onOpen }: {
  members: GraphNode[]
  active: string | undefined
  onOpen: (id: string) => void
}) {
  const strip = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const list = strip.current
    const button = list?.querySelector('button[aria-pressed="true"]')
    if (!list || !button) return
    const frame = list.getBoundingClientRect()
    const item = button.getBoundingClientRect()
    if (item.left < frame.left || item.right > frame.right) {
      list.scrollLeft += item.left - frame.left - (frame.width - item.width) / 2
    }
  }, [active])

  return <section className="nexus-member-roster" aria-labelledby="nexus-members-title">
    <div className="nexus-member-roster-heading">
      <h2 id="nexus-members-title">House members</h2>
      <span>{members.length} in this view</span>
    </div>
    <div className="nexus-member-strip" ref={strip}>
      {members.map(node => {
        const person = memberProfile(node)
        return <button key={node.id} type="button" aria-pressed={active === node.id} onClick={() => onOpen(node.id)}>
          {person && <img src={person.portrait} alt="" width="32" height="39" loading={active === node.id ? 'eager' : 'lazy'} />}
          <span>
            <strong>{person?.name ?? node.label}</strong>
            <small>{person && <span data-party={person.party}>{person.party} · </span>}{districtLabel(node.detail)}</small>
          </span>
        </button>
      })}
    </div>
  </section>
}

function Source({ href, children, title, excerpt, kind, eventDate }: { href: string; children: string; title?:string; excerpt?:string; kind?:string; eventDate?:string }) {
  return <SourceLink source={{title:title ?? children,url:href,excerpt,kind,eventDate}}>{children} ↗</SourceLink>
}

function References({ items }: { items: Reference[] }) {
  return <div className="dossier-references">
    {items.map((item, i) => <div key={item.label + item.source + i}>
      <strong>{item.label}</strong><p>{item.detail}</p><Source href={item.source} title={item.label} excerpt={item.detail} kind="Dated role or relationship source">Source</Source>
    </div>)}
  </div>
}

export function MemberDossier({ person, sections, onSection }: { person: MemberProfile; sections?: Record<string,boolean>; onSection?: (section:string,open:boolean)=>void }) {
  return <div className="member-dossier">
    <div className="dossier-identity">
      <a href={person.portrait_source} target="_blank" rel="noreferrer" aria-label={`Official portrait of ${person.name}`}>
        <img src={person.portrait} width="74" height="92" alt={person.name} />
      </a>
      <div>
        <h3>{person.name}</h3>
        <p><span data-party={person.party}>{person.party}</span> · {districtLabel(person.district)}</p>
        <Source href={person.profile_source} title={`${person.name} · official biography`}>Official biography</Source>
        {person.roster_date && <p>House roster dated {person.roster_date}</p>}
      </div>
    </div>

    <p className="dossier-sample-note">This profile shows selected saved records, not a complete contribution or lobbying history. <a href="#network?view=rankings">Open the broader campaign sample in Network →</a></p>

    <details open={sections?.roles} onToggle={event=>onSection?.('roles',event.currentTarget.open)}>
      <summary>House roles and caucuses <span>{person.committees.length + person.groups.length}</span></summary>
      {person.committees.length + person.groups.length
        ? <References items={[...person.committees, ...person.groups]} />
        : <p>The selected public sources list no roles for this profile.</p>}
    </details>

    <details open={sections?.lobbying} onToggle={event=>onSection?.('lobbying',event.currentTarget.open)}>
      <summary>Lobbying disclosures <span>{person.lobby_checked ? person.lobby_reports.length : '—'}</span></summary>
      <p>Examples from 2025 LD‑203 reports where a registered organization named this member as the honoree.</p>
      {person.lobby_reports.length ? <div className="dossier-references">
        {person.lobby_reports.map(item => <div key={item.label}>
          <OrganizationLink organization={{name:item.label,sources:[{title:`LD-203 filing naming ${person.name}`,url:item.source,eventDate:item.date,kind:'LD-203 filing',excerpt:`${dollars.format(item.amount)} reported by ${item.contributor} to ${item.detail} · ${item.date}`}]}}><strong>{item.label}</strong></OrganizationLink>
          <p>{dollars.format(item.amount)} reported by {item.contributor} to {item.detail} · {item.date}</p>
          <Source href={item.source} title={`${item.label} · ${person.name}`} kind="LD-203 filing" eventDate={item.date} excerpt={`${dollars.format(item.amount)} reported by ${item.contributor} to ${item.detail} · ${item.date}`}>LD‑203 filing</Source>
        </div>)}
      </div> : <p>{person.lobby_checked ? 'No matches in the sampled reports.' : 'No verified lobbying sample is available for this profile.'}</p>}
      <p>Senate Office of Public Records cannot vouch for the data or analyses derived from these data after the data have been retrieved from LDA.gov.</p>
    </details>

    <details open={sections?.campaign} onToggle={event=>onSection?.('campaign',event.currentTarget.open)}>
      <summary>Sampled PAC payments <span>{person.campaign_groups.length}</span></summary>
      <p>Selected large individual payments from organization PACs to the principal campaign committee in the 2023–24 cycle.</p>
      {person.campaign_groups.length ? <div className="dossier-references">
        {person.campaign_groups.map(item => <div key={item.committee}>
          <OrganizationLink organization={{name:item.label,sources:[{title:`PAC contribution to ${person.name}`,url:item.source,eventDate:item.date,kind:'FEC contribution',excerpt:`${dollars.format(item.amount)} from ${item.detail} · ${item.date}`}]}}><strong>{item.label}</strong></OrganizationLink>
          <p>{dollars.format(item.amount)} from {item.detail} · {item.date}</p>
          <Source href={item.source} title={`${item.label} · contribution to ${person.name}`} kind="FEC contribution" eventDate={item.date} excerpt={`${dollars.format(item.amount)} from ${item.detail} · ${item.date}`}>Filed report</Source>{' · '}<Source href={item.committee} title={item.detail} kind="FEC committee record">PAC record</Source>
        </div>)}
      </div> : <p>No payments are saved in this profile’s sample. This does not mean no contributions were received.</p>}
      <Source href={person.fec_source} title={`${person.name} · FEC candidate record`}>FEC candidate record</Source>
    </details>

    <details open={sections?.officials} onToggle={event=>onSection?.('officials',event.currentTarget.open)}>
      <summary>Documented links to officials <span>{person.officials.length}</span></summary>
      {person.officials.length ? <References items={person.officials} /> : <p>No links documented in the selected sources.</p>}
    </details>
  </div>
}
