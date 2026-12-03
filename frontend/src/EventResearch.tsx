import {useEffect,useState} from 'react'
import {MemberLink,SourceLink} from './InspectorContext'
import {request} from './argusShared'
import {ReviewRadar} from './ReviewRadar'
import {assetTypeLabel,houseAssetCodes} from './assetClassification'
import './event-research.css'
type Event={event_id:string;version:number;member_id:string;member_name:string;state_district:string|null;owner:string;action:string;trade_date:string|null;filing_date:string;available_at:string;first_available_at:string;superseded_at:string|null;asset_name:string;ticker:string|null;asset_type_code:string|null;amount_min_usd:number|null;amount_max_usd:number|null;filing_id:string;source_row_index:number;source_url:string;source_sha256:string;quality_flags:string[];suspicious_factor:number|null;display_group_id?:string;possible_repeat_records?:Event[]}
type Summary={as_of:string;active_events:number;members:{id:string;name:string}[];years:string[];owners:string[];asset_codes:string[];coverage:{raw_rows:number;event_versions:number;filings:number;non_member_filings:number};provenance:{revision:string;downloaded_at:string;upstream_generated_at:string};availability_note:string}
type Results={entries:Event[];total:number;display_total:number;possible_repeat_groups:number;members:number;has_more:boolean;as_of:string;top_asset_labels:{ticker:string|null;asset:string;code:string|null;events:number}[]}
const amount=(n:number|null)=>n===null?'Not disclosed':new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2}).format(n)
export function EventResearch({initialEvent='',initialAsOf='2025-12-31'}:{initialEvent?:string;initialAsOf?:string}){
 const [asOf,setAsOf]=useState(initialAsOf),[search,setSearch]=useState(initialEvent),[member,setMember]=useState(''),[year,setYear]=useState(''),[owner,setOwner]=useState(''),[asset,setAsset]=useState(''),[sort,setSort]=useState('recent'),[offset,setOffset]=useState(0)
 const [meta,setMeta]=useState<Summary|null>(null),[data,setData]=useState<Results|null>(null),[selected,setSelected]=useState<Event|null>(null),[history,setHistory]=useState<Event[]|null>(null),[error,setError]=useState(''),[historyError,setHistoryError]=useState(''),[loading,setLoading]=useState(true),[retry,setRetry]=useState(0)
 const params=new URLSearchParams({as_of:asOf,search,member,owner,asset,sort,offset:String(offset),group_repeats:'true'})
 if(year)params.set('year',year)
 const query=params.toString()
 useEffect(()=>{
  const controller=new AbortController()
  request<Summary>(`/api/events/summary?as_of=${encodeURIComponent(asOf)}`,{signal:controller.signal}).then(value=>{if(!controller.signal.aborted)setMeta(value)}).catch(failure=>{if(!controller.signal.aborted)setError((failure as Error).message)})
  return ()=>controller.abort()
 },[asOf,retry])
 useEffect(()=>{
  const controller=new AbortController();setLoading(true);setError('');setSelected(null)
  const timer=setTimeout(()=>{request<Results>(`/api/events?${query}`,{signal:controller.signal}).then(value=>{if(!controller.signal.aborted){setData(value);setSelected(value.entries[0]??null);setLoading(false)}}).catch(failure=>{if(!controller.signal.aborted){setError((failure as Error).message);setLoading(false);setData(null)}})},200)
  return ()=>{controller.abort();clearTimeout(timer)}
 },[query,retry])
 useEffect(()=>{
  setHistory(null);setHistoryError('')
  if(!selected)return
  const controller=new AbortController()
  request<{versions:Event[]}>(`/api/events/${encodeURIComponent(selected.event_id)}/versions?as_of=${encodeURIComponent(asOf)}`,{signal:controller.signal}).then(value=>{if(!controller.signal.aborted)setHistory(value.versions)}).catch(failure=>{if(!controller.signal.aborted)setHistoryError((failure as Error).message)})
  return ()=>controller.abort()
 },[selected?.event_id,asOf])
 function change(action:()=>void){action();setOffset(0)}
 const source=(e:Event)=>({title:`House filing ${e.filing_id} · source index ${e.source_row_index}`,url:e.source_url,filingId:e.filing_id,sha256:e.source_sha256,eventDate:e.trade_date,kind:'Hugging Face reconciled event',contentStatus:'Normalized event, not a verbatim source quote',excerpt:`${e.member_name} · ${e.action} · ${e.asset_name} · ${e.trade_date??'Trade date unspecified'} · Owner: ${e.owner}. Reported asset type: ${assetTypeLabel(e.asset_type_code)}. Disclosed range: ${amount(e.amount_min_usd)} to ${amount(e.amount_max_usd)}. Event ${e.event_id}, version ${e.version}. Source row index ${e.source_row_index} is zero-based, not a printed row ID.`})
 return <section className="event-research" aria-labelledby="event-research-title">
  <header className="event-heading"><div><p>PINNED DATA · RECONCILED EVENTS · POINT-IN-TIME VERSIONS</p><h2 id="event-research-title">What was public, <em>when?</em></h2><p>Research House disclosures using the version available on your selected date. Raw filing rows stay available in the original source archive.</p></div></header>
  <div className="event-filters"><label>Known by<input type="date" value={asOf} min="2021-01-01" max={meta?.provenance.upstream_generated_at.slice(0,10)??'2026-11-30'} onInput={e=>{const value=e.currentTarget.value;change(()=>setAsOf(value))}}/></label><label>Search events<input type="search" maxLength={200} value={search} placeholder="Member, ticker, asset, filing or event ID" onChange={e=>change(()=>setSearch(e.target.value))}/></label>
   <label>Member<select value={member} onChange={e=>change(()=>setMember(e.target.value))}><option value="">All covered members</option>{meta?.members.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
   <label>Trade year<select value={year} onChange={e=>change(()=>setYear(e.target.value))}><option value="">All trade years</option>{meta?.years.map(y=><option key={y}>{y}</option>)}</select></label>
   <label>Asset type<select value={asset} onChange={e=>change(()=>setAsset(e.target.value))}><option value="">All asset types</option>{meta?.asset_codes.map(code=><option key={code} value={code}>{assetTypeLabel(code)}</option>)}</select></label>
   <label>Reported owner<select value={owner} onChange={e=>change(()=>setOwner(e.target.value))}><option value="">All ownership</option>{meta?.owners.map(o=><option key={o} value={o}>{o.replaceAll('_',' ')}</option>)}</select></label>
   <label>Sort events<select value={sort} onChange={e=>change(()=>setSort(e.target.value))}><option value="recent">Newest trade date</option><option value="priority">Highest Suspicious Factor</option></select></label>
  </div>
  {error && <p role="alert" className="event-error">{error} <button onClick={()=>setRetry(v=>v+1)}>Retry</button></p>}
  <div className="event-summary" role="status"><strong>{loading?'Updating…':`${data?.total.toLocaleString()??'—'} reconciled events`}</strong><span>{loading?'':`${data?.members??0} reporting members · versions known by ${data?.as_of??asOf}`}</span></div>
  {meta && <details className="event-provenance"><summary>Coverage, provenance &amp; exclusions</summary><p>{meta.coverage.raw_rows.toLocaleString()} source rows across {meta.coverage.filings.toLocaleString()} House filings; {meta.coverage.event_versions.toLocaleString()} retained event versions. Reconciliation follows the publisher’s rules. Extraction includes model-assisted records; structured fields still require original-PDF checks. Versions of the same upstream event are reconciled. Matching entries assigned different event IDs are grouped as possible repeated disclosures, not confirmed duplicates. They remain separate in exports and analytical calculations; counts and results may include repeated reports. {meta.coverage.non_member_filings} non-member filings remain in the source tables and are excluded from member-event analysis.</p><p>{meta.availability_note}</p><p>Source revision <code>{meta.provenance.revision}</code> · downloaded {meta.provenance.downloaded_at}. Counts describe the chosen House sample, not all Congress or holdings.</p><p><a href="https://huggingface.co/datasets/austin-starks/congressional-stock-trades" target="_blank" rel="noreferrer">Dataset and methodology ↗</a> · <a href={`/api/events/summary?as_of=${encodeURIComponent(asOf)}`} target="_blank" rel="noreferrer">Snapshot provenance JSON ↗</a></p></details>}
  {!loading && data && data.possible_repeat_groups>0 && <p className="event-caveat">{data.possible_repeat_groups} possible repeated-disclosure {data.possible_repeat_groups===1?'group':'groups'} shown together · {data.display_total.toLocaleString()} displayed items. Matching details do not prove one underlying trade. Every event remains in analytical counts and CSV exports.</p>}
  {!loading && data?.entries.length===0 && <p>No events match. Try a later availability date or clear the search and filters.</p>}
  {!loading && data && <div className="event-layout"><div>
   {data.top_asset_labels.length>0 && <details className="event-provenance"><summary>Most reported asset labels in this selection</summary><ol>{data.top_asset_labels.map((item,i)=><li key={i}>{item.asset} ({item.ticker??'No ticker'} · {assetTypeLabel(item.code)}) — {item.events} events</li>)}</ol><p>Counts concern reported labels, not independently verified distinct companies, positions or trade values.</p></details>}
   <ul className="event-list">{data.entries.map(e=><li key={e.display_group_id??e.event_id}>
    <button className="event-row" onClick={()=>setSelected(e)} aria-pressed={selected?.event_id===e.event_id}><span>{e.trade_date??'Date unspecified'} · {e.action} · {e.owner.replaceAll('_',' ')}</span><strong>{e.asset_name}</strong><span>{e.member_name} · {assetTypeLabel(e.asset_type_code)}</span><span>{amount(e.amount_min_usd)} – {amount(e.amount_max_usd)}</span>{sort==='priority' && <b>Suspicious Factor {e.suspicious_factor===null?'Not scored':`${e.suspicious_factor}/100`}</b>}<small>Event version {e.version} · filing {e.filing_id}</small></button>
    {Boolean(e.possible_repeat_records?.length) && <details className="event-repeat"><summary>Possible repeated disclosure · {e.possible_repeat_records!.length} filings</summary>
      <p>Same reported transaction details across different filings. Separate trades remain possible, especially when ownership is unspecified. Select each record to inspect its source, score, and THREAD link.</p>
      {e.possible_repeat_records!.map(record=><button type="button" className="event-row" key={record.event_id} aria-pressed={selected?.event_id===record.event_id} onClick={()=>setSelected(record)}>
        <strong>Filing {record.filing_id} · filed {record.filing_date}</strong><span>Available {record.available_at}</span><small>{record.event_id} · version {record.version} · source index {record.source_row_index}</small>
      </button>)}
    </details>}
   </li>)}</ul>
   <div className="event-pagination"><button disabled={!offset} onClick={()=>setOffset(v=>Math.max(0,v-50))}>Previous events</button><span>Page {Math.floor(offset/50)+1} of {Math.max(1,Math.ceil(data.display_total/50))}</span><button disabled={!data.has_more} onClick={()=>setOffset(v=>v+50)}>Next events</button></div>
   <a className="event-export" href={`/api/events/export?${params}`}>Export all underlying events as CSV ↗</a>
  </div><aside className="event-detail" aria-label="Selected reconciled event">{selected?<>
   <p>RECONCILED EVENT · VERSION {selected.version}</p><h3>{selected.asset_name}</h3><MemberLink member={{name:selected.member_name,bioguide:selected.member_id,district:selected.state_district??undefined,source:selected.source_url}}/>
   <dl>{[['Reported asset type',assetTypeLabel(selected.asset_type_code)],['Reported owner',selected.owner.replaceAll('_',' ')],['Trade date',selected.trade_date??'Not disclosed'],['Filed',selected.filing_date],['Available from',selected.available_at],['Superseded at',selected.superseded_at??'Not superseded in this snapshot'],['Reported range',`${amount(selected.amount_min_usd)} – ${amount(selected.amount_max_usd)}`],['Source row index',`${selected.source_row_index} (zero-based; not printed ID)`]].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
   <p><a href={houseAssetCodes} target="_blank" rel="noreferrer">House asset-type definitions ↗</a></p>
   {selected.quality_flags.length>0 && <p className="event-caveat">Source limitations: {selected.quality_flags.join(' · ')}</p>}
   <SourceLink source={source(selected)}>Inspect original disclosure ↗</SourceLink><p><a href={`#thread?event=${encodeURIComponent(selected.event_id)}&asof=${asOf}`}>Develop this event in THREAD →</a></p>
   <ReviewRadar key={`${selected.event_id}:${asOf}`} filing={selected.filing_id} row={0} eventId={selected.event_id} asOf={asOf}/>
   <details className="event-provenance"><summary>Event versions &amp; corrections · {history?.length??'…'}</summary>{historyError && <p role="alert">{historyError}</p>}{history?.map(e=><div className="event-version" key={e.version}><strong>Version {e.version}{e.version===selected.version?' · selected at this date':''}</strong><p>Available {e.available_at}{e.superseded_at?` until ${e.superseded_at}`:''}.</p><p>{e.trade_date} · {e.action} · {assetTypeLabel(e.asset_type_code)} · {amount(e.amount_min_usd)}–{amount(e.amount_max_usd)}</p><SourceLink source={source(e)}>Inspect this version’s source ↗</SourceLink></div>)}</details>
  </>:<p>Choose an event to inspect.</p>}</aside></div>}
 </section>
}
